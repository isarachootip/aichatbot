"""Tenant billing read queries (overview & invoices) and shared subscription helpers."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.plans import PLANS, get_plan_config
from app.core.tenant_context import tenant_scoped_session
from app.models.billing import Invoice
from app.models.tenant import Subscription, Tenant, UsageMonthly
from app.schemas.billing import (
    BillingOverviewResponse,
    InvoiceResponse,
    InvoiceStatus,
    PaymentMethod,
    PlanTierResponse,
)
from app.services.quota import current_usage_month

BILLING_CYCLE_DAYS = 30
GRACE_PERIOD_DAYS = 3
PAID_PLANS: tuple[str, ...] = ("starter", "pro", "business")


def invoice_to_response(inv: Invoice) -> InvoiceResponse:
    """Serialize an Invoice ORM row into a typed API response."""
    pm: PaymentMethod = inv.payment_method  # type: ignore[assignment]
    st: InvoiceStatus = inv.status  # type: ignore[assignment]
    return InvoiceResponse(
        id=inv.id,
        plan=inv.plan,
        amount_thb=inv.amount_thb,
        currency=inv.currency,
        payment_method=pm,
        status=st,
        omise_charge_id=inv.omise_charge_id,
        qr_image_url=inv.qr_image_url,
        expires_at=inv.expires_at,
        paid_at=inv.paid_at,
        created_at=inv.created_at,
    )


async def ensure_subscription(session: AsyncSession, tenant: Tenant) -> Subscription:
    """Load the tenant's subscription row, creating a default trialing row if absent."""
    sub = (
        await session.execute(select(Subscription).where(Subscription.tenant_id == tenant.id))
    ).scalar_one_or_none()
    if sub is None:
        sub = Subscription(tenant_id=tenant.id, plan=tenant.plan, status="trialing")
        session.add(sub)
        await session.flush()
    return sub


async def list_invoices(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    limit: int = 30,
) -> list[InvoiceResponse]:
    """List recent invoices for a tenant ordered newest-first under FORCE RLS."""
    async with tenant_scoped_session(session_factory, tenant_id) as session:
        rows = (
            await session.execute(
                select(Invoice)
                .where(Invoice.tenant_id == tenant_id)
                .order_by(Invoice.created_at.desc())
                .limit(limit)
            )
        ).scalars().all()
    return [invoice_to_response(r) for r in rows]


async def get_billing_overview(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    tenant_id: UUID,
    now: datetime | None = None,
) -> BillingOverviewResponse:
    """Return current plan, subscription status, usage meter, available plans, and invoices."""
    ts = now or datetime.now(UTC)
    month = current_usage_month(ts)

    async with tenant_scoped_session(session_factory, tenant_id) as session:
        tenant = (await session.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one()
        sub = await ensure_subscription(session, tenant)
        usage = (
            await session.execute(
                select(UsageMonthly).where(
                    UsageMonthly.tenant_id == tenant_id, UsageMonthly.month == month
                )
            )
        ).scalar_one_or_none()
        inv_rows = (
            await session.execute(
                select(Invoice)
                .where(Invoice.tenant_id == tenant_id)
                .order_by(Invoice.created_at.desc())
                .limit(20)
            )
        ).scalars().all()

        plan_cfg = get_plan_config(tenant.plan)
        used = usage.message_count if usage is not None else 0
        pct = round(min(100.0, (used * 100.0) / max(1, plan_cfg.monthly_messages)), 1)
        plans = [
            PlanTierResponse(
                name=PLANS[p].name,
                monthly_messages=PLANS[p].monthly_messages,
                max_channels=PLANS[p].max_channels,
                max_documents=PLANS[p].max_documents,
                price_thb=PLANS[p].price_thb,
            )
            for p in PAID_PLANS
        ]
        return BillingOverviewResponse(
            plan=tenant.plan,
            tenant_status=tenant.status,
            subscription_status=sub.status,
            payment_method=sub.payment_method,
            has_saved_card=bool(sub.omise_customer_id and sub.omise_card_id),
            cancel_at_period_end=sub.cancel_at_period_end,
            pending_plan=sub.pending_plan,
            trial_ends_at=tenant.trial_ends_at,
            current_period_end=sub.current_period_end,
            grace_period_ends_at=sub.grace_period_ends_at,
            used_messages=used,
            limit_messages=plan_cfg.monthly_messages,
            usage_percent=pct,
            omise_public_key=settings.omise_public_key,
            plans=plans,
            invoices=[invoice_to_response(i) for i in inv_rows],
        )
