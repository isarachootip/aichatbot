"""Super-Admin router exposing platform-wide tenant usage and cost-vs-revenue metrics."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.security import AuthContext, UserRole, require_roles
from app.schemas.admin import SuperAdminOverviewResponse
from app.services.admin import get_super_admin_overview

ALL_ROLES: tuple[UserRole, ...] = ("owner", "admin", "agent")


def create_admin_router(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> APIRouter:
    """Build router restricted strictly to users with is_super_admin=True."""
    router = APIRouter(prefix="/admin", tags=["admin"])
    base_auth = require_roles(
        session_factory=session_factory,
        settings=settings,
        allowed_roles=ALL_ROLES,
    )
    AuthDep = Annotated[AuthContext, Depends(base_auth)]

    @router.get("/overview", response_model=SuperAdminOverviewResponse)
    async def super_admin_overview(
        auth: AuthDep,
        month: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$")] = None,
    ) -> SuperAdminOverviewResponse:
        if not auth.is_super_admin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Super-admin privileges required",
            )
        return await get_super_admin_overview(
            session_factory,
            settings,
            month=month,
        )

    return router
