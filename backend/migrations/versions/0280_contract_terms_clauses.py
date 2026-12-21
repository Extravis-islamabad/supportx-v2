"""WP-065, DIBPL Annexure B item 44: a contract's terms and its clauses, as their own fields.

Two rich-text fields on `contracts`, sanitised on the server (nh3's allow-list, app/shared/
richtext.py) before they are stored: `terms` (the terms and conditions) and `clauses` (specific
clauses, e.g. liability, termination, SLA). Expand only: nullable, no data step. A length check
bounds each (the cleaned HTML).

**Downgrade:** refused while any tenant has a contract with either filled in (rule 5h: text people
wrote); else the columns go.

Revision ID: 0280
Revises: 0277 (main's head now; re-pointed onto 0278 at its queue turn)
Created: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0280"
down_revision: str | None = "0277"  # main's head now; re-pointed onto 0278 at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "contracts"
RICH_MAX = 50_000
FIELDS = ("terms", "clauses")

_REFUSE_IF_FILLED = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM {TABLE} WHERE terms IS NOT NULL OR clauses IS NOT NULL) THEN
            RAISE EXCEPTION
                'downgrade refused: tenant % has contract terms or clauses (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - a fixed table name, no input


def upgrade() -> None:
    """The two columns and their length checks."""
    for name in FIELDS:
        op.add_column(TABLE, sa.Column(name, sa.Text(), nullable=True))
        op.create_check_constraint(
            op.f(f"ck_{TABLE}_{name}_length"),
            TABLE,
            f"{name} IS NULL OR length({name}) <= {RICH_MAX}",
        )


def downgrade() -> None:
    """Refused while filled in (rule 5h); else the columns go."""
    op.execute(_REFUSE_IF_FILLED)
    for name in FIELDS:
        op.drop_constraint(op.f(f"ck_{TABLE}_{name}_length"), TABLE, type_="check")
        op.drop_column(TABLE, name)
