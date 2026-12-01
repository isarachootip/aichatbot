"""Pydantic v2 schemas for plans, Omise card/PromptPay checkout, and invoices."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

PaidPlanName = Literal["starter", "pro", "business"]
PaymentMethod = Literal["card", "promptpay"]
InvoiceStatus = Literal["pending", "paid", "failed", "expired"]


class PlanTierResponse(BaseModel):
    """Public subscription tier pricing and quota metadata."""

    name: str
    monthly_messages: int
    max_channels: int
    max_documents: int
    price_thb: int


class InvoiceResponse(BaseModel):
    """Single tenant payment invoice record."""

    id: UUID
    plan: str
    amount_thb: int
    currency: str
    payment_method: PaymentMethod
    status: InvoiceStatus
    omise_charge_id: str | None
    qr_image_url: str | None
    expires_at: datetime | None
    paid_at: datetime | None
    created_at: datetime


class InvoiceListResponse(BaseModel):
    """List wrapper for tenant invoices."""

    items: list[InvoiceResponse]


class BillingOverviewResponse(BaseModel):
    """Complete billing state rendered on the /billing dashboard page."""

    plan: str
    tenant_status: str
    subscription_status: str
    payment_method: str | None
    has_saved_card: bool
    cancel_at_period_end: bool
    pending_plan: str | None
    trial_ends_at: datetime | None
    current_period_end: datetime | None
    grace_period_ends_at: datetime | None
    used_messages: int
    limit_messages: int
    usage_percent: float
    omise_public_key: str
    plans: list[PlanTierResponse]
    invoices: list[InvoiceResponse]


class CardCheckoutRequest(BaseModel):
    """Checkout request attaching an Omise card token and charging monthly plan."""

    plan: PaidPlanName
    card_token: str = Field(min_length=4, max_length=255)


class PromptPayCheckoutRequest(BaseModel):
    """Checkout request generating a PromptPay QR charge for a monthly plan."""

    plan: PaidPlanName


class CheckoutResponse(BaseModel):
    """Checkout response containing the resulting invoice and optional QR/3DS URL."""

    invoice: InvoiceResponse
    subscription_status: str
    tenant_status: str
    authorize_uri: str | None = None


class PlanChangeRequest(BaseModel):
    """Upgrade or downgrade request for an active subscriber."""

    plan: PaidPlanName


class PlanChangeResponse(BaseModel):
    """Outcome of changing plan (immediate upgrade or scheduled downgrade)."""

    plan: str
    pending_plan: str | None
    effective: Literal["immediate", "next_period"]
    invoice: InvoiceResponse | None = None


class CancelSubscriptionRequest(BaseModel):
    """Toggle cancel-at-period-end flag for an active subscription."""

    cancel_at_period_end: bool = True


class CancelSubscriptionResponse(BaseModel):
    """Updated cancellation state for the subscription."""

    subscription_status: str
    cancel_at_period_end: bool
    current_period_end: datetime | None
