"""A catalogue item's "Check your request" step on the portal form (D-237 point 1), 0274.

Expand only, no data step: `catalog_items.review_step`, NOT NULL with a server default of true,
so every existing item keeps the review step (lane A's condition). A published version made
before this has no such key in its snapshot and reads the live column, as every field added
after 0250 does (lane B's #949 note), which is true until an admin turns it off and publishes.
Presentation only: the server checks a request the same either way. The table is already
tenant-scoped with RLS forced; this only adds a column.

The downgrade drops the column; it refuses per tenant while any item has the step turned off
(rule 5h, as 0261 does), so a rollback never silently turns a tenant's choice back on.

Revision ID: 0274
Revises: 0264 (main's head now; re-pointed onto main's head at its queue turn)
Created: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0274"
down_revision: str | None = "0264"  # main's head now; re-pointed at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "catalog_items"
COLUMN = "review_step"

# Per tenant: the table forces RLS, so a plain count would see no rows (as 0261 does).
_REFUSE_IF_OFF = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM {TABLE} WHERE NOT {COLUMN}) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % turned the review step off (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - fixed table and column names, no input


def upgrade() -> None:
    op.add_column(
        TABLE, sa.Column(COLUMN, sa.Boolean(), nullable=False, server_default=sa.text("true"))
    )


def downgrade() -> None:
    """Drops the column only while every item keeps the review step."""
    op.execute(_REFUSE_IF_OFF)
    op.drop_column(TABLE, COLUMN)
