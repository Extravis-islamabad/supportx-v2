"""An asset held by a location (WP-065, BID-011), 0294.

Expand only. An asset may be allocated to a place, a site with an optional building, floor and
room (0293), the way it is allocated to a person or a department:
- `assets.held_at_site_id`: the site holding it, one holder at a time like `owner_user_id`,
  `department_id` and `parent_asset_id` (the service sets one and clears the others).
- `asset_assignments.holder_kind` gains `location` (the CHECK is rewritten from 0111's list, the
  only migration that set it), so the holder history records it like any other.

The asset report projection `rpt_assets_asset` carries every column a grant condition may name,
so it gains `held_at_site_id` at its end (0293's definition otherwise), internal.

No data step. The downgrade stops (rule 5h) while any asset is held by a location or any
assignment of that kind exists, as dropping them would lose the allocation and its history.

Revision ID: 0294
Revises: 0293 (L-a, BID-005; re-pointed at its queue turn if needed)
Created: 2026-12-26
"""

import importlib
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from migrations.helpers import grant_report

revision: str = "0294"
down_revision: str | None = "0293"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KINDS_BEFORE = ("user", "department", "asset")  # 0111
KINDS = (*KINDS_BEFORE, "location")
CHECK = "ck_asset_assignments_holder_kind"

_0293 = importlib.import_module("migrations.versions.0293_asset_building_floor_room")
ASSET_VIEW = _0293.ASSET_VIEW
# The asset view as 0294 leaves it (tests read the latest definition from here).
ASSET_VIEW_SQL = _0293.ASSET_VIEW_SQL.replace("a.room \n", "a.room, a.held_at_site_id \n", 1)

GUARD = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM assets WHERE held_at_site_id IS NOT NULL)
           OR EXISTS (SELECT 1 FROM asset_assignments WHERE holder_kind = 'location') THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has assets held by a location', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _kinds(values: tuple[str, ...]) -> None:
    # op.f: the name as 0111 made it (the naming convention would prefix it again otherwise).
    op.drop_constraint(op.f(CHECK), "asset_assignments", type_="check")
    op.create_check_constraint(op.f(CHECK), "asset_assignments", _in("holder_kind", values))


def upgrade() -> None:
    """The column, its index and the wider kind list."""
    op.add_column("assets", sa.Column("held_at_site_id", sa.Uuid(), nullable=True))
    op.create_index("ix_assets_held_at_site", "assets", ["tenant_id", "held_at_site_id"])
    _kinds(KINDS)
    op.execute(f"CREATE OR REPLACE VIEW {ASSET_VIEW} WITH (security_barrier) AS {ASSET_VIEW_SQL}")


def downgrade() -> None:
    """Back to 0293 (stops while any asset is held by a location)."""
    op.execute(GUARD)
    # A view never loses a column in place: made again as 0293 left it, and re-granted.
    op.execute(f"DROP VIEW {ASSET_VIEW}")
    op.execute(f"CREATE VIEW {ASSET_VIEW} WITH (security_barrier) AS {_0293.ASSET_VIEW_SQL}")
    grant_report(ASSET_VIEW)
    _kinds(KINDS_BEFORE)
    op.drop_index("ix_assets_held_at_site", "assets")
    op.drop_column("assets", "held_at_site_id")
