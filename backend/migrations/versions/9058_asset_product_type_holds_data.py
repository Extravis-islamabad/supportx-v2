"""A product type says whether its devices store data (B9 data-wipe, D-257; lane A's half).

PLACEHOLDER NUMBER: 9058 until the coordinator books the real one at its migration turn (after
#1134's disposal approval, before lane B's wipe-record PR that reads it); then the file,
`revision` and the tests' constant are renamed and `down_revision` re-pointed to main's head.

`asset_product_types.holds_data`, nullable boolean: true (stores data), false (doesn't), NULL
(as its parent; a top-level type with none doesn't). Additive, no default, no data step: every
type inherits until an admin says otherwise. RLS and grants are the table's own (unchanged).
Down: the column goes (refused while any type has set it: rule 5h, an admin's choice is data).

Revision ID: 9058
Revises: 0295 (main's head when written)
Created: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9058"
down_revision: str | None = "0295"  # main's head when written (placeholder, re-pointed later)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "asset_product_types"
_REFUSE_IF_SET = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT audit_tenant_ids() LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM {TABLE} WHERE tenant_id = t AND holds_data IS NOT NULL) THEN
            RAISE EXCEPTION
                'downgrade refused: tenant % has product types that say whether they store data'
                ' (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - fixed names, no input


def upgrade() -> None:
    """The column, nullable: every type inherits until an admin sets it."""
    op.add_column(TABLE, sa.Column("holds_data", sa.Boolean(), nullable=True))


def downgrade() -> None:
    """Refused while any type has set it (rule 5h); else the column goes."""
    op.execute(_REFUSE_IF_SET)
    op.drop_column(TABLE, "holds_data")
