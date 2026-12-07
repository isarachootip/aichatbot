"""Phase 7 tests: security headers, request ID, rate limiting, upload magic bytes, and PDPA."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.channels.base import InboundEvent, UserProfile
from app.core.config import Settings
from app.core.crypto import encrypt_credentials, generate_fernet_key
from app.core.queue import InMemoryJobEnqueuer
from app.core.storage import InMemoryStorage
from app.core.tenant_context import tenant_scoped_session
from app.main import create_app
from app.models.messaging import Channel, Conversation, Message, UnansweredQuestion
from app.rag.embeddings import MockEmbedder
from app.rag.types import StructuredLLMResponse
from app.services.debounce import InMemoryBurstDebouncer
from app.services.rate_limit import InMemoryRateLimiter
from app.workers.line_inbound import handle_line_event
from app.workers.pdpa_cron import purge_expired_pdpa_messages


class _DummyAdapter:
    def verify_signature(self, body: bytes, signature: str, secret: str) -> bool:
        del body, signature, secret
        return True

    def parse_events(self, payload: dict[str, object]) -> list[InboundEvent]:
        del payload
        return []

    async def send_reply(self, reply_token: str, text: str) -> None:
        del reply_token, text

    async def send_push(self, external_user_id: str, text: str) -> None:
        del external_user_id, text

    async def get_profile(self, external_user_id: str) -> UserProfile:
        return UserProfile(external_user_id=external_user_id, display_name="คุณลูกค้า")

    async def show_loading(self, external_user_id: str, seconds: int = 20) -> None:
        del external_user_id, seconds


class _DummyLLM:
    async def generate_grounded_reply(
        self,
        *,
        system_prompt: str,
        messages: Sequence[dict[str, str]],
        model: str,
        max_tokens: int = 600,
    ) -> StructuredLLMResponse:
        del system_prompt, messages, max_tokens
        return StructuredLLMResponse(
            answer_text="สวัสดีค่ะ", handoff=False, handoff_reason=None,
            cited_chunk_indices=[], input_tokens=50, output_tokens=10, model=model,
        )


def test_production_config_guardrails_reject_unsafe_defaults() -> None:
    """Staging/production startup fails fast if FERNET_KEY or wildcard CORS is unsafe."""
    with pytest.raises(RuntimeError, match="FERNET_KEY"):
        Settings(app_env="production", fernet_key="").validate_production_readiness()

    with pytest.raises(RuntimeError, match="CORS_ORIGINS"):
        Settings(
            app_env="production",
            fernet_key=generate_fernet_key(),
            supabase_jwks_url="https://example.supabase.co/auth/v1/.well-known/jwks.json",
            cors_origins="*",
        ).validate_production_readiness()


@pytest.mark.usefixtures("clean_database")
async def test_security_headers_request_id_rate_limit_and_upload_magic_bytes(
    test_settings: Settings,
) -> None:
    cfg = test_settings.model_copy(
        update={
            "fernet_key": generate_fernet_key(),
            "rate_limit_tenant_per_minute": 4,
        }
    )
    app = create_app(
        cfg,
        storage=InMemoryStorage(),
        enqueuer=InMemoryJobEnqueuer(),
        rate_limiter=InMemoryRateLimiter(),
    )

    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client,
    ):
        r_signup = await client.post(
            "/signup",
            json={"shop_name": "Sec Shop", "email": "sec@shop.th"},
            headers={"X-Request-ID": "req-custom-123"},
        )
        assert r_signup.status_code == 201
        assert r_signup.headers["X-Request-ID"] == "req-custom-123"
        assert r_signup.headers["X-Content-Type-Options"] == "nosniff"
        assert r_signup.headers["X-Frame-Options"] == "DENY"
        token = r_signup.json()["access_token"]
        h = {"Authorization": f"Bearer {token}"}

        # Disguised executable pretending to be .pdf -> rejected by magic-byte check (422)
        r_fake_pdf = await client.post(
            "/documents",
            files={"file": ("fake.pdf", b"MZ\x90\x00not-a-pdf", "application/pdf")},
            headers=h,
        )
        assert r_fake_pdf.status_code == 422

        # Per-tenant API rate limit triggers 429 on 5th authenticated request in the window
        for _ in range(3):
            ok_resp = await client.get("/me", headers=h)
            assert ok_resp.status_code == 200
        limited = await client.get("/me", headers=h)
        assert limited.status_code == 429
        assert "Retry-After" in limited.headers


@pytest.mark.usefixtures("clean_database")
async def test_pdpa_settings_export_delete_retention_cron_and_customer_rate_limit(
    test_settings: Settings,
    admin_session_factory: async_sessionmaker[AsyncSession],
    app_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    fernet_key = generate_fernet_key()
    cfg = test_settings.model_copy(
        update={
            "fernet_key": fernet_key,
            "rate_limit_tenant_per_minute": 100,
            "rate_limit_customer_per_minute": 1,
        }
    )
    app = create_app(cfg, rate_limiter=InMemoryRateLimiter())

    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client,
    ):
        own_a = (
            await client.post("/signup", json={"shop_name": "PDPA Shop", "email": "pdpa@shop.th"})
        ).json()
        own_b = (
            await client.post("/signup", json={"shop_name": "Other Shop", "email": "other@shop.th"})
        ).json()
        tid_a = UUID(own_a["tenant_id"])
        h_a = {"Authorization": f"Bearer {own_a['access_token']}"}
        h_b = {"Authorization": f"Bearer {own_b['access_token']}"}

        # 1. Update PDPA retention days (30 days)
        r_put = await client.put("/pdpa/settings", json={"pdpa_retention_days": 30}, headers=h_a)
        assert r_put.status_code == 200
        assert r_put.json()["pdpa_retention_days"] == 30

        # 2. Seed channel + conversation + old (45d) and recent (5d) messages + unanswered
        now = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
        ch_id, conv_id = uuid4(), uuid4()
        enc = encrypt_credentials({"channel_access_token": "tok"}, fernet_key=fernet_key)
        async with admin_session_factory() as session, session.begin():
            session.add(
                Channel(
                    id=ch_id, tenant_id=tid_a, type="line", name="LINE",
                    credentials_encrypted=enc, webhook_secret="sec", active=True,
                )
            )
            await session.flush()
            session.add(
                Conversation(
                    id=conv_id, tenant_id=tid_a, channel_id=ch_id,
                    external_user_id="U_pdpa_cust", customer_name="คุณสมหญิง", mode="bot",
                )
            )
            await session.flush()
            session.add(
                Message(
                    tenant_id=tid_a, conversation_id=conv_id, role="customer",
                    content="ข้อความเก่า 45 วัน", created_at=now - timedelta(days=45),
                )
            )
            session.add(
                Message(
                    tenant_id=tid_a, conversation_id=conv_id, role="customer",
                    content="ข้อความใหม่ 5 วัน", created_at=now - timedelta(days=5),
                )
            )
            session.add(
                UnansweredQuestion(
                    tenant_id=tid_a, conversation_id=conv_id,
                    question="คำถามเก่า", created_at=now - timedelta(days=45),
                )
            )

        # 3. PDPA retention cron purges only records older than 30 days
        purge = await purge_expired_pdpa_messages(app_session_factory, now=now)
        assert purge.deleted_messages == 1
        assert purge.deleted_unanswered_questions == 1

        # 4. Export customer data returns remaining recent message; Tenant B sees empty export
        r_exp_b = await client.get("/pdpa/customers/U_pdpa_cust/export", headers=h_b)
        assert r_exp_b.status_code == 200
        assert r_exp_b.json()["conversations"] == []

        r_exp_a = await client.get("/pdpa/customers/U_pdpa_cust/export", headers=h_a)
        assert r_exp_a.status_code == 200
        exp = r_exp_a.json()
        assert len(exp["conversations"]) == 1
        assert len(exp["conversations"][0]["messages"]) == 1
        assert exp["conversations"][0]["messages"][0]["content"] == "ข้อความใหม่ 5 วัน"

        # 5. Per-customer inbound rate limiter blocks burst flood (> 1/min)
        cust_rl = InMemoryRateLimiter()
        out1 = await handle_line_event(
            app_session_factory, MockEmbedder(), _DummyLLM(), InMemoryBurstDebouncer(), cfg,
            tenant_id=tid_a, channel_id=ch_id,
            event=InboundEvent("e1", "U_pdpa_cust", "sticker", None, "rt1", 1000),
            adapter=_DummyAdapter(), rate_limiter=cust_rl,
        )
        out2 = await handle_line_event(
            app_session_factory, MockEmbedder(), _DummyLLM(), InMemoryBurstDebouncer(), cfg,
            tenant_id=tid_a, channel_id=ch_id,
            event=InboundEvent("e2", "U_pdpa_cust", "text", "สวัสดีอีกที", "rt2", 2000),
            adapter=_DummyAdapter(), rate_limiter=cust_rl,
        )
        assert out1.action == "sticker_fallback"
        assert out2.action == "rate_limited_skip"

        # 6. Delete customer data erases conversations and cascaded messages
        r_del = await client.delete("/pdpa/customers/U_pdpa_cust", headers=h_a)
        assert r_del.status_code == 200
        assert r_del.json()["deleted_conversations"] == 1
        assert r_del.json()["deleted_messages"] >= 1

        async with tenant_scoped_session(app_session_factory, tid_a) as session:
            assert (await session.execute(select(Conversation))).scalars().all() == []
            assert (await session.execute(select(Message))).scalars().all() == []
