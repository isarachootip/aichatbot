"""Super-Admin platform aggregation service (tenants, usage, LLM cost vs revenue)."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.observability import estimate_llm_cost_usd
from app.schemas.admin import SuperAdminOverviewResponse, SuperAdminTenantRow
from app.services.quota import current_usage_month


async def get_super_admin_overview(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    month: str | None = None,
    now: datetime | None = None,
) -> SuperAdminOverviewResponse:
    """Query cross-tenant usage and revenue via SECURITY DEFINER SQL for Super-Admin."""
    target_month = (month or "").strip() or current_usage_month(now or datetime.now(UTC))
    rate = settings.usd_to_thb_rate

    async with session_factory() as session, session.begin():
        rows = (
            await session.execute(
                text(
                    """
                    SELECT tenant_id, name, plan, status, created_at,
                           message_count, input_tokens, output_tokens, paid_revenue_thb
                    FROM list_super_admin_tenant_metrics(:month)
                    """
                ),
                {"month": target_month},
            )
        ).fetchall()

    tenants: list[SuperAdminTenantRow] = []
    total_messages = 0
    total_cost_usd = 0.0
    total_revenue_thb = 0
    active_paying = 0
    trial_count = 0

    for row in rows:
        tid: UUID = row[0]
        name, plan, status_str = str(row[1]), str(row[2]), str(row[3])
        created_at: datetime = row[4]
        msg_count, in_tok, out_tok = int(row[5]), int(row[6]), int(row[7])
        rev_thb = int(row[8])

        cost_usd = estimate_llm_cost_usd(
            model=settings.llm_default_model,
            input_tokens=in_tok,
            output_tokens=out_tok,
        )
        cost_thb = round(cost_usd * rate, 2)
        margin_thb = round(rev_thb - cost_thb, 2)

        total_messages += msg_count
        total_cost_usd += cost_usd
        total_revenue_thb += rev_thb
        if status_str == "active":
            active_paying += 1
        elif status_str == "trial":
            trial_count += 1

        tenants.append(
            SuperAdminTenantRow(
                tenant_id=tid,
                name=name,
                plan=plan,
                status=status_str,
                created_at=created_at,
                message_count=msg_count,
                input_tokens=in_tok,
                output_tokens=out_tok,
                estimated_llm_cost_usd=cost_usd,
                estimated_llm_cost_thb=cost_thb,
                paid_revenue_thb=rev_thb,
                gross_margin_thb=margin_thb,
            )
        )

    total_cost_usd = round(total_cost_usd, 6)
    total_cost_thb = round(total_cost_usd * rate, 2)
    gross_margin_thb = round(total_revenue_thb - total_cost_thb, 2)
    gross_margin_pct = (
        round((gross_margin_thb / total_revenue_thb) * 100.0, 1) if total_revenue_thb > 0 else 0.0
    )

    return SuperAdminOverviewResponse(
        month=target_month,
        usd_to_thb_rate=rate,
        total_tenants=len(tenants),
        active_paying_tenants=active_paying,
        trial_tenants=trial_count,
        total_messages=total_messages,
        total_llm_cost_usd=total_cost_usd,
        total_llm_cost_thb=total_cost_thb,
        total_revenue_thb=total_revenue_thb,
        gross_margin_thb=gross_margin_thb,
        gross_margin_percent=gross_margin_pct,
        tenants=tenants,
    )
