"""WP-065 (DIBPL Annexure B item 24): a software licence can hold documents.

The licence agreement and its terms and conditions, uploaded through the shared files service:
`file_links.owner_type` gains 'software_licence' (the check as 0220 left it, plus the new
type). The files tables already force RLS. The downgrade is refused while any tenant has a file
linked to a licence (rule 5h), else the check goes back.

Revision ID: 0279
Revises: 0276 (main's head now; re-pointed to main's head at its queue turn)
Created: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0279"
down_revision: str | None = "0276"  # main's head at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "file_links"
CHECK = "ck_file_links_owner_type"
OWNER_TYPES_BEFORE = (
    "owner_type IN ('work_item', 'conversation_entry', 'draft', 'branding', 'kb_article',"
    " 'asset_disposal', 'asset', 'kb_import')"
)
OWNER_TYPES_AFTER = (
    "owner_type IN ('work_item', 'conversation_entry', 'draft', 'branding', 'kb_article',"
    " 'asset_disposal', 'asset', 'kb_import', 'software_licence')"
)


def upgrade() -> None:
    """The wider check."""
    op.drop_constraint(op.f(CHECK), TABLE, type_="check")
    op.create_check_constraint(op.f(CHECK), TABLE, OWNER_TYPES_AFTER)


def downgrade() -> None:
    """Refuse while any tenant has a licence's file (rule 5h); else the check as before."""
    conn = op.get_bind()
    for tenant in conn.execute(sa.text("SELECT audit_tenant_ids()")).scalars().all():
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        held = conn.execute(
            sa.text(
                "SELECT count(*) FROM file_links"
                " WHERE tenant_id = :t AND owner_type = 'software_licence'"
            ),
            {"t": str(tenant)},
        ).scalar_one()
        if held:
            msg = f"0279 downgrade refused: tenant {tenant} has {held} files on software licences"
            raise RuntimeError(msg)
    op.drop_constraint(op.f(CHECK), TABLE, type_="check")
    op.create_check_constraint(op.f(CHECK), TABLE, OWNER_TYPES_BEFORE)
