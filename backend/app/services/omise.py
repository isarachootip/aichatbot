"""Omise REST API client protocol, live httpx adapter, and HMAC webhook verifier."""

import hashlib
import hmac
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, runtime_checkable

import httpx

OMISE_API_BASE = "https://api.omise.co"


@dataclass(frozen=True)
class OmiseCustomer:
    """Omise customer record holding a saved recurring card."""

    id: str
    default_card_id: str | None


@dataclass(frozen=True)
class OmiseCharge:
    """Normalized result of an Omise card or PromptPay charge."""

    id: str
    status: str
    paid: bool
    failure_code: str | None = None
    failure_message: str | None = None
    authorize_uri: str | None = None
    qr_image_url: str | None = None
    expires_at: datetime | None = None


def verify_omise_signature(raw_body: bytes, signature: str, secret: str) -> bool:
    """Verify Omise webhook HMAC-SHA256 hex signature in constant time."""
    if not signature or not secret:
        return False
    cleaned = signature.strip()
    if cleaned.startswith("sha256="):
        cleaned = cleaned[7:]
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, cleaned.lower())


@runtime_checkable
class OmiseClient(Protocol):
    """Async interface for Omise customer, card charge, and PromptPay QR operations."""

    async def create_customer(
        self, *, email: str, description: str, card_token: str
    ) -> OmiseCustomer: ...

    async def attach_card(self, *, customer_id: str, card_token: str) -> OmiseCustomer: ...

    async def create_card_charge(
        self,
        *,
        customer_id: str,
        amount_satang: int,
        currency: str,
        metadata: dict[str, str],
    ) -> OmiseCharge: ...

    async def create_promptpay_charge(
        self,
        *,
        amount_satang: int,
        currency: str,
        metadata: dict[str, str],
    ) -> OmiseCharge: ...


def _parse_iso_dt(raw: object) -> datetime | None:
    if not isinstance(raw, str) or not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def _parse_charge(data: dict[str, object]) -> OmiseCharge:
    source = data.get("source")
    qr_url: str | None = None
    if isinstance(source, dict):
        scannable = source.get("scannable_code")
        if isinstance(scannable, dict):
            img = scannable.get("image")
            if isinstance(img, dict) and isinstance(img.get("download_uri"), str):
                qr_url = str(img["download_uri"])

    return OmiseCharge(
        id=str(data.get("id", "")),
        status=str(data.get("status", "failed")),
        paid=bool(data.get("paid", False)),
        failure_code=str(data["failure_code"]) if data.get("failure_code") else None,
        failure_message=str(data["failure_message"]) if data.get("failure_message") else None,
        authorize_uri=str(data["authorize_uri"]) if data.get("authorize_uri") else None,
        qr_image_url=qr_url,
        expires_at=_parse_iso_dt(data.get("expires_at")),
    )


class HttpxOmiseClient:
    """Live Omise REST API client using HTTP Basic Auth (secret key)."""

    def __init__(self, *, secret_key: str, api_base: str = OMISE_API_BASE) -> None:
        if not secret_key:
            raise ValueError("OMISE_SECRET_KEY is required for HttpxOmiseClient")
        self._auth = httpx.BasicAuth(secret_key, "")
        self._api_base = api_base.rstrip("/")

    async def _request(
        self, method: str, path: str, payload: dict[str, object]
    ) -> dict[str, object]:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.request(
                method, f"{self._api_base}{path}", auth=self._auth, json=payload
            )
        if resp.status_code >= 400:
            raise RuntimeError(f"Omise API error {resp.status_code}: {resp.text[:250]}")
        data = resp.json()
        if not isinstance(data, dict):
            raise RuntimeError("Unexpected non-object response from Omise API")
        return data

    async def create_customer(
        self, *, email: str, description: str, card_token: str
    ) -> OmiseCustomer:
        data = await self._request(
            "POST", "/customers", {"email": email, "description": description, "card": card_token}
        )
        return OmiseCustomer(
            id=str(data["id"]),
            default_card_id=str(data["default_card"]) if data.get("default_card") else None,
        )

    async def attach_card(self, *, customer_id: str, card_token: str) -> OmiseCustomer:
        data = await self._request("PATCH", f"/customers/{customer_id}", {"card": card_token})
        return OmiseCustomer(
            id=str(data["id"]),
            default_card_id=str(data["default_card"]) if data.get("default_card") else None,
        )

    async def create_card_charge(
        self,
        *,
        customer_id: str,
        amount_satang: int,
        currency: str,
        metadata: dict[str, str],
    ) -> OmiseCharge:
        data = await self._request(
            "POST",
            "/charges",
            {
                "amount": amount_satang,
                "currency": currency,
                "customer": customer_id,
                "metadata": metadata,
            },
        )
        return _parse_charge(data)

    async def create_promptpay_charge(
        self,
        *,
        amount_satang: int,
        currency: str,
        metadata: dict[str, str],
    ) -> OmiseCharge:
        source = await self._request(
            "POST",
            "/sources",
            {"type": "promptpay", "amount": amount_satang, "currency": currency},
        )
        data = await self._request(
            "POST",
            "/charges",
            {
                "amount": amount_satang,
                "currency": currency,
                "source": str(source["id"]),
                "metadata": metadata,
            },
        )
        return _parse_charge(data)
