"""Deduplicated 80% and 100% monthly quota warning notifications for shop owners."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.plans import get_plan_config
from app.models.operations import Notification
from app.models.tenant import Tenant, UsageMonthly
from app.services.quota import current_usage_month


async def _has_monthly_alert(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    notif_type: str,
    month: str,
) -> bool:
    rows = (
        await session.execute(
            select(Notification.payload).where(
                Notification.tenant_id == tenant_id,
                Notification.type == notif_type,
            )
        )
    ).scalars().all()
    return any(isinstance(p, dict) and p.get("month") == month for p in rows)


async def emit_quota_threshold_warnings(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    now: datetime | None = None,
) -> list[str]:
    """Emit deduplicated owner notifications when monthly usage reaches 80% or 100%."""
    ts = now or datetime.now(UTC)
    month = current_usage_month(ts)

    tenant = (
        await session.execute(select(Tenant).where(Tenant.id == tenant_id))
    ).scalar_one_or_none()
    if tenant is None:
        return []

    plan = get_plan_config(tenant.plan)
    if plan.monthly_messages <= 0:
        return []

    usage = (
        await session.execute(
            select(UsageMonthly).where(
                UsageMonthly.tenant_id == tenant_id,
                UsageMonthly.month == month,
            )
        )
    ).scalar_one_or_none()
    used = usage.message_count if usage is not None else 0
    pct = (used * 100) / plan.monthly_messages

    emitted: list[str] = []
    if pct >= 80 and not await _has_monthly_alert(
        session, tenant_id=tenant_id, notif_type="quota_warning_80", month=month
    ):
        session.add(
            Notification(
                tenant_id=tenant_id,
                type="quota_warning_80",
                title="ใช้งานโควต้าข้อความถึง 80% แล้ว",
                body=(
                    f"ร้านคุณใช้ข้อความไปแล้ว {used:,}/{plan.monthly_messages:,} ข้อความในเดือน {month} "
                    "กรุณาพิจารณาอัปเกรดแพ็กเกจเพื่อไม่ให้บอทหยุดทำงาน"
                ),
                payload={"month": month, "used": used, "limit": plan.monthly_messages, "pct": 80},
            )
        )
        emitted.append("quota_warning_80")

    if pct >= 100 and not await _has_monthly_alert(
        session, tenant_id=tenant_id, notif_type="quota_exceeded_100", month=month
    ):
        session.add(
            Notification(
                tenant_id=tenant_id,
                type="quota_exceeded_100",
                title="โควต้าข้อความรายเดือนเต็ม 100% แล้ว",
                body=(
                    f"ใช้งานครบ {used:,}/{plan.monthly_messages:,} ข้อความในเดือน {month} "
                    "บอทจะสลับแชทใหม่เป็นโหมดแอดมินจนกว่าจะอัปเกรดแพ็กเกจ"
                ),
                payload={"month": month, "used": used, "limit": plan.monthly_messages, "pct": 100},
            )
        )
        emitted.append("quota_exceeded_100")

    if emitted:
        await session.flush()

    return emitted
