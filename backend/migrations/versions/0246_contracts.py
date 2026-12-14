"""Contracts (WP-054 S1; REQ-CON-001..005, 011, 012, 015), 0246.

Expand only, no data step (each tenant's built-in contract types are made the first time its
contracts are used, by the service):
- `contract_types`: the contract types (warranty, lease, maintenance, ...), built-ins by label,
  each with a colour from a fixed palette (REQ-CON-002).
- `contracts`: the contract record. `display_id` CON-n from the per-tenant counter; the vendor
  and the owner are same-tenant foreign keys; cost is one amount in `currency` (the tenant's one
  currency until REQ-PUR-019; stored per row so currencies later are additive, the coordinator);
  `custom` (JSONB, GIN) is kept for custom fields (S2, REQ-CON-017).
- `contract_items`: what a contract covers, by kind and ID only (assets and CIs are never a
  foreign key here: rule e). Rows are added and removed (SELECT, INSERT, DELETE); the contract's
  history records each.

Every table is tenant-scoped with RLS forced, through migrations/helpers.py only; every index
starts with tenant_id. The downgrade refuses while any tenant has a contract or its own type
(rule 5h), per tenant with app.tenant_id set.

Revision ID: 0246
Revises: 0242 (main's head today; re-pointed to main's head at its queue turn, after 0243-0245)
Created: 2026-12-14
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

revision: str = "0246"
down_revision: str | None = "0242"  # re-pointed to main's head at its turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TYPES = "contract_types"
CONTRACTS = "contracts"
ITEMS = "contract_items"
STATUSES = ("draft", "active", "expired", "renewed", "canceled")
TERMS = ("fixed", "open")
KINDS = ("asset", "ci")
COLOURS = ("grey", "blue", "teal", "green", "amber", "red", "purple")
SEARCH_VECTOR = (
    "sx_search_vector(name || ' ' || display_id || ' ' || replace(display_id, '-', ' '),"
    " coalesce(support_details, '') || ' ' || coalesce(comments, ''))"
)


def _codes(column: str, codes: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{c}'" for c in codes) + ")"


def _entity_columns() -> list[sa.Column[Any]]:
    """A TenantEntity's own columns (app/shared/db/models.py), in its order."""
    return [
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
    ]


def _audit_columns() -> list[sa.Column[Any]]:
    return [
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
        ["tenant_id"],
        ["tenants.id"],
        name=op.f(f"fk_{table}_tenant_id_tenants"),
        ondelete="RESTRICT",
    )


def upgrade() -> None:
    """The three contract tables."""
    op.create_table(
        TYPES,
        *_entity_columns(),
        sa.Column("api_name", sa.String(length=63), nullable=False),
        sa.Column("built_in", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("names", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        # REQ-CON-002: the type's colour, a fixed palette code (the tag tones).
        sa.Column("colour", sa.String(length=16), server_default="grey", nullable=False),
        *_audit_columns(),
        sa.CheckConstraint(
            "api_name ~ '^[a-z][a-z0-9_]{1,62}$'", name=op.f(f"ck_{TYPES}_api_name_format")
        ),
        sa.CheckConstraint(_codes("colour", COLOURS), name=op.f(f"ck_{TYPES}_colour_code")),
        _tenant_fk(TYPES),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TYPES}")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_contract_types_tenant_id_id"),
    )
    op.create_index(
        "uq_contract_types_api_name",
        TYPES,
        ["tenant_id", "api_name"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    op.create_table(
        CONTRACTS,
        *_entity_columns(),
        sa.Column("display_id", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("type_id", sa.Uuid(), nullable=False),
        sa.Column("vendor_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=20), server_default="draft", nullable=False),
        sa.Column("term", sa.String(length=10), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=True),
        sa.Column("cost", sa.Numeric(14, 2), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column(
            "site_ids",
            postgresql.ARRAY(sa.Uuid()),
            server_default=sa.text("'{}'::uuid[]"),
            nullable=False,
        ),
        sa.Column("support_details", sa.Text(), nullable=True),
        sa.Column("comments", sa.Text(), nullable=True),
        sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("custom", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.Column(
            "search_vector",
            postgresql.TSVECTOR(),
            sa.Computed(SEARCH_VECTOR, persisted=True),
            nullable=True,
        ),
        *_audit_columns(),
        sa.CheckConstraint(
            "length(btrim(name)) BETWEEN 1 AND 200", name=op.f(f"ck_{CONTRACTS}_name_length")
        ),
        sa.CheckConstraint(_codes("status", STATUSES), name=op.f(f"ck_{CONTRACTS}_status_code")),
        sa.CheckConstraint(_codes("term", TERMS), name=op.f(f"ck_{CONTRACTS}_term_code")),
        # REQ-CON-001 AC1: a fixed term ends after it starts; an open one has no end.
        sa.CheckConstraint(
            "(term = 'fixed' AND ends_on IS NOT NULL AND ends_on > starts_on)"
            " OR (term = 'open' AND ends_on IS NULL)",
            name=op.f(f"ck_{CONTRACTS}_period"),
        ),
        sa.CheckConstraint(
            "cost IS NULL OR cost >= 0", name=op.f(f"ck_{CONTRACTS}_cost_not_negative")
        ),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name=op.f(f"ck_{CONTRACTS}_currency_code")),
        sa.CheckConstraint(
            "cardinality(site_ids) <= 50", name=op.f(f"ck_{CONTRACTS}_site_ids_count")
        ),
        sa.CheckConstraint(
            "support_details IS NULL OR length(support_details) <= 10000",
            name=op.f(f"ck_{CONTRACTS}_support_details_length"),
        ),
        sa.CheckConstraint(
            "comments IS NULL OR length(comments) <= 10000",
            name=op.f(f"ck_{CONTRACTS}_comments_length"),
        ),
        sa.CheckConstraint(
            "parent_id IS DISTINCT FROM id", name=op.f(f"ck_{CONTRACTS}_not_own_parent")
        ),
        _tenant_fk(CONTRACTS),
        sa.ForeignKeyConstraint(
            ["tenant_id", "type_id"],
            [f"{TYPES}.tenant_id", f"{TYPES}.id"],
            name="fk_contracts_type",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "vendor_id"],
            ["vendors.tenant_id", "vendors.id"],
            name="fk_contracts_vendor",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "owner_id"], ["users.tenant_id", "users.id"], name="fk_contracts_owner"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "parent_id"],
            [f"{CONTRACTS}.tenant_id", f"{CONTRACTS}.id"],
            name="fk_contracts_parent",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{CONTRACTS}")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_contracts_tenant_id_id"),
        sa.UniqueConstraint("tenant_id", "display_id", name="uq_contracts_tenant_id_display_id"),
    )
    for name, cols in (
        ("ix_contracts_tenant_updated", ["tenant_id", "updated_at", "id"]),
        ("ix_contracts_tenant_status_ends", ["tenant_id", "status", "ends_on", "id"]),
        ("ix_contracts_tenant_vendor", ["tenant_id", "vendor_id", "id"]),
        ("ix_contracts_tenant_type", ["tenant_id", "type_id", "id"]),
        ("ix_contracts_tenant_owner", ["tenant_id", "owner_id"]),
        ("ix_contracts_tenant_parent", ["tenant_id", "parent_id"]),
    ):
        op.create_index(name, CONTRACTS, cols)
    op.create_index("ix_contracts_site_ids", CONTRACTS, ["site_ids"], postgresql_using="gin")
    op.create_index("ix_contracts_custom", CONTRACTS, ["custom"], postgresql_using="gin")
    op.create_index(
        "ix_contracts_search_vector", CONTRACTS, ["search_vector"], postgresql_using="gin"
    )

    op.create_table(
        ITEMS,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("contract_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column(
            "added_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("added_by", sa.Uuid(), nullable=True),
        sa.CheckConstraint(_codes("kind", KINDS), name=op.f(f"ck_{ITEMS}_kind_code")),
        _tenant_fk(ITEMS),
        sa.ForeignKeyConstraint(
            ["tenant_id", "contract_id"],
            [f"{CONTRACTS}.tenant_id", f"{CONTRACTS}.id"],
            name="fk_contract_items_contract",
        ),
        sa.PrimaryKeyConstraint("tenant_id", "id", name=op.f(f"pk_{ITEMS}")),
        sa.UniqueConstraint(
            "tenant_id", "contract_id", "kind", "item_id", name="uq_contract_items_item"
        ),
    )
    # An asset's or a CI's contracts tab, and paging a contract's items (REQ-CON-004 AC2).
    op.create_index("ix_contract_items_item", ITEMS, ["tenant_id", "kind", "item_id"])
    op.create_index(
        "ix_contract_items_contract", ITEMS, ["tenant_id", "contract_id", "added_at", "id"]
    )

    for table in (TYPES, CONTRACTS, ITEMS):
        enable_tenant_rls(table)
    for table in (TYPES, CONTRACTS):
        grant_app(table, ("SELECT", "INSERT", "UPDATE"))  # soft delete only
        enable_actor_audit(table)
    grant_app(ITEMS, ("SELECT", "INSERT", "DELETE"))  # a link: added and removed, never edited


# Each tenant's rows are visible only with its app.tenant_id set (RLS FORCE).
_REFUSE_IF_ANY = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM {CONTRACTS})
           OR EXISTS (SELECT 1 FROM {TYPES} WHERE NOT built_in) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has contracts (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - fixed table names, no input


def downgrade() -> None:
    """Drops the contract tables only while no tenant has a contract or its own type."""
    op.execute(_REFUSE_IF_ANY)
    for table in (ITEMS, CONTRACTS, TYPES):
        op.drop_table(table)  # its indexes and policies go with it
