"""Procurement tables (WP-049a s2: vendors; WP-054 S1: contracts, their types and items)."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, Unmapped, mapped_column, unmapped_column

from app.shared.db.models import Base, TenantEntity, TenantKeyed

CONTRACT_STATUSES = ("draft", "active", "expired", "renewed", "canceled")
CONTRACT_TERMS = ("fixed", "open")
CONTRACT_ITEM_KINDS = ("asset", "ci")
TYPE_COLOURS = ("grey", "blue", "teal", "green", "amber", "red", "purple")  # domain TYPE_COLOURS
CONTRACT_SEARCH_VECTOR = (
    "sx_search_vector(name || ' ' || display_id || ' ' || replace(display_id, '-', ' '),"
    " coalesce(support_details, '') || ' ' || coalesce(comments, ''))"
)


def _codes(column: str, codes: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{c}'" for c in codes) + ")"


class Vendor(TenantEntity):
    """Someone the tenant buys from or holds contracts with (REQ-PUR-001)."""

    __tablename__ = "vendors"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_vendors_tenant_id_id"),
        CheckConstraint("length(name) BETWEEN 1 AND 200", name="name"),
        CheckConstraint("currency IS NULL OR currency ~ '^[A-Z]{3}$'", name="currency"),
        # Names are unique among the tenant's live vendors, case and spacing aside.
        Index(
            "uq_vendors_name",
            "tenant_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_vendors_name", "tenant_id", "name", "id"),
    )

    name: Mapped[str] = mapped_column(String(200))
    currency: Mapped[str | None] = mapped_column(String(3))
    description: Mapped[str | None] = mapped_column(Text)
    contact_person: Mapped[str | None] = mapped_column(String(120))
    address: Mapped[str | None] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(String(254))
    phone: Mapped[str | None] = mapped_column(String(120))
    fax: Mapped[str | None] = mapped_column(String(120))
    website: Mapped[str | None] = mapped_column(String(300))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default="true")


class ContractType(TenantEntity):
    """A contract type (REQ-CON-002): built-ins by label, a tenant's own with en/ar/ur names."""

    __tablename__ = "contract_types"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_contract_types_tenant_id_id"),
        CheckConstraint("api_name ~ '^[a-z][a-z0-9_]{1,62}$'", name="api_name_format"),
        CheckConstraint(_codes("colour", TYPE_COLOURS), name="colour_code"),
        Index(
            "uq_contract_types_api_name",
            "tenant_id",
            "api_name",
            unique=True,
            postgresql_where="deleted_at IS NULL",
        ),
    )

    api_name: Mapped[str] = mapped_column(String(63))
    built_in: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # A tenant's own type: its name per language ({"en": ..., "ar": ..., "ur": ...}).
    names: Mapped[dict[str, str]] = mapped_column(JSONB, server_default="{}")
    position: Mapped[int] = mapped_column(Integer, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, server_default="true")
    # REQ-CON-002: one of the fixed palette (domain TYPE_COLOURS); shown as the type's tag tone.
    colour: Mapped[str] = mapped_column(String(16), server_default="grey")


class Contract(TenantEntity):
    """One contract (REQ-CON-001, 003, 005)."""

    __tablename__ = "contracts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_contracts_tenant_id_id"),
        UniqueConstraint("tenant_id", "display_id", name="uq_contracts_tenant_id_display_id"),
        ForeignKeyConstraint(
            ["tenant_id", "type_id"],
            ["contract_types.tenant_id", "contract_types.id"],
            name="fk_contracts_type",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "vendor_id"],
            ["vendors.tenant_id", "vendors.id"],
            name="fk_contracts_vendor",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "owner_id"], ["users.tenant_id", "users.id"], name="fk_contracts_owner"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "parent_id"],
            ["contracts.tenant_id", "contracts.id"],
            name="fk_contracts_parent",
        ),
        CheckConstraint("length(btrim(name)) BETWEEN 1 AND 200", name="name_length"),
        CheckConstraint(_codes("status", CONTRACT_STATUSES), name="status_code"),
        CheckConstraint(_codes("term", CONTRACT_TERMS), name="term_code"),
        CheckConstraint(
            "(term = 'fixed' AND ends_on IS NOT NULL AND ends_on > starts_on)"
            " OR (term = 'open' AND ends_on IS NULL)",
            name="period",
        ),
        CheckConstraint("cost IS NULL OR cost >= 0", name="cost_not_negative"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_code"),
        CheckConstraint("cardinality(site_ids) <= 50", name="site_ids_count"),
        CheckConstraint(
            "support_details IS NULL OR length(support_details) <= 10000",
            name="support_details_length",
        ),
        CheckConstraint("comments IS NULL OR length(comments) <= 10000", name="comments_length"),
        CheckConstraint("parent_id IS DISTINCT FROM id", name="not_own_parent"),
        # WP-065 B4 (0261; REQ-CON-006..008, D-230): renewals and their reminders.
        ForeignKeyConstraint(
            ["tenant_id", "renewed_from_id"],
            ["contracts.tenant_id", "contracts.id"],
            name="fk_contracts_renewed_from",
        ),
        CheckConstraint(
            "reminder_days IS NULL OR (cardinality(reminder_days) BETWEEN 1 AND 10"
            " AND 0 < ALL(reminder_days) AND 3650 >= ALL(reminder_days))",
            name="reminder_days_valid",
        ),
        CheckConstraint("cardinality(notify_ids) <= 10", name="notify_ids_count"),
        CheckConstraint(
            "(NOT auto_renew OR renew_months IS NOT NULL)"
            " AND (renew_months IS NULL OR renew_months BETWEEN 1 AND 120)",
            name="auto_renew_months",
        ),
        CheckConstraint("renewed_from_id IS DISTINCT FROM id", name="not_own_renewal"),
        Index("ix_contracts_tenant_renewed_from", "tenant_id", "renewed_from_id"),
        Index("ix_contracts_tenant_updated", "tenant_id", "updated_at", "id"),
        Index("ix_contracts_tenant_status_ends", "tenant_id", "status", "ends_on", "id"),
        Index("ix_contracts_tenant_vendor", "tenant_id", "vendor_id", "id"),
        Index("ix_contracts_tenant_type", "tenant_id", "type_id", "id"),
        Index("ix_contracts_tenant_owner", "tenant_id", "owner_id"),
        Index("ix_contracts_tenant_parent", "tenant_id", "parent_id"),
        Index("ix_contracts_site_ids", "site_ids", postgresql_using="gin"),
        Index("ix_contracts_custom", "custom", postgresql_using="gin"),
        Index("ix_contracts_search_vector", "search_vector", postgresql_using="gin"),
    )

    display_id: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))
    type_id: Mapped[uuid.UUID]
    vendor_id: Mapped[uuid.UUID]
    owner_id: Mapped[uuid.UUID]
    parent_id: Mapped[uuid.UUID | None]
    status: Mapped[str] = mapped_column(String(20), server_default="draft")
    term: Mapped[str] = mapped_column(String(10))
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date | None] = mapped_column(Date)
    cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    # The tenant's one currency until REQ-PUR-019, stored per row (the coordinator, 12-14).
    currency: Mapped[str] = mapped_column(String(3))
    site_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(Uuid()), server_default=text("'{}'::uuid[]")
    )
    support_details: Mapped[str | None] = mapped_column(Text)
    comments: Mapped[str | None] = mapped_column(Text)
    status_changed_at: Mapped[datetime | None]
    custom: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    search_vector: Unmapped[Any] = unmapped_column(
        TSVECTOR, Computed(CONTRACT_SEARCH_VECTOR, persisted=True)
    )
    # WP-065 B4 (0261): NULL reminds at the default lead times (90/60/30/7, D-230).
    reminder_days: Mapped[list[int] | None] = mapped_column(ARRAY(Integer))
    notify_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(Uuid()), server_default=text("'{}'::uuid[]")
    )
    auto_renew: Mapped[bool] = mapped_column(Boolean, server_default="false")
    renew_months: Mapped[int | None] = mapped_column(Integer)
    renewed_from_id: Mapped[uuid.UUID | None]


class ContractReminder(TenantKeyed, Base):
    """A renewal reminder due for one period of a contract, written once (REQ-CON-006)."""

    __tablename__ = "contract_reminders"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "contract_id"],
            ["contracts.tenant_id", "contracts.id"],
            name="fk_contract_reminders_contract",
        ),
        UniqueConstraint(
            "tenant_id", "contract_id", "ends_on", "days", name="uq_contract_reminders_due"
        ),
        CheckConstraint("days > 0", name="days_positive"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    contract_id: Mapped[uuid.UUID]
    ends_on: Mapped[date] = mapped_column(Date)
    days: Mapped[int] = mapped_column(Integer)
    # False: passed over (a longer lead time already gone when the contract was made or edited).
    sent: Mapped[bool] = mapped_column(Boolean, server_default="true")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ContractItem(TenantKeyed, Base):
    """An asset or CI a contract covers, by ID (REQ-CON-004; rule e: never a foreign key)."""

    __tablename__ = "contract_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "contract_id"],
            ["contracts.tenant_id", "contracts.id"],
            name="fk_contract_items_contract",
        ),
        UniqueConstraint(
            "tenant_id", "contract_id", "kind", "item_id", name="uq_contract_items_item"
        ),
        CheckConstraint(_codes("kind", CONTRACT_ITEM_KINDS), name="kind_code"),
        Index("ix_contract_items_item", "tenant_id", "kind", "item_id"),
        Index("ix_contract_items_contract", "tenant_id", "contract_id", "added_at", "id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    contract_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(String(10))
    item_id: Mapped[uuid.UUID]
    added_at: Mapped[datetime] = mapped_column(server_default=func.now())
    added_by: Mapped[uuid.UUID | None]
