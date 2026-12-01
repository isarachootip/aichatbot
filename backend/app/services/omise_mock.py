"""Deterministic in-memory Omise simulator for automated tests and local dev."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.services.omise import OmiseCharge, OmiseCustomer


class MockOmiseClient:
    """In-memory Omise client recording customers and charges without network calls."""

    def __init__(self, *, fail_card_charges: bool = False) -> None:
        self.fail_card_charges = fail_card_charges
        self.created_customers: list[OmiseCustomer] = []
        self.created_charges: list[OmiseCharge] = []

    async def create_customer(
        self, *, email: str, description: str, card_token: str
    ) -> OmiseCustomer:
        del email, description, card_token
        cust = OmiseCustomer(id=f"cust_test_{uuid4().hex[:10]}", default_card_id="card_test_1")
        self.created_customers.append(cust)
        return cust

    async def attach_card(self, *, customer_id: str, card_token: str) -> OmiseCustomer:
        del card_token
        return OmiseCustomer(id=customer_id, default_card_id=f"card_test_{uuid4().hex[:6]}")

    async def create_card_charge(
        self,
        *,
        customer_id: str,
        amount_satang: int,
        currency: str,
        metadata: dict[str, str],
    ) -> OmiseCharge:
        del customer_id, amount_satang, currency, metadata
        if self.fail_card_charges:
            charge = OmiseCharge(
                id=f"chrg_fail_{uuid4().hex[:10]}",
                status="failed",
                paid=False,
                failure_code="insufficient_fund",
                failure_message="Insufficient funds",
            )
        else:
            charge = OmiseCharge(id=f"chrg_card_{uuid4().hex[:10]}", status="successful", paid=True)
        self.created_charges.append(charge)
        return charge

    async def create_promptpay_charge(
        self,
        *,
        amount_satang: int,
        currency: str,
        metadata: dict[str, str],
    ) -> OmiseCharge:
        del amount_satang, currency, metadata
        cid = f"chrg_pp_{uuid4().hex[:10]}"
        charge = OmiseCharge(
            id=cid,
            status="pending",
            paid=False,
            qr_image_url=f"https://api.omise.co/charges/{cid}/promptpay.svg",
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
        self.created_charges.append(charge)
        return charge
