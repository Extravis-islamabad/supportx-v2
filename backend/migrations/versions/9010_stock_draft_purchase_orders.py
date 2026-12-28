"""BID-029: a low stock makes a draft purchase order (lane B's half; lane A owns the port).

PLACEHOLDER NUMBER: 9010 until the coordinator books the real one at its migration turn; then the
file, `revision` and the tests' constant are renamed and `down_revision` re-pointed to main's head.

- `purchase_orders.vendor_id` becomes nullable, with CHECK (status IN ('draft', 'canceled') OR
  vendor_id IS NOT NULL): only a draft a low stock made may have no vendor, until the buyer
  chooses one; submitting needs it (the service refuses first, with a labelled field error), while
  a buyer who doesn't want the order may still cancel it.
- `source_stock_rule_id`, `source_stock_id`: the assets stock rule and stock row the draft was
  made for, by ID (assets' tables: no foreign key, rule 5e). Empty on orders people raised.
- `uq_purchase_orders_stock_draft`: one live draft per stock row (tenant first), the race guard
  behind the service's "an open order already exists" check. RLS is unchanged: the same table.
- **Downgrade:** refused while any tenant has an order with no vendor (rule 5h: NOT NULL would
  fail, and those drafts are people's work); else the index, the columns and the CHECK go and
  the vendor is required again.

Revision ID: 9010
Revises: 0295 (main's head when written; re-pointed at its queue turn)
Created: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9010"
down_revision: str | None = "0295"  # main's head when written (placeholder, re-pointed later)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ORDERS = "purchase_orders"
VENDOR_CHECK = "ck_purchase_orders_vendor_unless_draft"
STOCK_DRAFT = "uq_purchase_orders_stock_draft"

_REFUSE_IF_VENDORLESS = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT audit_tenant_ids() LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM {ORDERS} WHERE tenant_id = t AND vendor_id IS NULL) THEN
            RAISE EXCEPTION
                'downgrade refused: tenant % has purchase orders with no vendor (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - fixed names, no input


def upgrade() -> None:
    """The vendor may wait on a draft; the source columns and the one-draft-per-stock index."""
    op.alter_column(ORDERS, "vendor_id", existing_type=sa.Uuid(), nullable=True)
    op.create_check_constraint(
        op.f(VENDOR_CHECK), ORDERS, "status IN ('draft', 'canceled') OR vendor_id IS NOT NULL"
    )
    op.add_column(ORDERS, sa.Column("source_stock_rule_id", sa.Uuid(), nullable=True))
    op.add_column(ORDERS, sa.Column("source_stock_id", sa.Uuid(), nullable=True))
    op.create_index(
        STOCK_DRAFT,
        ORDERS,
        ["tenant_id", "source_stock_id"],
        unique=True,
        postgresql_where=sa.text("status = 'draft' AND deleted_at IS NULL"),
    )


def downgrade() -> None:
    """Refused while any order has no vendor (rule 5h); else back to the previous shape."""
    op.execute(_REFUSE_IF_VENDORLESS)
    op.drop_index(STOCK_DRAFT, table_name=ORDERS)
    op.drop_column(ORDERS, "source_stock_id")
    op.drop_column(ORDERS, "source_stock_rule_id")
    op.drop_constraint(op.f(VENDOR_CHECK), ORDERS, type_="check")
    op.alter_column(ORDERS, "vendor_id", existing_type=sa.Uuid(), nullable=False)
