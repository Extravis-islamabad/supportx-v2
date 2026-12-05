"""An asset import's field mapping (REQ-AST-053 "with field mapping"), 0232.

Expand only: one nullable JSONB column on asset_imports, no data step. `mapping` is a JSON
array with one field key per file column, in order ("" = the column is not imported,
`custom.<key>` = an asset custom field). NULL keeps today's behaviour: the file's headings name
the fields (the fixed headings). A CHECK keeps it an array when set.

The downgrade stops (rule 5h) while any tenant has an import with a mapping, as dropping the
column would make a checked dry run's real run read the file by its headings instead;
otherwise it drops the column.

Revision ID: 0232
Revises: 0225
Created: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0232"
down_revision: str | None = "0225"  # main's head when written; re-pointed at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "asset_imports"

GUARD = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM asset_imports WHERE mapping IS NOT NULL) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has asset imports with a field mapping;'
                ' dropping it would change how their files are read (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def upgrade() -> None:
    """The column and its check."""
    op.add_column(TABLE, sa.Column("mapping", postgresql.JSONB(), nullable=True))
    op.create_check_constraint(
        "mapping_array", TABLE, "mapping IS NULL OR jsonb_typeof(mapping) = 'array'"
    )


def downgrade() -> None:
    """Back to before (stops while any import has a mapping)."""
    op.execute(GUARD)
    op.drop_constraint("mapping_array", TABLE, type_="check")
    op.drop_column(TABLE, "mapping")
