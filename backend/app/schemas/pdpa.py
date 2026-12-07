"""Pydantic v2 schemas for PDPA retention settings, customer export, and erasure."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class PdpaSettingsResponse(BaseModel):
    """Per-tenant PDPA message retention period."""

    pdpa_retention_days: int


class UpdatePdpaSettingsRequest(BaseModel):
    """Validated update payload for tenant PDPA retention days (7 to 3650 days)."""

    pdpa_retention_days: int = Field(ge=7, le=3650)


class ExportedMessage(BaseModel):
    """Single customer/bot/agent message exported under PDPA data-subject access right."""

    id: UUID
    role: str
    content: str
    created_at: datetime


class ExportedConversation(BaseModel):
    """Conversation thread included in a customer's PDPA export bundle."""

    id: UUID
    channel_id: UUID
    external_user_id: str
    customer_name: str | None
    mode: str
    last_message_at: datetime
    messages: list[ExportedMessage]


class CustomerDataExportResponse(BaseModel):
    """Complete PDPA data export bundle for one external customer within a tenant."""

    tenant_id: UUID
    external_user_id: str
    exported_at: datetime
    conversations: list[ExportedConversation]
    unanswered_questions: list[str]


class CustomerDataDeleteResponse(BaseModel):
    """Counts confirming permanent erasure of a customer's records under PDPA."""

    external_user_id: str
    deleted_conversations: int
    deleted_messages: int
    deleted_unanswered_questions: int
