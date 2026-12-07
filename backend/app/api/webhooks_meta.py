"""Meta Messenger & Instagram DM webhook router (challenge verify + X-Hub-Signature-256)."""

import hmac
import json
from dataclasses import asdict
from datetime import timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.webhooks import LINE_INBOUND_JOB_NAME, _dedupe_events
from app.channels.meta import parse_meta_events, verify_meta_signature
from app.core.config import Settings
from app.core.crypto import decrypt_credentials
from app.core.logging import get_logger
from app.core.queue import JobEnqueuer
from app.core.tenant_context import resolve_channel_tenant, tenant_scoped_session
from app.models.messaging import Channel
from app.services.debounce import DEBOUNCE_WINDOW_SECONDS, BurstDebouncer

logger = get_logger("app.api.webhooks_meta")
MetaPlatform = Literal["facebook", "instagram"]


def create_meta_webhooks_router(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    enqueuer: JobEnqueuer,
    debouncer: BurstDebouncer,
    settings: Settings,
) -> APIRouter:
    """Build GET handshake and POST event webhooks for Facebook Messenger & Instagram DM."""
    router = APIRouter(prefix="/webhooks", tags=["webhooks"])

    @router.get("/{platform}/{channel_id}")
    async def verify_meta_webhook(
        platform: MetaPlatform,
        channel_id: UUID,
        hub_mode: Annotated[str | None, Query(alias="hub.mode")] = None,
        hub_verify_token: Annotated[str | None, Query(alias="hub.verify_token")] = None,
        hub_challenge: Annotated[str | None, Query(alias="hub.challenge")] = None,
    ) -> Response:
        if hub_mode != "subscribe" or not hub_verify_token or not hub_challenge:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Invalid Meta webhook verification parameters",
            )
        async with session_factory() as lookup_session, lookup_session.begin():
            tenant_id = await resolve_channel_tenant(lookup_session, channel_id)
        if tenant_id is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Active {platform} channel not found",
            )

        async with tenant_scoped_session(session_factory, tenant_id) as session:
            channel = (
                await session.execute(
                    select(Channel).where(
                        Channel.id == channel_id,
                        Channel.tenant_id == tenant_id,
                        Channel.type == platform,
                        Channel.active.is_(True),
                    )
                )
            ).scalar_one_or_none()
            if channel is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Active {platform} channel not found",
                )
            creds = decrypt_credentials(
                channel.credentials_encrypted, fernet_key=settings.fernet_key
            )
            expected_token = (creds.get("verify_token") or channel.webhook_secret).strip()

        if not expected_token or not hmac.compare_digest(expected_token, hub_verify_token.strip()):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Meta verify_token mismatch",
            )
        return Response(content=hub_challenge, media_type="text/plain")

    @router.post("/{platform}/{channel_id}")
    async def receive_meta_webhook(
        platform: MetaPlatform,
        channel_id: UUID,
        request: Request,
        x_hub_signature_256: str | None = Header(default=None, alias="X-Hub-Signature-256"),
    ) -> dict[str, object]:
        async with session_factory() as lookup_session, lookup_session.begin():
            tenant_id = await resolve_channel_tenant(lookup_session, channel_id)
        if tenant_id is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Active {platform} channel not found",
            )

        raw_body = await request.body()
        async with tenant_scoped_session(session_factory, tenant_id) as session:
            channel = (
                await session.execute(
                    select(Channel).where(
                        Channel.id == channel_id,
                        Channel.tenant_id == tenant_id,
                        Channel.type == platform,
                        Channel.active.is_(True),
                    )
                )
            ).scalar_one_or_none()
            if channel is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Active {platform} channel not found",
                )

            if not verify_meta_signature(
                raw_body, x_hub_signature_256 or "", channel.webhook_secret
            ):
                logger.warning(
                    "meta_webhook_invalid_signature",
                    platform=platform,
                    tenant_id=str(tenant_id),
                    channel_id=str(channel_id),
                )
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid X-Hub-Signature-256",
                )

            try:
                payload_obj = json.loads(raw_body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON payload"
                ) from exc
            if not isinstance(payload_obj, dict):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Webhook payload must be a JSON object",
                )

            events = parse_meta_events(payload_obj)
            accepted, duplicates = await _dedupe_events(
                session, tenant_id=tenant_id, channel_id=channel_id, events=events
            )

        for event in accepted:
            defer_by: timedelta | None = None
            if event.message_type == "text":
                await debouncer.mark_latest(
                    tenant_id=tenant_id,
                    channel_id=channel_id,
                    external_user_id=event.external_user_id,
                    event_id=event.event_id,
                )
                defer_by = timedelta(seconds=DEBOUNCE_WINDOW_SECONDS)

            await enqueuer.enqueue(
                LINE_INBOUND_JOB_NAME,
                str(tenant_id),
                str(channel_id),
                asdict(event),
                defer_by=defer_by,
            )

        logger.info(
            "meta_webhook_received",
            platform=platform,
            tenant_id=str(tenant_id),
            channel_id=str(channel_id),
            accepted=len(accepted),
            duplicates=duplicates,
        )
        return {"status": "ok", "accepted": len(accepted), "duplicates": duplicates}

    return router
