"""Tests for Omise billing API endpoints, idempotent webhooks, RBAC, and RLS isolation."""

import hashlib
import hmac
import json

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.core.crypto import generate_fernet_key
from app.main import create_app
from app.services.omise_mock import MockOmiseClient


def _sign_omise(body: bytes, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


@pytest.mark.usefixtures("clean_database")
async def test_omise_card_promptpay_webhook_plan_change_cancel_and_rbac(
    test_settings: Settings,
) -> None:
    webhook_secret = "omise-whsec-test-123"
    cfg = test_settings.model_copy(
        update={
            "fernet_key": generate_fernet_key(),
            "omise_public_key": "pkey_test_123",
            "omise_webhook_secret": webhook_secret,
        }
    )
    omise = MockOmiseClient()
    app = create_app(cfg, omise_client=omise)

    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client,
    ):
        # Setup Tenant A (owner + admin + agent) and Tenant B (owner)
        own_a = (
            await client.post("/signup", json={"shop_name": "Shop A", "email": "own-a@bill.th"})
        ).json()
        own_b = (
            await client.post("/signup", json={"shop_name": "Shop B", "email": "own-b@bill.th"})
        ).json()
        h_own_a = {"Authorization": f"Bearer {own_a['access_token']}"}
        h_own_b = {"Authorization": f"Bearer {own_b['access_token']}"}

        await client.post(
            "/team/invite", json={"email": "adm-a@bill.th", "role": "admin"}, headers=h_own_a
        )
        await client.post(
            "/team/invite", json={"email": "ag-a@bill.th", "role": "agent"}, headers=h_own_a
        )
        t_adm = (await client.post("/auth/dev-login", json={"email": "adm-a@bill.th"})).json()[
            "access_token"
        ]
        t_ag = (await client.post("/auth/dev-login", json={"email": "ag-a@bill.th"})).json()[
            "access_token"
        ]
        h_adm = {"Authorization": f"Bearer {t_adm}"}
        h_ag = {"Authorization": f"Bearer {t_ag}"}

        # 1. RBAC: agent blocked on overview; admin read-only; owner full
        assert (await client.get("/billing/overview", headers=h_ag)).status_code == 403
        assert (await client.get("/billing/overview", headers=h_adm)).status_code == 200
        assert (
            await client.post(
                "/billing/checkout/promptpay", json={"plan": "starter"}, headers=h_adm
            )
        ).status_code == 403

        # 2. Card checkout activates Starter immediately and creates paid invoice
        r_card = await client.post(
            "/billing/checkout/card",
            json={"plan": "starter", "card_token": "tokn_test_visa"},
            headers=h_own_a,
        )
        assert r_card.status_code == 201
        card_body = r_card.json()
        assert card_body["subscription_status"] == "active"
        assert card_body["invoice"]["status"] == "paid"
        assert card_body["invoice"]["amount_thb"] == 990

        # Tenant B cannot see Tenant A's invoices (RLS)
        r_inv_b = await client.get("/billing/invoices", headers=h_own_b)
        assert r_inv_b.json()["items"] == []

        # 3. Upgrade Starter -> Pro charges card immediately; Downgrade Pro -> Starter schedules
        r_up = await client.post("/billing/plan", json={"plan": "pro"}, headers=h_own_a)
        assert r_up.status_code == 200
        assert r_up.json()["plan"] == "pro"
        assert r_up.json()["effective"] == "immediate"

        r_down = await client.post("/billing/plan", json={"plan": "starter"}, headers=h_own_a)
        assert r_down.status_code == 200
        assert r_down.json()["effective"] == "next_period"
        assert r_down.json()["pending_plan"] == "starter"

        # 4. Cancel at period end & reactivate
        r_cancel = await client.post(
            "/billing/cancel", json={"cancel_at_period_end": True}, headers=h_own_a
        )
        assert r_cancel.status_code == 200
        assert r_cancel.json()["cancel_at_period_end"] is True
        r_resume = await client.post(
            "/billing/cancel", json={"cancel_at_period_end": False}, headers=h_own_a
        )
        assert r_resume.json()["cancel_at_period_end"] is False

        # 5. PromptPay checkout for Tenant B -> pending QR -> Omise webhook activates idempotently
        r_pp = await client.post(
            "/billing/checkout/promptpay", json={"plan": "business"}, headers=h_own_b
        )
        assert r_pp.status_code == 201
        pp_inv = r_pp.json()["invoice"]
        assert pp_inv["status"] == "pending"
        assert pp_inv["qr_image_url"].startswith("https://api.omise.co/")

        wh_payload = {
            "id": "evnt_test_pp_001",
            "key": "charge.complete",
            "data": {
                "id": pp_inv["omise_charge_id"],
                "paid": True,
                "status": "successful",
                "amount": 599000,
                "metadata": {
                    "tenant_id": own_b["tenant_id"],
                    "plan": "business",
                    "payment_method": "promptpay",
                },
            },
        }
        raw_wh = json.dumps(wh_payload).encode("utf-8")

        # Invalid signature -> 401
        r_bad_sig = await client.post(
            "/webhooks/omise", content=raw_wh, headers={"X-Omise-Signature": "deadbeef"}
        )
        assert r_bad_sig.status_code == 401

        # Valid signature -> activates Tenant B
        sig = _sign_omise(raw_wh, webhook_secret)
        r_wh1 = await client.post(
            "/webhooks/omise", content=raw_wh, headers={"X-Omise-Signature": sig}
        )
        assert r_wh1.status_code == 200
        assert r_wh1.json()["status"] == "activated"

        # Duplicate webhook -> idempotent duplicate
        r_wh2 = await client.post(
            "/webhooks/omise", content=raw_wh, headers={"X-Omise-Signature": sig}
        )
        assert r_wh2.status_code == 200
        assert r_wh2.json()["status"] == "duplicate"

        ov_b = (await client.get("/billing/overview", headers=h_own_b)).json()
        assert ov_b["plan"] == "business"
        assert ov_b["subscription_status"] == "active"
        assert ov_b["invoices"][0]["status"] == "paid"

        # 6. Failed charge webhook transitions active Tenant B to past_due with 3-day grace
        fail_payload = {
            "id": "evnt_test_fail_002",
            "key": "charge.failed",
            "data": {
                "id": "chrg_fail_webhook_002",
                "paid": False,
                "status": "failed",
                "amount": 599000,
                "metadata": {"tenant_id": own_b["tenant_id"], "plan": "business"},
            },
        }
        raw_fail = json.dumps(fail_payload).encode("utf-8")
        r_fail = await client.post(
            "/webhooks/omise",
            content=raw_fail,
            headers={"X-Omise-Signature": _sign_omise(raw_fail, webhook_secret)},
        )
        assert r_fail.status_code == 200
        assert r_fail.json()["status"] == "past_due"

        ov_b_after = (await client.get("/billing/overview", headers=h_own_b)).json()
        assert ov_b_after["subscription_status"] == "past_due"
        assert ov_b_after["grace_period_ends_at"] is not None
