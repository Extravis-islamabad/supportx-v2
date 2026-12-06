"""A MonetX problem policy's default site (REQ-INT-045 AC3(b)), 0227.

Expand only: one nullable UUID column on `monitoring_policies`, no data step. A problem whose
MonetX groups map to no SupportX site (the connection's `site_map`) makes its incident on this
site. No foreign key: sites are organization's (rule e), so the service checks the ID through
organization's public port on every save, and the incident path drops a site gone since.

The downgrade stops (rule 5h) while any tenant has a policy with a default site, as dropping the
column would lose it silently; otherwise it drops it.

Revision ID: 0227
Revises: 0217
Created: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0227"
down_revision: str | None = (
    "0217"  # main's head at its queue turn (0225 → 0228 after #744 → 0217 after #669)
)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "monitoring_policies"
COLUMN = "default_site_id"

GUARD = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM monitoring_policies WHERE default_site_id IS NOT NULL) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has a MonetX policy with a default'
                ' site; dropping it would lose the setting (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def upgrade() -> None:
    """The column."""
    op.add_column(TABLE, sa.Column(COLUMN, sa.Uuid(), nullable=True))


def downgrade() -> None:
    """Back to before (stops while any policy has a default site)."""
    op.execute(GUARD)
    op.drop_column(TABLE, COLUMN)
