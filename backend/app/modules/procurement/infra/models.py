"""Procurement tables.

WP-049a s2: vendors; WP-054 S1: contracts, their types and items; WP-065 B1: purchase orders
and their lines.
"""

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
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, Unmapped, mapped_column, unmapped_column

from app.shared.db.models import (
    Actors,
    Base,
    SoftDeleted,
    TenantEntity,
    TenantKeyed,
    Timestamps,
    utc_now,
)

CONTRACT_STATUSES = ("draft", "active", "expired", "renewed", "canceled")
CONTRACT_TERMS = ("fixed", "open")
CONTRACT_ITEM_KINDS = ("asset", "ci")
TYPE_COLOURS = ("grey", "blue", "teal", "green", "amber", "red", "purple")  # domain TYPE_COLOURS
VENDOR_KINDS = ("external", "internal")  # domain vendors.VendorKind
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
        # Item 34 (VMQA-84): in-house or outside, and the vendor manager.
        CheckConstraint(_codes("kind", VENDOR_KINDS), name="kind_code"),
        Index("ix_vendors_owner", "tenant_id", "owner_id"),
        Index("ix_vendors_kind", "tenant_id", "kind"),
        # Item 34 S3 (D-256): terms in whole days, an ISO country, and an IBAN never without
        # its mask.
        CheckConstraint(
            "payment_terms_days IS NULL OR payment_terms_days BETWEEN 0 AND 365",
            name="payment_terms_days_range",
        ),
        CheckConstraint("country IS NULL OR country ~ '^[A-Z]{2}$'", name="country_code"),
        CheckConstraint(
            "(bank_iban_sealed IS NULL) = (bank_iban_last4 IS NULL)", name="iban_mask_pair"
        ),
        CheckConstraint(
            "bank_iban_sealed IS NULL OR bank_iban_sealed LIKE 'sx2:%'", name="iban_sealed"
        ),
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
    # Item 34: 'external' (an outside supplier) or 'internal' (another department or group
    # company that bills internally); lane B's scorecards leave internal ones out by default.
    kind: Mapped[str] = mapped_column(String(16), server_default="external")
    # The vendor manager: a person (organization's, never a foreign key, rule e), who receives
    # the vendor's scorecards (WP-065 B8) and document reminders (S2).
    owner_id: Mapped[uuid.UUID | None] = mapped_column()
    # Item 34 S3 (D-256): tax numbers, payment terms and a structured address (the old
    # free-text `address` stays, never parsed).
    ntn: Mapped[str | None] = mapped_column(String(32))
    sales_tax_number: Mapped[str | None] = mapped_column(String(32))
    payment_terms_days: Mapped[int | None] = mapped_column(SmallInteger)
    payment_terms_note: Mapped[str | None] = mapped_column(String(200))
    address_line1: Mapped[str | None] = mapped_column(String(200))
    address_line2: Mapped[str | None] = mapped_column(String(200))
    city: Mapped[str | None] = mapped_column(String(120))
    region: Mapped[str | None] = mapped_column(String(120))
    postal_code: Mapped[str | None] = mapped_column(String(20))
    country: Mapped[str | None] = mapped_column(String(2))
    # Bank details: one named policy check decides who sees, changes or reveals them. The IBAN
    # is sealed (field.procurement.vendor_iban, bound to the vendor); only its last four are
    # kept in clear, for the mask.
    bank_name: Mapped[str | None] = mapped_column(String(120))
    bank_account_title: Mapped[str | None] = mapped_column(String(200))
    bank_iban_sealed: Mapped[str | None] = mapped_column(Text)
    bank_iban_last4: Mapped[str | None] = mapped_column(String(4))


VENDOR_DOCUMENT_TYPES = (  # domain vendors.DocumentType
    "trade_licence",
    "tax_registration",
    "insurance",
    "nda",
    "bank_letter",
    "other",
)


class VendorDocument(TenantEntity):
    """A vendor's document (item 34 S2, Haider Q2): a type, a reference, dates and its files.

    Its files live in the shared files service (owner `vendor_document`); an expiry date makes
    reminders (`vendor_document_reminders`), at the tenant's lead times, to the vendor manager.
    """

    __tablename__ = "vendor_documents"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_vendor_documents_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "vendor_id"],
            ["vendors.tenant_id", "vendors.id"],
            name="fk_vendor_documents_vendor",
        ),
        CheckConstraint(_codes("document_type", VENDOR_DOCUMENT_TYPES), name="type_code"),
        CheckConstraint("notes IS NULL OR length(notes) <= 2000", name="notes_length"),
        CheckConstraint(
            "expires_on IS NULL OR issued_on IS NULL OR expires_on >= issued_on",
            name="expires_after_issued",
        ),
        Index("ix_vendor_documents_vendor", "tenant_id", "vendor_id"),
        Index(
            "ix_vendor_documents_expires",
            "tenant_id",
            "expires_on",
            postgresql_where="deleted_at IS NULL AND expires_on IS NOT NULL",
        ),
    )

    vendor_id: Mapped[uuid.UUID] = mapped_column()
    document_type: Mapped[str] = mapped_column(String(32))
    reference: Mapped[str | None] = mapped_column(String(120))
    issued_on: Mapped[date | None] = mapped_column(Date)
    expires_on: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)


class VendorDocumentReminder(TenantKeyed, Base):
    """An expiry reminder due for one period of a vendor document, written once (item 34 S2)."""

    __tablename__ = "vendor_document_reminders"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "document_id"],
            ["vendor_documents.tenant_id", "vendor_documents.id"],
            name="fk_vendor_document_reminders_document",
        ),
        UniqueConstraint(
            "tenant_id",
            "document_id",
            "expires_on",
            "days",
            name="uq_vendor_document_reminders_due",
        ),
        CheckConstraint("days >= 0", name="days_not_negative"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    document_id: Mapped[uuid.UUID]
    expires_on: Mapped[date] = mapped_column(Date)
    days: Mapped[int] = mapped_column(Integer)
    # False: passed over (a longer lead time already gone when the document was added or edited).
    sent: Mapped[bool] = mapped_column(Boolean, server_default="true")


class VendorCategory(TenantEntity):
    """A vendor category (item 34, Haider Q1): built-ins by label, a tenant's own by its names."""

    __tablename__ = "vendor_categories"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_vendor_categories_tenant_id_id"),
        CheckConstraint("api_name ~ '^[a-z][a-z0-9_]{1,62}$'", name="api_name_format"),
        CheckConstraint(_codes("colour", TYPE_COLOURS), name="colour_code"),
        Index(
            "uq_vendor_categories_api_name",
            "tenant_id",
            "api_name",
            unique=True,
            postgresql_where="deleted_at IS NULL",
        ),
    )

    api_name: Mapped[str] = mapped_column(String(63))
    built_in: Mapped[bool] = mapped_column(Boolean, server_default="false")
    names: Mapped[dict[str, str]] = mapped_column(JSONB, server_default="{}")
    position: Mapped[int] = mapped_column(Integer, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, server_default="true")
    colour: Mapped[str] = mapped_column(String(16), server_default="grey")


class VendorCategoryLink(TenantKeyed, Base):
    """One of a vendor's categories (item 34: several per vendor): added and removed."""

    __tablename__ = "vendor_category_links"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "vendor_id"],
            ["vendors.tenant_id", "vendors.id"],
            name="fk_vendor_category_links_vendor",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "category_id"],
            ["vendor_categories.tenant_id", "vendor_categories.id"],
            name="fk_vendor_category_links_category",
        ),
        Index("ix_vendor_category_links_category", "tenant_id", "category_id"),
    )

    vendor_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    category_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    created_by: Mapped[uuid.UUID | None]


class VendorContact(TenantEntity):
    """A person at a vendor (item 34): several per vendor, at most one live primary.

    Personal data: masked for support sessions (D-180), never in AI prompts (D-207), and erased
    in place on request (Haider Q4): the personal fields blanked, `erased_at` set, audited.
    """

    __tablename__ = "vendor_contacts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_vendor_contacts_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "vendor_id"],
            ["vendors.tenant_id", "vendors.id"],
            name="fk_vendor_contacts_vendor",
        ),
        CheckConstraint("notes IS NULL OR length(notes) <= 2000", name="notes_length"),
        CheckConstraint(
            "erased_at IS NOT NULL OR coalesce(name, '') <> '' OR coalesce(email, '') <> ''"
            " OR coalesce(phone, '') <> ''",
            name="not_empty",
        ),
        Index("ix_vendor_contacts_vendor", "tenant_id", "vendor_id"),
        Index(
            "uq_vendor_contacts_primary",
            "tenant_id",
            "vendor_id",
            unique=True,
            postgresql_where="is_primary AND deleted_at IS NULL",
        ),
    )

    vendor_id: Mapped[uuid.UUID] = mapped_column()
    name: Mapped[str | None] = mapped_column(String(120))
    job_title: Mapped[str | None] = mapped_column(String(120))
    email: Mapped[str | None] = mapped_column(String(254))
    phone: Mapped[str | None] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(Text)
    is_primary: Mapped[bool] = mapped_column(Boolean, server_default="false")
    erased_at: Mapped[datetime | None] = mapped_column()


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
        CheckConstraint("terms IS NULL OR length(terms) <= 50000", name="terms_length"),
        CheckConstraint("clauses IS NULL OR length(clauses) <= 50000", name="clauses_length"),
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
    # Item 44 (0280): the terms and conditions and specific clauses, sanitised rich text.
    terms: Mapped[str | None] = mapped_column(Text)
    clauses: Mapped[str | None] = mapped_column(Text)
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


CONTRACT_LINE_PERIODS = ("term", "per_year", "per_month")  # domain LinePeriod
ENTITLEMENT_UNITS = ("none", "hours", "call_outs")  # domain EntitlementUnit


class ContractLine(TenantKeyed, Timestamps, Actors, SoftDeleted, Base):
    """What a contract covers, line by line, with an optional entitlement (WP-065 B6, 0286).

    REQ-CON-018: a description, quantity, unit cost (money: contracts.view_costs, D-164) and the
    period its entitlement counts over. A child of its contract, as a purchase order's lines:
    changed under the CONTRACT's version (rule g), so no version of its own. Use is never stored:
    it is worked out from the linked work (ContractLineUse) on read (REQ-CON-009).
    """

    __tablename__ = "contract_lines"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "contract_id"],
            ["contracts.tenant_id", "contracts.id"],
            name="fk_contract_lines_contract",
        ),
        CheckConstraint("length(btrim(description)) BETWEEN 1 AND 300", name="description_length"),
        CheckConstraint("quantity BETWEEN 1 AND 1000000", name="quantity_range"),
        CheckConstraint("unit_cost IS NULL OR unit_cost >= 0", name="unit_cost_not_negative"),
        CheckConstraint(_codes("period", CONTRACT_LINE_PERIODS), name="period_code"),
        CheckConstraint(
            _codes("entitlement_unit", ENTITLEMENT_UNITS), name="entitlement_unit_code"
        ),
        CheckConstraint(
            "(entitlement_unit = 'none') = (entitlement IS NULL)"
            " AND (entitlement IS NULL OR entitlement > 0)",
            name="entitlement_with_unit",
        ),
        CheckConstraint("alert_percent BETWEEN 1 AND 100", name="alert_percent_range"),
        Index("ix_contract_lines_contract", "tenant_id", "contract_id", "position"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    contract_id: Mapped[uuid.UUID]
    position: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(String(300))
    quantity: Mapped[int] = mapped_column(Integer)
    unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    period: Mapped[str] = mapped_column(String(16), server_default="term")
    entitlement_unit: Mapped[str] = mapped_column(String(16), server_default="none")
    entitlement: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    alert_percent: Mapped[int] = mapped_column(Integer, server_default="80")
    # The start of the period whose alert went (REQ-CON-009 AC2): once a period, never twice.
    alerted_period_start: Mapped[date | None] = mapped_column(Date)


class ContractLineUse(TenantKeyed, Timestamps, Actors, SoftDeleted, Base):
    """A work item handled under a contract line (B6): what feeds the line's use (REQ-CON-009).

    The work item by ID only (work_items' record; rule e: never a foreign key). A call-out is one
    linked work item, in the period it was logged against the line (`created_at`: "three
    call-outs logged against it", REQ-CON-018 AC1); hours are its worklog minutes in the period,
    read through work_items' `worklog_minutes`.
    """

    __tablename__ = "contract_line_uses"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "line_id"],
            ["contract_lines.tenant_id", "contract_lines.id"],
            name="fk_contract_line_uses_line",
        ),
        # One live link per line and work item.
        Index(
            "uq_contract_line_uses_live",
            "tenant_id",
            "line_id",
            "work_item_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_contract_line_uses_work_item", "tenant_id", "work_item_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    line_id: Mapped[uuid.UUID]
    work_item_id: Mapped[uuid.UUID]


PO_STATUSES = (
    "draft",
    "pending_approval",
    "rejected",  # B2 (0278)
    "approved",
    "ordered",
    "partly_received",
    "received",
    "invoice_received",  # B5 (0285)
    "closed",
    "canceled",
)
PO_LINE_KINDS = ("asset", "consumable", "software", "service")
PO_SEARCH_VECTOR = (
    "sx_search_vector(title || ' ' || display_id || ' ' || replace(display_id, '-', ' '),"
    " coalesce(cost_centre, '') || ' ' || coalesce(notes, ''))"
)


class PurchaseOrder(TenantEntity):
    """One purchase order (WP-065 B1; PUR-005..008)."""

    __tablename__ = "purchase_orders"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_purchase_orders_tenant_id_id"),
        UniqueConstraint("tenant_id", "display_id", name="uq_purchase_orders_tenant_id_display_id"),
        ForeignKeyConstraint(
            ["tenant_id", "vendor_id"],
            ["vendors.tenant_id", "vendors.id"],
            name="fk_purchase_orders_vendor",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "contract_id"],
            ["contracts.tenant_id", "contracts.id"],
            name="fk_purchase_orders_contract",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "requester_id"],
            ["users.tenant_id", "users.id"],
            name="fk_purchase_orders_requester",
        ),
        CheckConstraint("length(btrim(title)) BETWEEN 1 AND 200", name="title_length"),
        CheckConstraint(_codes("status", PO_STATUSES), name="status_code"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_code"),
        CheckConstraint(
            "tax_rate IS NULL OR (tax_rate >= 0 AND tax_rate <= 100)", name="tax_rate_range"
        ),
        CheckConstraint(
            "subtotal >= 0 AND tax_amount >= 0 AND total = subtotal + tax_amount",
            name="totals",
        ),
        CheckConstraint(
            "cost_centre IS NULL OR length(cost_centre) <= 100", name="cost_centre_length"
        ),
        CheckConstraint(
            "deliver_note IS NULL OR length(deliver_note) <= 300", name="deliver_note_length"
        ),
        CheckConstraint("notes IS NULL OR length(notes) <= 10000", name="notes_length"),
        Index("ix_purchase_orders_tenant_updated", "tenant_id", "updated_at", "id"),
        Index("ix_purchase_orders_tenant_status", "tenant_id", "status", "needed_by", "id"),
        Index("ix_purchase_orders_tenant_vendor", "tenant_id", "vendor_id", "id"),
        Index("ix_purchase_orders_tenant_contract", "tenant_id", "contract_id"),
        Index("ix_purchase_orders_tenant_requester", "tenant_id", "requester_id"),
        Index("ix_purchase_orders_cost_centre_id", "tenant_id", "cost_centre_id"),
        Index("ix_purchase_orders_custom", "custom", postgresql_using="gin"),
        Index("ix_purchase_orders_search_vector", "search_vector", postgresql_using="gin"),
    )

    display_id: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(200))
    vendor_id: Mapped[uuid.UUID]
    contract_id: Mapped[uuid.UUID | None]
    requester_id: Mapped[uuid.UUID]
    status: Mapped[str] = mapped_column(String(20), server_default="draft")
    # Free text until cost centres are records (B7, D-231).
    cost_centre: Mapped[str | None] = mapped_column(String(100))
    # WP-065 B7 (D-231, 0271): organization's cost centre by ID (no foreign key, rule 5e); the
    # text above stays beside it, written as the centre's code.
    cost_centre_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # A site by ID (organization's; rule e: no foreign key) and where in it.
    deliver_site_id: Mapped[uuid.UUID | None]
    deliver_note: Mapped[str | None] = mapped_column(String(300))
    needed_by: Mapped[date | None] = mapped_column(Date)
    # The tenant's one currency until REQ-PUR-019, stored per row (as contracts).
    currency: Mapped[str] = mapped_column(String(3))
    # Sales tax in percent (18.00 = 18 %); null: none.
    tax_rate: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    # Kept by the service on every line change (the list sorts and filters on total).
    subtotal: Mapped[Decimal] = mapped_column(Numeric(16, 2), server_default="0")
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(16, 2), server_default="0")
    total: Mapped[Decimal] = mapped_column(Numeric(16, 2), server_default="0")
    notes: Mapped[str | None] = mapped_column(Text)
    status_changed_at: Mapped[datetime | None]
    # B2 (0278): the round of the latest submit; a decided event for another round is ignored.
    approval_round: Mapped[int] = mapped_column(Integer, server_default="0")
    custom: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    search_vector: Unmapped[Any] = unmapped_column(
        TSVECTOR, Computed(PO_SEARCH_VECTOR, persisted=True)
    )


class PurchaseOrderLine(TenantKeyed, Base):
    """One line of an order: changed with its order (the order's version and history)."""

    __tablename__ = "purchase_order_lines"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "purchase_order_id"],
            ["purchase_orders.tenant_id", "purchase_orders.id"],
            name="fk_purchase_order_lines_order",
        ),
        CheckConstraint(_codes("kind", PO_LINE_KINDS), name="kind_code"),
        CheckConstraint("length(btrim(item_text)) BETWEEN 1 AND 300", name="item_text_length"),
        CheckConstraint("quantity BETWEEN 1 AND 1000000", name="quantity_range"),
        CheckConstraint(
            "received_quantity >= 0 AND received_quantity <= quantity", name="received_range"
        ),
        CheckConstraint("unit_cost IS NULL OR unit_cost >= 0", name="unit_cost_not_negative"),
        Index("ix_purchase_order_lines_order", "tenant_id", "purchase_order_id", "position"),
        Index("ix_purchase_order_lines_product", "tenant_id", "product_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    purchase_order_id: Mapped[uuid.UUID]
    position: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(16))
    item_text: Mapped[str] = mapped_column(String(300))
    # A catalogue product by ID (assets'; rule e: no foreign key).
    product_id: Mapped[uuid.UUID | None]
    quantity: Mapped[int] = mapped_column(Integer)
    unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    received_quantity: Mapped[int] = mapped_column(Integer, server_default="0")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=utc_now)


class PoApprovalLimit(TenantKeyed, Timestamps, Actors, SoftDeleted, Base):
    """An approval band (B2, 0278): a currency's [min, max) of the order total, and its stages."""

    __tablename__ = "po_approval_limits"
    __table_args__ = (
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_code"),
        CheckConstraint("min_total >= 0", name="min_not_negative"),
        CheckConstraint("max_total IS NULL OR max_total > min_total", name="range"),
        CheckConstraint("jsonb_typeof(stages) = 'array'", name="stages"),
        Index("ix_po_approval_limits_order", "tenant_id", "currency", "position"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3))
    min_total: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    max_total: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    stages: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")


class PoReceipt(TenantKeyed, Timestamps, Actors, SoftDeleted, Base):
    """Goods taken in against an order (WP-065 B3, 0276). Append-only: never changed or removed.

    A mistake is put right by a later document, never by rewriting this one, so no `version`
    (rule g covers records people edit); the app role holds SELECT and INSERT only.
    """

    __tablename__ = "po_receipts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "purchase_order_id"],
            ["purchase_orders.tenant_id", "purchase_orders.id"],
            name="fk_po_receipts_order",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "received_by"],
            ["users.tenant_id", "users.id"],
            name="fk_po_receipts_received_by",
        ),
        CheckConstraint("note IS NULL OR length(note) <= 2000", name="note_length"),
        UniqueConstraint("tenant_id", "display_id", name="uq_po_receipts_display_id"),
        Index("ix_po_receipts_order", "tenant_id", "purchase_order_id", "received_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    purchase_order_id: Mapped[uuid.UUID]
    display_id: Mapped[str] = mapped_column(String(20))
    received_by: Mapped[uuid.UUID]
    received_at: Mapped[datetime] = mapped_column(server_default=func.now())
    note: Mapped[str | None] = mapped_column(Text)
    # Where it was taken in (organization's site; no foreign key, rule e).
    site_id: Mapped[uuid.UUID | None]


class PoReceiptLine(TenantKeyed, Timestamps, Actors, SoftDeleted, Base):
    """How many of one order line a receipt took in, with any serial numbers (B3, 0276)."""

    __tablename__ = "po_receipt_lines"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "receipt_id"],
            ["po_receipts.tenant_id", "po_receipts.id"],
            name="fk_po_receipt_lines_receipt",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "purchase_order_line_id"],
            ["purchase_order_lines.tenant_id", "purchase_order_lines.id"],
            name="fk_po_receipt_lines_order_line",
        ),
        CheckConstraint("quantity BETWEEN 1 AND 1000000", name="quantity_range"),
        CheckConstraint("cardinality(serials) <= quantity", name="serials_count"),
        UniqueConstraint(
            "tenant_id", "receipt_id", "purchase_order_line_id", name="uq_po_receipt_lines_line"
        ),
        Index("ix_po_receipt_lines_order_line", "tenant_id", "purchase_order_line_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    receipt_id: Mapped[uuid.UUID]
    purchase_order_line_id: Mapped[uuid.UUID]
    quantity: Mapped[int] = mapped_column(Integer)
    serials: Mapped[list[str]] = mapped_column(
        ARRAY(String(100)), server_default=text("'{}'::varchar[]")
    )


INVOICE_MATCH_STATES = ("matched", "flagged", "accepted", "disputed")  # domain MatchState
INVOICE_MATCH_REASONS = ("over_invoiced", "price_off", "amount_off")  # domain MatchReason


class PoInvoice(TenantKeyed, Timestamps, Actors, SoftDeleted, Base):
    """A vendor's invoice against an order (WP-065 B5, 0285; PUR-011, PUR-012).

    Money in the order's currency, never converted. `match_state` is the three-way match's
    answer, worked out again on every save of any of the order's invoices; a flagged one is
    accepted or disputed by a person, with a reason (`decided_*`).

    A child of its order, as the lines are: every change is made under the ORDER's version
    (If-Match), bumps it and goes in its history, as one invoice's change can flip another's
    match. So no version of its own (rule g is met by the order's).
    """

    __tablename__ = "po_invoices"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "purchase_order_id"],
            ["purchase_orders.tenant_id", "purchase_orders.id"],
            name="fk_po_invoices_order",
        ),
        CheckConstraint("length(btrim(number)) BETWEEN 1 AND 100", name="number_length"),
        CheckConstraint("amount >= 0", name="amount_not_negative"),
        CheckConstraint("due_on IS NULL OR due_on >= received_on", name="due_after_received"),
        CheckConstraint("comments IS NULL OR length(comments) <= 2000", name="comments_length"),
        CheckConstraint(_codes("match_state", INVOICE_MATCH_STATES), name="match_state_code"),
        CheckConstraint(
            "match_reasons <@ ARRAY["
            + ", ".join(f"'{r}'" for r in INVOICE_MATCH_REASONS)
            + "]::varchar[]",
            name="match_reasons_codes",
        ),
        CheckConstraint(
            "(match_state IN ('accepted', 'disputed')) = (decided_by IS NOT NULL)",
            name="decided_when_decided",
        ),
        CheckConstraint(
            "decision_reason IS NULL OR length(btrim(decision_reason)) BETWEEN 1 AND 500",
            name="decision_reason_length",
        ),
        # One vendor number once per order among the live invoices (case aside).
        Index(
            "uq_po_invoices_number",
            "tenant_id",
            "purchase_order_id",
            text("lower(btrim(number))"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_po_invoices_order", "tenant_id", "purchase_order_id", "received_on"),
        # The payment reminder's daily pass (B5): live, reminder on, not yet sent.
        Index(
            "ix_po_invoices_remind",
            "tenant_id",
            "due_on",
            postgresql_where=text("remind AND reminded_on IS NULL AND deleted_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    purchase_order_id: Mapped[uuid.UUID]
    number: Mapped[str] = mapped_column(String(100))
    received_on: Mapped[date] = mapped_column(Date)
    due_on: Mapped[date | None] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    comments: Mapped[str | None] = mapped_column(Text)
    remind: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    reminded_on: Mapped[date | None] = mapped_column(Date)
    match_state: Mapped[str] = mapped_column(String(16))
    match_reasons: Mapped[list[str]] = mapped_column(
        ARRAY(String(32)), server_default=text("'{}'::varchar[]")
    )
    decided_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    decided_at: Mapped[datetime | None]
    decision_reason: Mapped[str | None] = mapped_column(String(500))


class PoInvoiceLine(TenantKeyed, Base):
    """What an invoice bills for one order line: changed with its invoice (its version)."""

    __tablename__ = "po_invoice_lines"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "invoice_id"],
            ["po_invoices.tenant_id", "po_invoices.id"],
            name="fk_po_invoice_lines_invoice",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "purchase_order_line_id"],
            ["purchase_order_lines.tenant_id", "purchase_order_lines.id"],
            name="fk_po_invoice_lines_order_line",
        ),
        CheckConstraint("quantity BETWEEN 1 AND 1000000", name="quantity_range"),
        CheckConstraint("unit_cost >= 0", name="unit_cost_not_negative"),
        UniqueConstraint(
            "tenant_id", "invoice_id", "purchase_order_line_id", name="uq_po_invoice_lines_line"
        ),
        Index("ix_po_invoice_lines_order_line", "tenant_id", "purchase_order_line_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    invoice_id: Mapped[uuid.UUID]
    purchase_order_line_id: Mapped[uuid.UUID]
    quantity: Mapped[int] = mapped_column(Integer)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(14, 2))


class ProcurementSettings(TenantKeyed, Base):
    """The tenant's procurement settings, created on first use (D-234: purchase order numbers).

    The defaults keep `PO-142`. `po_restart_yearly` needs `po_with_year` (the check below and
    domain/po_numbers.py), so a number never repeats.
    """

    __tablename__ = "procurement_settings"
    __table_args__ = (
        CheckConstraint("po_prefix ~ '^[A-Z]{2,6}$'", name="po_prefix_format"),
        CheckConstraint("po_padding BETWEEN 0 AND 8", name="po_padding_range"),
        CheckConstraint("po_with_year OR NOT po_restart_yearly", name="po_restart_needs_year"),
        CheckConstraint(
            "invoice_tolerance_percent BETWEEN 0 AND 100", name="invoice_tolerance_percent_range"
        ),
        CheckConstraint("invoice_tolerance_amount >= 0", name="invoice_tolerance_amount_range"),
    )

    po_prefix: Mapped[str] = mapped_column(String(6), server_default="PO")
    po_with_year: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    po_padding: Mapped[int] = mapped_column(Integer, server_default="0")
    po_restart_yearly: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # B3 (0276; Haider: no self-approval on money): who approved an order may not receive it.
    receive_separation: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    # B5 (0285): how far an invoice may be from its order and still match; either bound passes.
    # Both 0 by default: any difference is flagged for a person.
    invoice_tolerance_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), server_default="0")
    invoice_tolerance_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), server_default="0")
    version: Mapped[int] = mapped_column(Integer, server_default="1")
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=utc_now)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
