"""WP-065: assets and consumable stock remember the purchase order receipt that made them.

Procurement's receiving (lane B's B3-1, 0276) hands each received asset line and consumable line
to assets' registered receivers, in its own transaction:

- `assets`: one asset per received unit. `receipt_key` (the receipt's ID), `purchase_order_line_id`
  and `receipt_unit` (1..quantity) together are unique per tenant among the assets that have a
  key, so the same receipt line reaching assets twice never makes a second set of assets (the
  #1006 lesson: the receipt AND the line).
- `asset_consumable_movements`: one "receive" movement per received consumable line, unique on
  the receipt and the line likewise.

Expand only: nullable, no data step (nothing so far was received from an order). Both tables
already force RLS.

Revision ID: 0277
Revises: 0276 (lane B's B3-1; re-pointed to main's head at its queue turn)
Created: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0277"
down_revision: str | None = "0276"  # main's head at its queue turn (after B3-1)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ASSETS = "assets"
MOVEMENTS = "asset_consumable_movements"
ASSETS_INDEX = "uq_assets_tenant_receipt_unit"
MOVEMENTS_INDEX = "uq_asset_consumable_movements_tenant_receipt"
KEYED = sa.text("receipt_key IS NOT NULL")


def upgrade() -> None:
    """The columns and their partial unique indexes (tenant first)."""
    op.add_column(ASSETS, sa.Column("receipt_key", sa.String(length=64), nullable=True))
    op.add_column(ASSETS, sa.Column("purchase_order_line_id", sa.Uuid(), nullable=True))
    op.add_column(ASSETS, sa.Column("receipt_unit", sa.Integer(), nullable=True))
    op.create_index(
        ASSETS_INDEX,
        ASSETS,
        ["tenant_id", "receipt_key", "purchase_order_line_id", "receipt_unit"],
        unique=True,
        postgresql_where=KEYED,
    )
    op.add_column(MOVEMENTS, sa.Column("receipt_key", sa.String(length=64), nullable=True))
    op.add_column(MOVEMENTS, sa.Column("purchase_order_line_id", sa.Uuid(), nullable=True))
    op.create_index(
        MOVEMENTS_INDEX,
        MOVEMENTS,
        ["tenant_id", "receipt_key", "purchase_order_line_id"],
        unique=True,
        postgresql_where=KEYED,
    )


def downgrade() -> None:
    """Refuse while any tenant holds records a receipt made (rule 5h); else drop the columns."""
    conn = op.get_bind()
    for tenant in conn.execute(sa.text("SELECT audit_tenant_ids()")).scalars().all():
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        for table in (ASSETS, MOVEMENTS):  # constants, never input (no f-string SQL)
            held = conn.execute(
                sa.text(
                    "SELECT count(*) FROM assets WHERE tenant_id = :t AND receipt_key IS NOT NULL"
                    if table == ASSETS
                    else "SELECT count(*) FROM asset_consumable_movements"
                    " WHERE tenant_id = :t AND receipt_key IS NOT NULL"
                ),
                {"t": str(tenant)},
            ).scalar_one()
            if held:
                msg = f"0277 downgrade refused: tenant {tenant} has {held} {table} rows a receipt made"
                raise RuntimeError(msg)
    op.drop_index(MOVEMENTS_INDEX, table_name=MOVEMENTS)
    op.drop_column(MOVEMENTS, "purchase_order_line_id")
    op.drop_column(MOVEMENTS, "receipt_key")
    op.drop_index(ASSETS_INDEX, table_name=ASSETS)
    op.drop_column(ASSETS, "receipt_unit")
    op.drop_column(ASSETS, "purchase_order_line_id")
    op.drop_column(ASSETS, "receipt_key")
