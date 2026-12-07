"""Live connection probes for LINE Messaging API and Meta Graph API channels."""

from typing import Protocol

import httpx

from app.schemas.channels import ChannelTestResponse

LINE_BOT_INFO_URL = "https://api.line.me/v2/bot/info"
META_ME_URL = "https://graph.facebook.com/v21.0/me"


class ChannelTester(Protocol):
    """Protocol for verifying outbound messaging channel credentials."""

    async def test_line_token(self, access_token: str) -> ChannelTestResponse: ...

    async def test_meta_token(
        self, access_token: str, *, platform: str = "facebook"
    ) -> ChannelTestResponse: ...


class HttpxChannelTester:
    """Live HTTP connection tester for LINE OA and Meta (Facebook/Instagram)."""

    async def test_line_token(self, access_token: str) -> ChannelTestResponse:
        headers = {"Authorization": f"Bearer {access_token}"}
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(LINE_BOT_INFO_URL, headers=headers)
            if resp.status_code == 200:
                payload = resp.json()
                return ChannelTestResponse(
                    ok=True,
                    bot_name=str(payload.get("displayName", "")) or None,
                    basic_id=str(payload.get("basicId", "")) or None,
                )
            return ChannelTestResponse(
                ok=False,
                error=f"LINE API returned HTTP {resp.status_code}",
            )
        except Exception as exc:
            return ChannelTestResponse(ok=False, error=str(exc))

    async def test_meta_token(
        self, access_token: str, *, platform: str = "facebook"
    ) -> ChannelTestResponse:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(
                    META_ME_URL,
                    params={"fields": "id,name", "access_token": access_token},
                )
            if resp.status_code == 200:
                payload = resp.json()
                return ChannelTestResponse(
                    ok=True,
                    bot_name=str(payload.get("name", "")) or f"Meta {platform}",
                    basic_id=str(payload.get("id", "")) or None,
                )
            return ChannelTestResponse(
                ok=False,
                error=f"Meta Graph API ({platform}) returned HTTP {resp.status_code}",
            )
        except Exception as exc:
            return ChannelTestResponse(ok=False, error=str(exc))
