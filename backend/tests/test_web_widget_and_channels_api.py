"""Phase 8 tests: multi-channel CRUD (FB/IG/Web) and end-to-end Web Chat Widget flow."""

from collections.abc import Sequence
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.crypto import generate_fernet_key
from app.core.queue import InMemoryJobEnqueuer
from app.core.storage import InMemoryStorage
from app.main import create_app
from app.models.tenant import Tenant
from app.rag.embeddings import MockEmbedder
from app.rag.types import StructuredLLMResponse
from app.schemas.channels import ChannelTestResponse
from app.services.rate_limit import InMemoryRateLimiter
from app.workers.ingest import ingest_document


class _MultiChannelTester:
    async def test_line_token(self, access_token: str) -> ChannelTestResponse:
        del access_token
        return ChannelTestResponse(ok=True, bot_name="LINE Bot", basic_id="@line")

    async def test_meta_token(
        self, access_token: str, *, platform: str = "facebook"
    ) -> ChannelTestResponse:
        del access_token
        return ChannelTestResponse(ok=True, bot_name=f"Page ({platform})", basic_id="pg_1")


class _WidgetStubLLM:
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
            answer_text="ค่าส่ง 40 บาท ส่งฟรีครบ 500 บาทค่ะ",
            handoff=False,
            handoff_reason=None,
            cited_chunk_indices=[1],
            input_tokens=110,
            output_tokens=25,
            model=model,
        )


@pytest.mark.usefixtures("clean_database")
async def test_multi_channel_crud_and_web_widget_e2e_with_agent_reply(
    test_settings: Settings,
    admin_session_factory: async_sessionmaker[AsyncSession],
    app_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    cfg = test_settings.model_copy(
        update={
            "fernet_key": generate_fernet_key(),
            "public_api_base_url": "https://api.shopai.th",
        }
    )
    storage = InMemoryStorage()
    app = create_app(
        cfg,
        storage=storage,
        enqueuer=InMemoryJobEnqueuer(),
        embedder=MockEmbedder(),
        llm_client=_WidgetStubLLM(),
        channel_tester=_MultiChannelTester(),
        rate_limiter=InMemoryRateLimiter(),
    )

    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client,
    ):
        signup = (
            await client.post("/signup", json={"shop_name": "ร้านมัลติ", "email": "multi@shop.th"})
        ).json()
        tenant_id = UUID(signup["tenant_id"])
        headers = {"Authorization": f"Bearer {signup['access_token']}"}

        # Upgrade tenant to 'pro' (max_channels=3) so we can connect FB + IG + Web together
        async with admin_session_factory() as session, session.begin():
            t = (await session.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one()
            t.plan = "pro"
            t.status = "active"

        # 1. Connect Facebook Messenger, Instagram DM, and Web Chat Widget
        r_fb = await client.post(
            "/channels",
            json={
                "type": "facebook",
                "name": "FB Page หลัก",
                "page_access_token": "fb-page-token-12345",
                "webhook_secret": "fb-app-secret",
                "verify_token": "fb-verify-tok",
            },
            headers=headers,
        )
        assert r_fb.status_code == 201
        fb_id = r_fb.json()["id"]
        assert r_fb.json()["webhook_url"] == f"https://api.shopai.th/webhooks/facebook/{fb_id}"
        assert (await client.post(f"/channels/{fb_id}/test", headers=headers)).json()["ok"] is True

        r_ig = await client.post(
            "/channels",
            json={
                "type": "instagram",
                "name": "IG Official",
                "page_access_token": "ig-page-token-12345",
                "webhook_secret": "ig-app-secret",
            },
            headers=headers,
        )
        assert r_ig.status_code == 201
        ig_id = r_ig.json()["id"]
        assert (await client.post(f"/channels/{ig_id}/test", headers=headers)).json()["ok"] is True

        r_web = await client.post(
            "/channels",
            json={
                "type": "web",
                "name": "แชทหน้าเว็บ",
                "allowed_origins": ["https://myshop.th"],
                "accent_color": "#0f766e",
            },
            headers=headers,
        )
        assert r_web.status_code == 201
        web_data = r_web.json()
        web_id = web_data["id"]
        assert f"/widget/{web_id}/embed.js" in web_data["embed_snippet"]

        # 2. Ingest a Thai policy document so the widget gives a grounded RAG answer
        r_doc = await client.post(
            "/documents",
            files={"file": ("ship.txt", "ค่าส่ง 40 บาท ส่งฟรีครบ 500 บาท".encode(), "text/plain")},
            headers=headers,
        )
        await ingest_document(
            app_session_factory,
            storage,
            MockEmbedder(),
            tenant_id=tenant_id,
            document_id=UUID(r_doc.json()["id"]),
        )

        # 3. Widget config enforces allowed_origins (403 on wrong origin, 200 on allowed origin)
        r_cfg_bad = await client.get(
            f"/widget/{web_id}/config", headers={"Origin": "https://evil.com"}
        )
        assert r_cfg_bad.status_code == 403

        r_cfg_ok = await client.get(
            f"/widget/{web_id}/config", headers={"Origin": "https://myshop.th"}
        )
        assert r_cfg_ok.status_code == 200
        assert r_cfg_ok.json()["shop_name"] == "ร้านมัลติ"

        # 4. Embed JS renders valid browser script
        r_js = await client.get(f"/widget/{web_id}/embed.js")
        assert r_js.status_code == 200
        assert "application/javascript" in r_js.headers["content-type"]
        assert str(web_id) in r_js.text

        # 5. Visitor sends question -> grounded AI reply; then agent replies from inbox -> visible!
        r_msg = await client.post(
            f"/widget/{web_id}/messages",
            json={"visitor_id": "vis_999", "customer_name": "คุณเจ", "text": "ค่าส่งกี่บาทคะ"},
            headers={"Origin": "https://myshop.th"},
        )
        assert r_msg.status_code == 200
        send_body = r_msg.json()
        conv_id = send_body["conversation_id"]
        assert "40 บาท" in (send_body["reply"] or "")
        assert send_body["handoff"] is False

        # Agent replies through dashboard API -> WebWidgetChannelAdapter persists & widget polls it
        r_agent = await client.post(
            f"/conversations/{conv_id}/messages",
            json={"content": "แอดมินพร้อมดูแลเพิ่มเติมค่ะ"},
            headers=headers,
        )
        assert r_agent.status_code == 201

        r_poll = await client.get(
            f"/widget/{web_id}/messages",
            params={"visitor_id": "vis_999"},
            headers={"Origin": "https://myshop.th"},
        )
        assert r_poll.status_code == 200
        polled = r_poll.json()
        assert polled["mode"] == "human"
        assert [m["role"] for m in polled["items"]] == ["customer", "bot", "agent"]
        assert polled["items"][2]["content"] == "แอดมินพร้อมดูแลเพิ่มเติมค่ะ"
