"""Consumable stock moves between sites (BID-032), PLACEHOLDER 9032.

PLACEHOLDER NUMBER: booked with the coordinator at its turn (after 9 Jan). At that re-point the two
CHECKs rewritten here are compared with the LIVE parent database (not with this file's copy of
0130's text): only 0130 defined them on main when this was written.

A transfer is a pair of movements sharing a `transfer_id`: out at the source site (negative) and
in at the destination (positive), both in one transaction. So:
- `ck_asset_consumable_movements_kind` gains 'transfer';
- `ck_asset_consumable_movements_sign` lets a transfer row be either sign (each half is one
  direction), and requires its transfer_id; no other kind carries one;
- `transfer_id` (nullable) with an index to read a transfer's two rows together.

The downgrade refuses (rule 5h) while any tenant has a transfer row: removing 'transfer' from the
kind CHECK would fail on them, and they are history.

Revision ID: 9032 (placeholder)
Revises: 0295 (main's head; re-pointed at its turn)
Created: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9032"
down_revision: str | None = "0295"  # main's head; PLACEHOLDER, re-pointed at its turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "asset_consumable_movements"
INDEX = "ix_asset_consumable_movements_transfer"
KIND = "ck_asset_consumable_movements_kind"
SIGN = "ck_asset_consumable_movements_sign"

# 0130's text (the parent's), then this migration's.
KIND_BEFORE = "kind IN ('receive', 'allocate', 'adjust', 'return')"
SIGN_BEFORE = (
    "(kind IN ('receive', 'return') AND quantity > 0)"
    " OR (kind = 'allocate' AND quantity < 0) OR kind = 'adjust'"
)
KIND_AFTER = "kind IN ('receive', 'allocate', 'adjust', 'return', 'transfer')"
SIGN_AFTER = (
    "((kind IN ('receive', 'return') AND quantity > 0)"
    " OR (kind = 'allocate' AND quantity < 0) OR kind = 'adjust'"
    " OR kind = 'transfer')"
    " AND ((kind = 'transfer') = (transfer_id IS NOT NULL))"
)

GUARD = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM {TABLE} WHERE kind = 'transfer') THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has stock transfers (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - fixed names from this module, no input


def upgrade() -> None:
    """The transfer kind, its sign rule and its pairing column."""
    op.add_column(TABLE, sa.Column("transfer_id", sa.Uuid(), nullable=True))
    op.create_index(
        INDEX,
        TABLE,
        ["tenant_id", "transfer_id"],
        postgresql_where=sa.text("transfer_id IS NOT NULL"),
    )
    op.drop_constraint(op.f(KIND), TABLE, type_="check")
    op.create_check_constraint(op.f(KIND), TABLE, KIND_AFTER)
    op.drop_constraint(op.f(SIGN), TABLE, type_="check")
    op.create_check_constraint(op.f(SIGN), TABLE, SIGN_AFTER)


def downgrade() -> None:
    """Back to 0130's rules (stops while any tenant has a transfer)."""
    op.execute(GUARD)
    op.drop_constraint(op.f(SIGN), TABLE, type_="check")
    op.create_check_constraint(op.f(SIGN), TABLE, SIGN_BEFORE)
    op.drop_constraint(op.f(KIND), TABLE, type_="check")
    op.create_check_constraint(op.f(KIND), TABLE, KIND_BEFORE)
    op.drop_index(INDEX, table_name=TABLE)
    op.drop_column(TABLE, "transfer_id")
