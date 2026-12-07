"""Owner-only PDPA compliance router (retention settings, customer export, erasure)."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.security import AuthContext, UserRole, require_roles
from app.schemas.pdpa import (
    CustomerDataDeleteResponse,
    CustomerDataExportResponse,
    PdpaSettingsResponse,
    UpdatePdpaSettingsRequest,
)
from app.services.pdpa import (
    delete_customer_data,
    export_customer_data,
    get_pdpa_settings,
    update_pdpa_settings,
)

OWNER_ROLES: tuple[UserRole, ...] = ("owner",)


def create_pdpa_router(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> APIRouter:
    """Build tenant-isolated owner-only PDPA endpoints."""
    router = APIRouter(prefix="/pdpa", tags=["pdpa"])
    owner_auth = require_roles(
        session_factory=session_factory,
        settings=settings,
        allowed_roles=OWNER_ROLES,
    )
    OwnerDep = Annotated[AuthContext, Depends(owner_auth)]

    @router.get("/settings", response_model=PdpaSettingsResponse)
    async def read_pdpa_settings(auth: OwnerDep) -> PdpaSettingsResponse:
        return await get_pdpa_settings(session_factory, tenant_id=auth.tenant_id)

    @router.put("/settings", response_model=PdpaSettingsResponse)
    async def save_pdpa_settings(
        body: UpdatePdpaSettingsRequest,
        auth: OwnerDep,
    ) -> PdpaSettingsResponse:
        return await update_pdpa_settings(
            session_factory,
            tenant_id=auth.tenant_id,
            retention_days=body.pdpa_retention_days,
        )

    @router.get(
        "/customers/{external_user_id}/export",
        response_model=CustomerDataExportResponse,
    )
    async def export_customer(
        external_user_id: str,
        auth: OwnerDep,
    ) -> CustomerDataExportResponse:
        try:
            return await export_customer_data(
                session_factory,
                tenant_id=auth.tenant_id,
                external_user_id=external_user_id,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
            ) from exc

    @router.delete(
        "/customers/{external_user_id}",
        response_model=CustomerDataDeleteResponse,
    )
    async def erase_customer(
        external_user_id: str,
        auth: OwnerDep,
    ) -> CustomerDataDeleteResponse:
        try:
            return await delete_customer_data(
                session_factory,
                tenant_id=auth.tenant_id,
                external_user_id=external_user_id,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
            ) from exc

    return router
