"""PDPA compliance service: retention settings, customer data export, and right to erasure."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import get_logger
from app.core.tenant_context import tenant_scoped_session
from app.models.messaging import Conversation, Message, UnansweredQuestion
from app.models.tenant import Tenant
from app.schemas.pdpa import (
    CustomerDataDeleteResponse,
    CustomerDataExportResponse,
    ExportedConversation,
    ExportedMessage,
    PdpaSettingsResponse,
)

logger = get_logger("app.services.pdpa")


async def get_pdpa_settings(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
) -> PdpaSettingsResponse:
    """Return the tenant's configured PDPA data-retention period in days."""
    async with tenant_scoped_session(session_factory, tenant_id) as session:
        tenant = (await session.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one()
        return PdpaSettingsResponse(pdpa_retention_days=tenant.pdpa_retention_days)


async def update_pdpa_settings(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    retention_days: int,
) -> PdpaSettingsResponse:
    """Update the tenant's PDPA auto-delete retention period under FORCE RLS."""
    async with tenant_scoped_session(session_factory, tenant_id) as session:
        tenant = (await session.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one()
        tenant.pdpa_retention_days = retention_days
        await session.flush()
    logger.info("pdpa_retention_updated", tenant_id=str(tenant_id), retention_days=retention_days)
    return PdpaSettingsResponse(pdpa_retention_days=retention_days)


async def export_customer_data(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    external_user_id: str,
    now: datetime | None = None,
) -> CustomerDataExportResponse:
    """Export all conversations, messages, and unanswered questions for one customer."""
    ext_id = external_user_id.strip()
    if not ext_id:
        raise ValueError("external_user_id must not be blank")

    async with tenant_scoped_session(session_factory, tenant_id) as session:
        convs = (
            await session.execute(
                select(Conversation)
                .where(
                    Conversation.tenant_id == tenant_id,
                    Conversation.external_user_id == ext_id,
                )
                .order_by(Conversation.last_message_at.desc())
            )
        ).scalars().all()
        conv_ids = [c.id for c in convs]

        msgs_by_conv: dict[UUID, list[ExportedMessage]] = {cid: [] for cid in conv_ids}
        unanswered_list: list[str] = []

        if conv_ids:
            msgs = (
                await session.execute(
                    select(Message)
                    .where(Message.tenant_id == tenant_id, Message.conversation_id.in_(conv_ids))
                    .order_by(Message.created_at.asc())
                )
            ).scalars().all()
            for m in msgs:
                msgs_by_conv[m.conversation_id].append(
                    ExportedMessage(
                        id=m.id, role=m.role, content=m.content, created_at=m.created_at
                    )
                )

            uqs = (
                await session.execute(
                    select(UnansweredQuestion.question).where(
                        UnansweredQuestion.tenant_id == tenant_id,
                        UnansweredQuestion.conversation_id.in_(conv_ids),
                    )
                )
            ).scalars().all()
            unanswered_list = [str(q) for q in uqs]

        exported_convs = [
            ExportedConversation(
                id=c.id,
                channel_id=c.channel_id,
                external_user_id=c.external_user_id,
                customer_name=c.customer_name,
                mode=c.mode,
                last_message_at=c.last_message_at,
                messages=msgs_by_conv[c.id],
            )
            for c in convs
        ]

    return CustomerDataExportResponse(
        tenant_id=tenant_id,
        external_user_id=ext_id,
        exported_at=now or datetime.now(UTC),
        conversations=exported_convs,
        unanswered_questions=unanswered_list,
    )


async def delete_customer_data(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    external_user_id: str,
) -> CustomerDataDeleteResponse:
    """Permanently delete a customer's conversations and cascaded messages under FORCE RLS."""
    ext_id = external_user_id.strip()
    if not ext_id:
        raise ValueError("external_user_id must not be blank")

    async with tenant_scoped_session(session_factory, tenant_id) as session:
        conv_ids = list(
            (
                await session.execute(
                    select(Conversation.id).where(
                        Conversation.tenant_id == tenant_id,
                        Conversation.external_user_id == ext_id,
                    )
                )
            ).scalars().all()
        )
        if not conv_ids:
            return CustomerDataDeleteResponse(
                external_user_id=ext_id,
                deleted_conversations=0,
                deleted_messages=0,
                deleted_unanswered_questions=0,
            )

        msg_count = int(
            (
                await session.execute(
                    select(func.count(Message.id)).where(
                        Message.tenant_id == tenant_id, Message.conversation_id.in_(conv_ids)
                    )
                )
            ).scalar_one()
        )
        uq_count = int(
            (
                await session.execute(
                    select(func.count(UnansweredQuestion.id)).where(
                        UnansweredQuestion.tenant_id == tenant_id,
                        UnansweredQuestion.conversation_id.in_(conv_ids),
                    )
                )
            ).scalar_one()
        )
        await session.execute(
            delete(Conversation).where(
                Conversation.tenant_id == tenant_id,
                Conversation.id.in_(conv_ids),
            )
        )

    logger.info(
        "pdpa_customer_erased",
        tenant_id=str(tenant_id),
        external_user_id=ext_id,
        deleted_conversations=len(conv_ids),
        deleted_messages=msg_count,
    )
    return CustomerDataDeleteResponse(
        external_user_id=ext_id,
        deleted_conversations=len(conv_ids),
        deleted_messages=msg_count,
        deleted_unanswered_questions=uq_count,
    )
