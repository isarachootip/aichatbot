"""Pydantic v2 schemas for multi-channel management (LINE, Facebook, Instagram, Web)."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

ChannelType = Literal["line", "facebook", "instagram", "web"]


class CreateChannelRequest(BaseModel):
    """Unified payload to connect LINE OA, Facebook Messenger, Instagram DM, or Web Widget."""

    type: ChannelType = "line"
    name: str = Field(min_length=1, max_length=255)
    # LINE / Meta access token (optional for web widget)
    channel_access_token: str | None = Field(default=None, max_length=2000)
    page_access_token: str | None = Field(default=None, max_length=2000)
    # LINE channel secret or Meta App Secret (auto-generated for web widget if omitted)
    webhook_secret: str | None = Field(default=None, max_length=255)
    # Meta webhook hub.verify_token (optional; defaults to webhook_secret if omitted)
    verify_token: str | None = Field(default=None, max_length=255)
    # Web widget customization & origin allowlist
    allowed_origins: list[str] = Field(default_factory=list, max_length=20)
    accent_color: str = Field(default="#0f766e", max_length=32)


class ChannelResponse(BaseModel):
    """Sanitized channel record returned to the dashboard (secrets never exposed)."""

    id: UUID
    type: ChannelType
    name: str
    active: bool
    webhook_url: str
    embed_snippet: str | None = None
    created_at: datetime


class ChannelListResponse(BaseModel):
    """Collection wrapper for tenant messaging channels."""

    items: list[ChannelResponse]


class ChannelTestResponse(BaseModel):
    """Result of probing a channel's live API credentials or widget configuration."""

    ok: bool
    bot_name: str | None = None
    basic_id: str | None = None
    error: str | None = None
