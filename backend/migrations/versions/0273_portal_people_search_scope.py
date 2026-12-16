"""The portal person picker's scope, a tenant setting (D-237 point 8), 0273.

Expand only, no data step: `work_item_portal_settings.people_search_scope`, which people a
requester may find and name on a request form: their own site (the default, Haider's "my
site"), their department, or everyone in the organisation. NOT NULL with a server default, so a
tenant's existing row reads as "site" at once; a CHECK keeps it to the three codes. The table is
already tenant-scoped with RLS forced (WP-032 D8); this only adds a column.

The downgrade drops the column; a tenant that chose another scope goes back to having none
(the picker isn't on main before this), so it refuses while any tenant has a non-default scope
(rule 5h: never silently drop a tenant's choice).

Revision ID: 0273
Revises: 0264 (main's head now; re-pointed onto main's head at its queue turn)
Created: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0273"
down_revision: str | None = "0264"  # main's head now; re-pointed at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "work_item_portal_settings"
COLUMN = "people_search_scope"


def upgrade() -> None:
    op.add_column(
        TABLE,
        sa.Column(COLUMN, sa.String(12), nullable=False, server_default=sa.text("'site'")),
    )
    op.create_check_constraint(
        op.f(f"ck_{TABLE}_people_search_scope_code"),
        TABLE,
        "people_search_scope IN ('site', 'department', 'everyone')",
    )


# Per tenant: the table forces RLS, so a plain count would see no rows (as 0261 does). Written
# out in full, never formatted (Semgrep sx.sql-format, lane A's #949 note).
_REFUSE_IF_CHOSEN = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM work_item_portal_settings WHERE people_search_scope <> 'site') THEN
            RAISE EXCEPTION 'downgrade refused: tenant % chose a people search scope (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def downgrade() -> None:
    """Drops the column only while every tenant keeps the default."""
    op.execute(_REFUSE_IF_CHOSEN)
    op.drop_constraint(op.f(f"ck_{TABLE}_people_search_scope_code"), TABLE, type_="check")
    op.drop_column(TABLE, COLUMN)
