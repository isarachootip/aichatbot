"""Tests for quota 80%/100% warnings, grace-period eligibility, and daily billing cron."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.tenant_context import tenant_scoped_session
from app.models.billing import Invoice
from app.models.operations import Notification
from app.models.tenant import BotSetting, Subscription, Tenant, UsageMonthly
from app.services.omise_mock import MockOmiseClient
from app.services.quota import check_tenant_eligibility, current_usage_month
from app.services.quota_alerts import emit_quota_threshold_warnings
from app.workers.billing_cron import run_daily_billing_sweep


async def _seed_tenant_billing(
    admin_factory: async_sessionmaker[AsyncSession],
    *,
    name: str,
    plan: str = "trial",
    tenant_status: str = "trial",
    sub_status: str = "trialing",
    trial_ends_at: datetime | None = None,
    payment_method: str | None = None,
    omise_customer_id: str | None = None,
    current_period_end: datetime | None = None,
    grace_period_ends_at: datetime | None = None,
    cancel_at_period_end: bool = False,
    pending_plan: str | None = None,
    used_messages: int = 0,
    now: datetime | None = None,
) -> UUID:
    tenant_id = uuid4()
    async with admin_factory() as session, session.begin():
        session.add(
            Tenant(
                id=tenant_id, name=name, plan=plan,
                status=tenant_status, trial_ends_at=trial_ends_at,
            )
        )
        await session.flush()
        session.add(BotSetting(tenant_id=tenant_id, shop_name=name))
        session.add(
            Subscription(
                tenant_id=tenant_id, plan=plan, status=sub_status,
                payment_method=payment_method, omise_customer_id=omise_customer_id,
                current_period_end=current_period_end,
                grace_period_ends_at=grace_period_ends_at,
                cancel_at_period_end=cancel_at_period_end,
                pending_plan=pending_plan,
            )
        )
        if used_messages > 0:
            session.add(
                UsageMonthly(
                    tenant_id=tenant_id, month=current_usage_month(now),
                    message_count=used_messages, input_tokens=500, output_tokens=100,
                )
            )
    return tenant_id


@pytest.mark.usefixtures("clean_database")
async def test_quota_80_and_100_warnings_are_deduplicated_and_past_due_grace_works(
    admin_session_factory: async_sessionmaker[AsyncSession],
    app_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    now = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    # Trial limit = 200 -> 80% is 160, 100% is 200
    tid = await _seed_tenant_billing(
        admin_session_factory,
        name="Quota Shop",
        trial_ends_at=now + timedelta(days=5),
        used_messages=160,
        now=now,
    )

    async with tenant_scoped_session(app_session_factory, tid) as session:
        first_warn = await emit_quota_threshold_warnings(session, tenant_id=tid, now=now)
        second_warn = await emit_quota_threshold_warnings(session, tenant_id=tid, now=now)
        assert first_warn == ["quota_warning_80"]
        assert second_warn == []

        usage = (await session.execute(select(UsageMonthly))).scalar_one()
        usage.message_count = 200
        await session.flush()
        full_warn = await emit_quota_threshold_warnings(session, tenant_id=tid, now=now)
        dup_full = await emit_quota_threshold_warnings(session, tenant_id=tid, now=now)
        assert full_warn == ["quota_exceeded_100"]
        assert dup_full == []

        elig = await check_tenant_eligibility(session, tenant_id=tid, now=now)
        assert elig.allowed is False
        assert elig.reason == "quota_exceeded"

    # Past-due within 3-day grace period is still allowed; expired grace is blocked
    tid_grace = await _seed_tenant_billing(
        admin_session_factory,
        name="Grace Shop",
        plan="starter",
        tenant_status="past_due",
        sub_status="past_due",
        grace_period_ends_at=now + timedelta(days=2),
        now=now,
    )
    async with tenant_scoped_session(app_session_factory, tid_grace) as session:
        ok_grace = await check_tenant_eligibility(session, tenant_id=tid_grace, now=now)
        assert ok_grace.allowed is True
        expired_grace = await check_tenant_eligibility(
            session, tenant_id=tid_grace, now=now + timedelta(days=3)
        )
        assert expired_grace.allowed is False
        assert expired_grace.reason == "tenant_inactive"


@pytest.mark.usefixtures("clean_database")
async def test_daily_billing_cron_handles_all_subscription_state_transitions(
    admin_session_factory: async_sessionmaker[AsyncSession],
    app_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    now = datetime(2026, 12, 10, 1, 0, tzinfo=UTC)

    # 1. Expired trial -> trial_expired
    t_trial = await _seed_tenant_billing(
        admin_session_factory, name="Trial Expired",
        trial_ends_at=now - timedelta(hours=2), now=now,
    )
    # 2. Cancel at period end reached -> canceled
    t_cancel = await _seed_tenant_billing(
        admin_session_factory, name="Cancel Shop", plan="starter",
        tenant_status="active", sub_status="active", payment_method="card",
        cancel_at_period_end=True, current_period_end=now - timedelta(minutes=10), now=now,
    )
    # 3. Past-due grace expired -> suspended
    t_grace = await _seed_tenant_billing(
        admin_session_factory, name="Suspended Shop", plan="pro",
        tenant_status="past_due", sub_status="past_due", payment_method="card",
        grace_period_ends_at=now - timedelta(hours=1), now=now,
    )
    # 4. Card renewal due with scheduled downgrade (pro -> starter) applies starter
    t_renew = await _seed_tenant_billing(
        admin_session_factory, name="Renew Card", plan="pro",
        tenant_status="active", sub_status="active", payment_method="card",
        omise_customer_id="cust_live_1", current_period_end=now - timedelta(hours=1),
        pending_plan="starter", now=now,
    )
    # 5. PromptPay expiring in 2 days -> deduplicated reminder
    t_pp = await _seed_tenant_billing(
        admin_session_factory, name="PromptPay Reminder", plan="starter",
        tenant_status="active", sub_status="active", payment_method="promptpay",
        current_period_end=now + timedelta(days=2), now=now,
    )

    omise = MockOmiseClient(fail_card_charges=False)
    summary = await run_daily_billing_sweep(app_session_factory, omise, now=now)
    assert summary.trials_expired == 1
    assert summary.subscriptions_canceled == 1
    assert summary.grace_suspended == 1
    assert summary.cards_renewed == 1
    assert summary.cards_failed == 0
    assert summary.promptpay_reminders == 1

    # Re-running cron immediately does NOT duplicate PromptPay reminder
    summary2 = await run_daily_billing_sweep(app_session_factory, omise, now=now)
    assert summary2.promptpay_reminders == 0

    async with tenant_scoped_session(app_session_factory, t_trial) as s:
        assert (await s.execute(select(Tenant))).scalar_one().status == "trial_expired"
        assert (await s.execute(select(Notification))).scalar_one().type == "trial_expired"

    async with tenant_scoped_session(app_session_factory, t_cancel) as s:
        assert (await s.execute(select(Tenant))).scalar_one().status == "canceled"

    async with tenant_scoped_session(app_session_factory, t_grace) as s:
        assert (await s.execute(select(Tenant))).scalar_one().status == "suspended"

    async with tenant_scoped_session(app_session_factory, t_renew) as s:
        tenant_r = (await s.execute(select(Tenant))).scalar_one()
        sub_r = (await s.execute(select(Subscription))).scalar_one()
        inv_r = (await s.execute(select(Invoice))).scalar_one()
        assert tenant_r.plan == "starter"
        assert sub_r.pending_plan is None
        assert inv_r.status == "paid"
        assert inv_r.amount_thb == 990

    async with tenant_scoped_session(app_session_factory, t_pp) as s:
        notif_pp = (await s.execute(select(Notification))).scalar_one()
        assert notif_pp.type == "promptpay_renewal_reminder"

    # 6. Card renewal failure enters past_due with 3-day grace period
    t_fail = await _seed_tenant_billing(
        admin_session_factory, name="Fail Card", plan="pro",
        tenant_status="active", sub_status="active", payment_method="card",
        omise_customer_id="cust_fail_1", current_period_end=now - timedelta(hours=1), now=now,
    )
    fail_summary = await run_daily_billing_sweep(
        app_session_factory, MockOmiseClient(fail_card_charges=True), now=now
    )
    assert fail_summary.cards_failed == 1
    async with tenant_scoped_session(app_session_factory, t_fail) as s:
        assert (await s.execute(select(Tenant))).scalar_one().status == "past_due"
        sub_f = (await s.execute(select(Subscription))).scalar_one()
        assert sub_f.grace_period_ends_at is not None
