"""Billing invoices ORM model scoped to tenants with PostgreSQL FORCE RLS."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, created_at_col, uuid_pk


class Invoice(Base):
    """Per-tenant Omise payment invoice (card recurring or PromptPay QR)."""

    __tablename__ = "invoices"
    __table_args__ = (
        CheckConstraint(
            "payment_method IN ('card', 'promptpay')",
            name="payment_method_valid",
        ),
        CheckConstraint(
            "status IN ('pending', 'paid', 'failed', 'expired')",
            name="status_valid",
        ),
    )

    id: Mapped[UUID] = uuid_pk()
    tenant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    plan: Mapped[str] = mapped_column(String(64), nullable=False)
    amount_thb: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="THB")
    payment_method: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    omise_charge_id: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True)
    qr_image_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = created_at_col()
