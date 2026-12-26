"""An asset's building, floor and room beside its site (WP-065, BID-005), 0293.

Expand only: three nullable text columns on `assets`, each as typed (a building's name, "2", "B1",
"Room 204"). The free-text `location` stays as it is, for anything finer (a desk, a rack), and
is never rewritten. No data step, no index: lists filter them through the shared filter DSL,
and reports group by them as typed, as they already do the cost centre.

The reporting role reads the whole `assets` table (0124), so the new columns need no grant.
The asset report projection `rpt_assets_asset` (ADR-056) carries every column a grant condition
may name (tests/test_report_projections_lane_b.py), so it gains `location` (now a list field)
and the three new ones, appended at the end of 0264's definition, unchanged otherwise. They are
internal there: for conditions, never offered to another module's report.

The downgrade stops (rule 5h) while any tenant has a building, floor or room on an asset, as
dropping the columns would lose them; otherwise it drops them.

Revision ID: 0293
Revises: 0288 (main's head; re-pointed at its queue turn: 0289, 0291 and 0292 go first)
Created: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from migrations.helpers import grant_report

revision: str = "0293"
down_revision: str | None = "0288"  # main's head; re-pointed at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "assets"
# (column, length): the same limits as the API's (assets/domain/assets.py).
COLUMNS = (("building", 100), ("floor", 40), ("room", 60))

ASSET_VIEW = "rpt_assets_asset"
# 0264's asset view, as it stands (copied, never edited there), then this migration's columns.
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
VIEW_SQL_0264 = f"SELECT{_ASSET_COLUMNS_0264} {_ASSET_FROM}"
# The asset view as 0293 leaves it (tests read the latest definition from here).
ASSET_VIEW_SQL = (
    f"SELECT{_ASSET_COLUMNS_0264}, a.location, a.building, a.floor, a.room {_ASSET_FROM}"
)

GUARD = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (
            SELECT 1 FROM assets
            WHERE building IS NOT NULL OR floor IS NOT NULL OR room IS NOT NULL
        ) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has assets with a building, floor or room', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def upgrade() -> None:
    """The three columns."""
    for name, length in COLUMNS:
        op.add_column(TABLE, sa.Column(name, sa.String(length), nullable=True))
    # New columns at the end only, so the view is replaced in place and keeps its grant.
    op.execute(f"CREATE OR REPLACE VIEW {ASSET_VIEW} WITH (security_barrier) AS {ASSET_VIEW_SQL}")


def downgrade() -> None:
    """Drop them again (stops while any tenant has one set)."""
    op.execute(GUARD)
    # A view never loses columns in place: dropped and made again as 0264 left it, re-granted.
    op.execute(f"DROP VIEW {ASSET_VIEW}")
    op.execute(f"CREATE VIEW {ASSET_VIEW} WITH (security_barrier) AS {VIEW_SQL_0264}")
    grant_report(ASSET_VIEW)
    for name, _ in reversed(COLUMNS):
        op.drop_column(TABLE, name)
