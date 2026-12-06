"""Who may see and request a catalog item or a category's items (REQ-CAT-015), 0224.

Expand only, no data step: a target with no rule is open to everyone, as before.

- `catalog_audience_rules` (RLS): include or exclude rules on an item or a category, naming a
  site, department, group, role or person. The application role may read, add and soft-delete
  rows (an edit replaces the list).

The downgrade stops (rule 5h) while any tenant has a live rule, as dropping the table would open
those items to everyone; otherwise it drops the table.

Revision ID: 0224
Revises: 0225 (main's head at its queue turn)
Created: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

revision: str = "0224"
down_revision: str | None = "0225"  # main's head at its queue turn (0222 → 0225 → 0224)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "catalog_audience_rules"

GUARD = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM {TABLE} WHERE deleted_at IS NULL) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % limits catalog items to audiences;'
                ' dropping the rules would open them to everyone (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - a fixed table name, no input


def upgrade() -> None:
    """The rule table, its checks and indexes, RLS and the app role's grants."""
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("target_kind", sa.String(10), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column("effect", sa.String(10), nullable=False),
        sa.Column("principal_kind", sa.String(12), nullable=False),
        sa.Column("principal_id", sa.Uuid(), nullable=False),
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
        sa.CheckConstraint(
            "target_kind IN ('item', 'category')",
            name=op.f("ck_catalog_audience_rules_target_kind_code"),
        ),
        sa.CheckConstraint(
            "effect IN ('include', 'exclude')", name=op.f("ck_catalog_audience_rules_effect_code")
        ),
        sa.CheckConstraint(
            "principal_kind IN ('site', 'department', 'group', 'role', 'user')",
            name=op.f("ck_catalog_audience_rules_principal_kind_code"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{TABLE}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
    )
    op.create_index(
        "uq_catalog_audience_rules_rule",
        TABLE,
        ["tenant_id", "target_kind", "target_id", "effect", "principal_kind", "principal_id"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_catalog_audience_rules_target",
        TABLE,
        ["tenant_id", "target_kind", "target_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    enable_tenant_rls(TABLE)
    enable_actor_audit(TABLE)
    grant_app(TABLE, ("SELECT", "INSERT", "UPDATE"))


def downgrade() -> None:
    """Back to before (stops while any tenant has a live rule)."""
    op.execute(GUARD)
    op.drop_index("ix_catalog_audience_rules_target", table_name=TABLE)
    op.drop_index("uq_catalog_audience_rules_rule", table_name=TABLE)
    op.drop_table(TABLE)
