"""Vendor details (item 34, VMQA-84 S1; Haider's answers 12-27).

Expand only:
- `vendors.kind` ('external' or 'internal', default external) and `vendors.owner_id` (the
  vendor manager, a person, nullable; organization's people, never a foreign key: rule e).
- `vendor_categories`: built-ins by label (made the first time a tenant's categories are read,
  as contract types) and a tenant's own with en/ar/ur names; managed with vendors.manage.
- `vendor_category_links`: a vendor's several categories (added and removed, never edited).
- `vendor_contacts`: several contacts, one live primary per vendor (partial unique index);
  `erased_at` set when a contact's personal fields were erased (Haider Q4: written to audit).

Data step, once per tenant with app.tenant_id set (business tables force RLS): each live
vendor's existing contact_person / email / phone becomes its primary contact when any is set.
The old columns stay (read only, mirrored from the primary contact by the service) until a
contract migration after 30 Jan.

One migrator-owned SECURITY DEFINER function, through `create_definer_function` only (the app
role has no UPDATE on `field_changes`; record history stays append-only for it), Haider's option
(a), 12-28: `procurement_erase_vendor_contact_history(p_contact)` blanks the old and new values of
the vendor's contact_person / email / phone history, the values written before item 34 (or by a
client of the old columns) when they were edited on the vendor itself. Only once that contact of
this tenant has `erased_at` set, so it can never wipe a live contact's vendor's history; it takes
no vendor, field or value. Vendors are not a fingerprinted lifecycle record (ADR-046), so no row
it blanks is committed to by an audit entry. The audit log keeps only that the erasure happened.

Every table is tenant-scoped with RLS forced, through migrations/helpers.py only; every index
starts with tenant_id. The downgrade refuses while any tenant has a contact that is not a copy,
a category of its own, a link, a vendor manager or an internal vendor (rule 5h).

Revision ID: 9001 (placeholder: the coordinator gives the number at its queue turn)
Revises: 0295 (main's head now; re-pointed at its queue turn)
Created: 2026-12-29
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import (
    create_definer_function,
    drop_definer_function,
    enable_actor_audit,
    enable_tenant_rls,
    grant_app,
)

revision: str = "9001"
down_revision: str | None = "0295"  # main's head now; re-pointed at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

VENDORS = "vendors"
CATEGORIES = "vendor_categories"
LINKS = "vendor_category_links"
CONTACTS = "vendor_contacts"
KINDS = ("external", "internal")
COLOURS = ("grey", "blue", "teal", "green", "amber", "red", "purple")


def _codes(column: str, codes: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{c}'" for c in codes) + ")"


def _entity_columns() -> list[sa.Column[Any]]:
    return [
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
    ]


def _audit_columns(*, version: bool = True) -> list[sa.Column[Any]]:
    columns: list[sa.Column[Any]] = [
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
    ]
    if version:
        columns.append(sa.Column("version", sa.BigInteger(), server_default="1", nullable=False))
    columns.append(sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    return columns


def _tenant_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["tenant_id"],
        ["tenants.id"],
        name=op.f(f"fk_{table}_tenant_id_tenants"),
        ondelete="RESTRICT",
    )


def _vendor_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["tenant_id", "vendor_id"], ["vendors.tenant_id", "vendors.id"], name=f"fk_{table}_vendor"
    )


# Each tenant's vendors with a contact on the old columns get it as their primary contact.
_COPY_CONTACTS = """
INSERT INTO vendor_contacts
    (id, tenant_id, vendor_id, name, email, phone, is_primary, created_by, updated_by)
SELECT gen_random_uuid(), v.tenant_id, v.id, v.contact_person, v.email, v.phone, true,
       v.created_by, v.updated_by
FROM vendors v
WHERE v.tenant_id = :t AND v.deleted_at IS NULL
  AND (coalesce(v.contact_person, '') <> '' OR coalesce(v.email, '') <> ''
       OR coalesce(v.phone, '') <> '')
"""

# The tenant, from the transaction's setting: no parameter can name another one.
_TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
# The vendor's own contact columns, as its history names them (fixed here: a merged migration
# never changes with the code).
_CONTACT_FIELDS = "'contact_person', 'email', 'phone'"
ERASE_HISTORY = "procurement_erase_vendor_contact_history"
_ERASE_HISTORY = f"""
    WITH c AS (
        SELECT x.vendor_id FROM {CONTACTS} x
        WHERE x.tenant_id = {_TENANT} AND x.id = p_contact AND x.erased_at IS NOT NULL
    ), gone AS (
        UPDATE field_changes f SET old_value = NULL, new_value = NULL
        WHERE f.tenant_id = {_TENANT}
          AND f.record_type = 'vendor' AND f.record_id IN (SELECT vendor_id FROM c)
          AND f.field IN ({_CONTACT_FIELDS})
          AND (f.old_value IS NOT NULL OR f.new_value IS NOT NULL)
        RETURNING 1
    )
    SELECT count(*)::integer FROM gone
"""  # noqa: S608 - fixed names, no input


def upgrade() -> None:
    """The new vendor columns, the three tables, and each tenant's contacts copied in."""
    op.add_column(
        VENDORS, sa.Column("kind", sa.String(length=16), server_default="external", nullable=False)
    )
    op.add_column(VENDORS, sa.Column("owner_id", sa.Uuid(), nullable=True))
    op.create_check_constraint(op.f(f"ck_{VENDORS}_kind_code"), VENDORS, _codes("kind", KINDS))
    op.create_index("ix_vendors_owner", VENDORS, ["tenant_id", "owner_id"])
    op.create_index("ix_vendors_kind", VENDORS, ["tenant_id", "kind"])

    op.create_table(
        CATEGORIES,
        *_entity_columns(),
        sa.Column("api_name", sa.String(length=63), nullable=False),
        sa.Column("built_in", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("names", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("colour", sa.String(length=16), server_default="grey", nullable=False),
        *_audit_columns(),
        sa.CheckConstraint(
            "api_name ~ '^[a-z][a-z0-9_]{1,62}$'", name=op.f(f"ck_{CATEGORIES}_api_name_format")
        ),
        sa.CheckConstraint(_codes("colour", COLOURS), name=op.f(f"ck_{CATEGORIES}_colour_code")),
        _tenant_fk(CATEGORIES),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{CATEGORIES}")),
        sa.UniqueConstraint("tenant_id", "id", name=f"uq_{CATEGORIES}_tenant_id_id"),
    )
    op.create_index(
        f"uq_{CATEGORIES}_api_name",
        CATEGORIES,
        ["tenant_id", "api_name"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    op.create_table(
        LINKS,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("vendor_id", sa.Uuid(), nullable=False),
        sa.Column("category_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        _tenant_fk(LINKS),
        _vendor_fk(LINKS),
        sa.ForeignKeyConstraint(
            ["tenant_id", "category_id"],
            [f"{CATEGORIES}.tenant_id", f"{CATEGORIES}.id"],
            name=f"fk_{LINKS}_category",
        ),
        sa.PrimaryKeyConstraint("tenant_id", "vendor_id", "category_id", name=f"pk_{LINKS}"),
    )
    op.create_index(f"ix_{LINKS}_category", LINKS, ["tenant_id", "category_id"])

    op.create_table(
        CONTACTS,
        *_entity_columns(),
        sa.Column("vendor_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=True),
        sa.Column("job_title", sa.String(length=120), nullable=True),
        sa.Column("email", sa.String(length=254), nullable=True),
        sa.Column("phone", sa.String(length=120), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("is_primary", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("erased_at", sa.DateTime(timezone=True), nullable=True),
        *_audit_columns(),
        sa.CheckConstraint(
            "notes IS NULL OR length(notes) <= 2000", name=op.f(f"ck_{CONTACTS}_notes_length")
        ),
        # A contact says something, unless it was erased (Haider Q4: blanked in place).
        sa.CheckConstraint(
            "erased_at IS NOT NULL OR coalesce(name, '') <> '' OR coalesce(email, '') <> ''"
            " OR coalesce(phone, '') <> ''",
            name=op.f(f"ck_{CONTACTS}_not_empty"),
        ),
        _tenant_fk(CONTACTS),
        _vendor_fk(CONTACTS),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{CONTACTS}")),
        sa.UniqueConstraint("tenant_id", "id", name=f"uq_{CONTACTS}_tenant_id_id"),
    )
    op.create_index(f"ix_{CONTACTS}_vendor", CONTACTS, ["tenant_id", "vendor_id"])
    op.create_index(
        f"uq_{CONTACTS}_primary",
        CONTACTS,
        ["tenant_id", "vendor_id"],
        unique=True,
        postgresql_where=sa.text("is_primary AND deleted_at IS NULL"),
    )

    for table in (CATEGORIES, CONTACTS):
        enable_tenant_rls(table)
        grant_app(table, ("SELECT", "INSERT", "UPDATE"))  # soft delete only
        enable_actor_audit(table)
    # A link: added and removed, never edited; `created_by` set by the service (no actor-audit
    # trigger, which needs `updated_by`, as software_suite_members, 0253).
    enable_tenant_rls(LINKS)
    grant_app(LINKS, ("SELECT", "INSERT", "DELETE"))

    conn = op.get_bind()
    for tenant in conn.execute(sa.text("SELECT audit_tenant_ids()")).scalars().all():
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        conn.execute(sa.text(_COPY_CONTACTS), {"t": str(tenant)})
    conn.execute(sa.text("SELECT set_config('app.tenant_id', '', true)"))
    create_definer_function(
        ERASE_HISTORY, "p_contact uuid", "integer", _ERASE_HISTORY, volatility="VOLATILE"
    )


def downgrade() -> None:
    """Refuse while any tenant has vendor details someone entered (rule 5h); else drop them.

    Copied primary contacts mirror the old columns, which stay, so they go with their table;
    built-in categories are seeded rows, not anyone's work.
    """
    conn = op.get_bind()
    for tenant in conn.execute(sa.text("SELECT audit_tenant_ids()")).scalars().all():
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        held = conn.execute(
            sa.text(
                "SELECT (SELECT count(*) FROM vendor_contacts WHERE tenant_id = :t"
                "   AND (NOT is_primary OR version > 1 OR erased_at IS NOT NULL))"
                " + (SELECT count(*) FROM vendor_categories WHERE tenant_id = :t AND NOT built_in)"
                " + (SELECT count(*) FROM vendor_category_links WHERE tenant_id = :t)"
                " + (SELECT count(*) FROM vendors WHERE tenant_id = :t"
                "   AND (owner_id IS NOT NULL OR kind <> 'external'))"
            ),
            {"t": str(tenant)},
        ).scalar_one()
        if held:
            msg = f"9001 downgrade refused: tenant {tenant} has {held} vendor details (rule 5h)"
            raise RuntimeError(msg)
    conn.execute(sa.text("SELECT set_config('app.tenant_id', '', true)"))
    drop_definer_function(f"{ERASE_HISTORY}(uuid)")
    for table in (CONTACTS, LINKS, CATEGORIES):
        op.drop_table(table)  # its indexes and policies go with it
    op.drop_index("ix_vendors_kind", table_name=VENDORS)
    op.drop_index("ix_vendors_owner", table_name=VENDORS)
    op.drop_constraint(op.f(f"ck_{VENDORS}_kind_code"), VENDORS, type_="check")
    op.drop_column(VENDORS, "owner_id")
    op.drop_column(VENDORS, "kind")
