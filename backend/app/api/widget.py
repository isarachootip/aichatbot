"""Public embeddable Web Chat Widget API reusing the shared RAG/handoff/inbox pipeline."""

from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.widget_script import render_widget_embed_js
from app.channels.base import InboundEvent
from app.channels.web import WebWidgetChannelAdapter
from app.core.config import Settings
from app.core.crypto import decrypt_credentials
from app.core.tenant_context import resolve_channel_tenant, tenant_scoped_session
from app.models.messaging import Channel, Conversation, Message
from app.models.tenant import BotSetting, Tenant
from app.rag.embeddings import Embedder, create_embedder
from app.rag.llm import LLMClient, create_llm_client
from app.schemas.widget import (
    WidgetConfigResponse,
    WidgetMessageItem,
    WidgetMessagesResponse,
    WidgetSendRequest,
    WidgetSendResponse,
)
from app.services.debounce import InMemoryBurstDebouncer
from app.services.rate_limit import RateLimiter
from app.workers.line_inbound import handle_line_event


def _enforce_origin(origin: str | None, allowed_csv: str) -> None:
    allowed = [o.strip().rstrip("/").lower() for o in allowed_csv.split(",") if o.strip()]
    if not allowed:
        return
    req_origin = (origin or "").strip().rstrip("/").lower()
    if req_origin not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Origin is not allowed for this web chat widget",
        )


def create_widget_router(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    rate_limiter: RateLimiter,
    embedder: Embedder | None = None,
    llm_client: LLMClient | None = None,
) -> APIRouter:
    """Build public embeddable web chat widget endpoints backed by FORCE RLS."""
    router = APIRouter(prefix="/widget", tags=["widget"])
    resolved_emb: Embedder | None = embedder
    resolved_llm: LLMClient | None = llm_client

    def _get_rag() -> tuple[Embedder, LLMClient]:
        nonlocal resolved_emb, resolved_llm
        if resolved_emb is None:
            resolved_emb = create_embedder(settings)
        if resolved_llm is None:
            resolved_llm = create_llm_client(settings)
        return resolved_emb, resolved_llm

    async def _load_widget_meta(channel_id: UUID) -> tuple[UUID, str, str, str, str]:
        async with session_factory() as lookup, lookup.begin():
            tenant_id = await resolve_channel_tenant(lookup, channel_id)
        if tenant_id is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Widget not found")
        async with tenant_scoped_session(session_factory, tenant_id) as session:
            ch = (
                await session.execute(
                    select(Channel).where(
                        Channel.id == channel_id,
                        Channel.tenant_id == tenant_id,
                        Channel.type == "web",
                        Channel.active.is_(True),
                    )
                )
            ).scalar_one_or_none()
            if ch is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Widget not found"
                )
            creds = decrypt_credentials(ch.credentials_encrypted, fernet_key=settings.fernet_key)
            bot = (
                await session.execute(select(BotSetting).where(BotSetting.tenant_id == tenant_id))
            ).scalar_one_or_none()
            tenant = (
                await session.execute(select(Tenant).where(Tenant.id == tenant_id))
            ).scalar_one()
            shop_name = bot.shop_name if bot else tenant.name
            greeting = bot.greeting if bot else "สวัสดีค่ะ มีอะไรให้ช่วยดูแลสอบถามได้เลยนะคะ"
            return (
                tenant_id,
                shop_name,
                greeting,
                creds.get("accent_color", "#0f766e"),
                creds.get("allowed_origins", ""),
            )

    @router.get("/{channel_id}/config", response_model=WidgetConfigResponse)
    async def get_widget_config(
        channel_id: UUID,
        origin: str | None = Header(default=None, alias="Origin"),
    ) -> WidgetConfigResponse:
        _, shop_name, greeting, accent, allowed_csv = await _load_widget_meta(channel_id)
        _enforce_origin(origin, allowed_csv)
        return WidgetConfigResponse(
            channel_id=channel_id, shop_name=shop_name, greeting=greeting, accent_color=accent
        )

    @router.get("/{channel_id}/embed.js")
    async def get_widget_embed_js(channel_id: UUID) -> Response:
        _, shop_name, greeting, accent, _ = await _load_widget_meta(channel_id)
        js = render_widget_embed_js(
            api_base_url=settings.public_api_base_url,
            channel_id=channel_id,
            shop_name=shop_name,
            greeting=greeting,
            accent_color=accent,
        )
        return Response(content=js, media_type="application/javascript; charset=utf-8")

    @router.post("/{channel_id}/messages", response_model=WidgetSendResponse)
    async def send_widget_message(
        channel_id: UUID,
        body: WidgetSendRequest,
        origin: str | None = Header(default=None, alias="Origin"),
    ) -> WidgetSendResponse:
        tenant_id, _, _, _, allowed_csv = await _load_widget_meta(channel_id)
        _enforce_origin(origin, allowed_csv)
        emb, llm = _get_rag()
        adapter = WebWidgetChannelAdapter(visitor_name=body.customer_name)
        event = InboundEvent(
            event_id=f"web-{uuid4().hex}",
            external_user_id=body.visitor_id.strip(),
            message_type="text",
            text=body.text.strip(),
            reply_token=None,
            timestamp_ms=0,
        )
        outcome = await handle_line_event(
            session_factory, emb, llm, InMemoryBurstDebouncer(), settings,
            tenant_id=tenant_id, channel_id=channel_id, event=event,
            adapter=adapter, rate_limiter=rate_limiter,
        )
        return WidgetSendResponse(
            conversation_id=outcome.conversation_id,
            action=outcome.action,
            reply=adapter.last_pushed_text,
            handoff=outcome.handoff,
        )

    @router.get("/{channel_id}/messages", response_model=WidgetMessagesResponse)
    async def list_widget_messages(
        channel_id: UUID,
        visitor_id: Annotated[str, Query(min_length=3, max_length=128)],
        origin: str | None = Header(default=None, alias="Origin"),
    ) -> WidgetMessagesResponse:
        tenant_id, _, _, _, allowed_csv = await _load_widget_meta(channel_id)
        _enforce_origin(origin, allowed_csv)
        async with tenant_scoped_session(session_factory, tenant_id) as session:
            conv = (
                await session.execute(
                    select(Conversation).where(
                        Conversation.tenant_id == tenant_id,
                        Conversation.channel_id == channel_id,
                        Conversation.external_user_id == visitor_id.strip(),
                    )
                )
            ).scalar_one_or_none()
            if conv is None:
                return WidgetMessagesResponse(conversation_id=None, mode="bot", items=[])
            msgs = (
                await session.execute(
                    select(Message)
                    .where(Message.tenant_id == tenant_id, Message.conversation_id == conv.id)
                    .order_by(Message.created_at.asc())
                    .limit(100)
                )
            ).scalars().all()
            return WidgetMessagesResponse(
                conversation_id=conv.id,
                mode=conv.mode,
                items=[WidgetMessageItem(id=m.id, role=m.role, content=m.content) for m in msgs],
            )

    return router
