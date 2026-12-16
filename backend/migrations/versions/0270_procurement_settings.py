"""D-234: purchase order numbers as a tenant setting (`procurement_settings`).

One row per tenant, created on first use; no row means the defaults (`PO-142`). Prefix (2-6
capital letters, the rule of every display prefix), the year (YYYY, the year raised in the
tenant's time zone), padding (0-8 digits: the longest number fits `display_id`'s 20) and
"restart each year", allowed only with the year (checked here too, so a number never repeats).
Existing numbers are never changed: the format applies when an order is created.

"Restart each year" draws from one counter per year (`PO_2027`), so the counters' key rule
(`display_id_sequences`, 0011) takes digits after its first letter.

Revision ID: 0270
Revises: 0261 (main's head today; re-pointed at its queue turn)
Created: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from migrations.helpers import enable_tenant_rls, grant_app

revision: str = "0270"
down_revision: str | None = "0261"  # re-pointed to main's head at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "procurement_settings"
COUNTERS = "display_id_sequences"
KEY_CHECK = "ck_display_id_sequences_prefix_format"


def upgrade() -> None:
    """The settings table: RLS forced, the app may read, add and change its tenant's row."""
    op.create_table(
        TABLE,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("po_prefix", sa.String(length=6), server_default="PO", nullable=False),
        sa.Column("po_with_year", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("po_padding", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "po_restart_yearly", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "po_prefix ~ '^[A-Z]{2,6}$'", name=op.f("ck_procurement_settings_po_prefix_format")
        ),
        sa.CheckConstraint(
            "po_padding BETWEEN 0 AND 8", name=op.f("ck_procurement_settings_po_padding_range")
        ),
        sa.CheckConstraint(
            "po_with_year OR NOT po_restart_yearly",
            name=op.f("ck_procurement_settings_po_restart_needs_year"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_procurement_settings_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("tenant_id", name=op.f("pk_procurement_settings")),
    )
    enable_tenant_rls(TABLE)
    grant_app(TABLE, ("SELECT", "INSERT", "UPDATE"))
    # A yearly counter's key has the year in it (`PO_2027`).
    op.drop_constraint(op.f(KEY_CHECK), COUNTERS, "check")
    op.create_check_constraint(op.f(KEY_CHECK), COUNTERS, "prefix ~ '^[A-Z][A-Z0-9_]{1,39}$'")


def downgrade() -> None:
    """Refuse while any tenant has saved a format (an admin's choice, rule 5h); else drop."""
    conn = op.get_bind()
    for tenant in conn.execute(sa.text("SELECT audit_tenant_ids()")).scalars().all():
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        held = conn.execute(
            sa.text("SELECT count(*) FROM procurement_settings WHERE tenant_id = :t"),
            {"t": str(tenant)},
        ).scalar_one()
        yearly = conn.execute(
            sa.text(
                "SELECT count(*) FROM display_id_sequences WHERE tenant_id = :t AND prefix ~ '[0-9]'"
            ),
            {"t": str(tenant)},
        ).scalar_one()
        if held or yearly:
            msg = f"0270 downgrade refused: tenant {tenant} has saved its purchase order numbering"
            raise RuntimeError(msg)
    op.drop_constraint(op.f(KEY_CHECK), COUNTERS, "check")
    op.create_check_constraint(op.f(KEY_CHECK), COUNTERS, "prefix ~ '^[A-Z][A-Z_]{1,39}$'")
    op.drop_table(TABLE)
