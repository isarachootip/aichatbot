"""Add Omise subscription fields, RLS-enforced invoices table, and billing webhook helpers.

Revision ID: 0007_billing_invoices_omise
Revises: 0006_auth_email_lookup
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID as PG_UUID

revision: str = "0007_billing_invoices_omise"
down_revision: str | None = "0006_auth_email_lookup"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CURRENT_TENANT_EXPR = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.add_column("subscriptions", sa.Column("payment_method", sa.String(length=32), nullable=True))
    op.add_column("subscriptions", sa.Column("omise_card_id", sa.String(length=128), nullable=True))
    op.add_column(
        "subscriptions",
        sa.Column("cancel_at_period_end", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "subscriptions",
        sa.Column("grace_period_ends_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("subscriptions", sa.Column("pending_plan", sa.String(length=64), nullable=True))

    op.create_table(
        "invoices",
        sa.Column("id", PG_UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            PG_UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("plan", sa.String(length=64), nullable=False),
        sa.Column("amount_thb", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="THB"),
        sa.Column("payment_method", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("omise_charge_id", sa.String(length=128), nullable=True, unique=True),
        sa.Column("qr_image_url", sa.Text(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "payment_method IN ('card', 'promptpay')",
            name="ck_invoices_payment_method_valid",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'paid', 'failed', 'expired')",
            name="ck_invoices_status_valid",
        ),
    )
    op.create_index("ix_invoices_tenant_id", "invoices", ["tenant_id"])

    op.execute("ALTER TABLE invoices ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE invoices FORCE ROW LEVEL SECURITY")
    op.execute(
        f"""
        CREATE POLICY tenant_isolation ON invoices
            USING (tenant_id = {CURRENT_TENANT_EXPR})
            WITH CHECK (tenant_id = {CURRENT_TENANT_EXPR})
        """
    )

    op.create_table(
        "billing_webhook_events",
        sa.Column("event_id", sa.String(length=255), primary_key=True),
        sa.Column("event_key", sa.String(length=128), nullable=False),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION record_billing_webhook_event(
            p_event_id text,
            p_event_key text
        )
        RETURNS boolean
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public
        AS $$
        DECLARE
            inserted_id text;
        BEGIN
            INSERT INTO billing_webhook_events (event_id, event_key)
            VALUES (p_event_id, p_event_key)
            ON CONFLICT (event_id) DO NOTHING
            RETURNING event_id INTO inserted_id;
            RETURN inserted_id IS NOT NULL;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION resolve_omise_tenant(
            p_customer_id text,
            p_charge_id text
        )
        RETURNS uuid
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = public
        AS $$
            SELECT COALESCE(
                (SELECT tenant_id FROM invoices
                 WHERE p_charge_id IS NOT NULL AND omise_charge_id = p_charge_id LIMIT 1),
                (SELECT tenant_id FROM subscriptions
                 WHERE p_customer_id IS NOT NULL AND omise_customer_id = p_customer_id LIMIT 1)
            );
        $$
        """
    )

    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON invoices TO app_user;
                GRANT EXECUTE ON FUNCTION record_billing_webhook_event(text, text) TO app_user;
                GRANT EXECUTE ON FUNCTION resolve_omise_tenant(text, text) TO app_user;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS resolve_omise_tenant(text, text)")
    op.execute("DROP FUNCTION IF EXISTS record_billing_webhook_event(text, text)")
    op.drop_table("billing_webhook_events")
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON invoices")
    op.drop_index("ix_invoices_tenant_id", table_name="invoices")
    op.drop_table("invoices")
    op.drop_column("subscriptions", "pending_plan")
    op.drop_column("subscriptions", "grace_period_ends_at")
    op.drop_column("subscriptions", "cancel_at_period_end")
    op.drop_column("subscriptions", "omise_card_id")
    op.drop_column("subscriptions", "payment_method")
