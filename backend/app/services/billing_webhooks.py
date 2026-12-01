"""Idempotent Omise webhook processor updating invoices, subscriptions, and tenant status."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import get_logger
from app.core.plans import PLANS
from app.core.tenant_context import (
    record_billing_webhook_event,
    resolve_omise_tenant,
    tenant_scoped_session,
)
from app.models.billing import Invoice
from app.models.operations import Notification
from app.models.tenant import Tenant
from app.services.billing import BILLING_CYCLE_DAYS, GRACE_PERIOD_DAYS, ensure_subscription

logger = get_logger("app.services.billing_webhooks")


@dataclass(frozen=True)
class WebhookProcessResult:
    """Outcome of handling one verified Omise webhook event."""

    status: str
    event_id: str
    tenant_id: UUID | None = None


def _extract_metadata(data: dict[str, object]) -> dict[str, str]:
    raw_meta = data.get("metadata")
    if not isinstance(raw_meta, dict):
        return {}
    return {str(k): str(v) for k, v in raw_meta.items() if v is not None}


def _parse_uuid(raw: str | None) -> UUID | None:
    if not raw:
        return None
    try:
        return UUID(raw)
    except ValueError:
        return None


async def process_omise_webhook(
    session_factory: async_sessionmaker[AsyncSession],
    payload: dict[str, object],
    *,
    now: datetime | None = None,
) -> WebhookProcessResult:
    """Process one verified Omise webhook event idempotently under FORCE RLS."""
    event_id = str(payload.get("id", "")).strip()
    event_key = str(payload.get("key", "")).strip()
    data = payload.get("data")
    if not event_id or not event_key or not isinstance(data, dict):
        raise ValueError("Invalid Omise webhook payload")

    # 1. Deduplicate event globally via SECURITY DEFINER before any state mutations
    async with session_factory() as lookup_session, lookup_session.begin():
        is_new = await record_billing_webhook_event(
            lookup_session, event_id=event_id, event_key=event_key
        )
        if not is_new:
            return WebhookProcessResult(status="duplicate", event_id=event_id)

        meta = _extract_metadata(data)
        charge_id = str(data.get("id", "")).strip() or None
        customer_id = str(data.get("customer", "")).strip() or None
        tenant_id = _parse_uuid(meta.get("tenant_id")) or await resolve_omise_tenant(
            lookup_session, customer_id=customer_id, charge_id=charge_id
        )

    if tenant_id is None:
        logger.warning("omise_webhook_tenant_unresolved", event_id=event_id, charge_id=charge_id)
        return WebhookProcessResult(status="ignored_unknown_tenant", event_id=event_id)

    ts = now or datetime.now(UTC)
    paid = bool(data.get("paid", False))
    charge_status = str(data.get("status", "")).lower()
    amount_satang = int(data["amount"]) if isinstance(data.get("amount"), (int, float)) else 0
    amount_thb = max(0, amount_satang // 100)
    meta_plan = meta.get("plan", "")
    meta_method = meta.get("payment_method", "")

    async with tenant_scoped_session(session_factory, tenant_id) as session:
        tenant = (await session.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one()
        sub = await ensure_subscription(session, tenant)
        invoice = (
            (
                await session.execute(
                    select(Invoice).where(
                        Invoice.tenant_id == tenant_id,
                        Invoice.omise_charge_id == charge_id,
                    )
                )
            ).scalar_one_or_none()
            if charge_id
            else None
        )

        target_plan = (
            meta_plan
            if meta_plan in PLANS
            else (invoice.plan if invoice is not None else (sub.pending_plan or sub.plan))
        )
        payment_method = (
            "promptpay"
            if meta_method == "promptpay"
            or (invoice is not None and invoice.payment_method == "promptpay")
            else "card"
        )

        if event_key == "charge.complete" and paid:
            if invoice is None:
                invoice = Invoice(
                    id=uuid4(), tenant_id=tenant_id, plan=target_plan,
                    amount_thb=amount_thb or PLANS[target_plan].price_thb,
                    currency="THB", payment_method=payment_method,
                    status="paid", omise_charge_id=charge_id, paid_at=ts,
                )
                session.add(invoice)
            else:
                invoice.status, invoice.paid_at = "paid", ts

            tenant.plan, tenant.status = target_plan, "active"
            sub.plan, sub.status = target_plan, "active"
            sub.payment_method = payment_method
            sub.current_period_end = ts + timedelta(days=BILLING_CYCLE_DAYS)
            sub.cancel_at_period_end, sub.grace_period_ends_at, sub.pending_plan = False, None, None
            session.add(
                Notification(
                    tenant_id=tenant_id, type="payment_succeeded",
                    title=f"ชำระเงินแพ็กเกจ {target_plan.upper()} สำเร็จแล้ว",
                    body="ระบบต่ออายุและเปิดใช้งานแพ็กเกจให้ร้านของคุณเรียบร้อยแล้ว",
                    payload={"event_id": event_id, "charge_id": charge_id, "plan": target_plan},
                )
            )
            return WebhookProcessResult(status="activated", event_id=event_id, tenant_id=tenant_id)

        if event_key in {"charge.complete", "charge.failed"} and not paid:
            if charge_status == "expired":
                if invoice is not None:
                    invoice.status = "expired"
                return WebhookProcessResult(
                    status="invoice_expired", event_id=event_id, tenant_id=tenant_id
                )

            if invoice is not None:
                invoice.status = "failed"
            if sub.status in {"active", "past_due"}:
                sub.status, tenant.status = "past_due", "past_due"
                sub.grace_period_ends_at = ts + timedelta(days=GRACE_PERIOD_DAYS)
                session.add(
                    Notification(
                        tenant_id=tenant_id, type="payment_failed",
                        title="การตัดชำระเงินไม่สำเร็จ (ผ่อนผัน 3 วัน)",
                        body=(
                            "กรุณาอัปเดตบัตรหรือชำระเงินภายใน 3 วัน "
                            "มิฉะนั้นบอทจะหยุดทำงานอัตโนมัติ"
                        ),
                        payload={"event_id": event_id, "charge_id": charge_id},
                    )
                )
            return WebhookProcessResult(status="past_due", event_id=event_id, tenant_id=tenant_id)

    return WebhookProcessResult(status="ignored_event", event_id=event_id, tenant_id=tenant_id)
