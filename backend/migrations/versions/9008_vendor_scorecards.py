"""Vendor scorecards (WP-065 B8, D-229; REQ-PUR-022), placeholder revision 9008.

`vendor_scorecards`: one snapshot per vendor and period (`last_90_days`, `this_year`,
`last_year`), computed nightly and on demand from procurement's own records (receipts against
needed-by dates, invoices in the base currency, contracts' covered items) and work_items'
incident counts (through its port, never its tables). Measures are null when there is no data
(never zero); `trend` holds the period's monthly points. `spend_excluded` counts the invoices left
out of spend because their order is not in the base currency (D-253: never a silent zero).

Tenant-scoped with RLS forced, through migrations/helpers.py only; every index starts with
tenant_id. The app overwrites a row on each recompute and never deletes one (SELECT, INSERT,
UPDATE). Expand only, no data step: the first nightly run fills it.

**Downgrade:** drops the table even with rows. A snapshot is derived data, worked out again from
the records behind it by the next run, so no user data is lost (rule 5h protects records people
made; this table holds none).

Placeholder revision: the coordinator books the real number at this migration's queue turn.

Revision ID: 9008
Revises: 0295 (main's head when written)
Created: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

revision: str = "9008"
down_revision: str | None = "0295"  # main's head when written; re-pointed at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "vendor_scorecards"
PERIODS = ("last_90_days", "this_year", "last_year")


def _in(column: str, codes: Sequence[str]) -> str:
    return f"{column} IN (" + ", ".join(f"'{c}'" for c in codes) + ")"


def upgrade() -> None:
    """The snapshot table, its index and RLS."""
    op.create_table(
        TABLE,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("vendor_id", sa.Uuid(), nullable=False),
        sa.Column("period", sa.String(length=16), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("on_time_pct", sa.Numeric(4, 1), nullable=True),
        sa.Column("lines_received", sa.Integer(), server_default="0", nullable=False),
        sa.Column("on_time_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("orders_received", sa.Integer(), server_default="0", nullable=False),
        sa.Column("sla_pct", sa.Numeric(4, 1), nullable=True),
        sa.Column("incidents_total", sa.Integer(), nullable=True),
        sa.Column("incidents_resolved", sa.Integer(), nullable=True),
        sa.Column("incidents_with_sla", sa.Integer(), nullable=True),
        sa.Column("incidents_within_sla", sa.Integer(), nullable=True),
        sa.Column("spend", sa.Numeric(14, 2), server_default="0", nullable=False),
        sa.Column("spend_excluded", sa.Integer(), server_default="0", nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column(
            "trend",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.CheckConstraint(_in("period", PERIODS), name=op.f(f"ck_{TABLE}_period_code")),
        sa.CheckConstraint(
            "on_time_pct IS NULL OR on_time_pct BETWEEN 0 AND 100",
            name=op.f(f"ck_{TABLE}_on_time_pct_range"),
        ),
        sa.CheckConstraint(
            "sla_pct IS NULL OR sla_pct BETWEEN 0 AND 100", name=op.f(f"ck_{TABLE}_sla_pct_range")
        ),
        sa.CheckConstraint(
            "on_time_count >= 0 AND on_time_count <= lines_received AND orders_received >= 0",
            name=op.f(f"ck_{TABLE}_deliveries"),
        ),
        sa.CheckConstraint(
            "incidents_total IS NULL OR (incidents_resolved <= incidents_total"
            " AND incidents_within_sla <= incidents_with_sla"
            " AND incidents_with_sla <= incidents_total)",
            name=op.f(f"ck_{TABLE}_incidents"),
        ),
        sa.CheckConstraint("spend >= 0", name=op.f(f"ck_{TABLE}_spend_not_negative")),
        sa.CheckConstraint(
            "spend_excluded >= 0", name=op.f(f"ck_{TABLE}_spend_excluded_not_negative")
        ),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name=op.f(f"ck_{TABLE}_currency_code")),
        sa.CheckConstraint("jsonb_typeof(trend) = 'array'", name=op.f(f"ck_{TABLE}_trend_array")),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{TABLE}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "vendor_id"],
            ["vendors.tenant_id", "vendors.id"],
            name="fk_vendor_scorecards_vendor",
        ),
        sa.PrimaryKeyConstraint("tenant_id", "id", name=op.f(f"pk_{TABLE}")),
        sa.UniqueConstraint("tenant_id", "vendor_id", "period", name="uq_vendor_scorecards_period"),
    )
    op.create_index("ix_vendor_scorecards_period", TABLE, ["tenant_id", "period", "vendor_id"])
    enable_tenant_rls(TABLE)
    enable_actor_audit(TABLE)
    grant_app(TABLE, ("SELECT", "INSERT", "UPDATE"))  # overwritten on recompute, never deleted


def downgrade() -> None:
    """Drops the snapshots: derived data the next run computes again (see the docstring)."""
    op.drop_table(TABLE)
