"""WP-065 B6: a contract's line items, their entitlements and the work that uses them.

- `contract_lines` (REQ-CON-018): description, quantity, unit cost (money: D-164), the period
  an entitlement counts over (`term`, `per_year`, `per_month`), the entitlement (`hours` or
  `call_outs`, with an amount; `none` without), the alert percent (80 by default) and the start
  of the period whose alert went (once a period). A child of its contract: changed under the
  contract's version (rule g), soft delete.
- `contract_line_uses` (REQ-CON-009): a work item handled under a line, by ID (rule e). One live
  link per line and work item. Use is never stored: it is worked out from these on read.
- RLS forced on both tables, tenant first in every index (rule a).
- **Downgrade:** refused while any tenant has a contract line (rule 5h); else both tables go.

Revision ID: 0286
Revises: 0285 (B5 invoices; re-pointed onto main's head at its queue turn)
Created: 2026-12-24
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

from migrations.helpers import enable_tenant_rls, grant_app

revision: str = "0286"
down_revision: str | None = "0285"  # main's head at its queue turn (re-pointed then)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LINES = "contract_lines"
USES = "contract_line_uses"
PERIODS = ("term", "per_year", "per_month")
UNITS = ("none", "hours", "call_outs")


def _in(column: str, codes: Sequence[str]) -> str:
    return f"{column} IN (" + ", ".join(f"'{c}'" for c in codes) + ")"


_REFUSE_IF_ANY = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT audit_tenant_ids() LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM {LINES} WHERE tenant_id = t) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has contract lines (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - fixed names, no input


def _audit_columns() -> list[sa.Column[Any]]:  # Any: columns of mixed Python types
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    """Lines and their uses (RLS)."""
    op.create_table(
        LINES,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("contract_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("description", sa.String(length=300), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_cost", sa.Numeric(14, 2), nullable=True),
        sa.Column("period", sa.String(length=16), server_default="term", nullable=False),
        sa.Column("entitlement_unit", sa.String(length=16), server_default="none", nullable=False),
        sa.Column("entitlement", sa.Numeric(12, 2), nullable=True),
        sa.Column("alert_percent", sa.Integer(), server_default="80", nullable=False),
        sa.Column("alerted_period_start", sa.Date(), nullable=True),
        *_audit_columns(),
        sa.CheckConstraint(
            "length(btrim(description)) BETWEEN 1 AND 300",
            name=op.f("ck_contract_lines_description_length"),
        ),
        sa.CheckConstraint(
            "quantity BETWEEN 1 AND 1000000", name=op.f("ck_contract_lines_quantity_range")
        ),
        sa.CheckConstraint(
            "unit_cost IS NULL OR unit_cost >= 0",
            name=op.f("ck_contract_lines_unit_cost_not_negative"),
        ),
        sa.CheckConstraint(_in("period", PERIODS), name=op.f("ck_contract_lines_period_code")),
        sa.CheckConstraint(
            _in("entitlement_unit", UNITS), name=op.f("ck_contract_lines_entitlement_unit_code")
        ),
        sa.CheckConstraint(
            "(entitlement_unit = 'none') = (entitlement IS NULL)"
            " AND (entitlement IS NULL OR entitlement > 0)",
            name=op.f("ck_contract_lines_entitlement_with_unit"),
        ),
        sa.CheckConstraint(
            "alert_percent BETWEEN 1 AND 100", name=op.f("ck_contract_lines_alert_percent_range")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_contract_lines_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "contract_id"],
            ["contracts.tenant_id", "contracts.id"],
            name="fk_contract_lines_contract",
        ),
        sa.PrimaryKeyConstraint("tenant_id", "id", name=op.f("pk_contract_lines")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_contract_lines_tenant_id_id"),
    )
    op.create_index("ix_contract_lines_contract", LINES, ["tenant_id", "contract_id", "position"])
    enable_tenant_rls(LINES)
    grant_app(LINES, ("SELECT", "INSERT", "UPDATE"))  # removed by soft delete

    op.create_table(
        USES,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("line_id", sa.Uuid(), nullable=False),
        sa.Column("work_item_id", sa.Uuid(), nullable=False),
        *_audit_columns(),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_contract_line_uses_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "line_id"],
            [f"{LINES}.tenant_id", f"{LINES}.id"],
            name="fk_contract_line_uses_line",
        ),
        sa.PrimaryKeyConstraint("tenant_id", "id", name=op.f("pk_contract_line_uses")),
    )
    op.create_index(
        "uq_contract_line_uses_live",
        USES,
        ["tenant_id", "line_id", "work_item_id"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index("ix_contract_line_uses_work_item", USES, ["tenant_id", "work_item_id"])
    enable_tenant_rls(USES)
    grant_app(USES, ("SELECT", "INSERT", "UPDATE"))  # unlinked by soft delete


def downgrade() -> None:
    """Refused while any tenant has a contract line (rule 5h); else both tables go."""
    op.execute(_REFUSE_IF_ANY)
    op.drop_table(USES)
    op.drop_table(LINES)
