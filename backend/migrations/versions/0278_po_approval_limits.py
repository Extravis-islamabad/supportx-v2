"""WP-065 B2: purchase order approval limits, the approval round, and the rejected status.

- `po_approval_limits`: the admins' bands, per currency, of an order's total (incl. tax):
  [min_total, max_total), with their stages (JSONB: [{approvers: [{kind: person|group|role,
  id}], rule: any|all|majority}]). Editable records: `version` (rule g), RLS forced, tenant first.
- `purchase_orders.approval_round`: the round the engine opened for the order's latest submit, so
  the decided event is applied only to the round it belongs to (an older round's late event is
  ignored).
- `purchase_orders.status` gains `rejected` (an approver said no: reopen to draft, or cancel).
- **Downgrade:** refused while any tenant has a limit or a rejected order (rule 5h: admins' choices
  and decisions people made); else the table, the column and the status go.

Revision ID: 0278
Revises: 0276 (main's head now; re-pointed at its queue turn)
Created: 2026-12-21
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import enable_tenant_rls, grant_app

revision: str = "0278"
down_revision: str | None = "0276"  # main's head now; re-pointed to main's head (0277+) at its turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LIMITS = "po_approval_limits"
ORDERS = "purchase_orders"
STATUS_CHECK = "ck_purchase_orders_status_code"
BEFORE = ("draft", "pending_approval", "approved", "ordered", "partly_received", "received",
          "closed", "canceled")  # fmt: skip
AFTER = (*BEFORE[:2], "rejected", *BEFORE[2:])


def _codes(codes: Sequence[str]) -> str:
    return "status IN (" + ", ".join(f"'{c}'" for c in codes) + ")"


_REFUSE_IF_USED = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM {LIMITS}) OR EXISTS (
            SELECT 1 FROM {ORDERS} WHERE status = 'rejected'
        ) THEN
            RAISE EXCEPTION
                'downgrade refused: tenant % has approval limits or rejected orders (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - fixed names, no input


def upgrade() -> None:
    """The limits table (RLS), the round column, and the rejected status."""
    columns: list[sa.Column[Any]] = [  # Any: columns of mixed Python types
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("min_total", sa.Numeric(16, 2), nullable=False),
        sa.Column("max_total", sa.Numeric(16, 2), nullable=True),
        sa.Column(
            "stages",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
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
    op.create_table(
        LIMITS,
        *columns,
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name=op.f(f"ck_{LIMITS}_currency_code")),
        sa.CheckConstraint("min_total >= 0", name=op.f(f"ck_{LIMITS}_min_not_negative")),
        sa.CheckConstraint(
            "max_total IS NULL OR max_total > min_total", name=op.f(f"ck_{LIMITS}_range")
        ),
        sa.CheckConstraint("jsonb_typeof(stages) = 'array'", name=op.f(f"ck_{LIMITS}_stages")),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{LIMITS}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("tenant_id", "id", name=op.f(f"pk_{LIMITS}")),
    )
    op.create_index(f"ix_{LIMITS}_order", LIMITS, ["tenant_id", "currency", "position"])
    enable_tenant_rls(LIMITS)
    grant_app(LIMITS, ("SELECT", "INSERT", "UPDATE"))

    op.add_column(
        ORDERS, sa.Column("approval_round", sa.Integer(), server_default="0", nullable=False)
    )
    op.drop_constraint(op.f(STATUS_CHECK), ORDERS, type_="check")
    op.create_check_constraint(op.f(STATUS_CHECK), ORDERS, _codes(AFTER))


def downgrade() -> None:
    """Refused while used (rule 5h); else everything goes back to the previous shape."""
    op.execute(_REFUSE_IF_USED)
    op.drop_constraint(op.f(STATUS_CHECK), ORDERS, type_="check")
    op.create_check_constraint(op.f(STATUS_CHECK), ORDERS, _codes(BEFORE))
    op.drop_column(ORDERS, "approval_round")
    op.drop_table(LIMITS)
