"""Omise card and PromptPay QR checkout domain service."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.plans import get_plan_config
from app.core.tenant_context import tenant_scoped_session
from app.models.billing import Invoice
from app.models.operations import Notification
from app.models.tenant import Tenant
from app.schemas.billing import CheckoutResponse, PaidPlanName
from app.services.billing import (
    BILLING_CYCLE_DAYS,
    GRACE_PERIOD_DAYS,
    ensure_subscription,
    invoice_to_response,
)
from app.services.omise import OmiseClient


async def checkout_card(
    session_factory: async_sessionmaker[AsyncSession],
    omise_client: OmiseClient,
    *,
    tenant_id: UUID,
    owner_email: str,
    plan_name: PaidPlanName,
    card_token: str,
    now: datetime | None = None,
) -> CheckoutResponse:
    """Attach an Omise card token, charge the monthly tier, and activate on success."""
    ts = now or datetime.now(UTC)
    plan_cfg = get_plan_config(plan_name)

    async with tenant_scoped_session(session_factory, tenant_id) as session:
        tenant = (await session.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one()
        sub = await ensure_subscription(session, tenant)
        existing_cust_id, shop_name = sub.omise_customer_id, tenant.name

    customer = (
        await omise_client.attach_card(customer_id=existing_cust_id, card_token=card_token)
        if existing_cust_id
        else await omise_client.create_customer(
            email=owner_email, description=f"ShopAI tenant {shop_name}", card_token=card_token
        )
    )
    charge = await omise_client.create_card_charge(
        customer_id=customer.id,
        amount_satang=plan_cfg.price_thb * 100,
        currency="THB",
        metadata={"tenant_id": str(tenant_id), "plan": plan_name, "payment_method": "card"},
    )

    inv_status = "paid" if charge.paid else ("pending" if charge.status == "pending" else "failed")
    async with tenant_scoped_session(session_factory, tenant_id) as session:
        tenant = (await session.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one()
        sub = await ensure_subscription(session, tenant)
        sub.omise_customer_id = customer.id
        sub.omise_card_id = customer.default_card_id
        sub.payment_method = "card"

        invoice = Invoice(
            id=uuid4(),
            tenant_id=tenant_id,
            plan=plan_name,
            amount_thb=plan_cfg.price_thb,
            currency="THB",
            payment_method="card",
            status=inv_status,
            omise_charge_id=charge.id,
            paid_at=ts if charge.paid else None,
        )
        session.add(invoice)

        if charge.paid:
            tenant.plan, tenant.status = plan_name, "active"
            sub.plan, sub.status = plan_name, "active"
            sub.current_period_end = ts + timedelta(days=BILLING_CYCLE_DAYS)
            sub.cancel_at_period_end = False
            sub.grace_period_ends_at = None
            sub.pending_plan = None
            session.add(
                Notification(
                    tenant_id=tenant_id,
                    type="payment_succeeded",
                    title=f"ชำระเงินแพ็กเกจ {plan_name.upper()} สำเร็จ",
                    body=(
                        f"เปิดใช้งานแพ็กเกจ {plan_name.upper()} "
                        f"({plan_cfg.price_thb:,} บาท/เดือน) แล้ว"
                    ),
                    payload={"plan": plan_name, "charge_id": charge.id},
                )
            )
        elif inv_status == "failed" and sub.status == "active":
            sub.status, tenant.status = "past_due", "past_due"
            sub.grace_period_ends_at = ts + timedelta(days=GRACE_PERIOD_DAYS)

        await session.flush()
        return CheckoutResponse(
            invoice=invoice_to_response(invoice),
            subscription_status=sub.status,
            tenant_status=tenant.status,
            authorize_uri=charge.authorize_uri,
        )


async def checkout_promptpay(
    session_factory: async_sessionmaker[AsyncSession],
    omise_client: OmiseClient,
    *,
    tenant_id: UUID,
    plan_name: PaidPlanName,
) -> CheckoutResponse:
    """Generate a PromptPay QR charge and record a pending invoice awaiting webhook."""
    plan_cfg = get_plan_config(plan_name)
    charge = await omise_client.create_promptpay_charge(
        amount_satang=plan_cfg.price_thb * 100,
        currency="THB",
        metadata={"tenant_id": str(tenant_id), "plan": plan_name, "payment_method": "promptpay"},
    )
    async with tenant_scoped_session(session_factory, tenant_id) as session:
        tenant = (await session.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one()
        sub = await ensure_subscription(session, tenant)
        sub.pending_plan = plan_name
        invoice = Invoice(
            id=uuid4(),
            tenant_id=tenant_id,
            plan=plan_name,
            amount_thb=plan_cfg.price_thb,
            currency="THB",
            payment_method="promptpay",
            status="pending",
            omise_charge_id=charge.id,
            qr_image_url=charge.qr_image_url,
            expires_at=charge.expires_at,
        )
        session.add(invoice)
        await session.flush()
        return CheckoutResponse(
            invoice=invoice_to_response(invoice),
            subscription_status=sub.status,
            tenant_status=tenant.status,
        )
