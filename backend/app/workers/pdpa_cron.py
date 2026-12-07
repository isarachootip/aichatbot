"""Daily ARQ PDPA retention cron deleting expired messages per tenant."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import get_logger
from app.core.tenant_context import list_active_tenant_ids, tenant_scoped_session
from app.models.messaging import Message, UnansweredQuestion
from app.models.tenant import Tenant

logger = get_logger("app.workers.pdpa_cron")


@dataclass(frozen=True)
class PdpaPurgeSummary:
    """Counters emitted after a PDPA data-retention sweep."""

    tenants_checked: int
    deleted_messages: int
    deleted_unanswered_questions: int


async def purge_expired_pdpa_messages(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    now: datetime | None = None,
) -> PdpaPurgeSummary:
    """Delete messages and unanswered questions older than each tenant's retention period."""
    ts = now or datetime.now(UTC)
    async with session_factory() as lookup_session, lookup_session.begin():
        tenant_ids = await list_active_tenant_ids(lookup_session)

    total_msgs = 0
    total_uqs = 0

    for tenant_id in tenant_ids:
        async with tenant_scoped_session(session_factory, tenant_id) as session:
            tenant = (
                await session.execute(select(Tenant).where(Tenant.id == tenant_id))
            ).scalar_one_or_none()
            if tenant is None or tenant.pdpa_retention_days <= 0:
                continue

            cutoff = ts - timedelta(days=tenant.pdpa_retention_days)
            del_msgs = await session.execute(
                delete(Message)
                .where(Message.tenant_id == tenant_id, Message.created_at < cutoff)
                .returning(Message.id)
            )
            msg_cnt = len(del_msgs.fetchall())

            del_uqs = await session.execute(
                delete(UnansweredQuestion)
                .where(
                    UnansweredQuestion.tenant_id == tenant_id,
                    UnansweredQuestion.created_at < cutoff,
                )
                .returning(UnansweredQuestion.id)
            )
            uq_cnt = len(del_uqs.fetchall())

            if msg_cnt or uq_cnt:
                total_msgs += msg_cnt
                total_uqs += uq_cnt
                logger.info(
                    "pdpa_retention_purged",
                    tenant_id=str(tenant_id),
                    retention_days=tenant.pdpa_retention_days,
                    deleted_messages=msg_cnt,
                    deleted_unanswered_questions=uq_cnt,
                )

    return PdpaPurgeSummary(
        tenants_checked=len(tenant_ids),
        deleted_messages=total_msgs,
        deleted_unanswered_questions=total_uqs,
    )


async def purge_expired_pdpa_messages_job(ctx: dict[str, object]) -> dict[str, int]:
    """ARQ daily cron entrypoint executing PDPA message retention cleanup."""
    session_factory = ctx.get("session_factory")
    if session_factory is None:
        raise RuntimeError("ARQ worker context missing session_factory")
    summary = await purge_expired_pdpa_messages(session_factory)  # type: ignore[arg-type]
    return dict(summary.__dict__)
