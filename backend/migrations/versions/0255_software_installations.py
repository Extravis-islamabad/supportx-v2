"""WP-065 L4: installations of software titles and licence allocations (REQ-SAM-005, -013).

`software_installations`: a title on an asset, from an import or added by hand (`source`). An
installation is never refused for want of a seat; without one it stays unallocated, and L5
counts it as over-deployed (the coordinator, 2026-12-21). One live installation per asset,
title and title version (the row's own `version` is its edit counter); `uninstalled_at` ends it. `licence_key_hint` keeps at most the last four
characters, never a key.

`software_allocations`: a licence given to an installation (computer-tracked) or a person
(user-tracked), exactly one of the two. `released_at` ends it, with the reason. One live
allocation per installation (whichever licence), and per licence and person. The cap itself
(REQ-SAM-013 AC2) is the service's, under the licence's row lock.

RLS forced, actor audit, and no DELETE grant (soft delete), as 0254.

Revision ID: 0255
Revises: 0276 (main's head now; re-pointed to main's head at its queue turn)
Created: 2026-12-21
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

revision: str = "0255"
down_revision: str | None = "0276"  # main's head at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INSTALLATIONS = "software_installations"
ALLOCATIONS = "software_allocations"
SOURCES = "'manual', 'import'"
REASONS = "'uninstalled', 'by_hand', 'moved'"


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
    """The installations, then the allocations."""
    op.create_table(
        INSTALLATIONS,
        *_record_columns(),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("title_id", sa.Uuid(), nullable=False),
        sa.Column("title_version", sa.String(length=100), nullable=True),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("source", sa.String(length=10), nullable=False),
        sa.Column("licence_key_hint", sa.String(length=4), nullable=True),
        sa.Column("installed_on", sa.Date(), nullable=True),
        sa.Column("uninstalled_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=f"pk_{INSTALLATIONS}"),
        _tenant_fk(INSTALLATIONS),
        _same_tenant(INSTALLATIONS, "asset_id", "assets", "asset"),
        _same_tenant(INSTALLATIONS, "title_id", "software_titles", "title"),
        sa.CheckConstraint(f"source IN ({SOURCES})", name=f"ck_{INSTALLATIONS}_source"),
        sa.CheckConstraint("version >= 1", name=f"ck_{INSTALLATIONS}_version_positive"),
    )
    op.create_index(
        f"ix_{INSTALLATIONS}_tenant_id_id", INSTALLATIONS, ["tenant_id", "id"], unique=True
    )
    op.create_index(
        f"uq_{INSTALLATIONS}_live",
        INSTALLATIONS,
        ["tenant_id", "asset_id", "title_id", sa.text("coalesce(title_version, '')")],
        unique=True,
        postgresql_where=sa.text("uninstalled_at IS NULL AND deleted_at IS NULL"),
    )
    op.create_index(f"ix_{INSTALLATIONS}_title", INSTALLATIONS, ["tenant_id", "title_id"])
    op.create_index(f"ix_{INSTALLATIONS}_asset", INSTALLATIONS, ["tenant_id", "asset_id"])
    _secure(INSTALLATIONS)

    op.create_table(
        ALLOCATIONS,
        *_record_columns(),
        sa.Column("licence_id", sa.Uuid(), nullable=False),
        sa.Column("installation_id", sa.Uuid(), nullable=True),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("release_reason", sa.String(length=20), nullable=True),
        sa.PrimaryKeyConstraint("id", name=f"pk_{ALLOCATIONS}"),
        _tenant_fk(ALLOCATIONS),
        _same_tenant(ALLOCATIONS, "licence_id", "software_licences", "licence"),
        _same_tenant(ALLOCATIONS, "installation_id", INSTALLATIONS, "installation"),
        sa.CheckConstraint(
            "(installation_id IS NULL) <> (user_id IS NULL)", name=f"ck_{ALLOCATIONS}_one_target"
        ),
        sa.CheckConstraint(
            f"release_reason IS NULL OR release_reason IN ({REASONS})",
            name=f"ck_{ALLOCATIONS}_release_reason",
        ),
        sa.CheckConstraint(
            "(released_at IS NULL) = (release_reason IS NULL)", name=f"ck_{ALLOCATIONS}_released"
        ),
        sa.CheckConstraint("version >= 1", name=f"ck_{ALLOCATIONS}_version_positive"),
    )
    op.create_index(f"ix_{ALLOCATIONS}_tenant_id_id", ALLOCATIONS, ["tenant_id", "id"], unique=True)
    live = sa.text("released_at IS NULL AND deleted_at IS NULL")
    op.create_index(
        f"uq_{ALLOCATIONS}_live_installation",
        ALLOCATIONS,
        # One seat per installation, from any licence (lane B's #1016 review).
        ["tenant_id", "installation_id"],
        unique=True,
        postgresql_where=sa.text(
            "installation_id IS NOT NULL AND released_at IS NULL AND deleted_at IS NULL"
        ),
    )
    op.create_index(
        f"uq_{ALLOCATIONS}_live_user",
        ALLOCATIONS,
        ["tenant_id", "licence_id", "user_id"],
        unique=True,
        postgresql_where=sa.text(
            "user_id IS NOT NULL AND released_at IS NULL AND deleted_at IS NULL"
        ),
    )
    op.create_index(
        f"ix_{ALLOCATIONS}_live_licence",
        ALLOCATIONS,
        ["tenant_id", "licence_id"],
        postgresql_where=live,
    )
    op.create_index(f"ix_{ALLOCATIONS}_installation", ALLOCATIONS, ["tenant_id", "installation_id"])
    _secure(ALLOCATIONS)


def downgrade() -> None:
    """Refuse while any tenant has an installation or an allocation (rule 5h); else drop."""
    conn = op.get_bind()
    for tenant in conn.execute(sa.text("SELECT audit_tenant_ids()")).scalars().all():
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        held = conn.execute(
            sa.text(
                "SELECT (SELECT count(*) FROM software_installations WHERE tenant_id = :t)"
                " + (SELECT count(*) FROM software_allocations WHERE tenant_id = :t)"
            ),
            {"t": str(tenant)},
        ).scalar_one()
        if held:
            msg = f"0255 downgrade refused: tenant {tenant} has {held} installation records"
            raise RuntimeError(msg)
    op.drop_table(ALLOCATIONS)
    op.drop_table(INSTALLATIONS)
