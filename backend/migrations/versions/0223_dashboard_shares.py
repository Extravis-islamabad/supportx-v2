"""Dashboards shared by role, group and user, with view or edit rights (REQ-DSH-027), 0223.

Expand (architecture.md §14.3); the contract that drops the old columns comes later:

- `dashboard_shares` (RLS): one row per principal of a dashboard, `everyone` (view only, no
  ID), a `role`, a support `group` or a `user`, each with `view` or `edit`. The source of truth
  for who sees and edits a user-made dashboard.
- Data step, once per tenant with app.tenant_id set (business tables force RLS; see 0023):
  `dashboards.shared` becomes an everyone/view share, `dashboards.group_id` a group/view share.
- `dashboards.shared` and `group_id` stay, kept in step by the application until the contract:
  shared = an everyone share exists; group_id = the one group share when it is the only one and
  nothing is shared with everyone, else NULL.

The downgrade stops (rule 5h) while any share exists that the old columns cannot express: a role
or user share, an edit right, or more than one group, or a group beside everyone. Otherwise the
old columns already say the same, and the table goes.

Revision ID: 0223
Revises: 0237 (main's head at its queue turn; written on 0222)
Created: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

revision: str = "0223"
down_revision: str | None = "0237"  # main's head at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "dashboard_shares"

_PER_TENANT = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        STATEMENTS
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""

# Today's sharing, as shares (uuidv7-like IDs are not needed for a one-off copy: gen_random_uuid).
_COPY = """
        INSERT INTO dashboard_shares
            (id, tenant_id, dashboard_id, principal_kind, principal_id, access, created_by,
             updated_by)
        SELECT gen_random_uuid(), d.tenant_id, d.id, 'everyone', NULL, 'view', d.owner_id,
               d.owner_id
        FROM dashboards d WHERE d.shared AND d.deleted_at IS NULL;
        INSERT INTO dashboard_shares
            (id, tenant_id, dashboard_id, principal_kind, principal_id, access, created_by,
             updated_by)
        SELECT gen_random_uuid(), d.tenant_id, d.id, 'group', d.group_id, 'view', d.owner_id,
               d.owner_id
        FROM dashboards d WHERE d.group_id IS NOT NULL AND d.deleted_at IS NULL;
"""

_REFUSE = """
        IF EXISTS (
            SELECT 1 FROM dashboard_shares
            WHERE deleted_at IS NULL AND (principal_kind IN ('role', 'user') OR access = 'edit')
        ) OR EXISTS (
            SELECT dashboard_id FROM dashboard_shares
            WHERE deleted_at IS NULL AND principal_kind IN ('group', 'everyone')
            GROUP BY dashboard_id HAVING count(*) > 1
        ) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has dashboard shares the shared flag and'
                ' group cannot express (role, user, edit, or several) (rule 5h)',
                current_setting('app.tenant_id');
        END IF;
"""


def upgrade() -> None:
    """The share table, its checks and indexes, RLS, grants, and today's sharing copied in."""
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("dashboard_id", sa.Uuid(), nullable=False),
        sa.Column("principal_kind", sa.String(10), nullable=False),
        sa.Column("principal_id", sa.Uuid(), nullable=True),
        sa.Column("access", sa.String(10), nullable=False),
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
            "principal_kind IN ('everyone', 'role', 'group', 'user')",
            name=op.f("ck_dashboard_shares_principal_kind_code"),
        ),
        sa.CheckConstraint(
            "access IN ('view', 'edit')", name=op.f("ck_dashboard_shares_access_code")
        ),
        sa.CheckConstraint(
            "(principal_kind = 'everyone') = (principal_id IS NULL)",
            name=op.f("ck_dashboard_shares_principal_id_present"),
        ),
        sa.CheckConstraint(
            "principal_kind <> 'everyone' OR access = 'view'",
            name=op.f("ck_dashboard_shares_everyone_views_only"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{TABLE}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "dashboard_id"],
            ["dashboards.tenant_id", "dashboards.id"],
            name="fk_dashboard_shares_dashboard",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
    )
    op.create_index(
        "uq_dashboard_shares_principal",
        TABLE,
        ["tenant_id", "dashboard_id", "principal_kind", "principal_id"],
        unique=True,
        postgresql_nulls_not_distinct=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_dashboard_shares_principal",
        TABLE,
        ["tenant_id", "principal_kind", "principal_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    enable_tenant_rls(TABLE)
    enable_actor_audit(TABLE)
    grant_app(TABLE, ("SELECT", "INSERT", "UPDATE"))
    op.execute(_PER_TENANT.replace("STATEMENTS", _COPY))


def downgrade() -> None:
    """Back to the shared flag and group (stops while a share cannot be expressed by them)."""
    op.execute(_PER_TENANT.replace("STATEMENTS", _REFUSE))
    op.drop_index("ix_dashboard_shares_principal", table_name=TABLE)
    op.drop_index("uq_dashboard_shares_principal", table_name=TABLE)
    op.drop_table(TABLE)
