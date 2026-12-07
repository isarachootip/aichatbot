"""Pydantic v2 schemas for the Super-Admin platform overview (tenants, cost vs revenue)."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class SuperAdminTenantRow(BaseModel):
    """Per-tenant monthly usage, estimated LLM cost, and paid revenue row."""

    tenant_id: UUID
    name: str
    plan: str
    status: str
    created_at: datetime
    message_count: int
    input_tokens: int
    output_tokens: int
    estimated_llm_cost_usd: float
    estimated_llm_cost_thb: float
    paid_revenue_thb: int
    gross_margin_thb: float


class SuperAdminOverviewResponse(BaseModel):
    """Platform-wide Super-Admin KPI summary and per-tenant cost-vs-revenue table."""

    month: str
    usd_to_thb_rate: float
    total_tenants: int
    active_paying_tenants: int
    trial_tenants: int
    total_messages: int
    total_llm_cost_usd: float
    total_llm_cost_thb: float
    total_revenue_thb: int
    gross_margin_thb: float
    gross_margin_percent: float
    tenants: list[SuperAdminTenantRow]
