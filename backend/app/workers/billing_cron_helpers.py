"""Helper routines for daily billing cron (card renewal and PromptPay reminders)."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.plans import get_plan_config
from app.core.tenant_context import tenant_scoped_session
from app.models.billing import Invoice
from app.models.operations import Notification
from app.models.tenant import Tenant
from app.services.billing import BILLING_CYCLE_DAYS, GRACE_PERIOD_DAYS, ensure_subscription
from app.services.omise import OmiseClient


def as_utc(dt: datetime) -> datetime:
    """Ensure a datetime object carries UTC timezone info."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


async def has_promptpay_reminder(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    period_key: str,
) -> bool:
    """Check if a 3-day PromptPay renewal reminder was already sent for this period."""
    rows = (
        await session.execute(
            select(Notification.payload).where(
                Notification.tenant_id == tenant_id,
                Notification.type == "promptpay_renewal_reminder",
            )
        )
    ).scalars().all()
    return any(isinstance(p, dict) and p.get("period_end") == period_key for p in rows)


async def renew_card_subscription(
    session_factory: async_sessionmaker[AsyncSession],
    omise_client: OmiseClient,
    *,
    tenant_id: UUID,
    customer_id: str,
    plan_name: str,
    ts: datetime,
) -> bool:
    """Charge a tenant's saved Omise card and update subscription + invoice."""
    plan_cfg = get_plan_config(plan_name)
    charge = await omise_client.create_card_charge(
        customer_id=customer_id,
        amount_satang=plan_cfg.price_thb * 100,
        currency="THB",
        metadata={"tenant_id": str(tenant_id), "plan": plan_name, "payment_method": "card"},
    )
    async with tenant_scoped_session(session_factory, tenant_id) as session:
        tenant = (await session.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one()
        sub = await ensure_subscription(session, tenant)
        inv = Invoice(
            id=uuid4(),
            tenant_id=tenant_id,
            plan=plan_name,
            amount_thb=plan_cfg.price_thb,
            currency="THB",
            payment_method="card",
            status="paid" if charge.paid else "failed",
            omise_charge_id=charge.id,
            paid_at=ts if charge.paid else None,
        )
        session.add(inv)
        if charge.paid:
            tenant.plan, tenant.status = plan_name, "active"
            sub.plan, sub.status, sub.pending_plan = plan_name, "active", None
            sub.current_period_end = ts + timedelta(days=BILLING_CYCLE_DAYS)
            sub.grace_period_ends_at = None
            return True

        tenant.status, sub.status = "past_due", "past_due"
        sub.grace_period_ends_at = ts + timedelta(days=GRACE_PERIOD_DAYS)
        session.add(
            Notification(
                tenant_id=tenant_id,
                type="payment_failed",
                title="ตัดบัตรต่ออายุรายเดือนไม่สำเร็จ (ผ่อนผัน 3 วัน)",
                body="กรุณาอัปเดตบัตรเครดิตหรือชำระผ่าน PromptPay ภายใน 3 วันเพื่อไม่ให้บอทหยุดทำงาน",
                payload={"charge_id": charge.id, "plan": plan_name},
            )
        )
        return False
