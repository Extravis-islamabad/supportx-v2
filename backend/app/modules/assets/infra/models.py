"""The asset catalogue's tables (migration 0080; parity 07 §1-4; D-141).

Constraint names and indexes live in the migration. These models mirror the columns so the
service can read and write them; the checks are repeated only where the service relies on them.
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
    ForeignKey,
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

from app.shared.db.models import Base, TenantEntity, TenantKeyed, utc_now

# Any: localised names, {"en": "...", "ar": "...", "ur": "..."}, checked by the domain.
Names = dict[str, Any]


class AssetLifeCycle(TenantEntity):
    """A set of allowed moves between states (REQ-AST-013)."""

    __tablename__ = "asset_life_cycles"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_asset_life_cycles_tenant_id_id"),
        Index(
            "uq_asset_life_cycles_code",
            "tenant_id",
            "code",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        # At most one default life cycle per tenant.
        Index(
            "uq_asset_life_cycles_default",
            "tenant_id",
            unique=True,
            postgresql_where=text("is_default AND deleted_at IS NULL"),
        ),
    )

    code: Mapped[str] = mapped_column(String(40))  # stable; names are display text only
    names: Mapped[Names] = mapped_column(JSONB)
    is_default: Mapped[bool] = mapped_column(Boolean, server_default="false")


class AssetState(TenantEntity):
    """A state an asset can be in, with its category (REQ-AST-012)."""

    __tablename__ = "asset_states"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_asset_states_tenant_id_id"),
        Index(
            "uq_asset_states_code",
            "tenant_id",
            "code",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        # One default state per category (the automatic moves go there).
        Index(
            "uq_asset_states_category_default",
            "tenant_id",
            "category",
            unique=True,
            postgresql_where=text("is_default_for_category AND deleted_at IS NULL"),
        ),
    )

    code: Mapped[str] = mapped_column(String(40))
    names: Mapped[Names] = mapped_column(JSONB)
    category: Mapped[str] = mapped_column(String(12))
    reason_required: Mapped[bool] = mapped_column(Boolean, server_default="false")
    is_default_for_category: Mapped[bool] = mapped_column(Boolean, server_default="false")
    system: Mapped[bool] = mapped_column(Boolean, server_default="false")
    sort: Mapped[int] = mapped_column(Integer, server_default="0")


class AssetLifeCycleTransition(Base):
    """One allowed move of a life cycle; an edit replaces the life cycle's rows."""

    __tablename__ = "asset_life_cycle_transitions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "life_cycle_id"],
            ["asset_life_cycles.tenant_id", "asset_life_cycles.id"],
            name="fk_asset_life_cycle_transitions_life_cycle",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "from_state_id"],
            ["asset_states.tenant_id", "asset_states.id"],
            name="fk_asset_life_cycle_transitions_from_state",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "to_state_id"],
            ["asset_states.tenant_id", "asset_states.id"],
            name="fk_asset_life_cycle_transitions_to_state",
        ),
        UniqueConstraint("tenant_id", "id", name="uq_asset_life_cycle_transitions_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "life_cycle_id",
            "from_state_id",
            "to_state_id",
            name="uq_asset_life_cycle_transitions_move",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"), sort_order=-90
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    life_cycle_id: Mapped[uuid.UUID] = mapped_column()
    from_state_id: Mapped[uuid.UUID] = mapped_column()
    to_state_id: Mapped[uuid.UUID] = mapped_column()
    reason_required: Mapped[bool] = mapped_column(Boolean, server_default="false")
    required_fields: Mapped[list[str]] = mapped_column(JSONB, server_default="[]")
    permission: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    created_by: Mapped[uuid.UUID | None] = mapped_column()


class AssetProductType(TenantEntity):
    """A node of the product type tree (REQ-AST-002, 003), IT or non-IT (D-141)."""

    __tablename__ = "asset_product_types"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_asset_product_types_tenant_id_id"),
        Index(
            "uq_asset_product_types_api_name",
            "tenant_id",
            "api_name",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_asset_product_types_parent", "tenant_id", "parent_id"),
        ForeignKeyConstraint(
            ["tenant_id", "parent_id"],
            ["asset_product_types.tenant_id", "asset_product_types.id"],
            name="fk_asset_product_types_parent",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "life_cycle_id"],
            ["asset_life_cycles.tenant_id", "asset_life_cycles.id"],
            name="fk_asset_product_types_life_cycle",
        ),
    )

    parent_id: Mapped[uuid.UUID | None] = mapped_column()
    api_name: Mapped[str] = mapped_column(String(64))
    names: Mapped[Names] = mapped_column(JSONB)
    icon: Mapped[str | None] = mapped_column(String(40))
    category: Mapped[str] = mapped_column(String(6))
    kind: Mapped[str] = mapped_column(String(12))
    description: Mapped[str | None] = mapped_column(Text)
    life_cycle_id: Mapped[uuid.UUID | None] = mapped_column()
    tag_pattern: Mapped[str | None] = mapped_column(String(40))
    ack_required: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # B9 data-wipe (D-257): whether a device of this type stores data, so its disposal needs a
    # wipe record. None: as its parent (a top-level type with none: it doesn't). Placeholder 9058.
    holds_data: Mapped[bool | None] = mapped_column(Boolean)
    sort: Mapped[int] = mapped_column(Integer, server_default="0")
    # 0136 (D-157): declining balance's factor on the straight-line rate for this type's assets.
    depreciation_factor: Mapped[Decimal] = mapped_column(Numeric(4, 2), server_default="2")


class AssetProduct(TenantEntity):
    """A product of a type (REQ-AST-005), with its price and tax apart (D-141)."""

    __tablename__ = "asset_products"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_asset_products_tenant_id_id"),
        Index("ix_asset_products_type", "tenant_id", "product_type_id"),
        Index("ix_asset_products_name", "tenant_id", "name", "id"),
        ForeignKeyConstraint(
            ["tenant_id", "product_type_id"],
            ["asset_product_types.tenant_id", "asset_product_types.id"],
            name="fk_asset_products_product_type",
        ),
    )

    product_type_id: Mapped[uuid.UUID] = mapped_column()
    name: Mapped[str] = mapped_column(String(200))
    manufacturer: Mapped[str | None] = mapped_column(String(200))
    part_number: Mapped[str | None] = mapped_column(String(100))
    price: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    tax: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    currency: Mapped[str | None] = mapped_column(String(3))
    gl_code: Mapped[str | None] = mapped_column(String(40))
    hide_from_purchase_orders: Mapped[bool] = mapped_column(Boolean, server_default="false")
    depreciation_method: Mapped[str | None] = mapped_column(String(30))
    useful_life_years: Mapped[int | None] = mapped_column(Integer)
    salvage_value: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    description: Mapped[str | None] = mapped_column(Text)


class AssetSettings(TenantKeyed, Base):
    """One row per tenant once an admin saves; Appendix A's defaults until then (D-041)."""

    __tablename__ = "asset_settings"

    tag_pattern: Mapped[str] = mapped_column(String(40), server_default="AST-{n}")
    age_basis: Mapped[str] = mapped_column(String(20), server_default="acquisition_date")
    cost_includes_tax: Mapped[bool] = mapped_column(Boolean, server_default="true")  # D-141
    copy_limit: Mapped[int] = mapped_column(Integer, server_default="50")
    site_follows_owner: Mapped[bool] = mapped_column(Boolean, server_default="false")
    portal_own_assets_only: Mapped[bool] = mapped_column(Boolean, server_default="true")
    email_include_assets: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # Days before a warranty ends that its managers hear of it (0114; Appendix A: 30).
    warranty_notice_days: Mapped[int] = mapped_column(Integer, server_default="30")
    scan_retention_months: Mapped[int] = mapped_column(Integer, server_default="6")
    # Requesters may book loanable assets from the portal (0130; REQ-AST-032 AC3; off by default).
    portal_booking: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # 0299 (WP-065 B9; D-232): disposal needs an approved request (off, all, product_types),
    # the approval stages ([{people, groups, roles, rule}]) and the cost-centre owner first.
    disposal_approval_mode: Mapped[str] = mapped_column(String(20), server_default="off")
    # Any: the stages as JSON, checked by domain/disposal_approval.py when saved.
    disposal_approval_stages: Mapped[list[Any]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    disposal_approval_owner_first: Mapped[bool] = mapped_column(Boolean, server_default="false")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=utc_now)
    created_by: Mapped[uuid.UUID | None] = mapped_column()
    updated_by: Mapped[uuid.UUID | None] = mapped_column()
    version: Mapped[int] = mapped_column(default=1, server_default="1")


# Search (WP-027 engine): the name and every identifier, so a serial, tag or barcode finds it.
_IDENTIFIERS = (
    "coalesce(tag, '') || ' ' || coalesce(serial_number, '') || ' '"
    " || coalesce(discovered_serial, '') || ' ' || coalesce(barcode, '')"
)
# The parser reads "AST-12" as "ast" and the number "-12": identifiers and custom text go in
# again with their separators as spaces, so "12" and "AST-12" both find it.
_SPLIT = "'[-./:#_]+'"
ASSET_SEARCH_VECTOR = (
    f"sx_search_vector(name || ' ' || {_IDENTIFIERS} || ' '"
    f" || regexp_replace({_IDENTIFIERS}, {_SPLIT}, ' ', 'g'),"
    " coalesce(description, '') || ' ' || coalesce(custom_text, '') || ' '"
    f" || regexp_replace(coalesce(custom_text, ''), {_SPLIT}, ' ', 'g'))"
)
ASSET_SEARCH_TEXT = f"sx_search_normalize(name || ' ' || {_IDENTIFIERS})"


class Asset(TenantEntity):
    """One asset (WP-049a s2; REQ-AST-007): what the tenant holds, of one product.

    The product's type is kept on the asset too (it decides the fields and whether the asset
    counts toward the plan's limit, D-141), and moves with a product change. Vendor, site and
    purchase order belong to other modules: plain IDs, checked through their interfaces.
    """

    __tablename__ = "assets"
    # The INSERT returns the database's defaults (timestamps, version), so a new asset needs no
    # SELECT after it (an import saves thousands, WP-049b).
    __mapper_args__ = {"eager_defaults": True}  # noqa: RUF012 - SQLAlchemy reads it as a dict
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_assets_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["asset_products.tenant_id", "asset_products.id"],
            name="fk_assets_product",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_type_id"],
            ["asset_product_types.tenant_id", "asset_product_types.id"],
            name="fk_assets_product_type",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "state_id"],
            ["asset_states.tenant_id", "asset_states.id"],
            name="fk_assets_state",
        ),
        # Unique per tenant when filled, ignoring case, trash included: a restored asset never
        # collides, and a deleted asset's tag is never reused (REQ-AST-007, 008).
        Index("uq_assets_tag", "tenant_id", text("lower(tag)"), unique=True),
        Index("uq_assets_serial", "tenant_id", text("lower(serial_number)"), unique=True),
        Index(  # 0277: one asset per received unit of a receipt line
            "uq_assets_tenant_receipt_unit",
            "tenant_id",
            "receipt_key",
            "purchase_order_line_id",
            "receipt_unit",
            unique=True,
            postgresql_where=text("receipt_key IS NOT NULL"),
        ),
        Index("ix_assets_updated", "tenant_id", "updated_at", "id"),
        Index("ix_assets_type", "tenant_id", "product_type_id"),
        # 0140 (REQ-AST-047 AC1, AC3): a product type tree node's assets, newest change first.
        Index(
            "ix_assets_type_updated",
            "tenant_id",
            "product_type_id",
            "updated_at",
            "id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_assets_state", "tenant_id", "state_id"),
        Index("ix_assets_vendor", "tenant_id", "vendor_id"),
        Index("ix_assets_site", "tenant_id", "site_id"),
        # Its managing group (0183, D-172): the `group` scope, plain ID (organization's).
        Index("ix_assets_managed_by_group", "tenant_id", "managed_by_group_id"),
        # Its holder (0111): a person, a department, or the asset it is fitted to.
        ForeignKeyConstraint(
            ["tenant_id", "owner_user_id"],
            ["users.tenant_id", "users.id"],
            name="fk_assets_owner_user",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "parent_asset_id"],
            ["assets.tenant_id", "assets.id"],
            name="fk_assets_parent_asset",
        ),
        Index("ix_assets_owner_user", "tenant_id", "owner_user_id"),
        Index("ix_assets_department", "tenant_id", "department_id"),
        Index("ix_assets_parent", "tenant_id", "parent_asset_id"),
        Index("ix_assets_search_vector", "search_vector", postgresql_using="gin"),
        Index(
            "ix_assets_search_text",
            "search_text",
            postgresql_using="gin",
            postgresql_ops={"search_text": "gin_trgm_ops"},
        ),
        Index("ix_assets_custom", "custom", postgresql_using="gin"),
        Index("ix_assets_cost_centre", "tenant_id", "cost_centre"),  # 0131: reports group by it
        Index("ix_assets_cost_centre_id", "tenant_id", "cost_centre_id"),  # 0264
        # 0134: the overdue-scan rule (REQ-AST-056) reads the last good scan.
        Index(
            "ix_assets_last_scanned",
            "tenant_id",
            "last_scanned_at",
            postgresql_where=text("last_scanned_at IS NOT NULL AND deleted_at IS NULL"),
        ),
    )

    name: Mapped[str] = mapped_column(String(200))
    product_id: Mapped[uuid.UUID] = mapped_column()
    product_type_id: Mapped[uuid.UUID] = mapped_column()
    state_id: Mapped[uuid.UUID] = mapped_column()
    tag: Mapped[str | None] = mapped_column(String(120))
    serial_number: Mapped[str | None] = mapped_column(String(120))
    discovered_serial: Mapped[str | None] = mapped_column(String(120))  # set by discovery only
    barcode: Mapped[str | None] = mapped_column(String(120))
    vendor_id: Mapped[uuid.UUID | None] = mapped_column()
    site_id: Mapped[uuid.UUID | None] = mapped_column()
    managed_by_group_id: Mapped[uuid.UUID | None] = mapped_column()
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column()
    department_id: Mapped[uuid.UUID | None] = mapped_column()
    parent_asset_id: Mapped[uuid.UUID | None] = mapped_column()
    loanable: Mapped[bool] = mapped_column(Boolean, server_default="false")  # 0114
    warranty_noticed_on: Mapped[date | None] = mapped_column(Date)  # the date last noticed
    location: Mapped[str | None] = mapped_column(String(200))
    purchase_order_id: Mapped[uuid.UUID | None] = mapped_column()  # WP-054
    # 0277: set only on assets a purchase order receipt made (receipt, line, unit 1..quantity).
    receipt_key: Mapped[str | None] = mapped_column(String(64))
    purchase_order_line_id: Mapped[uuid.UUID | None] = mapped_column()
    receipt_unit: Mapped[int | None] = mapped_column(Integer)
    # D-141: price and tax apart; the total is worked out. Currency of both.
    purchase_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    purchase_tax: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    currency: Mapped[str | None] = mapped_column(String(3))
    acquired_on: Mapped[date | None] = mapped_column(Date)
    warranty_expires_on: Mapped[date | None] = mapped_column(Date)
    expires_on: Mapped[date | None] = mapped_column(Date)
    description: Mapped[str | None] = mapped_column(Text)
    # 0131 (REQ-AST-038): free text until WP-054 brings real cost centres; the GL code
    # defaults from the product.
    cost_centre: Mapped[str | None] = mapped_column(String(60))
    # WP-065 B7 (0264, D-231): the organization's cost centre by ID (rule e: no foreign key);
    # `cost_centre` keeps its code beside it.
    cost_centre_id: Mapped[uuid.UUID | None]
    gl_code: Mapped[str | None] = mapped_column(String(40))
    # 0131 (REQ-AST-037): the asset's own depreciation (a method or "none"); NULL: the product's.
    depreciation_method: Mapped[str | None] = mapped_column(String(30))
    useful_life_years: Mapped[int | None] = mapped_column(Integer)
    salvage_value: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    custom: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    custom_text: Mapped[str | None] = mapped_column(Text)  # custom values as words, for search
    # 0134 (REQ-AST-054, 056): the last good scan, kept when old scans are cleaned up. Set by
    # the scan port only, never by a person: no version bump, no history of its own.
    last_scanned_at: Mapped[datetime | None]
    search_vector: Unmapped[Any] = unmapped_column(
        TSVECTOR, Computed(ASSET_SEARCH_VECTOR, persisted=True)
    )
    search_text: Unmapped[str] = unmapped_column(Text, Computed(ASSET_SEARCH_TEXT, persisted=True))


class AssetDisposal(TenantEntity):
    """How an asset was disposed of (migration 0108; REQ-AST-017): one record per asset.

    The approver is a person of the tenant (a same-tenant foreign key to users, as for the
    asset's own references); the certificate is a file linked to this record.
    """

    __tablename__ = "asset_disposals"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_asset_disposals_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["assets.tenant_id", "assets.id"],
            name="fk_asset_disposals_asset",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "approved_by"],
            ["users.tenant_id", "users.id"],
            name="fk_asset_disposals_approver",
        ),
        Index("uq_asset_disposals_asset", "tenant_id", "asset_id", unique=True),
        Index("ix_asset_disposals_on", "tenant_id", "disposed_on", "id"),
    )

    asset_id: Mapped[uuid.UUID]
    disposed_on: Mapped[date] = mapped_column(Date)
    method: Mapped[str] = mapped_column(String(40))
    reason: Mapped[str] = mapped_column(Text)
    cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    currency: Mapped[str | None] = mapped_column(String(3))
    approved_by: Mapped[uuid.UUID | None]


class AssetDisposalApprovalType(TenantKeyed, Base):
    """A product type whose subtree needs disposal approval (0299; D-232, `product_types` mode)."""

    __tablename__ = "asset_disposal_approval_types"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "product_type_id"],
            ["asset_product_types.tenant_id", "asset_product_types.id"],
            name="fk_asset_disposal_approval_types_type",
        ),
    )

    product_type_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    created_by: Mapped[uuid.UUID | None]


class AssetDisposalRequest(TenantEntity):
    """A request to dispose of an asset, decided on the approval engine (0299; D-232).

    It keeps the disposal's values as requested; once approved they are the disposal's, locked
    (money: nothing changes after approval). One open (pending or approved) request per asset.
    """

    __tablename__ = "asset_disposal_requests"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_asset_disposal_requests_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["assets.tenant_id", "assets.id"],
            name="fk_asset_disposal_requests_asset",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "requester_id"],
            ["users.tenant_id", "users.id"],
            name="fk_asset_disposal_requests_requester",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "decided_by"],
            ["users.tenant_id", "users.id"],
            name="fk_asset_disposal_requests_decider",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "disposal_id"],
            ["asset_disposals.tenant_id", "asset_disposals.id"],
            name="fk_asset_disposal_requests_disposal",
        ),
        Index(
            "uq_asset_disposal_requests_open",
            "tenant_id",
            "asset_id",
            unique=True,
            postgresql_where=text("status IN ('pending', 'approved') AND deleted_at IS NULL"),
        ),
        Index("ix_asset_disposal_requests_asset", "tenant_id", "asset_id", "created_at"),
        Index("ix_asset_disposal_requests_status", "tenant_id", "status", "updated_at"),
    )

    asset_id: Mapped[uuid.UUID]
    status: Mapped[str] = mapped_column(String(20))
    round: Mapped[int] = mapped_column(Integer, server_default="0")
    requester_id: Mapped[uuid.UUID]
    disposed_on: Mapped[date] = mapped_column(Date)
    method: Mapped[str] = mapped_column(String(40))
    reason: Mapped[str] = mapped_column(Text)
    cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    currency: Mapped[str | None] = mapped_column(String(3))
    components: Mapped[str | None] = mapped_column(String(10))
    decided_at: Mapped[datetime | None]
    decided_by: Mapped[uuid.UUID | None]
    disposal_id: Mapped[uuid.UUID | None]


class AssetDisposalWipe(TenantEntity):
    """How an asset's data was wiped before it is disposed of (9013, placeholder; D-257).

    One live record per asset not yet disposed; disposing of the asset consumes it
    (`consumed_at`). The vendor is procurement's and the certificate a file of the shared files
    service: neither is a foreign key.
    """

    __tablename__ = "asset_disposal_wipes"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_asset_disposal_wipes_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["assets.tenant_id", "assets.id"],
            name="fk_asset_disposal_wipes_asset",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "wiped_by_id"],
            ["users.tenant_id", "users.id"],
            name="fk_asset_disposal_wipes_wiped_by",
        ),
        Index(
            "uq_asset_disposal_wipes_live",
            "tenant_id",
            "asset_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL AND consumed_at IS NULL"),
        ),
        Index("ix_asset_disposal_wipes_asset", "tenant_id", "asset_id", "created_at"),
    )

    asset_id: Mapped[uuid.UUID]
    method: Mapped[str] = mapped_column(String(30))
    note: Mapped[str | None] = mapped_column(Text)
    wiped_on: Mapped[date] = mapped_column(Date)
    wiped_by_id: Mapped[uuid.UUID | None]
    vendor_id: Mapped[uuid.UUID | None]
    certificate_file_id: Mapped[uuid.UUID | None]
    consumed_at: Mapped[datetime | None]


class AssetAssignment(TenantEntity):
    """One holding of an asset (migration 0111; REQ-AST-019): by whom, from when to when.

    Never rewritten: a new holder ends the current row and starts another. At most one current
    row per asset (a partial unique index). A disputed acknowledgement leaves it as it is.
    """

    __tablename__ = "asset_assignments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["assets.tenant_id", "assets.id"],
            name="fk_asset_assignments_asset",
        ),
        Index("ix_asset_assignments_asset", "tenant_id", "asset_id", "started_at"),
        Index("ix_asset_assignments_holder", "tenant_id", "holder_kind", "holder_id", "started_at"),
        Index(
            "uq_asset_assignments_current",
            "tenant_id",
            "asset_id",
            unique=True,
            postgresql_where=text("ended_at IS NULL AND deleted_at IS NULL"),
        ),
    )

    asset_id: Mapped[uuid.UUID]
    holder_kind: Mapped[str] = mapped_column(String(20))
    holder_id: Mapped[uuid.UUID]
    started_at: Mapped[datetime]
    ended_at: Mapped[datetime | None]
    source: Mapped[str] = mapped_column(String(20))


class AssetRelationship(TenantEntity):
    """A typed link between two assets (migration 0111; REQ-AST-027), shown from both ends."""

    __tablename__ = "asset_relationships"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "from_asset_id"],
            ["assets.tenant_id", "assets.id"],
            name="fk_asset_relationships_from",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "to_asset_id"],
            ["assets.tenant_id", "assets.id"],
            name="fk_asset_relationships_to",
        ),
        Index(
            "uq_asset_relationships_link",
            "tenant_id",
            "from_asset_id",
            "to_asset_id",
            "kind",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_asset_relationships_to", "tenant_id", "to_asset_id"),
    )

    from_asset_id: Mapped[uuid.UUID]
    to_asset_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(String(30))


class AssetAcknowledgement(TenantEntity):
    """A person acknowledges an asset given to them (migration 0112; REQ-AST-023).

    One per holding. A dispute keeps the holding and its history exactly as they are.
    """

    __tablename__ = "asset_acknowledgements"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["assets.tenant_id", "assets.id"],
            name="fk_asset_acknowledgements_asset",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            name="fk_asset_acknowledgements_user",
        ),
        # One per holding outside audits; one per holding and audit inside them (0134), so each
        # self-audit asks again (REQ-AST-042 AC2).
        Index(
            "uq_asset_acknowledgements_assignment",
            "tenant_id",
            "assignment_id",
            unique=True,
            postgresql_where=text("audit_id IS NULL"),
        ),
        Index(
            "uq_asset_acknowledgements_audit",
            "tenant_id",
            "audit_id",
            "assignment_id",
            unique=True,
            postgresql_where=text("audit_id IS NOT NULL"),
        ),
        ForeignKeyConstraint(
            ["tenant_id", "audit_id"],
            ["asset_audits.tenant_id", "asset_audits.id"],
            name="fk_asset_acknowledgements_audit",
        ),
        Index("ix_asset_acknowledgements_user", "tenant_id", "user_id", "status"),
    )

    asset_id: Mapped[uuid.UUID]
    assignment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("asset_assignments.id"))
    user_id: Mapped[uuid.UUID]
    status: Mapped[str] = mapped_column(String(20), server_default="pending")
    comment: Mapped[str | None] = mapped_column(Text)
    channel: Mapped[str | None] = mapped_column(String(20))
    answered_at: Mapped[datetime | None]
    audit_id: Mapped[uuid.UUID | None]  # 0134: asked by this self-audit (REQ-AST-042 AC2)


class AssetGroup(TenantEntity):
    """A named group of assets (migration 0113; REQ-AST-028): static, or a saved filter."""

    __tablename__ = "asset_groups"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_asset_groups_tenant_id_id"),
        Index(
            "uq_asset_groups_name",
            "tenant_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(20))
    # Any: a shared filter DSL tree (app/shared/api/filters.py), checked when saved.
    filter: Mapped[Any | None] = mapped_column(
        JSONB(none_as_null=True)
    )  # None is SQL NULL (the kind check)


class AssetGroupMember(TenantKeyed, Base):
    """A static group's member (migration 0113)."""

    __tablename__ = "asset_group_members"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "group_id"],
            ["asset_groups.tenant_id", "asset_groups.id"],
            name="fk_asset_group_members_group",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["assets.tenant_id", "assets.id"],
            name="fk_asset_group_members_asset",
        ),
        Index("ix_asset_group_members_asset", "tenant_id", "asset_id"),
    )

    group_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    asset_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    created_by: Mapped[uuid.UUID | None]


class AssetLoan(TenantEntity):
    """A loan of one or more assets to a person (migration 0114; REQ-AST-030).

    0130: its display ID (LN-1; loans made before have none), the department it is lent to (the
    borrower collects it for them), its site, and the booking it was handed over from.
    """

    __tablename__ = "asset_loans"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_asset_loans_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "borrower_id"],
            ["users.tenant_id", "users.id"],
            name="fk_asset_loans_borrower",
        ),
        Index(
            "ix_asset_loans_open_due",
            "tenant_id",
            "due_at",
            postgresql_where=text("closed_at IS NULL AND deleted_at IS NULL"),
        ),
        Index("ix_asset_loans_borrower", "tenant_id", "borrower_id"),
        Index(
            "uq_asset_loans_display_id",
            "tenant_id",
            "display_id",
            unique=True,
            postgresql_where=text("display_id IS NOT NULL"),
        ),
        Index("ix_asset_loans_site_id", "tenant_id", "site_id"),
    )

    borrower_id: Mapped[uuid.UUID]
    display_id: Mapped[str | None] = mapped_column(String(20))
    department_id: Mapped[uuid.UUID | None]
    site_id: Mapped[uuid.UUID | None]
    booking_id: Mapped[uuid.UUID | None]
    starts_at: Mapped[datetime]
    due_at: Mapped[datetime]
    closed_at: Mapped[datetime | None]
    comment: Mapped[str | None] = mapped_column(Text)
    due_noticed_at: Mapped[datetime | None]
    overdue_noticed_at: Mapped[datetime | None]


class AssetLoanItem(TenantEntity):
    """One asset of a loan, and how it came back (migration 0114; REQ-AST-031).

    At most one unreturned item per asset: the database refuses a second open loan.
    """

    __tablename__ = "asset_loan_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "loan_id"],
            ["asset_loans.tenant_id", "asset_loans.id"],
            name="fk_asset_loan_items_loan",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["assets.tenant_id", "assets.id"],
            name="fk_asset_loan_items_asset",
        ),
        Index(
            "uq_asset_loan_items_out",
            "tenant_id",
            "asset_id",
            unique=True,
            postgresql_where=text("returned_at IS NULL AND deleted_at IS NULL"),
        ),
        Index("ix_asset_loan_items_loan", "tenant_id", "loan_id"),
    )

    loan_id: Mapped[uuid.UUID]
    asset_id: Mapped[uuid.UUID]
    returned_at: Mapped[datetime | None]
    outcome: Mapped[str | None] = mapped_column(String(20))
    return_comment: Mapped[str | None] = mapped_column(Text)


# --- consumables, minimum stock, bookings (migration 0130; WP-049b s1) ------------------------


class AssetConsumable(TenantEntity):
    """A consumable product kept in stock (REQ-AST-033): its batch tracking is fixed when made."""

    __tablename__ = "asset_consumables"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_asset_consumables_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["asset_products.tenant_id", "asset_products.id"],
            name="fk_asset_consumables_product",
        ),
        Index(
            "uq_asset_consumables_product",
            "tenant_id",
            "product_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_asset_consumables_updated", "tenant_id", "updated_at", "id"),
    )

    product_id: Mapped[uuid.UUID]
    batch_tracked: Mapped[bool] = mapped_column(Boolean)
    barcode: Mapped[str | None] = mapped_column(String(120))
    vendor_id: Mapped[uuid.UUID | None]  # procurement's vendor, checked through its interface
    unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))  # base currency
    comment: Mapped[str | None] = mapped_column(Text)


class AssetConsumableStock(TenantEntity):
    """How many of a consumable a site holds (REQ-AST-033); never below zero (REQ-AST-034)."""

    __tablename__ = "asset_consumable_stocks"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_asset_consumable_stocks_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "consumable_id"],
            ["asset_consumables.tenant_id", "asset_consumables.id"],
            name="fk_asset_consumable_stocks_consumable",
        ),
        Index(
            "uq_asset_consumable_stocks_site",
            "tenant_id",
            "consumable_id",
            "site_id",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
        Index("ix_asset_consumable_stocks_site_id", "tenant_id", "site_id"),
    )

    consumable_id: Mapped[uuid.UUID]
    site_id: Mapped[uuid.UUID | None]
    location: Mapped[str | None] = mapped_column(String(200))
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), server_default="0")
    low_alerted_at: Mapped[datetime | None]


class AssetConsumableBatch(TenantEntity):
    """A lot of a batch-tracked consumable at one site (REQ-AST-033 AC2)."""

    __tablename__ = "asset_consumable_batches"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_asset_consumable_batches_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "consumable_id"],
            ["asset_consumables.tenant_id", "asset_consumables.id"],
            name="fk_asset_consumable_batches_consumable",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "stock_id"],
            ["asset_consumable_stocks.tenant_id", "asset_consumable_stocks.id"],
            name="fk_asset_consumable_batches_stock",
        ),
        Index(
            "uq_asset_consumable_batches_lot",
            "tenant_id",
            "stock_id",
            text("lower(lot_number)"),
            unique=True,
        ),
        Index("ix_asset_consumable_batches_expiry", "tenant_id", "consumable_id", "expires_on"),
    )

    consumable_id: Mapped[uuid.UUID]
    stock_id: Mapped[uuid.UUID]
    lot_number: Mapped[str] = mapped_column(String(120))
    reference: Mapped[str | None] = mapped_column(String(120))
    manufactured_on: Mapped[date | None] = mapped_column(Date)
    expires_on: Mapped[date | None] = mapped_column(Date)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), server_default="0")


class AssetConsumableMovement(Base):
    """One line of the stock ledger (REQ-AST-033, 034): append-only, never changed.

    The application role may only read and add rows (0130's grant), so there is no version or
    soft delete. `work_item_id` is the request it was allocated from: only an ID (rule e).
    """

    __tablename__ = "asset_consumable_movements"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "consumable_id"],
            ["asset_consumables.tenant_id", "asset_consumables.id"],
            name="fk_asset_consumable_movements_consumable",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "stock_id"],
            ["asset_consumable_stocks.tenant_id", "asset_consumable_stocks.id"],
            name="fk_asset_consumable_movements_stock",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "batch_id"],
            ["asset_consumable_batches.tenant_id", "asset_consumable_batches.id"],
            name="fk_asset_consumable_movements_batch",
        ),
        Index(
            "ix_asset_consumable_movements_consumable", "tenant_id", "consumable_id", "created_at"
        ),
        Index(
            "ix_asset_consumable_movements_work_item",
            "tenant_id",
            "work_item_id",
            postgresql_where=text("work_item_id IS NOT NULL"),
        ),
        Index(
            "ix_asset_consumable_movements_recipient", "tenant_id", "recipient_kind", "recipient_id"
        ),
        Index(  # 0277: one "receive" movement per receipt line
            "uq_asset_consumable_movements_tenant_receipt",
            "tenant_id",
            "receipt_key",
            "purchase_order_line_id",
            unique=True,
            postgresql_where=text("receipt_key IS NOT NULL"),
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"), sort_order=-90
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=utc_now
    )  # append-only (no UPDATE grant); the shared rule still holds
    created_by: Mapped[uuid.UUID | None] = mapped_column()
    updated_by: Mapped[uuid.UUID | None] = mapped_column()
    consumable_id: Mapped[uuid.UUID] = mapped_column()
    stock_id: Mapped[uuid.UUID] = mapped_column()
    batch_id: Mapped[uuid.UUID | None] = mapped_column()
    kind: Mapped[str] = mapped_column(String(12))
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    balance_after: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    happened_on: Mapped[date] = mapped_column(Date)
    recipient_kind: Mapped[str | None] = mapped_column(String(20))
    recipient_id: Mapped[uuid.UUID | None] = mapped_column()
    work_item_id: Mapped[uuid.UUID | None] = mapped_column()
    unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    comment: Mapped[str | None] = mapped_column(Text)
    # 0277: set only on the movement a purchase order receipt line made.
    receipt_key: Mapped[str | None] = mapped_column(String(64))
    purchase_order_line_id: Mapped[uuid.UUID | None] = mapped_column()


class AssetStockRule(TenantEntity):
    """A minimum stock per product type or product, and per site or all sites (REQ-AST-035)."""

    __tablename__ = "asset_stock_rules"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "product_type_id"],
            ["asset_product_types.tenant_id", "asset_product_types.id"],
            name="fk_asset_stock_rules_product_type",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["asset_products.tenant_id", "asset_products.id"],
            name="fk_asset_stock_rules_product",
        ),
        Index(
            "uq_asset_stock_rules_target",
            "tenant_id",
            "product_type_id",
            "product_id",
            "site_id",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    product_type_id: Mapped[uuid.UUID | None]
    product_id: Mapped[uuid.UUID | None]
    site_id: Mapped[uuid.UUID | None]
    min_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    # Any: a JSON array of user IDs (strings), checked by the service when saved.
    notify_user_ids: Mapped[list[Any]] = mapped_column(JSONB, server_default="[]")
    create_purchase_request: Mapped[bool] = mapped_column(Boolean, server_default="false")
    reorder_quantity: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))


class AssetBooking(TenantEntity):
    """One asset held ahead for a person, for a period (REQ-AST-032)."""

    __tablename__ = "asset_bookings"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["assets.tenant_id", "assets.id"],
            name="fk_asset_bookings_asset",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "borrower_id"],
            ["users.tenant_id", "users.id"],
            name="fk_asset_bookings_borrower",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "loan_id"],
            ["asset_loans.tenant_id", "asset_loans.id"],
            name="fk_asset_bookings_loan",
        ),
        Index(
            "ix_asset_bookings_asset_open",
            "tenant_id",
            "asset_id",
            "starts_at",
            postgresql_where=text("status = 'booked' AND deleted_at IS NULL"),
        ),
        Index("ix_asset_bookings_borrower", "tenant_id", "borrower_id"),
    )

    asset_id: Mapped[uuid.UUID]
    borrower_id: Mapped[uuid.UUID]
    department_id: Mapped[uuid.UUID | None]
    starts_at: Mapped[datetime]
    ends_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(String(20), server_default="booked")
    loan_id: Mapped[uuid.UUID | None]
    channel: Mapped[str] = mapped_column(String(20), server_default="console")
    comment: Mapped[str | None] = mapped_column(Text)


class AssetCost(TenantEntity):
    """One cost line of an asset (migration 0131; REQ-AST-036), in the tenant's base currency."""

    __tablename__ = "asset_costs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["assets.tenant_id", "assets.id"],
            name="fk_asset_costs_asset",
        ),
        Index(
            "ix_asset_costs_asset",
            "tenant_id",
            "asset_id",
            "incurred_on",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    asset_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(String(20))
    incurred_on: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    description: Mapped[str | None] = mapped_column(String(500))


class AssetNote(TenantEntity):
    """A note on an asset (migration 0131; REQ-AST-050): sanitised rich text, staff only."""

    __tablename__ = "asset_notes"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["assets.tenant_id", "assets.id"],
            name="fk_asset_notes_asset",
        ),
        Index("ix_asset_notes_asset", "tenant_id", "asset_id", "created_at", "id"),
    )

    asset_id: Mapped[uuid.UUID]
    body: Mapped[str] = mapped_column(Text)
    mentioned_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid), server_default="{}")
    edited_at: Mapped[datetime | None]
    deleted_by: Mapped[uuid.UUID | None]


class AssetValuation(TenantKeyed, Base):
    """An asset's book value today and its total cost of ownership (0131; REQ-AST-038 AC2).

    Derived from the asset, its product and its cost lines: refreshed when they change and once
    a day (book values move with time). What reports group by cost centre; the record page
    always works its figures out afresh.
    """

    __tablename__ = "asset_valuations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["assets.tenant_id", "assets.id"],
            name="fk_asset_valuations_asset",
        ),
        Index("ix_asset_valuations_valued_on", "tenant_id", "valued_on"),
    )

    asset_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    book_value: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))  # None: no cost known
    total_cost: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    valued_on: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=utc_now)
    created_by: Mapped[uuid.UUID | None] = mapped_column()
    updated_by: Mapped[uuid.UUID | None] = mapped_column()


# --- WP-049b s3 (migration 0134): labels, audits, scan history, the overdue-scan rule ---------


class AssetLabelJob(TenantEntity):
    """One PDF of labels, built by the worker (REQ-AST-039): progress, the file, or why not.

    Not edited by people (the worker moves it from running to ready or failed), so no If-Match.
    """

    __tablename__ = "asset_label_jobs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_asset_label_jobs_tenant_id_id"),
        Index("ix_asset_label_jobs_requested", "tenant_id", "requested_by", "created_at"),
    )

    requested_by: Mapped[uuid.UUID]
    target: Mapped[str] = mapped_column(String(12))  # asset | vendor_code
    layout: Mapped[str] = mapped_column(String(12))
    symbology: Mapped[str] = mapped_column(String(10))
    language: Mapped[str] = mapped_column(String(5))
    asset_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid), server_default="{}")
    codes: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    item_count: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), server_default="running")
    problem: Mapped[str | None] = mapped_column(String(60))
    done: Mapped[int] = mapped_column(Integer, server_default="0")
    pages: Mapped[int | None] = mapped_column(Integer)
    size_bytes: Mapped[int | None]
    object_key: Mapped[str | None] = mapped_column(String(300))
    reprint_of: Mapped[uuid.UUID | None]
    finished_at: Mapped[datetime | None]
    expires_at: Mapped[datetime | None]


class AssetLabelPrint(Base):
    """One print or reprint of labels (REQ-AST-039 AC3): append-only, never changed.

    The application role may only read and add rows (0134's grant): no version, no soft delete.
    """

    __tablename__ = "asset_label_prints"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "job_id"],
            ["asset_label_jobs.tenant_id", "asset_label_jobs.id"],
            name="fk_asset_label_prints_job",
        ),
        Index("ix_asset_label_prints_created", "tenant_id", "created_at", "id"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"), sort_order=-90
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=utc_now
    )  # append-only (no UPDATE grant); the shared rule still holds
    created_by: Mapped[uuid.UUID | None] = mapped_column()
    updated_by: Mapped[uuid.UUID | None] = mapped_column()
    job_id: Mapped[uuid.UUID] = mapped_column()
    target: Mapped[str] = mapped_column(String(12))
    layout: Mapped[str] = mapped_column(String(12))
    symbology: Mapped[str] = mapped_column(String(10))
    asset_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid), server_default="{}")
    codes: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    item_count: Mapped[int] = mapped_column(Integer)
    reprint: Mapped[bool] = mapped_column(Boolean, server_default="false")


class AssetAudit(TenantEntity):
    """An asset audit (REQ-AST-042): its scope, plan and state (draft, running, closed)."""

    __tablename__ = "asset_audits"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_asset_audits_tenant_id_id"),
        Index("uq_asset_audits_display_id", "tenant_id", "display_id", unique=True),
        Index("ix_asset_audits_updated", "tenant_id", "updated_at", "id"),
    )

    display_id: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(12))  # technician | self
    description: Mapped[str | None] = mapped_column(Text)
    site_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid), server_default="{}")
    product_type_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid), server_default="{}")
    group_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid), server_default="{}")
    planned_start: Mapped[date | None] = mapped_column(Date)
    planned_end: Mapped[date | None] = mapped_column(Date)
    state: Mapped[str] = mapped_column(String(10), server_default="draft")
    started_at: Mapped[datetime | None]
    started_by: Mapped[uuid.UUID | None]
    closed_at: Mapped[datetime | None]
    closed_by: Mapped[uuid.UUID | None]


class AssetAuditAuditor(TenantKeyed, Base):
    """A person named to audit (REQ-AST-042): only they mark the audit's items."""

    __tablename__ = "asset_audit_auditors"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "audit_id"],
            ["asset_audits.tenant_id", "asset_audits.id"],
            name="fk_asset_audit_auditors_audit",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            name="fk_asset_audit_auditors_user",
        ),
        Index("ix_asset_audit_auditors_user", "tenant_id", "user_id"),
    )

    audit_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=utc_now)
    created_by: Mapped[uuid.UUID | None] = mapped_column()
    updated_by: Mapped[uuid.UUID | None] = mapped_column()


class AssetAuditItem(TenantEntity):
    """One asset in an audit (REQ-AST-043): expected (frozen at start) or found unexpectedly."""

    __tablename__ = "asset_audit_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "audit_id"],
            ["asset_audits.tenant_id", "asset_audits.id"],
            name="fk_asset_audit_items_audit",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["assets.tenant_id", "assets.id"],
            name="fk_asset_audit_items_asset",
        ),
        Index("uq_asset_audit_items_asset", "tenant_id", "audit_id", "asset_id", unique=True),
        Index("ix_asset_audit_items_result", "tenant_id", "audit_id", "result"),
    )

    audit_id: Mapped[uuid.UUID]
    asset_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(String(12))  # expected | unexpected
    expected_site_id: Mapped[uuid.UUID | None]  # the asset's site when the audit started
    result: Mapped[str | None] = mapped_column(String(12))
    marked_by: Mapped[uuid.UUID | None]
    marked_at: Mapped[datetime | None]
    method: Mapped[str | None] = mapped_column(String(10))  # scanned | manual
    seen_site_id: Mapped[uuid.UUID | None]
    note: Mapped[str | None] = mapped_column(String(500))
    dispute_comment: Mapped[str | None] = mapped_column(Text)  # a self-audit holder's "why"
    fix: Mapped[str | None] = mapped_column(String(14))  # the last fix applied from the audit
    fixed_at: Mapped[datetime | None]
    fixed_by: Mapped[uuid.UUID | None]


class AssetScan(Base):
    """One scan of an asset (REQ-AST-054): append-only; the retention clean-up deletes it."""

    __tablename__ = "asset_scans"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["assets.tenant_id", "assets.id"],
            name="fk_asset_scans_asset",
        ),
        Index("ix_asset_scans_asset", "tenant_id", "asset_id", "scanned_at", "id"),
        Index("ix_asset_scans_scanned", "tenant_id", "scanned_at"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"), sort_order=-90
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=utc_now
    )  # append-only (no UPDATE grant); the shared rule still holds
    created_by: Mapped[uuid.UUID | None] = mapped_column()
    updated_by: Mapped[uuid.UUID | None] = mapped_column()
    asset_id: Mapped[uuid.UUID] = mapped_column()
    scanned_at: Mapped[datetime] = mapped_column()
    source: Mapped[str] = mapped_column(String(10))
    scan_type: Mapped[str | None] = mapped_column(String(12))
    result: Mapped[str] = mapped_column(String(10))
    failure_reason: Mapped[str | None] = mapped_column(String(30))
    # Any: [{"kind": "hardware_added", "category": "disk", "name": ..., ...}], domain/scans.py.
    changes: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))


class AssetOverdueRule(TenantKeyed, Base):
    """The tenant's overdue-scan rule (REQ-AST-056): off by default; trash at most, never delete."""

    __tablename__ = "asset_overdue_rules"

    enabled: Mapped[bool] = mapped_column(Boolean, server_default="false")
    days: Mapped[int] = mapped_column(Integer, server_default="60")
    product_type_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid), server_default="{}")
    action: Mapped[str] = mapped_column(String(12), server_default="move_state")
    state_id: Mapped[uuid.UUID | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=utc_now)
    created_by: Mapped[uuid.UUID | None] = mapped_column()
    updated_by: Mapped[uuid.UUID | None] = mapped_column()
    version: Mapped[int] = mapped_column(default=1, server_default="1")


class AssetOverdueRun(Base):
    """One run of the overdue-scan rule and what it changed (REQ-AST-056): append-only."""

    __tablename__ = "asset_overdue_runs"
    __table_args__ = (Index("ix_asset_overdue_runs_ran", "tenant_id", "ran_at"),)

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"), sort_order=-90
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=utc_now
    )  # append-only (no UPDATE grant); the shared rule still holds
    created_by: Mapped[uuid.UUID | None] = mapped_column()
    updated_by: Mapped[uuid.UUID | None] = mapped_column()
    ran_at: Mapped[datetime] = mapped_column()
    days: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(12))
    state_id: Mapped[uuid.UUID | None] = mapped_column()
    changed_count: Mapped[int] = mapped_column(Integer)
    # Any: [{"asset_id": ..., "from_state_id": ..., "to_state_id": ...}] (IDs only).
    changed: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))


# --- bulk jobs, merges and imports (migration 0145; WP-049b S4b) ------------------------------


class AssetBulkJob(TenantEntity):
    """A bulk action on up to 1,000 assets (REQ-AST-051), run by the consumers worker.

    The assets are frozen when the job is asked for (`asset_ids`); each runs as the requester
    (`created_by`) through the single-asset service call, with its own permission and scope
    checks. `results` holds one entry per finished asset: {"id", "tag", "outcome", "code",
    "field", "params"} (codes only; the screen words them).
    """

    __tablename__ = "asset_bulk_jobs"
    __table_args__ = (
        Index("ix_asset_bulk_jobs_requested", "tenant_id", "created_by", "created_at"),
        Index(
            "ix_asset_bulk_jobs_pending",
            "tenant_id",
            "created_at",
            postgresql_where=text("status IN ('queued', 'running') AND deleted_at IS NULL"),
        ),
    )

    action: Mapped[str] = mapped_column(String(20))
    # Edit: the fields to set; move: the state and reason; assign: the holder. IDs and codes.
    changes: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    source: Mapped[str] = mapped_column(String(20))  # history source of the request (ui, api)
    asset_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid))
    status: Mapped[str] = mapped_column(String(20), server_default="queued")
    total: Mapped[int] = mapped_column(Integer)
    processed: Mapped[int] = mapped_column(Integer, server_default="0")
    done_count: Mapped[int] = mapped_column(Integer, server_default="0")
    skipped_count: Mapped[int] = mapped_column(Integer, server_default="0")
    results: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class AssetMerge(TenantEntity):
    """One asset merged into another (REQ-AST-052), and the alias it leaves.

    The merged asset is in the trash; its tag, serial and barcode stay on it (unique, trash
    included) and are copied here, so they still find the survivor. `mapping` is the field-by-
    field choice ([{"field", "side"}], codes only; the values are in each asset's history).
    A restore of the merged asset ends the alias (`restored_at`); it never undoes the merge.
    """

    __tablename__ = "asset_merges"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "survivor_id"],
            ["assets.tenant_id", "assets.id"],
            name="fk_asset_merges_survivor",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "merged_id"],
            ["assets.tenant_id", "assets.id"],
            name="fk_asset_merges_merged",
        ),
        Index(
            "uq_asset_merges_merged",
            "tenant_id",
            "merged_id",
            unique=True,
            postgresql_where=text("restored_at IS NULL AND deleted_at IS NULL"),
        ),
        Index("ix_asset_merges_survivor", "tenant_id", "survivor_id"),
        Index("ix_asset_merges_tag", "tenant_id", text("lower(merged_tag)")),
        Index("ix_asset_merges_serial", "tenant_id", text("lower(merged_serial)")),
        Index("ix_asset_merges_barcode", "tenant_id", text("lower(merged_barcode)")),
    )

    survivor_id: Mapped[uuid.UUID]
    merged_id: Mapped[uuid.UUID]
    merged_tag: Mapped[str | None] = mapped_column(String(120))
    merged_serial: Mapped[str | None] = mapped_column(String(120))
    merged_barcode: Mapped[str | None] = mapped_column(String(120))
    # Any: [{"field": "name", "side": "survivor"}, ...] (codes only).
    mapping: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    restored_at: Mapped[datetime | None]
    restored_by: Mapped[uuid.UUID | None]


class AssetImport(TenantEntity):
    """One CSV or Excel file of assets, consumables or vendors (REQ-AST-053), in the background.

    A dry run reads and checks every row inside savepoints it rolls back, so nothing changes;
    it ends `checked`, keeping the file for the real run. The file is cleared once the real run
    has read it. Results keep counts and per-row problems (row, field, code), never values.
    """

    __tablename__ = "asset_imports"
    __table_args__ = (
        Index("ix_asset_imports_requested", "tenant_id", "created_by", "created_at"),
        Index(
            "ix_asset_imports_pending",
            "tenant_id",
            "created_at",
            postgresql_where=text("status IN ('queued', 'running') AND deleted_at IS NULL"),
        ),
    )

    kind: Mapped[str] = mapped_column(String(20))
    mode: Mapped[str] = mapped_column(String(20))
    match_on: Mapped[str] = mapped_column(String(20))
    dry_run: Mapped[bool] = mapped_column(Boolean, server_default="true")
    file_name: Mapped[str] = mapped_column(String(255))
    file_format: Mapped[str] = mapped_column(String(10))
    content: Mapped[bytes | None]
    status: Mapped[str] = mapped_column(String(20), server_default="queued")
    total: Mapped[int] = mapped_column(Integer, server_default="0")
    processed: Mapped[int] = mapped_column(Integer, server_default="0")
    created_count: Mapped[int] = mapped_column(Integer, server_default="0")
    updated_count: Mapped[int] = mapped_column(Integer, server_default="0")
    failed_count: Mapped[int] = mapped_column(Integer, server_default="0")
    # Any: [{"row": 12, "field": "site", "code": "site_not_found"}, ...] (codes only).
    problems: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    # 0232 (REQ-AST-053 field mapping): one field key per file column, in order ("" = not
    # imported, custom.<key> = a custom field); NULL = the file's headings name the fields.
    # Kept an array by 0232's CHECK (the table's checks live in its migrations, as 0145's).
    mapping: Mapped[list[str] | None] = mapped_column(JSONB(none_as_null=True))
    failure: Mapped[str | None] = mapped_column(String(50))
    failure_detail: Mapped[str | None] = mapped_column(String(100))
    checked_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


# --- the software catalogue (WP-065 L1, migration 0253; REQ-SAM-001..004) -----------------------


class SoftwareManufacturer(TenantEntity):
    """A software manufacturer; once merged into another, `merged_into_id` names the survivor."""

    __tablename__ = "software_manufacturers"
    __table_args__ = (
        CheckConstraint("char_length(btrim(name)) > 0", name="name_set"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index("ix_software_manufacturers_tenant_id_id", "tenant_id", "id", unique=True),
        ForeignKeyConstraint(
            ["tenant_id", "merged_into_id"],
            ["software_manufacturers.tenant_id", "software_manufacturers.id"],
            name="fk_software_manufacturers_merged_into",
            ondelete="RESTRICT",
        ),
        Index(
            "uq_software_manufacturers_tenant_name",
            "tenant_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL AND merged_into_id IS NULL"),
        ),
    )

    name: Mapped[str] = mapped_column(String(200))
    display_name: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    merged_into_id: Mapped[uuid.UUID | None]


class SoftwareCategory(TenantEntity):
    """A software category (database, development, graphics ...)."""

    __tablename__ = "software_categories"
    __table_args__ = (
        CheckConstraint("char_length(btrim(name)) > 0", name="name_set"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index("ix_software_categories_tenant_id_id", "tenant_id", "id", unique=True),
        Index(
            "uq_software_categories_tenant_name",
            "tenant_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)


class SoftwareType(TenantEntity):
    """A software type with one fixed meaning (REQ-SAM-002); built-in ones have no name."""

    __tablename__ = "software_types"
    __table_args__ = (
        CheckConstraint(
            "meaning IN ('managed', 'prohibited', 'freeware', 'shareware', 'excluded',"
            " 'unidentified')",
            name="meaning_code",
        ),
        CheckConstraint("system OR char_length(btrim(coalesce(name, ''))) > 0", name="named"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index("ix_software_types_tenant_id_id", "tenant_id", "id", unique=True),
        Index(
            "uq_software_types_tenant_system_meaning",
            "tenant_id",
            "meaning",
            unique=True,
            postgresql_where=text("system"),
        ),
        Index(
            "uq_software_types_tenant_name",
            "tenant_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL AND name IS NOT NULL"),
        ),
    )

    name: Mapped[str | None] = mapped_column(String(200))
    meaning: Mapped[str] = mapped_column(String(20))
    system: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))


class SoftwareTitle(TenantEntity):
    """A software title (REQ-SAM-001): `version_label` is the product version ("2024")."""

    __tablename__ = "software_titles"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "manufacturer_id"],
            ["software_manufacturers.tenant_id", "software_manufacturers.id"],
            name="fk_software_titles_manufacturer",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "category_id"],
            ["software_categories.tenant_id", "software_categories.id"],
            name="fk_software_titles_category",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "type_id"],
            ["software_types.tenant_id", "software_types.id"],
            name="fk_software_titles_type",
            ondelete="RESTRICT",
        ),
        CheckConstraint("char_length(btrim(name)) > 0", name="name_set"),
        CheckConstraint("cost IS NULL OR cost >= 0", name="cost_not_negative"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index("ix_software_titles_tenant_id_id", "tenant_id", "id", unique=True),
        Index(
            "uq_software_titles_tenant_identity",
            "tenant_id",
            text("coalesce(manufacturer_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            text("lower(name)"),
            text("coalesce(lower(version_label), '')"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_software_titles_tenant_type", "tenant_id", "type_id", "id"),
        Index("ix_software_titles_tenant_updated", "tenant_id", "updated_at", "id"),
    )

    name: Mapped[str] = mapped_column(String(300))
    version_label: Mapped[str | None] = mapped_column(String(100))
    manufacturer_id: Mapped[uuid.UUID | None]
    category_id: Mapped[uuid.UUID | None]
    type_id: Mapped[uuid.UUID]
    is_suite: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    description: Mapped[str | None] = mapped_column(Text)
    # Money (D-164): shown and set only with assets.view_financials.
    cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))


class SoftwareLicenceType(TenantEntity):
    """A licence type (REQ-SAM-009): what it tracks, how many uses it allows (migration 0254).

    A built-in one (`system`) has a `code` (Appendix A) and no name; an admin's own has a name
    and may be tied to one manufacturer.
    """

    __tablename__ = "software_licence_types"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "manufacturer_id"],
            ["software_manufacturers.tenant_id", "software_manufacturers.id"],
            name="fk_software_licence_types_manufacturer",
            ondelete="RESTRICT",
        ),
        CheckConstraint("tracked_by IN ('computer', 'user', 'user_or_device')", name="tracked_by"),
        CheckConstraint(
            "allowance IN ('single', 'volume', 'unlimited', 'oem', 'per_user', 'concurrent')",
            name="allowance",
        ),
        CheckConstraint(
            "(system AND code IS NOT NULL AND name IS NULL)"
            " OR (NOT system AND code IS NULL AND char_length(btrim(name)) > 0)",
            name="code_or_name",
        ),
        CheckConstraint("jsonb_typeof(options) = 'array'", name="options"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index("ix_software_licence_types_tenant_id_id", "tenant_id", "id", unique=True),
        Index(
            "uq_software_licence_types_tenant_system_code",
            "tenant_id",
            "code",
            unique=True,
            postgresql_where=text("system"),
        ),
        Index(
            "uq_software_licence_types_tenant_name",
            "tenant_id",
            text("coalesce(manufacturer_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            text("lower(name)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL AND name IS NOT NULL"),
        ),
    )

    code: Mapped[str | None] = mapped_column(String(40))
    name: Mapped[str | None] = mapped_column(String(200))
    manufacturer_id: Mapped[uuid.UUID | None]
    tracked_by: Mapped[str] = mapped_column(String(20))
    allowance: Mapped[str] = mapped_column(String(20))
    perpetual: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    free: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    options: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    system: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))


class SoftwareLicence(TenantEntity):
    """A licence (REQ-SAM-010): LIC-n, standard or upgrade, its keys sealed (REQ-SAM-011).

    Vendor, site, department, owner, cost centre, purchase order (line) and contract belong to
    other modules: no foreign key, checked through their ports on save (rule 5e).
    """

    __tablename__ = "software_licences"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "title_id"],
            ["software_titles.tenant_id", "software_titles.id"],
            name="fk_software_licences_title",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "licence_type_id"],
            ["software_licence_types.tenant_id", "software_licence_types.id"],
            name="fk_software_licences_licence_type",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "upgrades_id"],
            ["software_licences.tenant_id", "software_licences.id"],
            name="fk_software_licences_upgrades",
            ondelete="RESTRICT",
        ),
        CheckConstraint("kind IN ('standard', 'upgrade')", name="kind"),
        CheckConstraint("(kind = 'upgrade') = (upgrades_id IS NOT NULL)", name="upgrade_target"),
        CheckConstraint("upgrades_id IS DISTINCT FROM id", name="not_self"),
        CheckConstraint("quantity IS NULL OR quantity BETWEEN 1 AND 10000000", name="quantity"),
        CheckConstraint("key_count BETWEEN 0 AND 20", name="key_count"),
        CheckConstraint("keys_sealed IS NULL OR keys_sealed LIKE 'sx2:%'", name="keys_sealed"),
        CheckConstraint(
            "renewal IS NULL OR renewal IN"
            " ('monthly', 'quarterly', 'half_yearly', 'annual', 'custom')",
            name="renewal",
        ),
        CheckConstraint(
            "(renewal = 'custom') = (renewal_months IS NOT NULL)"
            " AND (renewal_months IS NULL OR renewal_months BETWEEN 1 AND 120)",
            name="renewal_months",
        ),
        CheckConstraint(
            "expires_on IS NULL OR acquired_on IS NULL OR expires_on >= acquired_on",
            name="dates",
        ),
        CheckConstraint("purchase_cost IS NULL OR purchase_cost >= 0", name="cost"),
        CheckConstraint(
            "purchase_order_line_id IS NULL OR purchase_order_id IS NOT NULL",
            name="po_line_has_po",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        Index("ix_software_licences_tenant_id_id", "tenant_id", "id", unique=True),
        Index("uq_software_licences_tenant_display_id", "tenant_id", "display_id", unique=True),
        Index(
            "ix_software_licences_title",
            "tenant_id",
            "title_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_software_licences_type", "tenant_id", "licence_type_id"),
        Index(
            "ix_software_licences_expires",
            "tenant_id",
            "expires_on",
            postgresql_where=text("deleted_at IS NULL AND expires_on IS NOT NULL"),
        ),
        Index(
            "ix_software_licences_purchase_order",
            "tenant_id",
            "purchase_order_id",
            postgresql_where=text("deleted_at IS NULL AND purchase_order_id IS NOT NULL"),
        ),
        Index(
            "uq_software_licences_tenant_receipt_key",
            "tenant_id",
            "receipt_key",
            "purchase_order_line_id",
            unique=True,
            postgresql_where=text("receipt_key IS NOT NULL"),
        ),
        Index(
            "ix_software_licences_cost_centre",
            "tenant_id",
            "cost_centre_id",
            postgresql_where=text("deleted_at IS NULL AND cost_centre_id IS NOT NULL"),
        ),
    )

    display_id: Mapped[str] = mapped_column(String(20))
    title_id: Mapped[uuid.UUID]
    licence_type_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(String(10), server_default="standard")
    upgrades_id: Mapped[uuid.UUID | None]
    name: Mapped[str | None] = mapped_column(String(200))
    option: Mapped[str | None] = mapped_column(String(100))
    quantity: Mapped[int | None] = mapped_column(Integer)
    # REQ-SAM-011: the keys, sealed (the shared field cipher); never read outside the reveal.
    keys_sealed: Mapped[str | None] = mapped_column(Text)
    key_count: Mapped[int] = mapped_column(Integer, server_default="0")
    org_wide: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    site_id: Mapped[uuid.UUID | None]
    renewal: Mapped[str | None] = mapped_column(String(20))
    renewal_months: Mapped[int | None] = mapped_column(Integer)
    acquired_on: Mapped[date | None] = mapped_column(Date)
    expires_on: Mapped[date | None] = mapped_column(Date)
    # Money (D-164): shown and set only with assets.view_financials.
    purchase_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    currency: Mapped[str | None] = mapped_column(String(3))
    vendor_id: Mapped[uuid.UUID | None]
    department_id: Mapped[uuid.UUID | None]
    owner_id: Mapped[uuid.UUID | None]
    cost_centre_id: Mapped[uuid.UUID | None]
    purchase_order_line_id: Mapped[uuid.UUID | None]
    purchase_order_id: Mapped[uuid.UUID | None]
    contract_id: Mapped[uuid.UUID | None]
    description: Mapped[str | None] = mapped_column(Text)
    # WP-065 L3 (0275): the purchase order receipt that made it (procurement's receiving).
    receipt_key: Mapped[str | None] = mapped_column(String(64))


class SoftwareSuiteMember(TenantKeyed, Base):
    """A suite's member title (REQ-SAM-004): a link, added and removed."""

    __tablename__ = "software_suite_members"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "suite_id"],
            ["software_titles.tenant_id", "software_titles.id"],
            name="fk_software_suite_members_suite",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "member_id"],
            ["software_titles.tenant_id", "software_titles.id"],
            name="fk_software_suite_members_member",
            ondelete="RESTRICT",
        ),
        CheckConstraint("suite_id <> member_id", name="not_itself"),
        Index("ix_software_suite_members_tenant_member", "tenant_id", "member_id"),
    )

    suite_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    member_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    created_by: Mapped[uuid.UUID | None]


class SoftwareInstallation(TenantEntity):
    """A title on an asset (WP-065 L4; REQ-SAM-005): imported or added by hand (`source`).

    Never refused for want of a seat: without a free licence it stays unallocated, and L5 counts
    it as over-deployed. `licence_key_hint` holds at most the last four characters of a key.
    `title_version` is the software's version; `version` is the row's edit counter.
    """

    __tablename__ = "software_installations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["assets.tenant_id", "assets.id"],
            name="fk_software_installations_asset",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "title_id"],
            ["software_titles.tenant_id", "software_titles.id"],
            name="fk_software_installations_title",
            ondelete="RESTRICT",
        ),
        CheckConstraint("source IN ('manual', 'import')", name="source"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index("ix_software_installations_tenant_id_id", "tenant_id", "id", unique=True),
        Index(
            "uq_software_installations_live",
            "tenant_id",
            "asset_id",
            "title_id",
            text("coalesce(title_version, '')"),
            unique=True,
            postgresql_where=text("uninstalled_at IS NULL AND deleted_at IS NULL"),
        ),
        Index("ix_software_installations_title", "tenant_id", "title_id"),
        Index("ix_software_installations_asset", "tenant_id", "asset_id"),
    )

    asset_id: Mapped[uuid.UUID] = mapped_column()
    title_id: Mapped[uuid.UUID] = mapped_column()
    title_version: Mapped[str | None] = mapped_column(String(100))
    user_id: Mapped[uuid.UUID | None] = mapped_column()
    source: Mapped[str] = mapped_column(String(10))
    licence_key_hint: Mapped[str | None] = mapped_column(String(4))
    installed_on: Mapped[date | None] = mapped_column(Date)
    uninstalled_at: Mapped[datetime | None] = mapped_column()


class SoftwareAllocation(TenantEntity):
    """A licence given to an installation or a person (WP-065 L4; REQ-SAM-013).

    Exactly one target. `released_at` and its reason end it (an uninstall, by hand, a move). The
    cap is the service's, under the licence's row lock (AC2).
    """

    __tablename__ = "software_allocations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "licence_id"],
            ["software_licences.tenant_id", "software_licences.id"],
            name="fk_software_allocations_licence",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "installation_id"],
            ["software_installations.tenant_id", "software_installations.id"],
            name="fk_software_allocations_installation",
            ondelete="RESTRICT",
        ),
        CheckConstraint("(installation_id IS NULL) <> (user_id IS NULL)", name="one_target"),
        CheckConstraint(
            "release_reason IS NULL OR release_reason IN ('uninstalled', 'by_hand', 'moved')",
            name="release_reason",
        ),
        CheckConstraint("(released_at IS NULL) = (release_reason IS NULL)", name="released"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index("ix_software_allocations_tenant_id_id", "tenant_id", "id", unique=True),
        Index(
            "uq_software_allocations_live_installation",  # one seat per installation
            "tenant_id",
            "installation_id",
            unique=True,
            postgresql_where=text(
                "installation_id IS NOT NULL AND released_at IS NULL AND deleted_at IS NULL"
            ),
        ),
        Index(
            "uq_software_allocations_live_user",
            "tenant_id",
            "licence_id",
            "user_id",
            unique=True,
            postgresql_where=text(
                "user_id IS NOT NULL AND released_at IS NULL AND deleted_at IS NULL"
            ),
        ),
        Index(
            "ix_software_allocations_live_licence",
            "tenant_id",
            "licence_id",
            postgresql_where=text("released_at IS NULL AND deleted_at IS NULL"),
        ),
        Index("ix_software_allocations_installation", "tenant_id", "installation_id"),
    )

    licence_id: Mapped[uuid.UUID] = mapped_column()
    installation_id: Mapped[uuid.UUID | None] = mapped_column()
    user_id: Mapped[uuid.UUID | None] = mapped_column()
    released_at: Mapped[datetime | None] = mapped_column()
    release_reason: Mapped[str | None] = mapped_column(String(20))


class SoftwareLicenceRight(TenantEntity):
    """A title a licence may also cover: its downgrade rights (WP-065 L5; REQ-SAM-014)."""

    __tablename__ = "software_licence_rights"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "licence_id"],
            ["software_licences.tenant_id", "software_licences.id"],
            name="fk_software_licence_rights_licence",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "title_id"],
            ["software_titles.tenant_id", "software_titles.id"],
            name="fk_software_licence_rights_title",
            ondelete="RESTRICT",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        Index("ix_software_licence_rights_tenant_id_id", "tenant_id", "id", unique=True),
        Index(
            "uq_software_licence_rights_live",
            "tenant_id",
            "licence_id",
            "title_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_software_licence_rights_title", "tenant_id", "title_id"),
    )

    licence_id: Mapped[uuid.UUID] = mapped_column()
    title_id: Mapped[uuid.UUID] = mapped_column()


class SoftwareLicenceReminder(TenantKeyed, Base):
    """An expiry reminder due for one period of a licence, written once (WP-065 L6; 0282).

    Keyed on the expiry date, so a renewed licence (a new date) is reminded afresh (REQ-SAM-019).
    """

    __tablename__ = "software_licence_reminders"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "licence_id"],
            ["software_licences.tenant_id", "software_licences.id"],
            name="fk_software_licence_reminders_licence",
        ),
        UniqueConstraint(
            "tenant_id",
            "licence_id",
            "expires_on",
            "days",
            name="uq_software_licence_reminders_due",
        ),
        CheckConstraint("days > 0", name="days_positive"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    licence_id: Mapped[uuid.UUID]
    expires_on: Mapped[date] = mapped_column(Date)
    days: Mapped[int] = mapped_column(Integer)
    # False: passed over (a longer lead time already gone when the licence was made or edited).
    sent: Mapped[bool] = mapped_column(Boolean, server_default="true")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
