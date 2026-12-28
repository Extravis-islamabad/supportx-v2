"""WP-065 (DIBPL Annexure B item 44): a contract can hold documents.

The agreement and its signed copies, uploaded through the shared files service:
`file_links.owner_type` gains 'contract' (the check as 0279 left it, plus the new type). The
files tables already force RLS. The downgrade is refused while any tenant has a file linked to a
contract (rule 5h), else the check goes back.

Revision ID: 0284
Revises: 0282 (main's head; re-pointed to main's head at its queue turn)
Created: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0284"
down_revision: str | None = "0282"  # main's head at its queue turn (12-24, after #988 and L6)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "file_links"
CHECK = "ck_file_links_owner_type"
OWNER_TYPES_BEFORE = (
    "owner_type IN ('work_item', 'conversation_entry', 'draft', 'branding', 'kb_article',"
    " 'asset_disposal', 'asset', 'kb_import', 'software_licence', 'import_run')"
)
OWNER_TYPES_AFTER = (
    "owner_type IN ('work_item', 'conversation_entry', 'draft', 'branding', 'kb_article',"
    " 'asset_disposal', 'asset', 'kb_import', 'software_licence', 'import_run', 'contract')"
)


def upgrade() -> None:
    """The wider check."""
    op.drop_constraint(op.f(CHECK), TABLE, type_="check")
    op.create_check_constraint(op.f(CHECK), TABLE, OWNER_TYPES_AFTER)


def downgrade() -> None:
    """Refuse while any tenant has a contract's file (rule 5h); else the check as before."""
    conn = op.get_bind()
    for tenant in conn.execute(sa.text("SELECT audit_tenant_ids()")).scalars().all():
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        held = conn.execute(
            sa.text(
                "SELECT count(*) FROM file_links WHERE tenant_id = :t AND owner_type = 'contract'"
            ),
            {"t": str(tenant)},
        ).scalar_one()
        if held:
            msg = f"0284 downgrade refused: tenant {tenant} has {held} files on contracts"
            raise RuntimeError(msg)
    op.drop_constraint(op.f(CHECK), TABLE, type_="check")
    op.create_check_constraint(op.f(CHECK), TABLE, OWNER_TYPES_BEFORE)
