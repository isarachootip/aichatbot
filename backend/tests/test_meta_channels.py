"""Phase 8 tests: Facebook Messenger & Instagram DM adapter, signatures, webhooks, and worker."""

import hashlib
import hmac
import json
from uuid import uuid4

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.channels.meta import MetaChannelAdapter, parse_meta_events, verify_meta_signature
from app.core.config import Settings
from app.core.crypto import encrypt_credentials, generate_fernet_key
from app.core.queue import InMemoryJobEnqueuer
from app.main import create_app
from app.models.messaging import Channel
from app.models.tenant import BotSetting, Tenant
from app.services.debounce import InMemoryBurstDebouncer
from app.services.rate_limit import InMemoryRateLimiter


def _sign_meta(body: bytes, app_secret: str) -> str:
    digest = hmac.new(app_secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def test_meta_signature_and_event_parsing_skips_echoes() -> None:
    """Verify X-Hub-Signature-256 HMAC validation and FB/IG parsing (text, image, sticker, echo)."""
    body = b'{"object":"page","entry":[]}'
    secret = "meta_app_secret_123"
    sig = _sign_meta(body, secret)

    assert verify_meta_signature(body, sig, secret) is True
    assert verify_meta_signature(body, sig.replace("sha256=", ""), secret) is False
    assert verify_meta_signature(body + b"x", sig, secret) is False
    assert verify_meta_signature(body, "", secret) is False

    payload: dict[str, object] = {
        "object": "instagram",
        "entry": [
            {
                "id": "ig_page_1",
                "messaging": [
                    {
                        "sender": {"id": "ig_user_1"},
                        "timestamp": 1700000001000,
                        "message": {"mid": "m_text_1", "text": "ค่าส่งกี่บาทคะ"},
                    },
                    {
                        "sender": {"id": "ig_page_1"},
                        "timestamp": 1700000002000,
                        "message": {"mid": "m_echo_1", "text": "บอทตอบ", "is_echo": True},
                    },
                    {
                        "sender": {"id": "ig_user_1"},
                        "timestamp": 1700000003000,
                        "message": {
                            "mid": "m_img_1",
                            "attachments": [{"type": "image", "payload": {"url": "https://img"}}],
                        },
                    },
                    {
                        "sender": {"id": "ig_user_1"},
                        "timestamp": 1700000004000,
                        "message": {"mid": "m_stk_1", "sticker_id": 369239263222822},
                    },
                ],
            }
        ],
    }
    events = parse_meta_events(payload)
    assert [e.event_id for e in events] == ["m_text_1", "m_img_1", "m_stk_1"]
    assert [e.message_type for e in events] == ["text", "image", "sticker"]
    assert events[0].text == "ค่าส่งกี่บาทคะ"


async def test_meta_adapter_outbound_push_profile_and_typing_indicator() -> None:
    """Verify MetaChannelAdapter Graph API requests with mocked httpx transport."""
    seen: list[tuple[str, str, dict[str, object] | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8")) if request.content else None
        seen.append((request.method, request.url.path, body))
        if request.method == "GET":
            return httpx.Response(200, json={"name": "คุณเมต้า"})
        return httpx.Response(200, json={"message_id": "m_out_1"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = MetaChannelAdapter(
            page_access_token="page-tok-1", platform="facebook", http_client=client
        )
        await adapter.show_loading("psid_1")
        await adapter.send_push("psid_1", "สวัสดีค่ะ ค่าส่ง 40 บาท")
        profile = await adapter.get_profile("psid_1")

    assert profile.display_name == "คุณเมต้า"
    assert seen[0][0] == "POST" and seen[0][1].endswith("/me/messages")
    assert seen[1][2] is not None and seen[1][2]["messaging_type"] == "RESPONSE"


@pytest.mark.usefixtures("clean_database")
async def test_meta_webhooks_handshake_signature_dedupe_and_enqueue(
    test_settings: Settings,
    admin_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    fernet_key = generate_fernet_key()
    cfg = test_settings.model_copy(update={"fernet_key": fernet_key})
    tenant_id, fb_id, ig_id = uuid4(), uuid4(), uuid4()
    enc = encrypt_credentials(
        {"page_access_token": "meta-tok-12345", "verify_token": "meta-verify-ok"},
        fernet_key=fernet_key,
    )
    async with admin_session_factory() as session, session.begin():
        session.add(Tenant(id=tenant_id, name="Meta Shop"))
        await session.flush()
        session.add(BotSetting(tenant_id=tenant_id, shop_name="Meta Shop"))
        session.add(
            Channel(
                id=fb_id, tenant_id=tenant_id, type="facebook", name="FB Page",
                credentials_encrypted=enc, webhook_secret="fb_app_sec", active=True,
            )
        )
        session.add(
            Channel(
                id=ig_id, tenant_id=tenant_id, type="instagram", name="IG DM",
                credentials_encrypted=enc, webhook_secret="ig_app_sec", active=True,
            )
        )

    enqueuer = InMemoryJobEnqueuer()
    app = create_app(
        cfg,
        enqueuer=enqueuer,
        debouncer=InMemoryBurstDebouncer(),
        rate_limiter=InMemoryRateLimiter(),
    )

    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client,
    ):
        # 1. GET verification handshake (wrong token -> 403, valid -> 200 plain challenge)
        r_bad = await client.get(
            f"/webhooks/facebook/{fb_id}",
            params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "999"},
        )
        assert r_bad.status_code == 403

        r_ok = await client.get(
            f"/webhooks/instagram/{ig_id}",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "meta-verify-ok",
                "hub.challenge": "ch_12345",
            },
        )
        assert r_ok.status_code == 200
        assert r_ok.text == "ch_12345"

        # 2. POST webhook rejects bad signature (401), accepts valid, and dedupes retries
        raw_payload = json.dumps(
            {
                "object": "page",
                "entry": [
                    {
                        "id": "p1",
                        "messaging": [
                            {
                                "sender": {"id": "psid_buyer"},
                                "timestamp": 1700000001000,
                                "message": {"mid": "mid_fb_1", "text": "ส่งฟรีไหมคะ"},
                            }
                        ],
                    }
                ],
            }
        ).encode("utf-8")

        r_sig_bad = await client.post(
            f"/webhooks/facebook/{fb_id}",
            content=raw_payload,
            headers={"X-Hub-Signature-256": "sha256=deadbeef"},
        )
        assert r_sig_bad.status_code == 401

        sig = _sign_meta(raw_payload, "fb_app_sec")
        r_post1 = await client.post(
            f"/webhooks/facebook/{fb_id}",
            content=raw_payload,
            headers={"X-Hub-Signature-256": sig},
        )
        assert r_post1.status_code == 200
        assert r_post1.json() == {"status": "ok", "accepted": 1, "duplicates": 0}
        assert len(enqueuer.jobs) == 1
        assert enqueuer.jobs[0].args[0] == str(tenant_id)
        assert enqueuer.jobs[0].args[1] == str(fb_id)

        r_post2 = await client.post(
            f"/webhooks/facebook/{fb_id}",
            content=raw_payload,
            headers={"X-Hub-Signature-256": sig},
        )
        assert r_post2.json() == {"status": "ok", "accepted": 0, "duplicates": 1}
        assert len(enqueuer.jobs) == 1
