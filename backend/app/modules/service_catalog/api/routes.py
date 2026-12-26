"""The service catalog over HTTP (WP-030 s1, WP-031 s1; plan D1..D13).

GET    /api/v1/catalog/categories              categories (requesters: the ones they may browse)
POST   /api/v1/catalog/categories              add one (catalog_items.manage), Idempotency-Key
PATCH  /api/v1/catalog/categories/{id}         change it (If-Match)
DELETE /api/v1/catalog/categories/{id}         delete an empty one (If-Match; 409 with counts)
GET    /api/v1/catalog/items                   what the viewer may see (filters: category, status)
GET    /api/v1/catalog/items/search?q=         search them (names, keywords, texts, typos)
GET    /api/v1/catalog/items/{id}              one item
POST   /api/v1/catalog/items                   add one (a draft unless published at once)
PATCH  /api/v1/catalog/items/{id}              change it, publish or retire it (If-Match)
POST   /api/v1/catalog/items/{id}/copy         an independent draft copy, Idempotency-Key
DELETE /api/v1/catalog/items/{id}              delete one no request names (If-Match; else 409)
GET    /api/v1/catalog/settings                the tenant's catalog settings
PATCH  /api/v1/catalog/settings                change them (If-Match)
GET    /api/v1/catalog/starter                 how many starter items are still drafts
POST   /api/v1/catalog/starter/publish         choose their group and publish them (D-138)
"""

import uuid
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authorization import require_signed_in
from app.core.database import TenantSession
from app.core.errors import NotFound, PermissionDenied
from app.modules import cmdb
from app.modules.audit import AuditNote, audited
from app.modules.identity_access import Subject
from app.modules.organization import base_currency
from app.modules.service_catalog.domain.catalog import ItemKind, ItemStatus
from app.modules.service_catalog.domain.items import (
    QUANTITY,
    SECTION_PREFIX,
    ApproverKind,
    AssetScope,
    EscalationTarget,
    ItemAudience,
    LinkOnlyRefusal,
    PlanStepKind,
    QuestionAudience,
    QuestionKind,
    RestartOn,
    StageRule,
    TaskFieldKind,
    TaskOwnerKind,
)
from app.modules.service_catalog.domain.pricing import ChargeTo, PricePeriod
from app.modules.service_catalog.domain.versions import PartDiff
from app.modules.service_catalog.infra.models import CatalogItem, CatalogSettings, ServiceCategory
from app.modules.service_catalog.service import (
    audience_rules,
    audiences,
    categories,
    search,
    settings,
    starter,
    versions,
    views,
)
from app.modules.service_catalog.service import catalog as service
from app.modules.service_catalog.service.common import MANAGE, is_staff
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.ratelimit import rate_limit
from app.shared.form_rules import RuleAction, limited_to
from app.shared.history import source_of

SignedIn = Annotated[Subject, Depends(require_signed_in())]

router = APIRouter(
    prefix="/catalog", tags=["catalog"], dependencies=[Depends(rate_limit("catalog"))]
)

# Any in the models below: a question's default is a JSON value of the question's own kind.


# REQ-CAT-022: what happens to a request over the item's limit.
OverLimit = Literal["refuse", "extra_approval"]


class QuestionIO(BaseModel):
    """A form question."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(max_length=40)
    label: dict[str, str]
    kind: QuestionKind
    required: bool = False
    options: list[str] = Field(default_factory=list, max_length=50)
    option_labels: dict[str, dict[str, str]] = Field(default_factory=dict)
    # WP-047b S1 (REQ-CAT-020): a choice's extra price per option (amounts as decimal text).
    option_prices: dict[str, str] = Field(default_factory=dict, max_length=50)
    help: dict[str, str] = Field(default_factory=dict)
    default: Any = None
    shown_to: list[QuestionAudience] = Field(default_factory=lambda: list(QuestionAudience))
    restarts_approval: bool = Field(
        default=False,
        description="A change to this answer after submitting restarts approval (REQ-SR-041).",
    )
    section: str | None = Field(
        default=None, max_length=40, description="The key of its form section (REQ-CAT-011)."
    )
    columns: list["CatalogTableColumnIO"] = Field(
        default_factory=list,
        max_length=10,
        description="A table's columns (REQ-CAT-010): text, number, decimal, choice, date or "
        "yes_no. The answer is a list of rows, each an object by column key.",
    )
    max_rows: int | None = Field(
        default=None, ge=1, le=50, description="A table's most rows (REQ-CAT-010)."
    )
    multiple: bool | None = Field(
        default=None,
        description="A lookup (asset, ci, site, department) may name up to 10 records "
        "(REQ-CAT-009); the answer is then a list of IDs.",
    )
    scope: AssetScope | None = Field(
        default=None,
        description="An asset lookup's assets: mine (the requested-for person's) or visible.",
    )


class CatalogTableColumnIO(BaseModel):
    """One column of a table question (REQ-CAT-010)."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(max_length=40)
    label: dict[str, str]
    kind: QuestionKind = QuestionKind.TEXT
    required: bool = False
    options: list[str] = Field(default_factory=list, max_length=50)
    option_labels: dict[str, dict[str, str]] = Field(default_factory=dict)


class CatalogFormSectionIO(BaseModel):
    """A titled part of an item's form; rules show or hide it whole (REQ-CAT-011)."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(max_length=40)
    label: dict[str, str]
    help: dict[str, str] = Field(default_factory=dict)


class CatalogFormRuleActionIO(BaseModel):
    """What a matching rule does to a question or a section (`section.<key>`)."""

    model_config = ConfigDict(extra="forbid")

    do: RuleAction = Field(description="show, hide, require, lock, set (a section: show, hide).")
    field: str = Field(max_length=60)
    value: str | int | bool | None = Field(default=None, description="`set` only.")
    keep_value: bool | None = Field(
        default=None, description="`hide` only: keep the answer instead of refusing it."
    )


class CatalogFormRuleIO(BaseModel):
    """An item form rule: the same engine as incident templates, in the browser and the server."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(max_length=40)
    when: Any = Field(
        description="A condition over the answers and `quantity`: {field, op, value} with op "
        "eq, ne, in, not_in, is_null, is_not_null, lt, lte, gt or gte, nested in and / or lists."
    )
    then: list[CatalogFormRuleActionIO] = Field(min_length=1, max_length=20)


class ApproverIO(BaseModel):
    """An approver: a kind, and the person, group or question it names (REQ-SR-022, -031)."""

    model_config = ConfigDict(extra="forbid")

    kind: ApproverKind
    person_id: uuid.UUID | None = None
    group_id: uuid.UUID | None = Field(default=None, description="`group` only.")
    question_key: str | None = Field(
        default=None, max_length=40, description="`person_answer` only: a person question."
    )


class AutoRuleIO(BaseModel):
    """A rule that approves a stage automatically (WP-047a S2b; REQ-SR-033)."""

    model_config = ConfigDict(extra="forbid")

    name: dict[str, str] = Field(
        description="Shown on the record as the reason, per language (English required)."
    )
    condition: dict[str, Any] = Field(
        description="The form rules' condition language over the answers, `quantity` and "
        "`requester_groups` (`eq` a group ID: the requester is a member)."
    )


class ApprovalStageIO(BaseModel):
    """One approval stage (WP-047a S2a; REQ-SR-029..032)."""

    model_config = ConfigDict(extra="forbid")

    approvers: list[ApproverIO] = Field(max_length=10)  # required as before S2a (additive API)
    backup_id: uuid.UUID | None = None
    comments_required: bool = False
    self_approval: bool = False
    rule: StageRule = Field(
        default=StageRule.ANY, description="any (the first decision), all, majority."
    )
    parallel_group: str | None = Field(
        default=None,
        max_length=40,
        description="Stages with the same group open together (REQ-SR-030).",
    )
    condition: dict[str, Any] | None = Field(
        default=None,
        description="The stage applies only when this holds (REQ-SR-032): the form rules' "
        "condition language over the answers and `quantity`.",
    )
    auto_earlier: bool | None = Field(
        default=None,
        description="Someone who approved an earlier stage of the same request is not asked "
        "again (REQ-SR-033); null: the tenant's setting decides. Professional.",
    )
    auto_rules: list[AutoRuleIO] = Field(
        default_factory=list,
        max_length=5,
        description="Rules that approve the stage at once when one holds (REQ-SR-033). "
        "Professional.",
    )
    escalate_to: EscalationTarget = Field(
        default=EscalationTarget.BACKUP,
        description="Where a pending approval goes after its last reminder (REQ-SR-034): the "
        "backup, the approver's manager, the request's group, or none. The approver keeps it too.",
    )


class ApprovalIO(ApprovalStageIO):
    """The item's approval: one stage (as before), or `stages` in order (Professional)."""

    stages: list[ApprovalStageIO] | None = Field(
        default=None,
        max_length=10,
        description="Every stage in order (WP-047a S2a). When given, the top-level stage "
        "fields are ignored on save; on read they repeat the first stage.",
    )
    restart_on: list[RestartOn] = Field(
        default_factory=list,
        description="The request's own values whose change restarts approval (REQ-SR-041): "
        "quantity, requested_for. Marked questions restart it too.",
    )
    link_only: bool = Field(
        default=False,
        description="D-244: its approvers may decide from their e-mailed link without signing "
        "in. Refused unless the item issues no asset, grants no access (no fulfilment task or "
        "workflow), costs nothing and each approver is one person; see `link_only_refusals`.",
    )

    @classmethod
    def read(cls, stored: dict[str, Any] | None) -> "ApprovalIO | None":
        """From the stored JSON: the old single stage, or `stages` with stage 1 on top."""
        if not stored:
            return None
        if "stages" not in stored:
            return cls.model_validate(stored)
        stages = stored["stages"] or []
        first = dict(stages[0]) if stages else {}
        extra = {k: stored[k] for k in ("restart_on", "link_only") if stored.get(k)}
        return cls.model_validate({**first, "stages": stages, **extra})


class TaskFieldIO(BaseModel):
    """A value a fulfilment task's owner fills in (WP-047a S5; REQ-SR-049)."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(max_length=40)
    label: dict[str, str]
    kind: TaskFieldKind = TaskFieldKind.TEXT
    required: bool = False
    options: list[str] = Field(default_factory=list, max_length=50)
    requester_visible: bool = Field(
        default=False, description="Its value may reach the requester's notices (off)."
    )


class PlannedTaskIO(BaseModel):
    """A fulfilment task the plan creates (WP-047a S5: order, condition, fields, owner, kind)."""

    model_config = ConfigDict(extra="forbid")

    title: dict[str, str]
    group_id: uuid.UUID | None = None
    owner_id: uuid.UUID | None = None
    required: bool = True
    internal: bool = False
    key: str | None = Field(default=None, max_length=40, description="For waits_for (REQ-SR-047).")
    waits_for: list[str] = Field(default_factory=list, max_length=20)
    condition: dict[str, Any] | None = Field(
        default=None, description="Made only when this holds (REQ-SR-048)."
    )
    fields: list[TaskFieldIO] = Field(default_factory=list, max_length=10)
    owner_kind: TaskOwnerKind | None = Field(
        default=None, description="Who it goes to (REQ-SR-050); none: the group or owner."
    )
    question_key: str | None = Field(default=None, max_length=40)
    kind: PlanStepKind = PlanStepKind.TASK


class CatalogItemIn(BaseModel):
    """What an item decides for its requests (only what is sent changes, on PATCH)."""

    model_config = ConfigDict(extra="forbid")

    names: dict[str, str] | None = None
    summaries: dict[str, str] | None = None
    descriptions: dict[str, str] | None = Field(
        default=None, description="Rich text per language; sanitised on the server."
    )
    keywords: dict[str, list[str]] | None = None
    icon: str | None = Field(default=None, max_length=40)
    category_id: uuid.UUID | None = None
    extra_category_ids: list[uuid.UUID] | None = Field(default=None, max_length=5)
    kind: ItemKind | None = None
    template_id: uuid.UUID | None = None
    audience: ItemAudience | None = None
    status: ItemStatus | None = Field(
        default=None, description="draft → published → retired → published (plan D3)."
    )
    enabled: bool | None = Field(
        default=None, deprecated=True, description="Use status: true publishes, false retires."
    )
    publish_at: datetime | None = None
    retire_at: datetime | None = None
    owner_id: uuid.UUID | None = None
    featured: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=100_000)
    subject_template: str | None = Field(default=None, max_length=200)
    requesters_see_approval: bool | None = None
    workflow_id: uuid.UUID | None = Field(
        default=None, description="Its fulfilment workflow: a service request workflow."
    )
    questions: list[QuestionIO] | None = Field(default=None, max_length=30)
    # WP-047b S2a (REQ-CAT-011, Essentials).
    form_sections: list[CatalogFormSectionIO] | None = Field(default=None, max_length=10)
    form_rules: list[CatalogFormRuleIO] | None = Field(default=None, max_length=50)
    approval: ApprovalIO | None = None
    plan: list[PlannedTaskIO] | None = Field(default=None, max_length=20)
    default_priority: str | None = Field(default=None, max_length=10)
    requester_sets_priority: bool | None = None
    sla_policy_id: uuid.UUID | None = None
    group_id: uuid.UUID | None = None
    technician_id: uuid.UUID | None = None
    technician_after_approval: bool | None = None
    count_approval_time: bool | None = None
    auto_fulfil: bool | None = None
    # WP-047a S1: REQ-SR-014 (Professional: `catalog`) and REQ-SR-015.
    max_quantity: int | None = Field(default=None, ge=1, le=10_000)
    asks_needed_by: bool | None = None
    # WP-047b S3 (REQ-CAT-029): a business-service CI the editor may see (cmdb's), or null.
    business_service_id: uuid.UUID | None = None
    # REQ-CAT-022: at most this many requests per person in so many days, and what happens over
    # it; send all three together (all null removes the limit).
    request_limit: int | None = Field(default=None, ge=1, le=100)
    request_limit_days: int | None = Field(default=None, ge=1, le=3650)
    over_limit: OverLimit | None = None
    # WP-047b S1 (REQ-CAT-020, -021; Professional): base currency only (D-164).
    price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    price_period: PricePeriod | None = None
    internal_cost: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    charge_to: ChargeTo | None = None
    charge_question_key: str | None = Field(default=None, max_length=40)


class CatalogMissingTranslation(BaseModel):
    """A text with English but nothing in one of the tenant's languages (plan D5)."""

    field: str
    language: str


class ExpectedDeliveryOut(BaseModel):
    """How long a request usually takes: "Usually delivered within N working days" (Haider)."""

    amount: int
    unit: str = Field(description="minutes, hours or business_days.")
    around_the_clock: bool = Field(description="False: counted in working time.")
    at: datetime | None = Field(
        default=None,
        description="When a request raised now should be delivered (REQ-SR-015 AC1), on the "
        "SLA's calendar; the form shows it in the requester's time zone.",
    )


class CatalogItemOut(BaseModel):
    """An item as screens show it; staff see the whole item, others what they raise it with."""

    id: uuid.UUID
    names: dict[str, str]
    summaries: dict[str, str]
    descriptions: dict[str, str]
    keywords: dict[str, list[str]]
    icon: str | None
    category_id: uuid.UUID | None
    extra_category_ids: list[uuid.UUID]
    kind: ItemKind
    template_id: uuid.UUID | None
    audience: ItemAudience
    status: ItemStatus
    enabled: bool = Field(
        description="True when the item is published (WP-030 clients; read status)."
    )
    publish_at: datetime | None
    retire_at: datetime | None
    published_at: datetime | None
    owner_id: uuid.UUID | None
    featured: bool
    sort_order: int
    subject_template: str | None
    requesters_see_approval: bool
    workflow_id: uuid.UUID | None = None
    starter: bool
    questions: list[QuestionIO]
    form_sections: list[CatalogFormSectionIO] = Field(default_factory=list)
    form_rules: list[CatalogFormRuleIO] = Field(
        default_factory=list,
        description="To requesters only the rules that read and change their own questions; "
        "the server enforces every rule.",
    )
    approval: ApprovalIO | None
    plan: list[PlannedTaskIO]
    default_priority: str | None
    requester_sets_priority: bool
    sla_policy_id: uuid.UUID | None
    group_id: uuid.UUID | None
    technician_id: uuid.UUID | None
    technician_after_approval: bool
    count_approval_time: bool
    auto_fulfil: bool
    max_quantity: int | None = Field(
        default=None, description="The most one request may ask for; null: no quantity asked."
    )
    asks_needed_by: bool = False
    business_service_id: uuid.UUID | None = Field(
        default=None,
        description="Staff only (REQ-CAT-029): the business service the item belongs to.",
    )
    request_limit: int | None = Field(
        default=None, description="At most this many requests per person (REQ-CAT-022)."
    )
    request_limit_days: int | None = None
    over_limit: OverLimit | None = None
    # WP-047b S1: to staff, and to requesters only when the tenant shows prices (D-184).
    price: Decimal | None = None
    price_period: PricePeriod = PricePeriod.ONCE
    internal_cost: Decimal | None = Field(default=None, description="Staff only.")
    charge_to: ChargeTo = ChargeTo.REQUESTED_FOR_DEPARTMENT
    charge_question_key: str | None = None
    currency: str | None = Field(
        default=None, description="The tenant's base currency, with a price shown (D-164)."
    )
    missing_translations: list[CatalogMissingTranslation]
    can_manage: bool
    version: int
    # WP-047b S4a (REQ-CAT-025): staff only; requesters always read the live item.
    unpublished: bool = Field(
        default=False,
        description="Staff: the item shown includes edits not yet published (the working copy).",
    )
    published_version: int | None = Field(
        default=None, description="Staff: the live version's number (null: never published)."
    )
    link_only_refusals: list[LinkOnlyRefusal] = Field(
        default_factory=list,
        description="Staff (D-244): why this item may not allow link-only approval as it is "
        "now; empty when it may. The editor shows the reasons and keeps the switch off.",
    )
    expected_delivery: ExpectedDeliveryOut | None = Field(
        default=None,
        description="How long a request usually takes, from the SLA that would apply at the "
        "item's default priority (also when requesters set the priority: it is the usual "
        "figure). Null: no SLA applies, so nothing is said. Lists give it without `at`, and "
        "never for an item shown with unpublished edits (staff).",
    )

    @classmethod
    def of(
        cls,
        view: service.ItemView,
        *,
        staff: bool,
        quantity_offered: bool = True,
        prices_shown: bool = True,
        currency: str | None = None,
    ) -> "CatalogItemOut":
        """From the service's view; requesters never see questions meant for others.

        `quantity_offered` false: no quantity is offered (REQ-SR-014 is Professional), so the
        portal never shows a field the server would refuse (lane C, #578).
        """
        item = view.item
        questions = [
            q
            for q in item.questions
            if staff
            or QuestionAudience.REQUESTER.value
            in (q.get("shown_to") or [QuestionAudience.REQUESTER])
        ]
        fields = {name: getattr(item, name) for name in service.ITEM_FIELDS}
        if not quantity_offered:
            fields["max_quantity"] = None
        if not staff:  # an internal cost is the desk's, never a requester's (REQ-CAT-020)
            fields["internal_cost"] = None
            # REQ-CAT-029: the portal is the business view; no CI ever reaches it.
            fields["business_service_id"] = None
            fields["charge_to"] = ChargeTo.REQUESTED_FOR_DEPARTMENT.value
            fields["charge_question_key"] = None
        if not prices_shown:  # D-184: requesters see prices only when the tenant shows them
            fields["price"] = None
            questions = [{k: v for k, v in q.items() if k != "option_prices"} for q in questions]
        fields["currency"] = currency if prices_shown else None
        if not staff:  # never a staff question's key or a value it tests (as templates)
            fields["form_rules"] = limited_to(
                item.form_rules or [],
                [q["key"] for q in questions]
                + [f"{SECTION_PREFIX}{s['key']}" for s in item.form_sections or []]
                + [QUANTITY],
            )
        return cls.model_validate(
            {
                **fields,
                "approval": ApprovalIO.read(item.approval),
                "questions": questions,
                "id": item.id,
                "status": item.status,
                "enabled": item.status == ItemStatus.PUBLISHED.value,
                "published_at": item.published_at,
                "starter": item.starter,
                "missing_translations": [
                    {"field": at, "language": lang} for at, lang in view.missing_translations
                ],
                "can_manage": view.can_manage,
                "version": item.version,
                "unpublished": view.unpublished if staff else False,
                "published_version": item.published_version if staff else None,
                "link_only_refusals": service.link_only_refusals_of(item) if staff else [],
            }
        )


class CategoryIn(BaseModel):
    """A new category (the WP-030 contract, plus the tree's fields)."""

    model_config = ConfigDict(extra="forbid")

    names: dict[str, str]
    sort_order: int = Field(default=0, ge=0, le=10_000)
    descriptions: dict[str, str] | None = None
    parent_id: uuid.UUID | None = None
    icon: str | None = Field(default=None, max_length=40)
    enabled: bool | None = None


class CategoryPatchIn(BaseModel):
    """A change to a category (only what is sent changes)."""

    model_config = ConfigDict(extra="forbid")

    names: dict[str, str] | None = None
    descriptions: dict[str, str] | None = None
    sort_order: int | None = Field(default=None, ge=0, le=10_000)
    parent_id: uuid.UUID | None = None
    icon: str | None = Field(default=None, max_length=40)
    enabled: bool | None = None


class CategoryOut(BaseModel):
    """A category."""

    id: uuid.UUID
    names: dict[str, str]
    descriptions: dict[str, str]
    sort_order: int
    parent_id: uuid.UUID | None
    icon: str | None
    enabled: bool
    version: int

    @classmethod
    def of(cls, row: ServiceCategory) -> "CategoryOut":
        """From the row."""
        return cls(
            id=row.id,
            names=row.names,
            descriptions=row.descriptions,
            sort_order=row.sort_order,
            parent_id=row.parent_id,
            icon=row.icon,
            enabled=row.enabled,
            version=row.version,
        )


class CatalogSettingsIn(BaseModel):
    """The tenant's catalog settings."""

    model_config = ConfigDict(extra="forbid")

    hide_default_incident_template: bool | None = None
    requesters_see_prices: bool | None = None  # WP-047b S1 (D-184), off by default


class CatalogSettingsOut(BaseModel):
    """The tenant's catalog settings."""

    hide_default_incident_template: bool
    requesters_see_prices: bool = False
    version: int

    @classmethod
    def of(cls, row: CatalogSettings) -> "CatalogSettingsOut":
        """From the row (or the defaults)."""
        return cls(
            hide_default_incident_template=row.hide_default_incident_template,
            requesters_see_prices=row.requesters_see_prices,
            version=row.version,
        )


class CatalogStarterOut(BaseModel):
    """The starter catalog's drafts still waiting for a group (D-138)."""

    drafts: int


class CatalogStarterPublishIn(BaseModel):
    """The fulfilment group the starter drafts get."""

    model_config = ConfigDict(extra="forbid")

    group_id: uuid.UUID


class CatalogStarterPublishOut(BaseModel):
    """How many were published, and which still need work before they can be."""

    published: int
    skipped: list[uuid.UUID]


def _fields(body: BaseModel) -> dict[str, Any]:
    return body.model_dump(mode="json", include=body.model_fields_set)


# --- categories -----------------------------------------------------------------------------------


@router.get("/categories", summary="Catalog categories")
async def list_categories(session: TenantSession, subject: SignedIn) -> list[CategoryOut]:
    """Every category, in their order (requesters: the ones they may browse)."""
    return [CategoryOut.of(c) for c in await categories.list_categories(session, subject)]


@router.post(
    "/categories",
    summary="Add a catalog category",
    status_code=status.HTTP_201_CREATED,
    response_model=CategoryOut,
    dependencies=[audited("catalog.category_changed", object_type="service_category")],
)
async def create_category(
    body: CategoryIn,
    session: TenantSession,
    subject: SignedIn,
    idempotency: Idempotency,
    request: Request,
) -> Response:
    """A new category, at the root or under a parent. Send an Idempotency-Key."""

    async def run() -> Created:
        row = await categories.create_category(
            session, subject, _fields(body), source=source_of(request)
        )
        return Created(body=CategoryOut.of(row), headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.patch(
    "/categories/{category_id}",
    summary="Change a catalog category",
    dependencies=[
        audited(
            "catalog.category_changed", object_type="service_category", object_param="category_id"
        )
    ],
)
async def update_category(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    category_id: uuid.UUID,
    body: CategoryPatchIn,
    version: ExpectedVersion,
    session: TenantSession,
    subject: SignedIn,
    request: Request,
    response: Response,
) -> CategoryOut:
    """Change what is sent; If-Match with the version read."""
    row = await categories.update_category(
        session,
        subject,
        category_id,
        expected_version=version,
        values=_fields(body),
        source=source_of(request),
    )
    set_etag(response, row.version)
    return CategoryOut.of(row)


@router.delete(
    "/categories/{category_id}",
    summary="Delete an empty catalog category",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        audited(
            "catalog.category_deleted", object_type="service_category", object_param="category_id"
        )
    ],
)
async def delete_category(
    category_id: uuid.UUID,
    version: ExpectedVersion,
    session: TenantSession,
    subject: SignedIn,
    request: Request,
) -> Response:
    """Only while it holds no items or categories (409 with the counts otherwise)."""
    await categories.delete_category(
        session, subject, category_id, expected_version=version, source=source_of(request)
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- items ----------------------------------------------------------------------------------------


class CatalogCiOut(BaseModel):
    """A CI as the catalogue shows it (cmdb's ref): never more than the reader may see."""

    id: uuid.UUID
    display_id: str | None = Field(description="CI-12; none when gone or hidden.")
    name: str | None = Field(description="None when gone or hidden.")
    type_label_key: str | None = Field(description="A built-in type's label key.")
    type_names: dict[str, str] = Field(description="A tenant's own type, its name per language.")
    state_category: str | None = Field(description="The state's category code.")
    gone: bool = Field(description="The CI was removed.")
    hidden: bool = Field(description="You may not see this CI.")

    @classmethod
    def of(cls, ref: cmdb.CiRef) -> "CatalogCiOut":
        """From cmdb's ref."""
        return cls(
            id=ref.id,
            display_id=ref.display_id,
            name=ref.name,
            type_label_key=ref.type_label_key,
            type_names=dict(ref.type_names),
            state_category=ref.state_category,
            gone=ref.gone,
            hidden=ref.hidden,
        )


class TechnicalItemOut(BaseModel):
    """One item of the technical view (REQ-CAT-029): the item and its business service."""

    item: CatalogItemOut
    business_service: CatalogCiOut | None = Field(
        description="The service the item belongs to, as you may see it; null: none set."
    )


class ServiceCisOut(BaseModel):
    """A business service's CIs, one level, as you may see them."""

    cis: list[CatalogCiOut]
    hidden: int = Field(description="CIs you may not see: counted, never named.")
    more: int = Field(description="More CIs than listed.")


@router.get("/technical-view", summary="The technical catalogue view (staff)")
async def technical_view(session: TenantSession, subject: SignedIn) -> list[TechnicalItemOut]:
    """Every published item, technician-only ones too, with its business service (AC1, AC2).

    Staff only: the portal is the business view and never shows a business service or a CI.
    """
    found = await views.technical_view(session, subject)
    _, _, currency = await _shown(session, subject, staff=True)
    return [
        TechnicalItemOut(
            item=CatalogItemOut.of(t.view, staff=True, currency=currency),
            business_service=CatalogCiOut.of(t.service) if t.service else None,
        )
        for t in found
    ]


@router.get("/business-services/{service_id}/cis", summary="A business service's CIs (staff)")
async def service_cis(
    session: TenantSession, subject: SignedIn, service_id: uuid.UUID
) -> ServiceCisOut:
    """The CIs the service relies on, one level, through cmdb (hidden ones counted only)."""
    linked = await views.service_cis(session, subject, service_id)
    return ServiceCisOut(
        cis=[CatalogCiOut.of(r) for r in linked.cis], hidden=linked.hidden, more=linked.more
    )


@router.get("/items", summary="Catalog items you may see")
async def list_items(
    session: TenantSession,
    subject: SignedIn,
    category_id: Annotated[uuid.UUID | None, Query()] = None,
    item_status: Annotated[list[ItemStatus] | None, Query(alias="status")] = None,
    featured: Annotated[bool | None, Query()] = None,
) -> list[CatalogItemOut]:
    """Staff see every item in any status; others the published items open to them."""
    staff = is_staff(subject)
    views = await service.list_items(
        session,
        subject,
        category_id=category_id,
        statuses=item_status or (),
        featured=featured,
    )
    offered, prices, currency = await _shown(session, subject, staff=staff)
    outs = [
        CatalogItemOut.of(
            v, staff=staff, quantity_offered=offered, prices_shown=prices, currency=currency
        )
        for v in views
    ]
    return await _with_delivery(session, views, outs)


async def _shown(session: AsyncSession, subject: Subject, *, staff: bool) -> tuple[bool, bool, str]:
    """(a quantity is offered, prices are shown, the base currency) (REQ-SR-014; D-184)."""
    currency = await base_currency(session)
    if staff:
        return True, True, currency
    licensed = await service.quantity_licensed(subject)  # both are the catalog feature
    shown = licensed and (await settings.read(session)).requesters_see_prices
    return licensed, shown, currency


async def _with_delivery(
    session: AsyncSession, views: Sequence[service.ItemView], outs: list[CatalogItemOut]
) -> list[CatalogItemOut]:
    """Lists say how long each item usually takes (Haider's portal review, 12-15; lane A's OK).

    One SLA read per (policy, default priority) in this request, kept in a local dict (never
    shared between requests or tenants), and no `at`, the per-item clock count of one item's
    read. Only the live row counts: an item shown with unpublished edits (staff) says nothing,
    so a working copy's SLA never shows (lane A's condition 2).
    """
    memo: dict[tuple[uuid.UUID | None, str | None], ExpectedDeliveryOut | None] = {}
    for view, out in zip(views, outs, strict=True):
        if view.unpublished:
            continue
        key = (view.item.sla_policy_id, view.item.default_priority)
        if key not in memo:
            target = await service.expected_delivery(session, view.item)
            memo[key] = (
                None
                if target is None
                else ExpectedDeliveryOut(
                    amount=target.amount,
                    unit=target.unit,
                    around_the_clock=target.around_the_clock,
                )
            )
        out.expected_delivery = memo[key]
    return outs


class ItemNameOut(BaseModel):
    """One item's names per language (WP-047b S1: reports name the items they group by)."""

    id: uuid.UUID
    names: dict[str, str]


ITEM_NAMES_MAX = 100


@router.get("/items/names", summary="Catalog item names by ID, for reports (staff)")
async def item_names(
    session: TenantSession,
    subject: SignedIn,
    ids: Annotated[list[uuid.UUID], Query(max_length=ITEM_NAMES_MAX)],
) -> list[ItemNameOut]:
    """Names of these items, retired, unpublished and deleted ones too (lane C's condition 1).

    A charge-back from last quarter still names an item retired since. Staff only (names are
    the desk's catalog, never anything about a request); unknown IDs are left out.
    """
    if not is_staff(subject):
        raise PermissionDenied(params={"permission": "catalog_items.view"})
    rows = await service.item_name_maps(session, list(ids))
    return [ItemNameOut(id=i, names=n) for i, n in rows.items()]


@router.get("/items/popular", summary="The most requested catalog items you may see")
async def popular_items(
    session: TenantSession,
    subject: SignedIn,
    limit: Annotated[int, Query(ge=1, le=20)] = 6,
) -> list[CatalogItemOut]:
    """Most requested over the last 90 days first (REQ-CAT-027, the portal home, WP-032)."""
    staff = is_staff(subject)
    views = await service.popular_items(session, subject, limit=limit)
    offered, prices, currency = await _shown(session, subject, staff=staff)
    outs = [
        CatalogItemOut.of(
            v, staff=staff, quantity_offered=offered, prices_shown=prices, currency=currency
        )
        for v in views
    ]
    return await _with_delivery(session, views, outs)


@router.get("/items/search", summary="Search the catalog items you may see")
async def search_items(
    session: TenantSession,
    subject: SignedIn,
    q: Annotated[str, Query(min_length=1, max_length=200)],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[CatalogItemOut]:
    """Names, keywords, summaries and descriptions in every language; best match first."""
    staff = is_staff(subject)
    offered, prices, currency = await _shown(session, subject, staff=staff)
    views = await search.search_items(session, subject, q, limit=limit)
    outs = [
        CatalogItemOut.of(
            v, staff=staff, quantity_offered=offered, prices_shown=prices, currency=currency
        )
        for v in views
    ]
    return await _with_delivery(session, views, outs)


@router.get("/items/{item_id}", summary="One catalog item")
async def get_item(
    item_id: uuid.UUID, session: TenantSession, subject: SignedIn, response: Response
) -> CatalogItemOut:
    """One item you may see (404 otherwise)."""
    view = await service.get_item(session, subject, item_id)
    set_etag(response, view.item.version)
    staff = is_staff(subject)
    offered, prices, currency = await _shown(session, subject, staff=staff)
    out = CatalogItemOut.of(
        view, staff=staff, quantity_offered=offered, prices_shown=prices, currency=currency
    )
    target = await service.expected_delivery(session, view.item)
    if target is not None:
        out.expected_delivery = ExpectedDeliveryOut(
            amount=target.amount,
            unit=target.unit,
            around_the_clock=target.around_the_clock,
            at=await service.expected_delivery_at(session, view.item),
        )
    return out


@router.post(
    "/items",
    summary="Add a catalog item",
    status_code=status.HTTP_201_CREATED,
    response_model=CatalogItemOut,
)
async def create_item(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    body: CatalogItemIn,
    session: TenantSession,
    subject: SignedIn,
    idempotency: Idempotency,
    request: Request,
    note: Annotated[AuditNote, audited("catalog.item_changed", object_type="catalog_item")],
) -> Response:
    """A new item (an English name at least), a draft unless `status` is published."""

    async def run() -> Created:
        view = await service.create_item(session, subject, _fields(body), source=source_of(request))
        note.object_id = str(view.item.id)
        out = CatalogItemOut.of(view, staff=True, currency=await base_currency(session))
        return Created(
            body=out,
            headers={"Location": f"/api/v1/catalog/items/{out.id}", "ETag": f'"{out.version}"'},
        )

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.patch("/items/{item_id}", summary="Change a catalog item")
async def update_item(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    item_id: uuid.UUID,
    body: CatalogItemIn,
    version: ExpectedVersion,
    session: TenantSession,
    subject: SignedIn,
    request: Request,
    response: Response,
    note: Annotated[
        AuditNote,
        audited("catalog.item_changed", object_type="catalog_item", object_param="item_id"),
    ],
) -> CatalogItemOut:
    """Change what is sent; If-Match with the version read (409 with what changed if stale)."""
    view = await service.update_item(
        session,
        subject,
        item_id,
        expected_version=version,
        values=_fields(body),
        source=source_of(request),
    )
    note.details = {"changed_fields": sorted(body.model_fields_set)}
    set_etag(response, view.item.version)
    return CatalogItemOut.of(view, staff=True, currency=await base_currency(session))


class CatalogItemVersionOut(BaseModel):
    """One published version of an item (WP-047b S4a; REQ-CAT-025)."""

    number: int
    published_at: datetime
    published_by: uuid.UUID | None
    live: bool = Field(description="The version requesters raise from now.")


class CatalogPartDiffOut(BaseModel):
    """A question, stage or task that differs between two versions."""

    key: str = Field(description="The question's or task's key, or the stage's number.")
    kind: Literal["added", "removed", "changed"]
    fields: list[str] = Field(description="What changed on a changed part (its attribute names).")
    names: dict[str, str] | None = Field(
        default=None, description="Its name per language, from its own version."
    )


class CatalogVersionDiffOut(BaseModel):
    """What changed from one version to another (REQ-CAT-025 AC2)."""

    older: int
    newer: int
    questions: list[CatalogPartDiffOut]
    stages: list[CatalogPartDiffOut]
    tasks: list[CatalogPartDiffOut]
    fields: list[str] = Field(description="The other fields that changed, by name.")


def _parts(parts: Sequence[PartDiff]) -> list[CatalogPartDiffOut]:
    return [
        CatalogPartDiffOut(
            key=p.key,
            kind=p.kind.value,
            fields=list(p.fields),
            names=None if p.names is None else dict(p.names),
        )
        for p in parts
    ]


@router.get("/items/{item_id}/working", summary="A catalog item as its managers edit it")
async def get_working_item(
    item_id: uuid.UUID, session: TenantSession, subject: SignedIn, response: Response
) -> CatalogItemOut:
    """The live item with its unpublished edits on top (`unpublished`); managers only.

    Requesters and every request read the live item (`GET /items/{id}`), never this.
    """
    view = await versions.get_working(session, subject, item_id)
    set_etag(response, view.item.version)
    return CatalogItemOut.of(view, staff=True, currency=await base_currency(session))


@router.post("/items/{item_id}/publish", summary="Publish a catalog item's changes")
async def publish_item_changes(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    item_id: uuid.UUID,
    version: ExpectedVersion,
    session: TenantSession,
    subject: SignedIn,
    request: Request,
    response: Response,
    _audit: Annotated[
        AuditNote,
        audited("catalog.item_published", object_type="catalog_item", object_param="item_id"),
    ],
) -> CatalogItemOut:
    """Make the unpublished edits live, as a new version (REQ-CAT-025).

    Checked as a save of the merged item: a refusal (422) keeps the edits as they were.
    """
    view = await versions.publish_draft(
        session, subject, item_id, expected_version=version, source=source_of(request)
    )
    set_etag(response, view.item.version)
    return CatalogItemOut.of(view, staff=True, currency=await base_currency(session))


@router.post(
    "/items/{item_id}/discard",
    summary="Discard a catalog item's unpublished changes",
)
async def discard_item_changes(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    item_id: uuid.UUID,
    version: ExpectedVersion,
    session: TenantSession,
    subject: SignedIn,
    request: Request,
    response: Response,
    _audit: Annotated[
        AuditNote,
        audited("catalog.item_draft_discarded", object_type="catalog_item", object_param="item_id"),
    ],
) -> CatalogItemOut:
    """Drop the unpublished edits; the live item stays as it is."""
    view = await versions.discard_draft(
        session, subject, item_id, expected_version=version, source=source_of(request)
    )
    set_etag(response, view.item.version)
    return CatalogItemOut.of(view, staff=True, currency=await base_currency(session))


@router.get("/items/{item_id}/versions", summary="A catalog item's published versions")
async def list_item_versions(
    item_id: uuid.UUID, session: TenantSession, subject: SignedIn
) -> list[CatalogItemVersionOut]:
    """Newest first; managers only."""
    found = await versions.list_versions(session, subject, item_id)
    return [
        CatalogItemVersionOut(
            number=v.number, published_at=v.published_at, published_by=v.published_by, live=v.live
        )
        for v in found
    ]


@router.get("/items/{item_id}/versions/compare", summary="Compare two versions of a catalog item")
async def compare_item_versions(
    item_id: uuid.UUID,
    session: TenantSession,
    subject: SignedIn,
    older: Annotated[int, Query(ge=1, alias="from")],
    newer: Annotated[int, Query(ge=1, alias="to")],
) -> CatalogVersionDiffOut:
    """The questions, stages and tasks added, removed or changed, and other fields (AC2)."""
    diff = await versions.compare_versions(session, subject, item_id, older, newer)
    return CatalogVersionDiffOut(
        older=older,
        newer=newer,
        questions=_parts(diff.questions),
        stages=_parts(diff.stages),
        tasks=_parts(diff.tasks),
        fields=diff.fields,
    )


@router.post(
    "/items/{item_id}/versions/{number}/restore",
    summary="Restore an earlier version as unpublished changes",
)
async def restore_item_version(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    item_id: uuid.UUID,
    number: int,
    version: ExpectedVersion,
    session: TenantSession,
    subject: SignedIn,
    request: Request,
    response: Response,
    note: Annotated[
        AuditNote,
        audited(
            "catalog.item_version_restored", object_type="catalog_item", object_param="item_id"
        ),
    ],
) -> CatalogItemOut:
    """The version's fields become the unpublished edits; nothing is live until published (AC3)."""
    view = await versions.restore_version(
        session,
        subject,
        item_id,
        number,
        expected_version=version,
        source=source_of(request),
    )
    note.details = {"version": number}
    set_etag(response, view.item.version)
    return CatalogItemOut.of(view, staff=True, currency=await base_currency(session))


@router.post(
    "/items/{item_id}/copy",
    summary="Copy a catalog item",
    status_code=status.HTTP_201_CREATED,
    response_model=CatalogItemOut,
)
async def copy_item(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    item_id: uuid.UUID,
    session: TenantSession,
    subject: SignedIn,
    idempotency: Idempotency,
    request: Request,
    note: Annotated[AuditNote, audited("catalog.item_changed", object_type="catalog_item")],
) -> Response:
    """An independent draft, "Copy of …". Send an Idempotency-Key."""

    async def run() -> Created:
        view = await service.copy_item(session, subject, item_id, source=source_of(request))
        note.object_id = str(view.item.id)
        note.details = {"copied_from": str(item_id)}
        out = CatalogItemOut.of(view, staff=True, currency=await base_currency(session))
        return Created(
            body=out,
            headers={"Location": f"/api/v1/catalog/items/{out.id}", "ETag": f'"{out.version}"'},
        )

    return await idempotency.run({"copy": str(item_id)}, run, status_code=status.HTTP_201_CREATED)


@router.delete(
    "/items/{item_id}",
    summary="Delete a catalog item no request names",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        audited("catalog.item_deleted", object_type="catalog_item", object_param="item_id")
    ],
)
async def delete_item(
    item_id: uuid.UUID,
    version: ExpectedVersion,
    session: TenantSession,
    subject: SignedIn,
    request: Request,
) -> Response:
    """Items with requests are retired instead (409 `catalog_item_in_use`)."""
    await service.delete_item(
        session, subject, item_id, expected_version=version, source=source_of(request)
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- settings and the starter catalog -------------------------------------------------------------


@router.get("/settings", summary="The catalog settings")
async def get_settings(
    session: TenantSession, subject: SignedIn, response: Response
) -> CatalogSettingsOut:
    """The tenant's catalog settings (everyone signed in may read them)."""
    del subject
    row = await settings.read(session)
    set_etag(response, row.version)
    return CatalogSettingsOut.of(row)


@router.patch(
    "/settings",
    summary="Change the catalog settings",
    dependencies=[audited("catalog.settings_changed", object_type="catalog_settings")],
)
async def update_settings(
    body: CatalogSettingsIn,
    version: ExpectedVersion,
    session: TenantSession,
    subject: SignedIn,
    response: Response,
) -> CatalogSettingsOut:
    """Change what is sent (catalog_items.manage, If-Match)."""
    row = await settings.update(session, subject, expected_version=version, values=_fields(body))
    set_etag(response, row.version)
    return CatalogSettingsOut.of(row)


@router.get("/starter", summary="Starter items still to publish")
async def starter_status(session: TenantSession, subject: SignedIn) -> CatalogStarterOut:
    """How many starter items are drafts (staff only see the banner; 0 for others)."""
    return CatalogStarterOut(
        drafts=await starter.starter_drafts(session) if is_staff(subject) else 0
    )


@router.post("/starter/publish", summary="Choose a group and publish the starter items")
async def publish_starter(
    body: CatalogStarterPublishIn,
    session: TenantSession,
    subject: SignedIn,
    request: Request,
    note: Annotated[AuditNote, audited("catalog.starter_published", object_type="support_group")],
) -> CatalogStarterPublishOut:
    """The starter drafts get the group; those whose checks pass are published."""
    done = await starter.publish_starter(session, subject, body.group_id, source=source_of(request))
    note.object_id = str(body.group_id)
    note.details = {"published": done.published, "skipped": len(done.skipped)}
    return CatalogStarterPublishOut(published=done.published, skipped=done.skipped)


__all__ = ["router"]


# --- who may see and request an item or a category (REQ-CAT-015) --------------------------------

AudienceEffect = Literal["include", "exclude"]
AudiencePrincipal = Literal["site", "department", "group", "role", "user"]


class AudienceRuleIn(BaseModel):
    """One rule: include or exclude a site, department, group, role or person."""

    model_config = ConfigDict(extra="forbid")
    effect: AudienceEffect
    principal_kind: AudiencePrincipal
    principal_id: uuid.UUID


class AudienceIn(BaseModel):
    """The whole list, replacing the current one (at most 200)."""

    model_config = ConfigDict(extra="forbid")
    rules: list[AudienceRuleIn] = Field(max_length=200)


class AudienceRuleOut(BaseModel):
    """A rule as the editor shows it; `available` is false when its principal is gone since."""

    effect: AudienceEffect
    principal_kind: AudiencePrincipal
    principal_id: str
    available: bool


class AudienceOut(BaseModel):
    """Who may see and request it: no include rule means everyone."""

    rules: list[AudienceRuleOut]
    version: int


async def _audience_out(session: AsyncSession, rules: list[Any], version: int) -> AudienceOut:
    live = await audience_rules.live_principals(session, rules)
    return AudienceOut(
        rules=[
            AudienceRuleOut(
                effect=r.effect,
                principal_kind=r.principal_kind,
                principal_id=str(r.principal_id),
                available=(r.principal_kind, r.principal_id) in live,
            )
            for r in rules
        ],
        version=version,
    )


def _target_route(kind: str, path: str, audit_action: str, object_type: str) -> None:
    """GET and PUT of one target kind's audience (items and categories alike)."""

    @router.get(f"{path}/audience", summary=f"Who may see and request this {object_type}")
    async def get_audience(
        target_id: uuid.UUID, session: TenantSession, subject: SignedIn, response: Response
    ) -> AudienceOut:
        """Its rules (`catalog_items.manage`)."""
        if not subject.holds(MANAGE):
            raise PermissionDenied(params={"permission": MANAGE})
        model = CatalogItem if kind == audiences.ITEM else ServiceCategory
        target = await session.get(model, target_id)
        if target is None or target.deleted_at is not None:
            raise NotFound(
                code="catalog_item_not_found" if kind == audiences.ITEM else "category_not_found"
            )
        set_etag(response, target.version)
        return await _audience_out(
            session, await audience_rules.rules_of(session, kind, target_id), target.version
        )

    @router.put(
        f"{path}/audience",
        summary=f"Set who may see and request this {object_type}",
        dependencies=[audited(audit_action, object_type=object_type, object_param="target_id")],
    )
    async def put_audience(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
        target_id: uuid.UUID,
        body: AudienceIn,
        version: ExpectedVersion,
        session: TenantSession,
        subject: SignedIn,
        request: Request,
        response: Response,
    ) -> AudienceOut:
        """Replace the list, with If-Match.

        A requester sees it only when an include names them (or none exists) and no exclude
        does; staff always see it.
        """
        rules, new_version = await audience_rules.set_rules(
            session,
            subject,
            kind,
            target_id,
            [
                audience_rules.RuleSpec(r.effect, r.principal_kind, r.principal_id)
                for r in body.rules
            ],
            expected_version=version,
            source=source_of(request),
        )
        set_etag(response, new_version)
        return await _audience_out(session, rules, new_version)

    del get_audience, put_audience


_target_route(audiences.ITEM, "/items/{target_id}", "catalog.item_changed", "catalog_item")
_target_route(
    audiences.CATEGORY, "/categories/{target_id}", "catalog.category_changed", "service_category"
)
