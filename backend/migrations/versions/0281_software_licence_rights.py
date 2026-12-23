"""WP-065 L5: a licence's downgrade rights (REQ-SAM-014).

`software_licence_rights`: the other titles a licence may also cover (earlier versions, or
other titles its terms allow). An allocation through a right takes one seat of the licence's
own cap, and counts as "allocated to downgrades". One row per licence and title, unique per
tenant; soft delete only; RLS forced, actor audit, as 0254.

Revision ID: 0281
Revises: 0255 (L4; re-pointed to main's head at its queue turn)
Created: 2026-12-21
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

revision: str = "0281"
down_revision: str | None = "0255"  # L4; main's head at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RIGHTS = "software_licence_rights"


def _record_columns() -> list[sa.Column[Any]]:  # Any: columns of several SQL types
    """Id, tenant, version, the audit columns and soft delete (`TenantEntity`)."""
    return [
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def _tenant_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["tenant_id"], ["tenants.id"], name=f"fk_{table}_tenant_id_tenants", ondelete="RESTRICT"
    )


def _same_tenant(table: str, column: str, target: str, name: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["tenant_id", column],
        [f"{target}.tenant_id", f"{target}.id"],
        name=f"fk_{table}_{name}",
        ondelete="RESTRICT",
    )


def _secure(table: str) -> None:
    enable_tenant_rls(table)
    grant_app(table, ("SELECT", "INSERT", "UPDATE"))
    enable_actor_audit(table)


def upgrade() -> None:
    """The rights table."""
    op.create_table(
        RIGHTS,
        *_record_columns(),
        sa.Column("licence_id", sa.Uuid(), nullable=False),
        sa.Column("title_id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=f"pk_{RIGHTS}"),
        _tenant_fk(RIGHTS),
        _same_tenant(RIGHTS, "licence_id", "software_licences", "licence"),
        _same_tenant(RIGHTS, "title_id", "software_titles", "title"),
        sa.CheckConstraint("version >= 1", name=f"ck_{RIGHTS}_version_positive"),
    )
    op.create_index(f"ix_{RIGHTS}_tenant_id_id", RIGHTS, ["tenant_id", "id"], unique=True)
    op.create_index(
        f"uq_{RIGHTS}_live",
        RIGHTS,
        ["tenant_id", "licence_id", "title_id"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(f"ix_{RIGHTS}_title", RIGHTS, ["tenant_id", "title_id"])
    _secure(RIGHTS)


def downgrade() -> None:
    """Refuse while any tenant has a downgrade right (rule 5h); else drop."""
    conn = op.get_bind()
    for tenant in conn.execute(sa.text("SELECT audit_tenant_ids()")).scalars().all():
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        held = conn.execute(
            sa.text("SELECT count(*) FROM software_licence_rights WHERE tenant_id = :t"),
            {"t": str(tenant)},
        ).scalar_one()
        if held:
            msg = f"0281 downgrade refused: tenant {tenant} has {held} licence downgrade rights"
            raise RuntimeError(msg)
    op.drop_table(RIGHTS)
