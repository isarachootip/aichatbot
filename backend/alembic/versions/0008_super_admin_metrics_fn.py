"""Add SECURITY DEFINER super-admin tenant metrics function preserving FORCE RLS.

Revision ID: 0008_super_admin_metrics
Revises: 0007_billing_invoices_omise
Create Date: 2026-12-06
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008_super_admin_metrics"
down_revision: str | None = "0007_billing_invoices_omise"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION list_super_admin_tenant_metrics(p_month text)
        RETURNS TABLE(
            tenant_id uuid,
            name text,
            plan text,
            status text,
            created_at timestamptz,
            message_count integer,
            input_tokens integer,
            output_tokens integer,
            paid_revenue_thb bigint
        )
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = public
        AS $$
            SELECT
                t.id AS tenant_id,
                t.name::text,
                t.plan::text,
                t.status::text,
                t.created_at,
                COALESCE(u.message_count, 0) AS message_count,
                COALESCE(u.input_tokens, 0) AS input_tokens,
                COALESCE(u.output_tokens, 0) AS output_tokens,
                COALESCE(rev.paid_thb, 0)::bigint AS paid_revenue_thb
            FROM tenants t
            LEFT JOIN usage_monthly u
                ON u.tenant_id = t.id AND u.month = p_month
            LEFT JOIN (
                SELECT
                    i.tenant_id,
                    SUM(i.amount_thb) AS paid_thb
                FROM invoices i
                WHERE i.status = 'paid'
                  AND to_char(i.paid_at AT TIME ZONE 'UTC', 'YYYY-MM') = p_month
                GROUP BY i.tenant_id
            ) rev ON rev.tenant_id = t.id
            ORDER BY t.created_at DESC;
        $$
        """
    )

    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
                GRANT EXECUTE ON FUNCTION list_super_admin_tenant_metrics(text) TO app_user;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS list_super_admin_tenant_metrics(text)")
