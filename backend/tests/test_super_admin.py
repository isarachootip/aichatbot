"""Phase 7 tests for Super-Admin platform overview (tenants, LLM cost vs revenue, RBAC)."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.crypto import generate_fernet_key
from app.main import create_app
from app.models.billing import Invoice
from app.models.tenant import Tenant, UsageMonthly, User
from app.services.quota import current_usage_month
from app.services.rate_limit import InMemoryRateLimiter


@pytest.mark.usefixtures("clean_database")
async def test_super_admin_overview_enforces_guard_and_aggregates_cost_vs_revenue(
    test_settings: Settings,
    admin_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    cfg = test_settings.model_copy(
        update={
            "fernet_key": generate_fernet_key(),
            "llm_default_model": "gemini-3.5-flash-lite",
            "usd_to_thb_rate": 35.0,
        }
    )
    app = create_app(cfg, rate_limiter=InMemoryRateLimiter())
    now = datetime.now(UTC)
    month = current_usage_month(now)

    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client,
    ):
        sa = (
            await client.post("/signup", json={"shop_name": "Platform HQ", "email": "boss@saas.th"})
        ).json()
        shop = (
            await client.post("/signup", json={"shop_name": "Paid Shop", "email": "shop@thai.th"})
        ).json()

        sa_user_id = UUID(sa["user_id"])
        shop_tid = UUID(shop["tenant_id"])
        h_sa = {"Authorization": f"Bearer {sa['access_token']}"}
        h_shop = {"Authorization": f"Bearer {shop['access_token']}"}

        # Regular owner is forbidden (403) before super-admin promotion
        assert (await client.get("/admin/overview", headers=h_shop)).status_code == 403
        assert (await client.get("/admin/overview", headers=h_sa)).status_code == 403

        # Promote boss@saas.th to is_super_admin=True and seed usage + paid invoice for Paid Shop
        async with admin_session_factory() as session, session.begin():
            boss = (await session.execute(select(User).where(User.id == sa_user_id))).scalar_one()
            boss.is_super_admin = True

            paid_tenant = (
                await session.execute(select(Tenant).where(Tenant.id == shop_tid))
            ).scalar_one()
            paid_tenant.plan = "pro"
            paid_tenant.status = "active"

            session.add(
                UsageMonthly(
                    tenant_id=shop_tid,
                    month=month,
                    message_count=500,
                    input_tokens=1_000_000,
                    output_tokens=250_000,
                )
            )
            session.add(
                Invoice(
                    id=uuid4(),
                    tenant_id=shop_tid,
                    plan="pro",
                    amount_thb=2490,
                    currency="THB",
                    payment_method="card",
                    status="paid",
                    omise_charge_id="chrg_sa_test_1",
                    paid_at=now,
                )
            )

        # Super-admin retrieves aggregated cost vs revenue
        r_admin = await client.get(f"/admin/overview?month={month}", headers=h_sa)
        assert r_admin.status_code == 200
        data = r_admin.json()
        assert data["total_tenants"] == 2
        assert data["active_paying_tenants"] == 1
        assert data["total_messages"] == 500
        assert data["total_revenue_thb"] == 2490
        # 1M input ($0.10) + 0.25M output ($0.10) = $0.20 * 35 = 7.0 THB
        assert data["total_llm_cost_usd"] == pytest.approx(0.20, rel=1e-3)
        assert data["total_llm_cost_thb"] == pytest.approx(7.0, rel=1e-2)
        assert data["gross_margin_thb"] == pytest.approx(2483.0, rel=1e-2)
