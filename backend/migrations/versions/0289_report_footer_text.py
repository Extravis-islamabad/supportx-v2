"""The report page's footer line as a tenant setting (VMQA-55 PR B), 0289.

Expand only: `report_settings.footer_text`, nullable, varchar(200) (the length is the type's). Empty
means the shipped confidentiality line in the reader's language, so nothing changes for a tenant
until an admin writes its own. No data step.

The downgrade stops (rule 5h) while any tenant has written a footer, as dropping the column
would lose it; otherwise it drops the column.

Revision ID: 0289
Revises: 0288 (main's head; re-pointed at its queue turn if another migration lands first)
Created: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0289"
down_revision: str | None = "0288"  # main's head; re-pointed at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "report_settings"
COLUMN = "footer_text"
FOOTER_MAX = 200

GUARD = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM report_settings WHERE footer_text IS NOT NULL) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has its own report footer', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def upgrade() -> None:
    """The footer column."""
    op.add_column(TABLE, sa.Column(COLUMN, sa.String(FOOTER_MAX), nullable=True))


def downgrade() -> None:
    """Drop it again (stops while any tenant has its own footer)."""
    op.execute(GUARD)
    op.drop_column(TABLE, COLUMN)
