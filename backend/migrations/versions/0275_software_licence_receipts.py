"""WP-065 L3: a licence remembers the purchase order receipt that made it (REQ-SAM-010 AC3).

`software_licences.receipt_key`: the receipt's ID, set only on licences procurement's receiving
made (lane B's B3, in its own transaction). One receipt can hold several software lines, so the
key is the receipt AND the line (lane B's #1006 review): unique per tenant among the licences
that have one, so a receipt line reaching assets twice can never make two licences, and two lines
of one receipt each make their own. Expand only: nullable, no data
step (every licence so far was added by hand). The table already forces RLS.

Revision ID: 0275
Revises: 0254 (main's head now; re-pointed to main's head at its queue turn)
Created: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0275"
down_revision: str | None = "0254"  # main's head now; re-pointed at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "software_licences"
INDEX = "uq_software_licences_tenant_receipt_key"


def upgrade() -> None:
    """The column and its partial unique index (tenant first)."""
    op.add_column(TABLE, sa.Column("receipt_key", sa.String(length=64), nullable=True))
    op.create_index(
        INDEX,
        TABLE,
        ["tenant_id", "receipt_key", "purchase_order_line_id"],
        unique=True,
        postgresql_where=sa.text("receipt_key IS NOT NULL"),
    )


def downgrade() -> None:
    """Refuse while any tenant has a licence a receipt made (rule 5h); else drop the column."""
    conn = op.get_bind()
    for tenant in conn.execute(sa.text("SELECT audit_tenant_ids()")).scalars().all():
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        held = conn.execute(
            sa.text(
                "SELECT count(*) FROM software_licences"
                " WHERE tenant_id = :t AND receipt_key IS NOT NULL"
            ),
            {"t": str(tenant)},
        ).scalar_one()
        if held:
            msg = f"0275 downgrade refused: tenant {tenant} has {held} licences made by a receipt"
            raise RuntimeError(msg)
    op.drop_index(INDEX, table_name=TABLE)
    op.drop_column(TABLE, "receipt_key")
