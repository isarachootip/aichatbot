"""Plan upgrade/downgrade and cancel-at-period-end subscription actions."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.plans import get_plan_config
from app.core.tenant_context import tenant_scoped_session
from app.models.billing import Invoice
from app.models.tenant import Tenant
from app.schemas.billing import (
    CancelSubscriptionResponse,
    PaidPlanName,
    PlanChangeResponse,
)
from app.services.billing import BILLING_CYCLE_DAYS, ensure_subscription, invoice_to_response
from app.services.omise import OmiseClient


async def change_plan(
    session_factory: async_sessionmaker[AsyncSession],
    omise_client: OmiseClient,
    *,
    tenant_id: UUID,
    target_plan: PaidPlanName,
    now: datetime | None = None,
) -> PlanChangeResponse:
    """Upgrade immediately (charging saved card) or schedule downgrade at next cycle."""
    ts = now or datetime.now(UTC)
    target_cfg = get_plan_config(target_plan)

    async with tenant_scoped_session(session_factory, tenant_id) as session:
        tenant = (await session.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one()
        sub = await ensure_subscription(session, tenant)
        if sub.status != "active":
            raise ValueError("กรุณาชำระเงินเปิดใช้งานแพ็กเกจก่อนเปลี่ยนแพ็กเกจ")
        current_cfg = get_plan_config(tenant.plan)
        if target_plan == tenant.plan:
            sub.pending_plan = None
            return PlanChangeResponse(plan=tenant.plan, pending_plan=None, effective="immediate")

        if target_cfg.price_thb < current_cfg.price_thb:
            sub.pending_plan = target_plan
            return PlanChangeResponse(
                plan=tenant.plan, pending_plan=target_plan, effective="next_period"
            )
        cust_id, pm = sub.omise_customer_id, sub.payment_method

    if pm == "card" and cust_id:
        charge = await omise_client.create_card_charge(
            customer_id=cust_id,
            amount_satang=target_cfg.price_thb * 100,
            currency="THB",
            metadata={"tenant_id": str(tenant_id), "plan": target_plan, "payment_method": "card"},
        )
        if not charge.paid:
            raise ValueError(charge.failure_message or "ไม่สามารถตัดบัตรสำหรับอัปเกรดได้")
        async with tenant_scoped_session(session_factory, tenant_id) as session:
            tenant = (
                await session.execute(select(Tenant).where(Tenant.id == tenant_id))
            ).scalar_one()
            sub = await ensure_subscription(session, tenant)
            tenant.plan, sub.plan, sub.pending_plan = target_plan, target_plan, None
            sub.current_period_end = ts + timedelta(days=BILLING_CYCLE_DAYS)
            inv = Invoice(
                id=uuid4(),
                tenant_id=tenant_id,
                plan=target_plan,
                amount_thb=target_cfg.price_thb,
                currency="THB",
                payment_method="card",
                status="paid",
                omise_charge_id=charge.id,
                paid_at=ts,
            )
            session.add(inv)
            await session.flush()
            return PlanChangeResponse(
                plan=target_plan,
                pending_plan=None,
                effective="immediate",
                invoice=invoice_to_response(inv),
            )

    raise ValueError("การอัปเกรดสำหรับ PromptPay กรุณาสร้าง QR ชำระเงินแพ็กเกจใหม่")


async def set_cancel_at_period_end(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    cancel_at_period_end: bool,
) -> CancelSubscriptionResponse:
    """Schedule cancellation at period end or reactivate an active subscription."""
    async with tenant_scoped_session(session_factory, tenant_id) as session:
        tenant = (await session.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one()
        sub = await ensure_subscription(session, tenant)
        if sub.status not in {"active", "past_due"}:
            raise ValueError("สามารถตั้งค่ายกเลิกได้เฉพาะแพ็กเกจที่เปิดใช้งานอยู่เท่านั้น")
        sub.cancel_at_period_end = cancel_at_period_end
        return CancelSubscriptionResponse(
            subscription_status=sub.status,
            cancel_at_period_end=sub.cancel_at_period_end,
            current_period_end=sub.current_period_end,
        )
