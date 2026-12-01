"""Tenant eligibility, trial/quota enforcement, monthly usage rollup, and notifications."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.plans import get_plan_config
from app.models.messaging import Conversation
from app.models.operations import Notification
from app.models.tenant import Subscription, Tenant, UsageMonthly

EligibilityReason = Literal["ok", "trial_expired", "tenant_inactive", "quota_exceeded"]


@dataclass(frozen=True)
class QuotaCheckResult:
    """Result of checking tenant subscription status and monthly message quota."""

    allowed: bool
    reason: EligibilityReason
    used_messages: int
    limit_messages: int


def current_usage_month(now: datetime | None = None) -> str:
    """Return the UTC billing month key formatted as YYYY-MM."""
    ts = now or datetime.now(UTC)
    return ts.astimezone(UTC).strftime("%Y-%m")


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


async def check_tenant_eligibility(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    now: datetime | None = None,
) -> QuotaCheckResult:
    """Verify tenant trial/subscription status, grace period, and monthly quota before LLM call."""
    ts = now or datetime.now(UTC)
    tenant = (
        await session.execute(select(Tenant).where(Tenant.id == tenant_id))
    ).scalar_one_or_none()
    if tenant is None:
        return QuotaCheckResult(False, "tenant_inactive", 0, 0)

    plan = get_plan_config(tenant.plan)
    month = current_usage_month(ts)
    usage = (
        await session.execute(
            select(UsageMonthly).where(
                UsageMonthly.tenant_id == tenant_id, UsageMonthly.month == month
            )
        )
    ).scalar_one_or_none()
    used = usage.message_count if usage is not None else 0

    if tenant.status == "trial_expired" or (
        tenant.status == "trial"
        and tenant.trial_ends_at is not None
        and _as_utc(tenant.trial_ends_at) <= ts
    ):
        return QuotaCheckResult(False, "trial_expired", used, plan.monthly_messages)

    if tenant.status == "past_due":
        sub = (
            await session.execute(select(Subscription).where(Subscription.tenant_id == tenant_id))
        ).scalar_one_or_none()
        grace_end = sub.grace_period_ends_at if sub is not None else None
        if grace_end is None or _as_utc(grace_end) <= ts:
            return QuotaCheckResult(False, "tenant_inactive", used, plan.monthly_messages)
    elif tenant.status not in {"trial", "active"}:
        return QuotaCheckResult(False, "tenant_inactive", used, plan.monthly_messages)

    if used >= plan.monthly_messages:
        return QuotaCheckResult(False, "quota_exceeded", used, plan.monthly_messages)

    return QuotaCheckResult(True, "ok", used, plan.monthly_messages)


async def increment_monthly_usage(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    input_tokens: int,
    output_tokens: int,
    message_increment: int = 1,
    now: datetime | None = None,
) -> None:
    """Atomically upsert and increment monthly message and LLM token counters."""
    month = current_usage_month(now)
    stmt = (
        pg_insert(UsageMonthly)
        .values(
            tenant_id=tenant_id,
            month=month,
            message_count=message_increment,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
        .on_conflict_do_update(
            index_elements=["tenant_id", "month"],
            set_={
                "message_count": UsageMonthly.message_count + message_increment,
                "input_tokens": UsageMonthly.input_tokens + input_tokens,
                "output_tokens": UsageMonthly.output_tokens + output_tokens,
            },
        )
    )
    await session.execute(stmt)


async def switch_to_human_and_notify(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    conversation: Conversation,
    notif_type: str,
    title: str,
    body: str,
    metadata: dict[str, object] | None = None,
) -> None:
    """Switch conversation to human mode and create an in-app owner notification."""
    conversation.mode = "human"
    session.add(
        Notification(
            tenant_id=tenant_id,
            type=notif_type,
            title=title,
            body=body,
            payload=metadata or {},
        )
    )


async def handle_ineligible_tenant(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    conversation_id: UUID,
    eligibility: QuotaCheckResult,
) -> None:
    """Switch conversation to human mode and alert the owner on trial/quota block."""
    conv_row = (
        await session.execute(select(Conversation).where(Conversation.id == conversation_id))
    ).scalar_one()
    title = (
        "ช่วงทดลองใช้งานหมดอายุแล้ว"
        if eligibility.reason == "trial_expired"
        else "โควต้าข้อความรายเดือนเต็มแล้ว"
    )
    await switch_to_human_and_notify(
        session,
        tenant_id=tenant_id,
        conversation=conv_row,
        notif_type=eligibility.reason,
        title=title,
        body="บอทหยุดตอบอัตโนมัติและสลับแชทเป็นโหมดแอดมินแล้ว กรุณาตรวจสอบแพ็กเกจของคุณ",
        metadata={
            "conversation_id": str(conversation_id),
            "used": eligibility.used_messages,
            "limit": eligibility.limit_messages,
        },
    )
