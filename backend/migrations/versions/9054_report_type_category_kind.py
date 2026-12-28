"""BID-054: a product type's category and kind, readable by reports.

PLACEHOLDER NUMBER: 9054 until the coordinator books the real one at its migration turn; then
the file, `revision` and the tests' constant are renamed and `down_revision` re-pointed.

Reports run as the reporting role, which reads product types only through the tree view (0234):
its id and parent. The asset source's "Type category" (IT / non-IT, D-141) and "Type kind"
(asset, component, consumable) groupings need two more of the type's columns, so the view gains
them at its end (CREATE OR REPLACE keeps its grants). Codes only, nothing about a person or money.
Down: the view as 0234 made it, granted again.

Revision ID: 9054
Revises: 0295 (main's head when written)
Created: 2026-12-29
"""

from collections.abc import Sequence

from alembic import op

from migrations.helpers import grant_app, grant_report, revoke_report

revision: str = "9054"
down_revision: str | None = "0295"  # main's head when written (placeholder, re-pointed later)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

VIEW = "rpt_assets_product_type_tree"
# Each view in full (fixed text, no input), as 0234 wrote its own.
_WITH = """
    SELECT t.tenant_id, t.id, t.parent_id, t.category, t.kind
    FROM asset_product_types t
    WHERE t.tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
"""
_BEFORE = """
    SELECT t.tenant_id, t.id, t.parent_id
    FROM asset_product_types t
    WHERE t.tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
"""


def upgrade() -> None:
    """The view gains the type's category and kind (appended: its grants stay)."""
    op.execute(f"CREATE OR REPLACE VIEW {VIEW} WITH (security_barrier) AS {_WITH}")


def downgrade() -> None:
    """Back to 0234's view: columns can't be dropped in place, so it is made again."""
    revoke_report(VIEW)
    op.execute(f"DROP VIEW {VIEW}")
    op.execute(f"CREATE VIEW {VIEW} WITH (security_barrier) AS {_BEFORE}")
    grant_report(VIEW)
    grant_app(VIEW, ("SELECT",))
