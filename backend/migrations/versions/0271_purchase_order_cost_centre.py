"""WP-065 B7 follow-up: a purchase order names its cost centre by ID (D-231; the coordinator,
2026-12-16: the bid's "spend by cost centre" needs POs on real cost centres by 30 Jan).

- `purchase_orders.cost_centre_id`: organization's cost centre (0264), with no foreign key (rule 5e:
  another module's table), checked through its port on save. The text `cost_centre` stays beside
  it, written as the centre's code, so lists and history show a code, never an ID.
- **Backfill, exact only (never fuzzy):** an order's existing text names a centre when, trimmed
  and case aside, it equals a live centre's code, or else the English name of exactly one live
  centre (an ambiguous name names none: organization's `find_cost_centre` rule). Each tenant on
  its own (`app.tenant_id`), orders in the trash included. The rest keep their text, stay unset,
  and are counted here (a NOTICE per tenant); the order list finds them (`cost_centre_id` is
  empty, `cost_centre` is not).
- **Downgrade:** the column goes; every order keeps its text (new choices write the code there
  too), so nothing a person entered is lost.

Revision ID: 0271
Revises: 0254 (main's head at its queue turn, after #993)
Created: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0271"
down_revision: str | None = "0254"  # main's head at its queue turn (after #993)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "purchase_orders"
INDEX = "ix_purchase_orders_cost_centre_id"

_FILL = """
DO $$
DECLARE t uuid; unmatched bigint;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        -- By code first (codes are unique among live centres).
        UPDATE purchase_orders AS p SET cost_centre_id = c.id
        FROM cost_centres AS c
        WHERE p.tenant_id = t AND c.tenant_id = t
          AND p.cost_centre_id IS NULL AND p.cost_centre IS NOT NULL
          AND c.deleted_at IS NULL
          AND lower(c.code) = lower(regexp_replace(btrim(p.cost_centre), '\\s+', ' ', 'g'));
        -- Else by English name, only when exactly one live centre has it.
        UPDATE purchase_orders AS p SET cost_centre_id = named.id
        FROM (
            -- Both sides folded alike (trimmed, spaces folded, case aside; lane A's #1004 review).
            SELECT lower(regexp_replace(btrim(names ->> 'en'), '\\s+', ' ', 'g')) AS name,
                   min(id::text)::uuid AS id
            FROM cost_centres
            WHERE tenant_id = t AND deleted_at IS NULL AND names ->> 'en' IS NOT NULL
            GROUP BY lower(regexp_replace(btrim(names ->> 'en'), '\\s+', ' ', 'g'))
            HAVING count(*) = 1
        ) AS named
        WHERE p.tenant_id = t
          AND p.cost_centre_id IS NULL AND p.cost_centre IS NOT NULL
          AND named.name = lower(regexp_replace(btrim(p.cost_centre), '\\s+', ' ', 'g'));
        SELECT count(*) INTO unmatched FROM purchase_orders
        WHERE tenant_id = t AND cost_centre_id IS NULL
          AND cost_centre IS NOT NULL AND btrim(cost_centre) <> '';
        IF unmatched > 0 THEN
            RAISE NOTICE 'tenant %: % purchase orders keep a cost centre text that names no centre',
                t, unmatched;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def upgrade() -> None:
    """The column, its index (tenant first), then the exact-only backfill per tenant."""
    op.add_column(TABLE, sa.Column("cost_centre_id", sa.Uuid(), nullable=True))
    op.create_index(INDEX, TABLE, ["tenant_id", "cost_centre_id"])
    op.execute(_FILL)


def downgrade() -> None:
    """The column goes; the text beside it stays on every order (nothing entered is lost)."""
    op.drop_index(INDEX, table_name=TABLE)
    op.drop_column(TABLE, "cost_centre_id")
