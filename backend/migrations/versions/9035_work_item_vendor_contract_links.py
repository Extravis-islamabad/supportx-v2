"""Vendors and contracts linked to work items (BID-035), PLACEHOLDER 9035.

PLACEHOLDER NUMBER: booked with the coordinator at its turn (after 9 Jan); `down_revision` moves
to the head then.

Two link tables beside `work_item_assets` (0127) and `work_item_cis`, the same shape: IDs only,
no foreign key to procurement (CLAUDE.md rule e), a partial unique index on the live link per
pair, an index by vendor or contract for the "tickets on this vendor" reads, RLS, actor audit,
and no DELETE for the app (an unlink soft-deletes). The downgrade stops while any tenant has a
link (rule 5h), as 0127's does.

Revision ID: 9035 (placeholder)
Revises: 0295 (main's head; re-pointed at its turn)
Created: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

revision: str = "9035"
down_revision: str | None = "0295"  # main's head; PLACEHOLDER, re-pointed at its turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (table, the linked record's column, index prefix)
TABLES = (
    ("work_item_vendors", "vendor_id", "wiv", "vendor"),
    ("work_item_contracts", "contract_id", "wic", "contract"),
)

GUARD = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM work_item_vendors) OR EXISTS (SELECT 1 FROM work_item_contracts)
        THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has linked vendors or contracts (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def _table(table: str, column: str, prefix: str, noun: str) -> None:
    op.create_table(
        table,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("work_item_id", sa.Uuid(), nullable=False),
        sa.Column(column, sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(20), server_default="ui", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{table}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "work_item_id"],
            ["work_items.tenant_id", "work_items.id"],
            name=op.f(f"fk_{table}_work_item"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
    )
    op.create_index(
        f"uq_{prefix}_tenant_item_{noun}",
        table,
        ["tenant_id", "work_item_id", column],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        f"ix_{prefix}_tenant_{noun}",
        table,
        ["tenant_id", column, "work_item_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    enable_tenant_rls(table)
    enable_actor_audit(table)
    grant_app(table, ("SELECT", "INSERT", "UPDATE"))


def upgrade() -> None:
    """The two link tables."""
    for table, column, prefix, noun in TABLES:
        _table(table, column, prefix, noun)


def downgrade() -> None:
    """Drop them while no tenant has a link (stops otherwise)."""
    op.execute(GUARD)
    for table, _, _, _ in reversed(TABLES):
        op.drop_table(table)
