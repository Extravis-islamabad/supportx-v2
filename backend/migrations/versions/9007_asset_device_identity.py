"""An asset's device identity: hostname, MAC address and IP address (BID-007), PLACEHOLDER 9007.

PLACEHOLDER NUMBER: the coordinator books the real one at its turn, after the location chain
(0293/0294). At that re-point, `down_revision` moves to that head and ASSET_VIEW_SQL is rebuilt on
the latest view definition (0294's, which adds building, floor, room and held_at_site_id), with
this migration's three columns appended after them: a view only gains columns at its end.

Expand only: three nullable columns on `assets`.
- `hostname` text (253, RFC 1123, stored lower-case);
- `mac_address` text (17, normalised `aa:bb:cc:dd:ee:ff`, EUI-48);
- `ip_address` inet (one host address, v4 or v6).
The API normalises and checks them (assets/domain/identity.py); the database keeps what it is
given. A non-unique index finds the live assets holding a MAC address, as the import matches on
it (a duplicate MAC is a review signal, never a hard error: MACs are reused and spoofed).

The reporting role reads the whole `assets` table (0124), so no grant. The report projection
`rpt_assets_asset` (ADR-056) carries every column a grant condition may name, so it gains the
three at its end, internal (tests/test_report_projections_lane_b.py).

The downgrade stops (rule 5h) while any tenant has one set; otherwise it drops them.

Revision ID: 9007 (placeholder)
Revises: 0295 (main's head; re-pointed at its turn)
Created: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import grant_report

revision: str = "9007"
down_revision: str | None = "0295"  # main's head; PLACEHOLDER, re-pointed at its turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "assets"
INDEX = "ix_assets_mac_address"

ASSET_VIEW = "rpt_assets_asset"
# 0264's asset view, as it stands on main (copied, never edited there), then this migration's.
_ASSET_COLUMNS_0264 = """
               a.tenant_id, a.id, a.tag, a.name, a.product_id, a.product_type_id, a.state_id,
               a.site_id, a.department_id, a.loanable, a.acquired_on, a.warranty_expires_on,
               a.created_at, a.owner_user_id, a.purchase_price,
               CASE WHEN a.purchase_price IS NULL AND a.purchase_tax IS NULL THEN NULL
                    ELSE COALESCE(a.purchase_price, 0) + COALESCE(a.purchase_tax, 0)
               END AS purchase_total,
               v.book_value, a.managed_by_group_id, a.serial_number, a.barcode, a.vendor_id,
               a.parent_asset_id, a.updated_at, a.cost_centre, a.gl_code, a.cost_centre_id"""
_ASSET_FROM = """
        FROM assets a
        LEFT JOIN asset_valuations v ON v.tenant_id = a.tenant_id AND v.asset_id = a.id
        WHERE a.tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
          AND a.deleted_at IS NULL"""
VIEW_SQL_BEFORE = f"SELECT{_ASSET_COLUMNS_0264} {_ASSET_FROM}"
# The asset view as this migration leaves it (tests read the latest definition from here).
ASSET_VIEW_SQL = (
    f"SELECT{_ASSET_COLUMNS_0264}, a.hostname, a.mac_address, a.ip_address {_ASSET_FROM}"
)

GUARD = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (
            SELECT 1 FROM assets
            WHERE hostname IS NOT NULL OR mac_address IS NOT NULL OR ip_address IS NOT NULL
        ) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has assets with a hostname, MAC or IP', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def upgrade() -> None:
    """The three columns, the MAC index, and the report view's new end."""
    op.add_column(TABLE, sa.Column("hostname", sa.String(253), nullable=True))
    op.add_column(TABLE, sa.Column("mac_address", sa.String(17), nullable=True))
    op.add_column(TABLE, sa.Column("ip_address", postgresql.INET(), nullable=True))
    op.create_index(
        INDEX,
        TABLE,
        ["tenant_id", "mac_address"],
        postgresql_where=sa.text("deleted_at IS NULL AND mac_address IS NOT NULL"),
    )
    # New columns at the end only, so the view is replaced in place and keeps its grant.
    op.execute(f"CREATE OR REPLACE VIEW {ASSET_VIEW} WITH (security_barrier) AS {ASSET_VIEW_SQL}")


def downgrade() -> None:
    """Drop them again (stops while any tenant has one set)."""
    op.execute(GUARD)
    # A view never loses columns in place: dropped and made again as before, re-granted.
    op.execute(f"DROP VIEW {ASSET_VIEW}")
    op.execute(f"CREATE VIEW {ASSET_VIEW} WITH (security_barrier) AS {VIEW_SQL_BEFORE}")
    grant_report(ASSET_VIEW)
    op.drop_index(INDEX, table_name=TABLE)
    for name in ("ip_address", "mac_address", "hostname"):
        op.drop_column(TABLE, name)
