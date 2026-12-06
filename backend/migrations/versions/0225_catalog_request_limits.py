"""Request limits per catalog item (REQ-CAT-022), 0225.

Expand only: three nullable columns on catalog_items, no data step. An item may allow at most N
requests per person within D days; over it the request is refused (naming the earlier one) or
gets an extra approval stage. Both checks keep a limit whole (all three set, or none).

The downgrade stops (rule 5h) while any tenant has an item with a limit, as dropping the columns
would lift it silently; otherwise it drops them.

Revision ID: 0225
Revises: 0222
Created: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0225"
down_revision: str | None = "0222"  # main's head when written; re-pointed at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "catalog_items"

GUARD = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM catalog_items WHERE request_limit IS NOT NULL) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has catalog items with request limits;'
                ' dropping them would lift the limits (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def upgrade() -> None:
    """The three columns and their checks."""
    op.add_column(TABLE, sa.Column("request_limit", sa.Integer(), nullable=True))
    op.add_column(TABLE, sa.Column("request_limit_days", sa.Integer(), nullable=True))
    op.add_column(TABLE, sa.Column("over_limit", sa.String(20), nullable=True))
    op.create_check_constraint(
        "request_limit_whole",
        TABLE,
        "(request_limit IS NULL) = (request_limit_days IS NULL)"
        " AND (request_limit IS NULL) = (over_limit IS NULL)",
    )
    op.create_check_constraint(
        "request_limit_range",
        TABLE,
        "request_limit IS NULL OR (request_limit BETWEEN 1 AND 100"
        " AND request_limit_days BETWEEN 1 AND 3650"
        " AND over_limit IN ('refuse', 'extra_approval'))",
    )


def downgrade() -> None:
    """Back to before (stops while any item has a limit)."""
    op.execute(GUARD)
    op.drop_constraint("request_limit_range", TABLE, type_="check")
    op.drop_constraint("request_limit_whole", TABLE, type_="check")
    op.drop_column(TABLE, "over_limit")
    op.drop_column(TABLE, "request_limit_days")
    op.drop_column(TABLE, "request_limit")
