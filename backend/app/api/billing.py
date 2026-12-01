"""Billing API endpoints (overview, card/PromptPay checkout, plan change, cancel, webhook)."""

import json
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.security import AuthContext, UserRole, require_roles
from app.schemas.billing import (
    BillingOverviewResponse,
    CancelSubscriptionRequest,
    CancelSubscriptionResponse,
    CardCheckoutRequest,
    CheckoutResponse,
    InvoiceListResponse,
    PlanChangeRequest,
    PlanChangeResponse,
    PromptPayCheckoutRequest,
)
from app.services.billing import get_billing_overview, list_invoices
from app.services.billing_actions import change_plan, set_cancel_at_period_end
from app.services.billing_checkout import checkout_card, checkout_promptpay
from app.services.billing_webhooks import process_omise_webhook
from app.services.omise import OmiseClient, verify_omise_signature

READ_ROLES: tuple[UserRole, ...] = ("owner", "admin")
OWNER_ROLES: tuple[UserRole, ...] = ("owner",)


def create_billing_router(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    omise_client: OmiseClient,
    settings: Settings,
) -> APIRouter:
    """Build tenant-isolated billing router and HMAC-verified Omise webhook endpoint."""
    router = APIRouter(tags=["billing"])
    read_auth = require_roles(
        session_factory=session_factory, settings=settings, allowed_roles=READ_ROLES
    )
    owner_auth = require_roles(
        session_factory=session_factory, settings=settings, allowed_roles=OWNER_ROLES
    )
    ReadDep = Annotated[AuthContext, Depends(read_auth)]
    OwnerDep = Annotated[AuthContext, Depends(owner_auth)]

    @router.get("/billing/overview", response_model=BillingOverviewResponse)
    async def billing_overview(auth: ReadDep) -> BillingOverviewResponse:
        return await get_billing_overview(session_factory, settings, tenant_id=auth.tenant_id)

    @router.get("/billing/invoices", response_model=InvoiceListResponse)
    async def billing_invoices(auth: ReadDep) -> InvoiceListResponse:
        items = await list_invoices(session_factory, tenant_id=auth.tenant_id)
        return InvoiceListResponse(items=items)

    @router.post(
        "/billing/checkout/card",
        response_model=CheckoutResponse,
        status_code=status.HTTP_201_CREATED,
    )
    async def billing_checkout_card(
        body: CardCheckoutRequest,
        auth: OwnerDep,
    ) -> CheckoutResponse:
        try:
            return await checkout_card(
                session_factory,
                omise_client,
                tenant_id=auth.tenant_id,
                owner_email=auth.email,
                plan_name=body.plan,
                card_token=body.card_token,
            )
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
            ) from exc

    @router.post(
        "/billing/checkout/promptpay",
        response_model=CheckoutResponse,
        status_code=status.HTTP_201_CREATED,
    )
    async def billing_checkout_promptpay(
        body: PromptPayCheckoutRequest,
        auth: OwnerDep,
    ) -> CheckoutResponse:
        try:
            return await checkout_promptpay(
                session_factory,
                omise_client,
                tenant_id=auth.tenant_id,
                plan_name=body.plan,
            )
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
            ) from exc

    @router.post("/billing/plan", response_model=PlanChangeResponse)
    async def billing_change_plan(
        body: PlanChangeRequest,
        auth: OwnerDep,
    ) -> PlanChangeResponse:
        try:
            return await change_plan(
                session_factory,
                omise_client,
                tenant_id=auth.tenant_id,
                target_plan=body.plan,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
            ) from exc

    @router.post("/billing/cancel", response_model=CancelSubscriptionResponse)
    async def billing_cancel(
        body: CancelSubscriptionRequest,
        auth: OwnerDep,
    ) -> CancelSubscriptionResponse:
        try:
            return await set_cancel_at_period_end(
                session_factory,
                tenant_id=auth.tenant_id,
                cancel_at_period_end=body.cancel_at_period_end,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
            ) from exc

    @router.post("/webhooks/omise")
    async def omise_webhook(
        request: Request,
        x_omise_signature: str | None = Header(default=None, alias="X-Omise-Signature"),
        omise_signature: str | None = Header(default=None, alias="Omise-Signature"),
    ) -> dict[str, object]:
        raw_body = await request.body()
        sig = x_omise_signature or omise_signature or ""
        if not verify_omise_signature(raw_body, sig, settings.omise_webhook_secret):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid Omise webhook signature",
            )
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON payload"
            ) from exc
        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Payload must be a JSON object"
            )

        try:
            res = await process_omise_webhook(session_factory, payload)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        return {
            "status": res.status,
            "event_id": res.event_id,
            "tenant_id": str(res.tenant_id) if res.tenant_id else None,
        }

    return router
