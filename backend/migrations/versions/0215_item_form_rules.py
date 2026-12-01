"""Item form sections and form rules (WP-047b S2a; REQ-CAT-011), 0215.

Expand only, no data step. On `catalog_items`:
- `form_sections`: the form's titled parts (at most 10), each `{key, label, help}`; a question
  names its section in the existing `questions` JSON;
- `form_rules`: the shared form-rule engine's rules (app/shared/form_rules.py, at most 50) over
  the answers and the quantity, enforced in the browser and on the server.

Both default to an empty array, so every item keeps its form unchanged. Reversible; RLS
unchanged (an existing table).

Revision ID: 0215
Revises: 0205
Created: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0215"
# On main's head 0205; re-pointed at its queue turn (0210-0214 are queued before it).
down_revision: str | None = "0205"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ITEMS = "catalog_items"


def upgrade() -> None:
    """Add the two JSONB arrays with their size checks."""
    for column in ("form_sections", "form_rules"):
        op.add_column(
            ITEMS,
            sa.Column(column, postgresql.JSONB(), server_default="[]", nullable=False),
        )
    op.create_check_constraint(
        op.f("ck_catalog_items_form_arrays"),
        ITEMS,
        "jsonb_typeof(form_sections) = 'array' AND jsonb_array_length(form_sections) <= 10"
        " AND jsonb_typeof(form_rules) = 'array' AND jsonb_array_length(form_rules) <= 50",
    )


def downgrade() -> None:
    """Back to before (the columns hold only what this added)."""
    op.drop_constraint(op.f("ck_catalog_items_form_arrays"), ITEMS, type_="check")
    for column in ("form_rules", "form_sections"):
        op.drop_column(ITEMS, column)
