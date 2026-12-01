"""Daily ARQ billing cron: trial expiry, card renewal, grace expiry, PromptPay reminders."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import get_logger
from app.core.tenant_context import list_active_tenant_ids, tenant_scoped_session
from app.models.operations import Notification
from app.models.tenant import Tenant
from app.services.billing import ensure_subscription
from app.services.omise import OmiseClient
from app.workers.billing_cron_helpers import (
    as_utc,
    has_promptpay_reminder,
    renew_card_subscription,
)

logger = get_logger("app.workers.billing_cron")
PROMPTPAY_REMINDER_DAYS = 3


@dataclass(frozen=True)
class BillingSweepSummary:
    """Counters summarizing one daily billing lifecycle sweep."""

    tenants_checked: int
    trials_expired: int
    subscriptions_canceled: int
    grace_suspended: int
    cards_renewed: int
    cards_failed: int
    promptpay_reminders: int


async def run_daily_billing_sweep(
    session_factory: async_sessionmaker[AsyncSession],
    omise_client: OmiseClient,
    *,
    now: datetime | None = None,
) -> BillingSweepSummary:
    """Execute all daily subscription lifecycle transitions under PostgreSQL FORCE RLS."""
    ts = now or datetime.now(UTC)
    async with session_factory() as lookup_session, lookup_session.begin():
        tenant_ids = await list_active_tenant_ids(lookup_session)

    trials_expired = canceled = suspended = renewed = failed = reminders = 0

    for tenant_id in tenant_ids:
        card_renewal_args: tuple[str, str] | None = None
        async with tenant_scoped_session(session_factory, tenant_id) as session:
            tenant = (
                await session.execute(select(Tenant).where(Tenant.id == tenant_id))
            ).scalar_one_or_none()
            if tenant is None:
                continue
            sub = await ensure_subscription(session, tenant)

            if (
                tenant.status == "trial"
                and tenant.trial_ends_at is not None
                and as_utc(tenant.trial_ends_at) <= ts
            ):
                tenant.status, sub.status = "trial_expired", "expired"
                session.add(
                    Notification(
                        tenant_id=tenant_id, type="trial_expired",
                        title="ช่วงทดลองใช้งานฟรี 7 วันหมดอายุแล้ว",
                        body="กรุณาเลือกแพ็กเกจและชำระเงินที่หน้า Billing เพื่อเปิดใช้งานบอทต่อ",
                        payload={"plan": tenant.plan},
                    )
                )
                trials_expired += 1
                continue

            if (
                sub.cancel_at_period_end
                and sub.status in {"active", "past_due"}
                and sub.current_period_end is not None
                and as_utc(sub.current_period_end) <= ts
            ):
                tenant.status, sub.status = "canceled", "canceled"
                session.add(
                    Notification(
                        tenant_id=tenant_id, type="subscription_canceled",
                        title="ยกเลิกแพ็กเกจเรียบร้อยแล้ว",
                        body="แพ็กเกจของคุณสิ้นสุดตามรอบบิลแล้ว สามารถสมัครใช้งานใหม่ได้ทุกเมื่อ",
                        payload={"plan": sub.plan},
                    )
                )
                canceled += 1
                continue

            if (
                sub.status == "past_due"
                and sub.grace_period_ends_at is not None
                and as_utc(sub.grace_period_ends_at) <= ts
            ):
                tenant.status, sub.status = "suspended", "expired"
                session.add(
                    Notification(
                        tenant_id=tenant_id, type="subscription_suspended",
                        title="ระงับการทำงานบอทชั่วคราวเนื่องจากค้างชำระเกิน 3 วัน",
                        body="กรุณาชำระค่าบริการเพื่อเปิดใช้งานบอทตอบแชทอัตโนมัติอีกครั้ง",
                        payload={"plan": sub.plan},
                    )
                )
                suspended += 1
                continue

            if (
                sub.status == "active"
                and not sub.cancel_at_period_end
                and sub.payment_method == "card"
                and sub.omise_customer_id
                and sub.current_period_end is not None
                and as_utc(sub.current_period_end) <= ts
            ):
                card_renewal_args = (sub.omise_customer_id, sub.pending_plan or sub.plan)
            elif (
                sub.status == "active"
                and not sub.cancel_at_period_end
                and sub.payment_method == "promptpay"
                and sub.current_period_end is not None
            ):
                period_end = as_utc(sub.current_period_end)
                if ts < period_end <= ts + timedelta(days=PROMPTPAY_REMINDER_DAYS):
                    period_key = period_end.date().isoformat()
                    if not await has_promptpay_reminder(
                        session, tenant_id=tenant_id, period_key=period_key
                    ):
                        session.add(
                            Notification(
                                tenant_id=tenant_id, type="promptpay_renewal_reminder",
                                title="แจ้งเตือนต่ออายุแพ็กเกจผ่าน PromptPay ภายใน 3 วัน",
                                body=(
                                    f"รอบบิลปัจจุบันจะหมดอายุวันที่ {period_key} "
                                    "กรุณาสร้าง QR ต่ออายุที่หน้า Billing"
                                ),
                                payload={"period_end": period_key, "plan": sub.plan},
                            )
                        )
                        reminders += 1

        if card_renewal_args is not None:
            ok = await renew_card_subscription(
                session_factory, omise_client,
                tenant_id=tenant_id, customer_id=card_renewal_args[0],
                plan_name=card_renewal_args[1], ts=ts,
            )
            renewed += 1 if ok else 0
            failed += 0 if ok else 1

    summary = BillingSweepSummary(
        tenants_checked=len(tenant_ids), trials_expired=trials_expired,
        subscriptions_canceled=canceled, grace_suspended=suspended,
        cards_renewed=renewed, cards_failed=failed, promptpay_reminders=reminders,
    )
    logger.info("daily_billing_sweep_complete", **summary.__dict__)
    return summary


async def daily_billing_sweep_job(ctx: dict[str, object]) -> dict[str, int]:
    """ARQ daily cron entrypoint for subscription lifecycle management."""
    session_factory, omise_client = ctx.get("session_factory"), ctx.get("omise_client")
    if session_factory is None or not isinstance(omise_client, OmiseClient):
        raise RuntimeError("ARQ worker context missing billing dependencies")
    summary = await run_daily_billing_sweep(session_factory, omise_client)  # type: ignore[arg-type]
    return dict(summary.__dict__)
