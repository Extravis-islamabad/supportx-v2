"""WP-065 L1: the software catalogue (REQ-SAM-001..004; DIBPL ITAM bid, D-227).

Every software title the tenant knows, from imports (later slices) and by hand, with its
manufacturer, category and type. Licences (L2, 0254) and installations (L4, 0255) hang off titles.

- `software_manufacturers`: name (unique per tenant among live rows, case-insensitive), display
  name, description; `merged_into_id` once merged into another (REQ-SAM-003 AC1).
- `software_categories`: name (unique per tenant among live rows), description.
- `software_types`: a type keeps one fixed meaning (`meaning`: managed, prohibited, freeware,
  shareware, excluded, unidentified; REQ-SAM-002). The six built-in ones (`system`, no name: the
  screen shows the meaning's label) are seeded by the service the first time a tenant needs
  them, one per meaning, so no data step here.
- `software_titles`: name, version, manufacturer, category, type, suite flag, description, cost
  (money: shown only with `assets.view_financials`, D-164). Versions of one title group under
  (manufacturer, name) in queries (REQ-SAM-001 AC3).
- `software_suite_members`: a suite's member titles (REQ-SAM-004).

Same-tenant foreign keys throughout (a foreign key ignores RLS; lane B, as 0250). RLS forced on
every table, actor audit, and no DELETE grant on the record tables (soft delete).

Revision ID: 0253
Revises: 0244 (main's head today; re-pointed to main's head at its queue turn)
Created: 2026-12-15
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

revision: str = "0253"
down_revision: str | None = "0244"  # main's head today; re-pointed at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MEANINGS = "'managed', 'prohibited', 'freeware', 'shareware', 'excluded', 'unidentified'"
TABLES = (
    "software_suite_members",
    "software_titles",
    "software_types",
    "software_categories",
    "software_manufacturers",
)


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


def _keyed(table: str) -> None:
    """(tenant_id, id) unique: the target of same-tenant foreign keys."""
    op.create_index(f"ix_{table}_tenant_id_id", table, ["tenant_id", "id"], unique=True)


def _secure(table: str, grants: tuple[str, ...]) -> None:
    enable_tenant_rls(table)
    grant_app(table, grants)
    enable_actor_audit(table)


def upgrade() -> None:
    """The five catalogue tables."""
    op.create_table(
        "software_manufacturers",
        *_record_columns(),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("display_name", sa.String(length=200), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("merged_into_id", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_software_manufacturers"),
        _tenant_fk("software_manufacturers"),
        sa.CheckConstraint(
            "char_length(btrim(name)) > 0", name="ck_software_manufacturers_name_set"
        ),
        sa.CheckConstraint("version >= 1", name="ck_software_manufacturers_version_positive"),
    )
    _keyed("software_manufacturers")
    op.create_foreign_key(
        "fk_software_manufacturers_merged_into",
        "software_manufacturers",
        "software_manufacturers",
        ["tenant_id", "merged_into_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "uq_software_manufacturers_tenant_name",
        "software_manufacturers",
        ["tenant_id", sa.text("lower(name)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL AND merged_into_id IS NULL"),
    )
    _secure("software_manufacturers", ("SELECT", "INSERT", "UPDATE"))

    op.create_table(
        "software_categories",
        *_record_columns(),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_software_categories"),
        _tenant_fk("software_categories"),
        sa.CheckConstraint("char_length(btrim(name)) > 0", name="ck_software_categories_name_set"),
        sa.CheckConstraint("version >= 1", name="ck_software_categories_version_positive"),
    )
    _keyed("software_categories")
    op.create_index(
        "uq_software_categories_tenant_name",
        "software_categories",
        ["tenant_id", sa.text("lower(name)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    _secure("software_categories", ("SELECT", "INSERT", "UPDATE"))

    op.create_table(
        "software_types",
        *_record_columns(),
        sa.Column("name", sa.String(length=200), nullable=True),
        sa.Column("meaning", sa.String(length=20), nullable=False),
        sa.Column("system", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_software_types"),
        _tenant_fk("software_types"),
        sa.CheckConstraint(f"meaning IN ({MEANINGS})", name="ck_software_types_meaning_code"),
        # A built-in type is named by its meaning's label; an admin's own type has a name.
        sa.CheckConstraint(
            "system OR char_length(btrim(coalesce(name, ''))) > 0",
            name="ck_software_types_named",
        ),
        sa.CheckConstraint("version >= 1", name="ck_software_types_version_positive"),
    )
    _keyed("software_types")
    # One built-in type per meaning: the seed's guard (insert, on conflict nothing).
    op.create_index(
        "uq_software_types_tenant_system_meaning",
        "software_types",
        ["tenant_id", "meaning"],
        unique=True,
        postgresql_where=sa.text("system"),
    )
    op.create_index(
        "uq_software_types_tenant_name",
        "software_types",
        ["tenant_id", sa.text("lower(name)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL AND name IS NOT NULL"),
    )
    _secure("software_types", ("SELECT", "INSERT", "UPDATE"))

    op.create_table(
        "software_titles",
        *_record_columns(),
        sa.Column("name", sa.String(length=300), nullable=False),
        sa.Column("version_label", sa.String(length=100), nullable=True),
        sa.Column("manufacturer_id", sa.Uuid(), nullable=True),
        sa.Column("category_id", sa.Uuid(), nullable=True),
        sa.Column("type_id", sa.Uuid(), nullable=False),
        sa.Column("is_suite", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("cost", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_software_titles"),
        _tenant_fk("software_titles"),
        _same_tenant(
            "software_titles", "manufacturer_id", "software_manufacturers", "manufacturer"
        ),
        _same_tenant("software_titles", "category_id", "software_categories", "category"),
        _same_tenant("software_titles", "type_id", "software_types", "type"),
        sa.CheckConstraint("char_length(btrim(name)) > 0", name="ck_software_titles_name_set"),
        sa.CheckConstraint(
            "cost IS NULL OR cost >= 0", name="ck_software_titles_cost_not_negative"
        ),
        sa.CheckConstraint("version >= 1", name="ck_software_titles_version_positive"),
    )
    _keyed("software_titles")
    # One live title per (manufacturer, name, version); versions of a name group under it.
    op.create_index(
        "uq_software_titles_tenant_identity",
        "software_titles",
        [
            "tenant_id",
            sa.text("coalesce(manufacturer_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            sa.text("lower(name)"),
            sa.text("coalesce(lower(version_label), '')"),
        ],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_software_titles_tenant_type", "software_titles", ["tenant_id", "type_id", "id"]
    )
    op.create_index(
        "ix_software_titles_tenant_updated", "software_titles", ["tenant_id", "updated_at", "id"]
    )
    _secure("software_titles", ("SELECT", "INSERT", "UPDATE"))

    op.create_table(
        "software_suite_members",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("suite_id", sa.Uuid(), nullable=False),
        sa.Column("member_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint(
            "tenant_id", "suite_id", "member_id", name="pk_software_suite_members"
        ),
        _tenant_fk("software_suite_members"),
        _same_tenant("software_suite_members", "suite_id", "software_titles", "suite"),
        _same_tenant("software_suite_members", "member_id", "software_titles", "member"),
        sa.CheckConstraint("suite_id <> member_id", name="ck_software_suite_members_not_itself"),
    )
    op.create_index(
        "ix_software_suite_members_tenant_member",
        "software_suite_members",
        ["tenant_id", "member_id"],
    )
    # A membership is a link: added and removed, `created_by` set by the service (no actor-audit
    # trigger, which needs `updated_by`; as asset_group_members, 0113).
    enable_tenant_rls("software_suite_members")
    grant_app("software_suite_members", ("SELECT", "INSERT", "DELETE"))


def downgrade() -> None:
    """Refuse while any tenant has a title, manufacturer or category (rule 5h); else drop all.

    Built-in types alone are seeded rows, not anyone's work, so they go with their table.
    """
    conn = op.get_bind()
    tenants = conn.execute(sa.text("SELECT audit_tenant_ids()")).scalars().all()
    for tenant in tenants:
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        held = conn.execute(
            sa.text(
                "SELECT (SELECT count(*) FROM software_titles WHERE tenant_id = :t)"
                " + (SELECT count(*) FROM software_manufacturers WHERE tenant_id = :t)"
                " + (SELECT count(*) FROM software_categories WHERE tenant_id = :t)"
                " + (SELECT count(*) FROM software_types WHERE tenant_id = :t AND NOT system)"
            ),
            {"t": str(tenant)},
        ).scalar_one()
        if held:
            msg = f"0253 downgrade refused: tenant {tenant} has {held} software catalogue records"
            raise RuntimeError(msg)
    for table in TABLES:
        op.drop_table(table)
