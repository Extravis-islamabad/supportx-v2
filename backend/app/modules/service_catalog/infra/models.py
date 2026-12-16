"""Service catalog tables (migrations 0062, 0073, 0074; WP-030 s1, WP-031 s1)."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, Unmapped, mapped_column, unmapped_column

from app.shared.db.models import (
    Actors,
    Base,
    TenantEntity,
    TenantScoped,
    Timestamps,
    UuidPrimaryKey,
    Versioned,
)

# Search (ADR-039; migration 0073): the database builds both from the row, in every language.
SEARCH_VECTOR = (
    "sx_search_vector("
    "catalog_texts(names) || ' ' || catalog_word_lists(keywords)"
    " || ' ' || catalog_texts(summaries),"
    " regexp_replace(catalog_texts(descriptions), '<[^>]*>|&[a-zA-Z0-9#]+;', ' ', 'g'))"
)
SEARCH_NAME = "sx_search_normalize(catalog_texts(names) || ' ' || catalog_word_lists(keywords))"


class ServiceCategory(TenantEntity):
    """A group of items in the catalog, named per language."""

    __tablename__ = "service_categories"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_service_categories_tenant_id_id"),
        CheckConstraint("jsonb_typeof(names) = 'object'", name="names_object"),
        Index("ix_service_categories_tenant_sort", "tenant_id", "sort_order", "id"),
        Index("ix_service_categories_tenant_parent", "tenant_id", "parent_id", "sort_order"),
        ForeignKeyConstraint(
            ["tenant_id", "parent_id"],
            ["service_categories.tenant_id", "service_categories.id"],
            name="fk_service_categories_parent_id_service_categories",
            ondelete="RESTRICT",
        ),
    )

    # JSONB of language -> text; Any: SQLAlchemy's JSON typing.
    names: Mapped[dict[str, Any]] = mapped_column(JSONB)
    sort_order: Mapped[int] = mapped_column(Integer, server_default="0")
    # WP-031 (plan D1): a tree of at most four levels; a disabled one hides its items.
    parent_id: Mapped[uuid.UUID | None]
    icon: Mapped[str | None] = mapped_column(String(40))
    descriptions: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    enabled: Mapped[bool] = mapped_column(Boolean, server_default="true")


class CatalogItem(TenantEntity):
    """Something people request, with what it decides for its requests (domain/items.py)."""

    __tablename__ = "catalog_items"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_catalog_items_tenant_id_id"),
        CheckConstraint("audience IN ('everyone', 'technicians')", name="audience_code"),
        CheckConstraint(
            "max_quantity IS NULL OR (max_quantity >= 1 AND max_quantity <= 10000)",
            name="max_quantity_range",
        ),
        # REQ-CAT-022 (0225): a limit is a number, a period and what happens over it, or none.
        CheckConstraint(
            "(request_limit IS NULL) = (request_limit_days IS NULL)"
            " AND (request_limit IS NULL) = (over_limit IS NULL)",
            name="request_limit_whole",
        ),
        CheckConstraint(
            "request_limit IS NULL OR (request_limit BETWEEN 1 AND 100"
            " AND request_limit_days BETWEEN 1 AND 3650"
            " AND over_limit IN ('refuse', 'extra_approval'))",
            name="request_limit_range",
        ),
        # WP-047b S1 (0205): the price, its period and who a fulfilled request charges.
        CheckConstraint(
            "(price IS NULL OR price >= 0) AND (internal_cost IS NULL OR internal_cost >= 0)",
            name="money_not_negative",
        ),
        CheckConstraint("price_period IN ('once', 'month', 'year')", name="price_period_code"),
        CheckConstraint(
            "charge_to IN ('requested_for_department', 'question')", name="charge_to_code"
        ),
        CheckConstraint(
            "default_priority IS NULL OR default_priority IN ('p1', 'p2', 'p3', 'p4')",
            name="default_priority_code",
        ),
        CheckConstraint("jsonb_typeof(names) = 'object'", name="names_object"),
        CheckConstraint(
            "jsonb_typeof(questions) = 'array' AND jsonb_typeof(plan) = 'array'",
            name="lists_array",
        ),
        # WP-047b S2a (0215; REQ-CAT-011): the form's sections and rules.
        CheckConstraint(
            "jsonb_typeof(form_sections) = 'array' AND jsonb_array_length(form_sections) <= 10"
            " AND jsonb_typeof(form_rules) = 'array' AND jsonb_array_length(form_rules) <= 50",
            name="form_arrays",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "category_id"],
            ["service_categories.tenant_id", "service_categories.id"],
            name="fk_catalog_items_category_id_service_categories",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "sla_policy_id"],
            ["sla_policies.tenant_id", "sla_policies.id"],
            name="fk_catalog_items_sla_policy_id_sla_policies",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "group_id"],
            ["support_groups.tenant_id", "support_groups.id"],
            name="fk_catalog_items_group_id_support_groups",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "technician_id"],
            ["users.tenant_id", "users.id"],
            name="fk_catalog_items_technician_id_users",
            ondelete="RESTRICT",
        ),
        Index("ix_catalog_items_tenant_category", "tenant_id", "category_id", "id"),
        Index("ix_catalog_items_tenant_updated", "tenant_id", "updated_at", "id"),
        # WP-031 (migration 0073).
        CheckConstraint("status IN ('draft', 'published', 'retired')", name="status_code"),
        # WP-047b S4b (0251): a bundle (REQ-CAT-023) is an item made of other items.
        CheckConstraint("kind IN ('service', 'incident_template', 'bundle')", name="kind_code"),
        CheckConstraint(
            "(kind = 'bundle') = (components IS NOT NULL)"
            " AND (components IS NULL OR jsonb_typeof(components) = 'array')",
            name="components_bundle_only",
        ),
        CheckConstraint(
            "jsonb_typeof(summaries) = 'object' AND jsonb_typeof(keywords) = 'object'",
            name="texts_object",
        ),
        CheckConstraint("cardinality(extra_category_ids) <= 5", name="extra_categories"),
        ForeignKeyConstraint(
            ["tenant_id", "template_id"],
            ["work_item_templates.tenant_id", "work_item_templates.id"],
            name="fk_catalog_items_template_id_work_item_templates",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "owner_id"],
            ["users.tenant_id", "users.id"],
            name="fk_catalog_items_owner_id_users",
            ondelete="RESTRICT",
        ),
        Index("ix_catalog_items_search", "search_vector", postgresql_using="gin"),
        Index(
            "ix_catalog_items_search_name",
            "search_name",
            postgresql_using="gin",
            postgresql_ops={"search_name": "gin_trgm_ops"},
        ),
        Index("ix_catalog_items_tenant_status", "tenant_id", "status", "category_id", "sort_order"),
        Index(
            "ix_catalog_items_extra_categories",
            "extra_category_ids",
            postgresql_using="gin",
        ),
        Index(
            "ix_catalog_items_tenant_due",
            "tenant_id",
            "publish_at",
            "retire_at",
            postgresql_where=text(
                "deleted_at IS NULL AND (publish_at IS NOT NULL OR retire_at IS NOT NULL)"
            ),
        ),
    )

    category_id: Mapped[uuid.UUID | None]
    # JSONB columns: names and descriptions per language, the form's questions, the approval
    # stage and the fulfilment plan, all checked by domain/items.py. Any: SQLAlchemy's JSON typing.
    names: Mapped[dict[str, Any]] = mapped_column(JSONB)
    descriptions: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    audience: Mapped[str] = mapped_column(String(20), server_default="everyone")
    # Replaced by `status` (0074); no longer read or written, dropped by a later contract step.
    enabled: Mapped[bool] = mapped_column(Boolean, server_default="true")
    questions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")
    approval: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    plan: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")
    default_priority: Mapped[str | None] = mapped_column(String(10))
    requester_sets_priority: Mapped[bool] = mapped_column(Boolean, server_default="false")
    sla_policy_id: Mapped[uuid.UUID | None]
    group_id: Mapped[uuid.UUID | None]
    technician_id: Mapped[uuid.UUID | None]
    technician_after_approval: Mapped[bool] = mapped_column(Boolean, server_default="false")
    count_approval_time: Mapped[bool] = mapped_column(Boolean, server_default="false")
    auto_fulfil: Mapped[bool] = mapped_column(Boolean, server_default="true")
    # WP-047a S1 (0193): a quantity up to this (REQ-SR-014; NULL: none asked) and a needed-by
    # date (REQ-SR-015).
    max_quantity: Mapped[int | None] = mapped_column(Integer)
    # WP-047b S3 (REQ-CAT-029, 0249): the business service it belongs to, a CI of cmdb's (no
    # cross-module foreign key, §6.1; checked through cmdb's public interface on save).
    business_service_id: Mapped[uuid.UUID | None]
    # REQ-CAT-022: at most `request_limit` requests per person in `request_limit_days`; over it
    # the request is refused or gets an extra approval stage (`over_limit`). None: no limit.
    request_limit: Mapped[int | None] = mapped_column(Integer)
    request_limit_days: Mapped[int | None] = mapped_column(Integer)
    over_limit: Mapped[str | None] = mapped_column(String(20))
    asks_needed_by: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # WP-031 s1 (domain/catalog.py): life, kind, texts, search words, placement.
    status: Mapped[str] = mapped_column(String(20), server_default="draft")
    publish_at: Mapped[datetime | None]
    retire_at: Mapped[datetime | None]
    published_at: Mapped[datetime | None]
    kind: Mapped[str] = mapped_column(String(30), server_default="service")
    template_id: Mapped[uuid.UUID | None]
    summaries: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    keywords: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    icon: Mapped[str | None] = mapped_column(String(40))
    owner_id: Mapped[uuid.UUID | None]
    featured: Mapped[bool] = mapped_column(Boolean, server_default="false")
    sort_order: Mapped[int] = mapped_column(Integer, server_default="0")
    subject_template: Mapped[str | None] = mapped_column(String(200))
    requesters_see_approval: Mapped[bool] = mapped_column(Boolean, server_default="true")
    starter: Mapped[bool] = mapped_column(Boolean, server_default="false")  # D-138
    extra_category_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid()), server_default="{}")
    # WP-047b S1 (0205; REQ-CAT-020, -021): base currency only (D-164).
    price: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    internal_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    price_period: Mapped[str] = mapped_column(String(10), server_default="once")
    charge_to: Mapped[str] = mapped_column(String(30), server_default="requested_for_department")
    charge_question_key: Mapped[str | None] = mapped_column(String(40))
    # WP-047a S5 (0204, REQ-SR-053): the item's fulfilment workflow (service request type).
    workflow_id: Mapped[uuid.UUID | None]
    # WP-047b S2a (0215; REQ-CAT-011): sections `{key, label, help}` and the shared engine's rules.
    form_sections: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")
    form_rules: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")
    # WP-047b S4a (0250; REQ-CAT-025): a published item's edits wait here until they are published
    # (the fields as `stored()` keeps them; NULL: none); the row stays the live item. The live
    # version's number (`catalog_item_versions`).
    draft: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    published_version: Mapped[int | None] = mapped_column(Integer)
    # WP-047b S4b (0251, REQ-CAT-023): a bundle's items, [{item_id, optional, position}];
    # NULL on every other kind. The rules are the service's, checked on save.
    components: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    # Columns of the table, not of the mapped object: never loaded or written by the ORM.
    search_vector: Unmapped[Any] = unmapped_column(
        TSVECTOR, Computed(SEARCH_VECTOR, persisted=True)
    )
    search_name: Unmapped[str] = unmapped_column(Text, Computed(SEARCH_NAME, persisted=True))


class CatalogItemVersion(UuidPrimaryKey, TenantScoped, Timestamps, Actors, Base):
    """One publish of an item (WP-047b S4a, 0250; REQ-CAT-025): its fields as they went live.

    Numbered per item from 1; never edited or removed (insert and read only). A request keeps the
    number it was raised on, and reads its form, approval and plan from here.
    """

    __tablename__ = "catalog_item_versions"
    __table_args__ = (
        # Same tenant as its item (a foreign key ignores RLS; lane B, #949).
        ForeignKeyConstraint(
            ["tenant_id", "item_id"],
            ["catalog_items.tenant_id", "catalog_items.id"],
            name="fk_catalog_item_versions_item",
            ondelete="RESTRICT",
        ),
        CheckConstraint("number >= 1", name="number_positive"),
        CheckConstraint("jsonb_typeof(snapshot) = 'object'", name="snapshot_object"),
        Index(
            "ix_catalog_item_versions_tenant_item_number",
            "tenant_id",
            "item_id",
            "number",
            unique=True,
        ),
    )

    item_id: Mapped[uuid.UUID]
    number: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    published_at: Mapped[datetime]
    published_by: Mapped[uuid.UUID | None]


class CatalogSettings(Timestamps, Actors, Versioned, Base):
    """The tenant's catalog settings, one row (migration 0073, RLS)."""

    __tablename__ = "catalog_settings"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"), primary_key=True
    )
    # D-138: set when the starter catalog was added (or the tenant existed before it); never
    # cleared, so a tenant that deletes everything never gets it back by itself.
    starter_seeded_at: Mapped[datetime | None]
    # WP-047b S1 (0205, D-184): requesters see prices and the estimate only when it is on.
    requesters_see_prices: Mapped[bool] = mapped_column(Boolean, server_default="false")
    hide_default_incident_template: Mapped[bool] = mapped_column(
        Boolean, server_default="false"
    )  # REQ-CAT-014


class CatalogAudienceRule(TenantEntity):
    """Who may see and request an item or a category's items (REQ-CAT-015, 0224).

    An include rule names a site, department, group, role or person; an exclude rule takes them
    out again, and any exclude wins. A target with no include rule is open to everyone (as
    before 0224). A category's rules hold for every item under it, at any depth. A rule naming a
    principal that is gone since matches nobody.
    """

    __tablename__ = "catalog_audience_rules"
    __table_args__ = (
        CheckConstraint("target_kind IN ('item', 'category')", name="target_kind_code"),
        CheckConstraint("effect IN ('include', 'exclude')", name="effect_code"),
        CheckConstraint(
            "principal_kind IN ('site', 'department', 'group', 'role', 'user')",
            name="principal_kind_code",
        ),
        Index(
            "uq_catalog_audience_rules_rule",
            "tenant_id",
            "target_kind",
            "target_id",
            "effect",
            "principal_kind",
            "principal_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_catalog_audience_rules_target",
            "tenant_id",
            "target_kind",
            "target_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    target_kind: Mapped[str] = mapped_column(String(10))
    target_id: Mapped[uuid.UUID]
    effect: Mapped[str] = mapped_column(String(10))
    principal_kind: Mapped[str] = mapped_column(String(12))
    principal_id: Mapped[uuid.UUID]


__all__ = ["CatalogAudienceRule", "CatalogItem", "CatalogSettings", "ServiceCategory"]
