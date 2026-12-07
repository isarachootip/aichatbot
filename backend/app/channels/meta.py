"""Meta Graph API ChannelAdapter for Facebook Messenger and Instagram DM."""

import hashlib
import hmac
from typing import Literal

import httpx

from app.channels.base import (
    ChannelAPIError,
    InboundEvent,
    MessageType,
    ReplyTokenExpiredError,
    UserProfile,
)
from app.core.logging import get_logger

logger = get_logger("app.channels.meta")

MetaPlatform = Literal["facebook", "instagram"]
META_GRAPH_BASE_URL = "https://graph.facebook.com/v21.0"


def verify_meta_signature(body: bytes, signature: str, secret: str) -> bool:
    """Verify Meta X-Hub-Signature-256 (`sha256=<hex>`) in constant time."""
    if not signature or not secret:
        return False
    cleaned = signature.strip()
    if not cleaned.startswith("sha256="):
        return False
    provided_hex = cleaned[7:].lower()
    expected_hex = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected_hex, provided_hex)


def _extract_attachment_type(message_obj: dict[str, object]) -> MessageType:
    if message_obj.get("sticker_id") is not None:
        return "sticker"
    attachments = message_obj.get("attachments")
    if isinstance(attachments, list):
        for att in attachments:
            if not isinstance(att, dict):
                continue
            att_type = str(att.get("type", "")).lower()
            if att_type == "image":
                return "image"
            if att_type == "sticker":
                return "sticker"
    return "unsupported"


def parse_meta_events(payload: dict[str, object]) -> list[InboundEvent]:
    """Parse Meta Messenger / Instagram DM webhook JSON into normalized InboundEvents.

    Echo events (`message.is_echo == true`) are strictly skipped so the bot never loops.
    """
    entries = payload.get("entry")
    if not isinstance(entries, list):
        return []

    events: list[InboundEvent] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        messaging_list = entry.get("messaging")
        if not isinstance(messaging_list, list):
            continue

        for item in messaging_list:
            if not isinstance(item, dict):
                continue
            sender = item.get("sender")
            msg = item.get("message")
            if not isinstance(sender, dict) or not isinstance(msg, dict):
                continue
            if bool(msg.get("is_echo", False)):
                continue

            sender_id = str(sender.get("id", "")).strip()
            mid = str(msg.get("mid", "")).strip()
            if not sender_id or not mid:
                continue

            ts_raw = item.get("timestamp", 0)
            ts_ms = int(ts_raw) if isinstance(ts_raw, (int, float)) else 0
            text_raw = msg.get("text")
            if isinstance(text_raw, str) and text_raw.strip():
                msg_type: MessageType = "text"
                text_val: str | None = text_raw.strip()
            else:
                msg_type = _extract_attachment_type(msg)
                text_val = None

            events.append(
                InboundEvent(
                    event_id=mid,
                    external_user_id=sender_id,
                    message_type=msg_type,
                    text=text_val,
                    reply_token=None,
                    timestamp_ms=ts_ms,
                )
            )
    return events


class MetaChannelAdapter:
    """ChannelAdapter targeting Meta Graph API v21.0 (Facebook Messenger & Instagram DM)."""

    def __init__(
        self,
        *,
        page_access_token: str,
        platform: MetaPlatform = "facebook",
        api_base_url: str = META_GRAPH_BASE_URL,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._token = page_access_token
        self._platform = platform
        self._api_base = api_base_url.rstrip("/")
        self._client = http_client

    def verify_signature(self, body: bytes, signature: str, secret: str) -> bool:
        return verify_meta_signature(body, signature, secret)

    def parse_events(self, payload: dict[str, object]) -> list[InboundEvent]:
        return parse_meta_events(payload)

    async def _post(self, path: str, json_body: dict[str, object]) -> httpx.Response:
        url = f"{self._api_base}{path}"
        params = {"access_token": self._token}
        if self._client is not None:
            return await self._client.post(url, params=params, json=json_body)
        async with httpx.AsyncClient(timeout=10.0) as client:
            return await client.post(url, params=params, json=json_body)

    async def _get(self, path: str, params: dict[str, str]) -> httpx.Response:
        url = f"{self._api_base}{path}"
        merged = {**params, "access_token": self._token}
        if self._client is not None:
            return await self._client.get(url, params=merged)
        async with httpx.AsyncClient(timeout=10.0) as client:
            return await client.get(url, params=merged)

    async def send_reply(self, reply_token: str, text: str) -> None:
        """Meta platforms do not use ephemeral reply tokens; defer to send_push."""
        del reply_token, text
        raise ReplyTokenExpiredError("Meta Graph API uses send_push directly")

    async def send_push(self, external_user_id: str, text: str) -> None:
        """Send an outbound text message via Meta Graph API /me/messages."""
        payload: dict[str, object] = {
            "messaging_type": "RESPONSE",
            "recipient": {"id": external_user_id},
            "message": {"text": text[:2000]},
        }
        resp = await self._post("/me/messages", payload)
        if resp.status_code >= 400:
            raise ChannelAPIError(
                f"Meta {self._platform} send failed ({resp.status_code}): {resp.text[:250]}"
            )

    async def get_profile(self, external_user_id: str) -> UserProfile:
        """Fetch customer display name from Meta Graph API (non-fatal on privacy restrictions)."""
        fields = "name,username" if self._platform == "instagram" else "name,first_name,last_name"
        try:
            resp = await self._get(f"/{external_user_id}", {"fields": fields})
            if resp.status_code == 200:
                data = resp.json()
                name = str(data.get("name", "")).strip()
                if not name:
                    first = str(data.get("first_name", "")).strip()
                    last = str(data.get("last_name", "")).strip()
                    name = f"{first} {last}".strip() or str(data.get("username", "")).strip()
                if name:
                    return UserProfile(external_user_id=external_user_id, display_name=name)
        except Exception as exc:
            logger.warning(
                "meta_profile_lookup_failed",
                platform=self._platform,
                user_id=external_user_id,
                error=str(exc),
            )
        return UserProfile(external_user_id=external_user_id, display_name=None)

    async def show_loading(self, external_user_id: str, seconds: int = 20) -> None:
        """Trigger native Meta 'typing_on' indicator (best-effort)."""
        del seconds
        try:
            await self._post(
                "/me/messages",
                {"recipient": {"id": external_user_id}, "sender_action": "typing_on"},
            )
        except Exception:
            logger.debug("meta_typing_indicator_skipped", user_id=external_user_id)
