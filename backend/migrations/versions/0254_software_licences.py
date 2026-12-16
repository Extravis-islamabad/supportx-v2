"""WP-065 L2: software licence types and licences (REQ-SAM-009..011; DIBPL ITAM bid, D-227).

- `software_licence_types`: what a type tracks (computer, user, or user or device), how many
  uses it allows (single, volume, unlimited, OEM, one per user, concurrent), whether it is
  perpetual and free, and its options (retail, volume agreement, ...). The 11 built-in types of
  Appendix A (`system`, a `code`, no name: the screen shows the code's label) are seeded by the
  service the first time a tenant needs them, so no data step here. An admin's own type may be
  tied to one manufacturer (`manufacturer_id`), or apply to all.
- `software_licences`: LIC-n, a title and a type, standard or upgrade (an upgrade names the
  licence it upgrades and adds no uses of its own, REQ-SAM-010 AC1), the quantity bought, the
  keys **sealed** (`keys_sealed`, the shared field cipher, ADR-050; only `key_count` is ever
  shown, REQ-SAM-011), renewal, dates, the purchase cost (money, D-164), and the links: vendor,
  site, department (purchased for), owner, cost centre (D-231), purchase order line, purchase
  order and contract. Those belong to other modules, so they carry no foreign key; the service
  checks each through its module's port on save.

Same-tenant foreign keys for the links inside assets (a foreign key ignores RLS; lane B, as
0250). RLS forced, actor audit, and no DELETE grant (soft delete).

Revision ID: 0254
Revises: 0253 (main's head today; re-pointed to main's head at its queue turn)
Created: 2026-12-16
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

revision: str = "0254"
down_revision: str | None = "0253"  # main's head today; re-pointed at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TYPES = "software_licence_types"
LICENCES = "software_licences"
TRACKED_BY = "'computer', 'user', 'user_or_device'"
ALLOWANCES = "'single', 'volume', 'unlimited', 'oem', 'per_user', 'concurrent'"
KINDS = "'standard', 'upgrade'"
RENEWALS = "'monthly', 'quarterly', 'half_yearly', 'annual', 'custom'"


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
    """The licence types and the licences."""
    op.create_table(
        TYPES,
        *_record_columns(),
        sa.Column("code", sa.String(length=40), nullable=True),
        sa.Column("name", sa.String(length=200), nullable=True),
        sa.Column("manufacturer_id", sa.Uuid(), nullable=True),
        sa.Column("tracked_by", sa.String(length=20), nullable=False),
        sa.Column("allowance", sa.String(length=20), nullable=False),
        sa.Column("perpetual", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("free", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "options",
            sa.dialects.postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("system", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=f"pk_{TYPES}"),
        _tenant_fk(TYPES),
        _same_tenant(TYPES, "manufacturer_id", "software_manufacturers", "manufacturer"),
        sa.CheckConstraint(f"tracked_by IN ({TRACKED_BY})", name=f"ck_{TYPES}_tracked_by"),
        sa.CheckConstraint(f"allowance IN ({ALLOWANCES})", name=f"ck_{TYPES}_allowance"),
        # A built-in type has a code and no name; an admin's own has a name and no code.
        sa.CheckConstraint(
            "(system AND code IS NOT NULL AND name IS NULL)"
            " OR (NOT system AND code IS NULL AND char_length(btrim(name)) > 0)",
            name=f"ck_{TYPES}_code_or_name",
        ),
        sa.CheckConstraint("jsonb_typeof(options) = 'array'", name=f"ck_{TYPES}_options"),
        sa.CheckConstraint("version >= 1", name=f"ck_{TYPES}_version_positive"),
    )
    op.create_index(f"ix_{TYPES}_tenant_id_id", TYPES, ["tenant_id", "id"], unique=True)
    # One built-in type per code: the seed's guard (insert, on conflict nothing).
    op.create_index(
        f"uq_{TYPES}_tenant_system_code",
        TYPES,
        ["tenant_id", "code"],
        unique=True,
        postgresql_where=sa.text("system"),
    )
    op.create_index(
        f"uq_{TYPES}_tenant_name",
        TYPES,
        [
            "tenant_id",
            sa.text("coalesce(manufacturer_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            sa.text("lower(name)"),
        ],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL AND name IS NOT NULL"),
    )
    _secure(TYPES)

    op.create_table(
        LICENCES,
        *_record_columns(),
        sa.Column("display_id", sa.String(length=20), nullable=False),
        sa.Column("title_id", sa.Uuid(), nullable=False),
        sa.Column("licence_type_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=10), server_default="standard", nullable=False),
        sa.Column("upgrades_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=200), nullable=True),
        sa.Column("option", sa.String(length=100), nullable=True),
        sa.Column("quantity", sa.Integer(), nullable=True),
        sa.Column("keys_sealed", sa.Text(), nullable=True),
        sa.Column("key_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("org_wide", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=True),
        sa.Column("renewal", sa.String(length=20), nullable=True),
        sa.Column("renewal_months", sa.Integer(), nullable=True),
        sa.Column("acquired_on", sa.Date(), nullable=True),
        sa.Column("expires_on", sa.Date(), nullable=True),
        sa.Column("purchase_cost", sa.Numeric(14, 2), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("vendor_id", sa.Uuid(), nullable=True),
        sa.Column("department_id", sa.Uuid(), nullable=True),
        sa.Column("owner_id", sa.Uuid(), nullable=True),
        sa.Column("cost_centre_id", sa.Uuid(), nullable=True),
        sa.Column("purchase_order_line_id", sa.Uuid(), nullable=True),
        sa.Column("purchase_order_id", sa.Uuid(), nullable=True),
        sa.Column("contract_id", sa.Uuid(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=f"pk_{LICENCES}"),
        _tenant_fk(LICENCES),
        _same_tenant(LICENCES, "title_id", "software_titles", "title"),
        _same_tenant(LICENCES, "licence_type_id", TYPES, "licence_type"),
        sa.CheckConstraint(f"kind IN ({KINDS})", name=f"ck_{LICENCES}_kind"),
        # REQ-SAM-010 AC1: an upgrade names the licence it upgrades; a standard one names none.
        sa.CheckConstraint(
            "(kind = 'upgrade') = (upgrades_id IS NOT NULL)", name=f"ck_{LICENCES}_upgrade_target"
        ),
        sa.CheckConstraint("upgrades_id IS DISTINCT FROM id", name=f"ck_{LICENCES}_not_self"),
        sa.CheckConstraint(
            "quantity IS NULL OR quantity BETWEEN 1 AND 10000000", name=f"ck_{LICENCES}_quantity"
        ),
        sa.CheckConstraint("key_count BETWEEN 0 AND 20", name=f"ck_{LICENCES}_key_count"),
        # The sealed keys are never plaintext: the shared field cipher's text form only.
        sa.CheckConstraint(
            "keys_sealed IS NULL OR keys_sealed LIKE 'sx2:%'", name=f"ck_{LICENCES}_keys_sealed"
        ),
        sa.CheckConstraint(
            f"renewal IS NULL OR renewal IN ({RENEWALS})", name=f"ck_{LICENCES}_renewal"
        ),
        sa.CheckConstraint(
            "(renewal = 'custom') = (renewal_months IS NOT NULL)"
            " AND (renewal_months IS NULL OR renewal_months BETWEEN 1 AND 120)",
            name=f"ck_{LICENCES}_renewal_months",
        ),
        sa.CheckConstraint(
            "expires_on IS NULL OR acquired_on IS NULL OR expires_on >= acquired_on",
            name=f"ck_{LICENCES}_dates",
        ),
        sa.CheckConstraint(
            "purchase_cost IS NULL OR purchase_cost >= 0", name=f"ck_{LICENCES}_cost"
        ),
        # A purchase order line always comes with its order (the port's answer, kept together).
        sa.CheckConstraint(
            "purchase_order_line_id IS NULL OR purchase_order_id IS NOT NULL",
            name=f"ck_{LICENCES}_po_line_has_po",
        ),
        sa.CheckConstraint("version >= 1", name=f"ck_{LICENCES}_version_positive"),
    )
    op.create_index(f"ix_{LICENCES}_tenant_id_id", LICENCES, ["tenant_id", "id"], unique=True)
    op.create_foreign_key(
        f"fk_{LICENCES}_upgrades",
        LICENCES,
        LICENCES,
        ["tenant_id", "upgrades_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        f"uq_{LICENCES}_tenant_display_id", LICENCES, ["tenant_id", "display_id"], unique=True
    )
    op.create_index(
        f"ix_{LICENCES}_title",
        LICENCES,
        ["tenant_id", "title_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(f"ix_{LICENCES}_type", LICENCES, ["tenant_id", "licence_type_id"])
    op.create_index(
        f"ix_{LICENCES}_expires",
        LICENCES,
        ["tenant_id", "expires_on"],
        postgresql_where=sa.text("deleted_at IS NULL AND expires_on IS NOT NULL"),
    )
    op.create_index(
        f"ix_{LICENCES}_purchase_order",
        LICENCES,
        ["tenant_id", "purchase_order_id"],
        postgresql_where=sa.text("deleted_at IS NULL AND purchase_order_id IS NOT NULL"),
    )
    op.create_index(
        f"ix_{LICENCES}_cost_centre",
        LICENCES,
        ["tenant_id", "cost_centre_id"],
        postgresql_where=sa.text("deleted_at IS NULL AND cost_centre_id IS NOT NULL"),
    )
    _secure(LICENCES)


def downgrade() -> None:
    """Refuse while any tenant has a licence or an own licence type (rule 5h); else drop.

    Built-in types alone are seeded rows, not anyone's work, so they go with their table.
    """
    conn = op.get_bind()
    for tenant in conn.execute(sa.text("SELECT audit_tenant_ids()")).scalars().all():
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        held = conn.execute(
            sa.text(
                "SELECT (SELECT count(*) FROM software_licences WHERE tenant_id = :t)"
                " + (SELECT count(*) FROM software_licence_types WHERE tenant_id = :t AND NOT system)"
            ),
            {"t": str(tenant)},
        ).scalar_one()
        if held:
            msg = f"0254 downgrade refused: tenant {tenant} has {held} software licence records"
            raise RuntimeError(msg)
    op.drop_table(LICENCES)
    op.drop_table(TYPES)
