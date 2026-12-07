"""Links to the same item in MonetX (REQ-INT-047), 0228.

`monitoring_connections` gains two optional templates an admin sets: `problem_url_template`
(`{problem_id}`) and `device_url_template` (`{host_id}`). MonetX has no stable deep-link
addresses yet, so SupportX keeps the pattern per connection (the coordinator's ruling); without
one no link is shown. The service checks a template (http(s), the connection's own host and
port, no credentials, its own placeholder only); the table only bounds the length.

No data step: both start empty. The table already has RLS (0207); nothing new to grant.
Reversible: the downgrade drops both columns, and refuses while any tenant has set one (rule 5h).

down_revision is main's head when this was written (0222); it is re-pointed to main's head at
its queue turn.

Revision ID: 0228
Revises: 0229
Created: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0228"
down_revision: str | None = "0229"  # main's head at its queue turn (0222 → 0229 after #747)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CONNECTIONS = "monitoring_connections"
COLUMNS = ("problem_url_template", "device_url_template")

_REFUSE_IF_ANY = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (
            SELECT 1 FROM monitoring_connections
            WHERE problem_url_template IS NOT NULL OR device_url_template IS NOT NULL
        ) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has a MonetX link template (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def upgrade() -> None:
    """The two optional link templates."""
    for column in COLUMNS:
        op.add_column(CONNECTIONS, sa.Column(column, sa.String(length=1000), nullable=True))


def downgrade() -> None:
    """Drop them again, only while no tenant has set one (rule 5h)."""
    op.execute(_REFUSE_IF_ANY)
    for column in reversed(COLUMNS):
        op.drop_column(CONNECTIONS, column)
