"""Contracts over HTTP under /api/v1/procurement (WP-054 S1). No business logic.

Reading needs `contracts.view` (the trash `contracts.delete`); every other check is the
service's, so a role with view only is refused there too (REQ-CON-015 AC1). Writes use
If-Match; creates take an Idempotency-Key.
"""

import base64
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    SerializerFunctionWrapHandler,
    model_serializer,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authorization import require_permission
from app.core.database import TenantSession
from app.core.errors import ProblemDetail
from app.core.tenancy import TenantContext
from app.modules.audit import audited
from app.modules.identity_access import PolicyService, Subject, get_policy
from app.modules.procurement.api.scorecard_routes import ServiceTargetsOut, targets_of
from app.modules.procurement.domain import contract_sla as sla_rules
from app.modules.procurement.domain import contracts as rules
from app.modules.procurement.domain.contracts import ContractAction, ContractItemKind
from app.modules.procurement.infra.models import Contract, ContractType
from app.modules.procurement.service import contract_names, scorecards
from app.modules.procurement.service import contracts as service
from app.modules.procurement.service.contracts import ContractView
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.listing import ListQuery, Page, list_query, paginate
from app.shared.api.ratelimit import rate_limit
from app.shared.history import source_of

Responses = dict[int | str, dict[str, object]]
WRITE: Responses = {
    404: {"model": ProblemDetail, "description": "contract_not_found"},
    409: {
        "model": ProblemDetail,
        "description": "version_conflict, contract_closed, contract_action_not_allowed,"
        " contract_cannot_activate or contract_has_children.",
    },
}

router = APIRouter(
    prefix="/procurement",
    tags=["procurement"],
    dependencies=[Depends(rate_limit("procurement"))],
    responses={
        401: {"model": ProblemDetail, "description": "Not signed in."},
        403: {"model": ProblemDetail, "description": "Missing permission or licence feature."},
    },
)

View = Annotated[Subject, Depends(require_permission(service.VIEW))]
Configure = Annotated[Subject, Depends(require_permission(service.CONFIGURE))]
Policy = Annotated[PolicyService, Depends(get_policy)]


# `view` and `covers_*` are read here, not filters; part of the cursor's fingerprint.
async def _money_withheld(request: Request, tenant: TenantContext) -> frozenset[str]:
    """Never filter or sort on cost without contracts.view_costs (D-164)."""
    return service.money_withheld(await get_policy(request).subject_for(request, tenant))


ContractsQuery = Annotated[
    ListQuery,
    Depends(
        list_query(
            service.CONTRACT_FIELDS,
            extra_parameters=frozenset({"view", "covers_kind", "covers_id"}),
            exclude_for=_money_withheld,
        )
    ),
]


class ContractActionStateOut(BaseModel):
    """One action as the screen shows it."""

    action: ContractAction
    allowed: bool
    reason: str | None = Field(description="Why not (a code the UI labels), when not allowed.")


class ContractRefNameOut(BaseModel):
    """How a referenced person, vendor, site or contract reads (never its ID)."""

    label: str | None
    restricted: bool
    gone: bool


class ContractOut(BaseModel):
    """A contract (REQ-CON-001)."""

    id: uuid.UUID
    display_id: str
    name: str
    type_id: uuid.UUID
    vendor_id: uuid.UUID
    owner_id: uuid.UUID
    parent_id: uuid.UUID | None
    status: rules.ContractStatus
    term: rules.ContractTerm
    starts_on: date
    ends_on: date | None
    cost: Decimal | None = Field(
        default=None,
        description="Absent without contracts.view_costs (D-164); null: no cost set.",
    )
    currency: str = Field(description="The cost's currency: the tenant's (one until currencies).")
    site_ids: list[uuid.UUID]
    support_details: str | None
    terms: str | None = Field(description="The terms and conditions (sanitised HTML; item 44).")
    clauses: str | None = Field(description="Specific clauses (sanitised HTML; item 44).")
    comments: str | None
    reminder_days: list[int] = Field(
        description="The lead times reminders go at, longest first (the default 90/60/30/7 when"
        " the contract set none, D-230)."
    )
    reminder_days_default: bool = Field(description="True: the default lead times apply.")
    notify_ids: list[uuid.UUID] = Field(description="People told besides the owner.")
    auto_renew: bool
    renew_months: int | None
    renewed_from_id: uuid.UUID | None = Field(description="The period this one renews.")
    response_target_hours: int | None = Field(
        description="Calendar hours the vendor has to respond (B8); null: no target."
    )
    resolution_target_hours: int | None = Field(
        description="Calendar hours the vendor has to resolve (B8); null: no target."
    )
    reminders: dict[str, bool] = Field(
        default_factory=dict,
        description="On a single read: the current period's reminders by lead time (days):"
        " true sent, false passed over.",
    )
    status_changed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None
    version: int
    actions: list[ContractActionStateOut] = Field(
        default_factory=list, description="On a single read only: every action, allowed or not."
    )
    names: dict[str, ContractRefNameOut] = Field(
        default_factory=dict,
        description="The owner, vendor, sites and parent by ID, as you may see them (rule d).",
    )

    _cost_withheld: bool = PrivateAttr(default=False)

    # Unannotated on purpose: with a return annotation Pydantic takes the response schema from it
    # (a bare object, every field lost from OpenAPI and the typed client); without one it keeps
    # the model's own schema.
    @model_serializer(mode="wrap")
    def _without_withheld_cost(self, handler: SerializerFunctionWrapHandler):  # type: ignore[no-untyped-def]  # noqa: ANN202 - see above
        """Leave `cost` out entirely when the reader may not see it: absent, never null or 0."""
        data: dict[str, Any] = handler(self)
        if self._cost_withheld:
            data.pop("cost", None)
        return data

    @classmethod
    def of(
        cls,
        row: Contract,
        actions: list[service.ActionState] | None = None,
        names: dict[str, contract_names.RefName] | None = None,
        *,
        cost: bool,
    ) -> "ContractOut":
        """From the row (and, on a single read, its action states), with its references' names.

        `cost`: the reader holds contracts.view_costs; else the cost never leaves the server.
        """
        out = cls._of(row, actions, names, cost=cost)
        out._cost_withheld = not cost  # noqa: SLF001 - its own class, set once when built
        return out

    @classmethod
    def _of(
        cls,
        row: Contract,
        actions: list[service.ActionState] | None,
        names: dict[str, contract_names.RefName] | None,
        *,
        cost: bool,
    ) -> "ContractOut":
        return cls(
            names={
                key: ContractRefNameOut(label=n.label, restricted=n.restricted, gone=n.gone)
                for key, n in (names or {}).items()
            },
            id=row.id,
            display_id=row.display_id,
            name=row.name,
            type_id=row.type_id,
            vendor_id=row.vendor_id,
            owner_id=row.owner_id,
            parent_id=row.parent_id,
            status=rules.ContractStatus(row.status),
            term=rules.ContractTerm(row.term),
            starts_on=row.starts_on,
            ends_on=row.ends_on,
            cost=row.cost if cost else None,
            currency=row.currency,
            site_ids=list(row.site_ids or []),
            support_details=row.support_details,
            terms=row.terms,
            clauses=row.clauses,
            comments=row.comments,
            reminder_days=list(rules.lead_times(row.reminder_days)),
            reminder_days_default=row.reminder_days is None,
            notify_ids=list(row.notify_ids or []),
            auto_renew=row.auto_renew,
            renew_months=row.renew_months,
            renewed_from_id=row.renewed_from_id,
            response_target_hours=row.response_target_hours,
            resolution_target_hours=row.resolution_target_hours,
            status_changed_at=row.status_changed_at,
            created_at=row.created_at,
            updated_at=row.updated_at,
            deleted_at=row.deleted_at,
            version=row.version,
            actions=[
                ContractActionStateOut(
                    action=ContractAction(a.action), allowed=a.allowed, reason=a.reason
                )
                for a in actions or []
            ],
        )


class ContractIn(BaseModel):
    """A new contract (a draft). The owner is you unless named."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=rules.NAME_MAX)
    type_id: uuid.UUID
    vendor_id: uuid.UUID
    owner_id: uuid.UUID | None = None
    parent_id: uuid.UUID | None = None
    term: rules.ContractTerm
    starts_on: date
    ends_on: date | None = None
    cost: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    site_ids: list[uuid.UUID] = Field(default_factory=list, max_length=rules.SITES_MAX)
    support_details: str | None = Field(default=None, max_length=rules.TEXT_MAX)
    terms: str | None = Field(
        default=None, max_length=rules.RICH_MAX, description="Rich text; cleaned on the server."
    )
    clauses: str | None = Field(
        default=None, max_length=rules.RICH_MAX, description="Rich text; cleaned on the server."
    )
    comments: str | None = Field(default=None, max_length=rules.TEXT_MAX)
    reminder_days: list[int] | None = Field(
        default=None, max_length=rules.REMINDERS_MAX, description="null: the default 90/60/30/7."
    )
    notify_ids: list[uuid.UUID] = Field(default_factory=list, max_length=rules.NOTIFY_MAX)
    auto_renew: bool = False
    renew_months: int | None = Field(default=None, ge=1, le=rules.RENEW_MONTHS_MAX)
    response_target_hours: int | None = Field(
        default=None,
        ge=sla_rules.TARGET_MIN_HOURS,
        le=sla_rules.TARGET_MAX_HOURS,
        description="Calendar hours to respond (B8); null: no target, never 0.",
    )
    resolution_target_hours: int | None = Field(
        default=None,
        ge=sla_rules.TARGET_MIN_HOURS,
        le=sla_rules.TARGET_MAX_HOURS,
        description="Calendar hours to resolve (B8); null: no target, never 0.",
    )


class ContractPatch(BaseModel):
    """Contract fields to change (only those sent; null clears an optional one)."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=rules.NAME_MAX)
    type_id: uuid.UUID | None = None
    vendor_id: uuid.UUID | None = None
    owner_id: uuid.UUID | None = None
    parent_id: uuid.UUID | None = None
    term: rules.ContractTerm | None = None
    starts_on: date | None = None
    ends_on: date | None = None
    cost: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    site_ids: list[uuid.UUID] | None = Field(default=None, max_length=rules.SITES_MAX)
    support_details: str | None = Field(default=None, max_length=rules.TEXT_MAX)
    terms: str | None = Field(
        default=None, max_length=rules.RICH_MAX, description="Rich text; cleaned on the server."
    )
    clauses: str | None = Field(
        default=None, max_length=rules.RICH_MAX, description="Rich text; cleaned on the server."
    )
    comments: str | None = Field(default=None, max_length=rules.TEXT_MAX)
    reminder_days: list[int] | None = Field(
        default=None, max_length=rules.REMINDERS_MAX, description="null: back to the default."
    )
    notify_ids: list[uuid.UUID] | None = Field(default=None, max_length=rules.NOTIFY_MAX)
    auto_renew: bool | None = None
    renew_months: int | None = Field(default=None, ge=1, le=rules.RENEW_MONTHS_MAX)
    response_target_hours: int | None = Field(
        default=None,
        ge=sla_rules.TARGET_MIN_HOURS,
        le=sla_rules.TARGET_MAX_HOURS,
        description="Calendar hours to respond (B8); null: no target, never 0.",
    )
    resolution_target_hours: int | None = Field(
        default=None,
        ge=sla_rules.TARGET_MIN_HOURS,
        le=sla_rules.TARGET_MAX_HOURS,
        description="Calendar hours to resolve (B8); null: no target, never 0.",
    )


class RenewIn(BaseModel):
    """The new period (REQ-CON-007).

    From the day after the end unless given; a cost needs contracts.view_costs, else the old
    period's carries over.
    """

    model_config = ConfigDict(extra="forbid")

    ends_on: date
    starts_on: date | None = None
    cost: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)


class ContractActionIn(BaseModel):
    """An action on a contract; a reason for cancel (kept in the history)."""

    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=rules.REASON_MAX)


class ContractItemsIn(BaseModel):
    """Items to cover and to stop covering, of one kind (at most 1,000 in all per call)."""

    model_config = ConfigDict(extra="forbid")

    kind: ContractItemKind
    add: list[uuid.UUID] = Field(default_factory=list, max_length=service.ITEMS_PER_CALL)
    remove: list[uuid.UUID] = Field(default_factory=list, max_length=service.ITEMS_PER_CALL)


class CoveredItemOut(BaseModel):
    """A covered item; `label` and `name` are null when it is gone or you may not see it."""

    kind: ContractItemKind
    id: uuid.UUID
    label: str | None
    name: str | None
    gone: bool
    hidden: bool
    added_at: datetime


class CoveredItemsPage(BaseModel):
    """A page of a contract's covered items, newest first."""

    items: list[CoveredItemOut]
    next_cursor: str | None


class ContractTypeOut(BaseModel):
    """A contract type: a built-in shows by its `api_name` label, a tenant's own by `names`."""

    id: uuid.UUID
    api_name: str
    built_in: bool
    names: dict[str, str]
    position: int
    is_active: bool
    colour: str = Field(
        description="A palette code (REQ-CON-002): grey, blue, teal, green, amber, red, purple."
    )
    version: int

    @classmethod
    def of(cls, row: ContractType) -> "ContractTypeOut":
        """From the row."""
        return cls(
            id=row.id,
            api_name=row.api_name,
            built_in=row.built_in,
            names=dict(row.names or {}),
            position=row.position,
            is_active=row.is_active,
            colour=row.colour,
            version=row.version,
        )


ColourCode = Literal["grey", "blue", "teal", "green", "amber", "red", "purple"]


class ContractTypeIn(BaseModel):
    """A tenant's own contract type (REQ-CON-002)."""

    api_name: str = Field(pattern=r"^[a-z][a-z0-9_]{1,62}$")
    names: dict[str, str] = Field(description="en (required), ar, ur.")
    colour: ColourCode = "grey"
    position: int = Field(default=100, ge=0, le=10_000)


class ContractTypePatch(BaseModel):
    """What to change; a built-in's names never change (its label is fixed)."""

    names: dict[str, str] | None = None
    colour: ColourCode | None = None
    position: int | None = Field(default=None, ge=0, le=10_000)
    is_active: bool | None = Field(default=None, description="false retires it: off new contracts.")


# Required fields a PATCH may not clear (null means "leave it", not "clear it").
_REQUIRED = {
    "name",
    "type_id",
    "vendor_id",
    "owner_id",
    "term",
    "starts_on",
    "notify_ids",
    "auto_renew",
}


def _cursor(after: tuple[datetime, uuid.UUID] | None) -> str | None:
    """URL-safe (a timestamp's `+` would read as a space in a query string)."""
    if after is None:
        return None
    raw = f"{after[0].isoformat()}|{after[1]}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _after(cursor: str | None) -> tuple[datetime, uuid.UUID] | None:
    if not cursor:
        return None
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        at, last = raw.split("|", 1)
        return datetime.fromisoformat(at), uuid.UUID(last)
    except (ValueError, UnicodeDecodeError):
        return None


async def _out(session: AsyncSession, subject: Subject, row: Contract) -> ContractOut:
    """One contract as a single read shows it: its action states and its references' names."""
    out = ContractOut.of(
        row,
        await service.action_states(session, subject, row),
        await contract_names.names_for(session, subject, [row]),
        cost=service.may_see_cost(subject),
    )
    out.reminders = {str(d): sent for d, sent in (await service.reminders_of(session, row)).items()}
    return out


@router.get("/contract-types", summary="Contract types")
async def list_contract_types(session: TenantSession, subject: View) -> list[ContractTypeOut]:
    """The live contract types, built-ins first."""
    return [ContractTypeOut.of(row) for row in await service.list_types(session, subject)]


@router.post(
    "/contract-types",
    summary="Add a contract type",
    status_code=status.HTTP_201_CREATED,
    responses=WRITE,
    response_model=ContractTypeOut,
    dependencies=[audited("contract_type.created", object_type="contract_type")],
)
async def create_contract_type(
    body: ContractTypeIn, session: TenantSession, subject: Configure, idempotency: Idempotency
) -> Response:
    """A tenant's own type (contracts.configure). Send an Idempotency-Key."""

    async def run() -> Created:
        row = await service.create_type(session, subject, body.model_dump())
        return Created(body=ContractTypeOut.of(row), headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.patch(
    "/contract-types/{type_id}",
    summary="Change a contract type",
    responses=WRITE,
    dependencies=[
        audited("contract_type.updated", object_type="contract_type", object_param="type_id")
    ],
)
async def update_contract_type(
    type_id: uuid.UUID,
    body: ContractTypePatch,
    session: TenantSession,
    subject: Configure,
    version: ExpectedVersion,
) -> ContractTypeOut:
    """Rename, recolour, reorder or retire (If-Match); a retired type stays on old contracts."""
    row = await service.update_type(
        session,
        subject,
        type_id,
        expected_version=version,
        changes=body.model_dump(exclude_unset=True, exclude_none=True),
    )
    return ContractTypeOut.of(row)


@router.delete(
    "/contract-types/{type_id}",
    summary="Remove a contract type",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=WRITE,
    dependencies=[
        audited("contract_type.deleted", object_type="contract_type", object_param="type_id")
    ],
)
async def delete_contract_type(
    type_id: uuid.UUID, session: TenantSession, subject: Configure, version: ExpectedVersion
) -> None:
    """A tenant's own type no contract uses (REQ-CON-002 AC2); a built-in or used one is refused."""
    await service.delete_type(session, subject, type_id, expected_version=version)


@router.get("/contracts", summary="Contracts")
async def list_contracts(  # noqa: PLR0913, PLR0917 - FastAPI dependencies and filters
    session: TenantSession,
    query: ContractsQuery,
    subject: View,
    view: Annotated[ContractView, Query(description="A built-in view (REQ-CON-003).")] = (
        ContractView.ALL
    ),
    covers_kind: Annotated[ContractItemKind | None, Query()] = None,
    covers_id: Annotated[uuid.UUID | None, Query(description="With covers_kind.")] = None,
) -> Page[ContractOut]:
    """Contracts of one view, filtered (the DSL) and paged; `covers_*`: those covering one item."""
    covers = (covers_kind.value, covers_id) if covers_kind and covers_id else None
    today = await service.tenant_today(session)
    page = await paginate(session, service.rows(subject, view, today, covers=covers), query)
    names = await contract_names.names_for(session, subject, page.rows)
    return Page[ContractOut](
        items=[
            ContractOut.of(row, names=names, cost=service.may_see_cost(subject))
            for row in page.rows
        ],
        next_cursor=page.next_cursor,
        has_more=page.has_more,
        estimated_total=page.estimated_total,
    )


@router.post(
    "/contracts",
    summary="Add a contract",
    status_code=status.HTTP_201_CREATED,
    response_model=ContractOut,
    dependencies=[audited("contract.created", object_type="contract")],
)
async def create_contract(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    body: ContractIn,
    session: TenantSession,
    subject: View,
    policy: Policy,
    idempotency: Idempotency,
    request: Request,
) -> Response:
    """A new draft contract (contracts.create). Send an Idempotency-Key."""

    async def run() -> Created:
        row = await service.create_contract(
            session,
            subject,
            body.model_dump(exclude_none=True),
            holders=policy,
            source=source_of(request),
        )
        out = await _out(session, subject, row)
        return Created(body=out, headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.get(
    "/contracts/{contract_id}",
    summary="Get a contract",
    responses={404: {"model": ProblemDetail, "description": "contract_not_found"}},
)
async def get_contract(
    contract_id: uuid.UUID,
    session: TenantSession,
    subject: View,
    response: Response,
    trashed: Annotated[bool, Query(description="One in the trash.")] = False,  # noqa: FBT002 - a query flag (FastAPI)
) -> ContractOut:
    """One contract, with every action's state."""
    row = await service.get_contract(session, subject, contract_id, trashed=trashed)
    set_etag(response, row.version)
    return await _out(session, subject, row)


@router.get(
    "/contracts/{contract_id}/service-targets",
    summary="A contract's service targets over the last 90 days",
    responses={
        404: {"model": ProblemDetail, "description": "contract_not_found"},
        409: {"model": ProblemDetail, "description": "vendor_scorecard_unavailable"},
    },
)
async def get_contract_service_targets(
    contract_id: uuid.UUID, session: TenantSession, subject: View
) -> ServiceTargetsOut:
    """Met, missed and open per measure, by contract target or SLA policy (B8; counts only)."""
    return targets_of(
        await scorecards.contract_service_targets(session, subject, contract_id, datetime.now(UTC))
    )


@router.patch(
    "/contracts/{contract_id}",
    summary="Change a contract",
    responses=WRITE,
    dependencies=[audited("contract.updated", object_type="contract", object_param="contract_id")],
)
async def patch_contract(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    contract_id: uuid.UUID,
    body: ContractPatch,
    session: TenantSession,
    subject: View,
    policy: Policy,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> ContractOut:
    """Change the fields sent (contracts.edit; If-Match)."""
    sent = body.model_dump(include=body.model_fields_set)
    values = {k: v for k, v in sent.items() if v is not None or k not in _REQUIRED}
    row = await service.update_contract(
        session,
        subject,
        contract_id,
        values,
        expected_version=version,
        holders=policy,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return await _out(session, subject, row)


@router.delete(
    "/contracts/{contract_id}",
    summary="Move a contract to the trash",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=WRITE,
    dependencies=[audited("contract.deleted", object_type="contract", object_param="contract_id")],
)
async def delete_contract(
    contract_id: uuid.UUID,
    session: TenantSession,
    subject: View,
    version: ExpectedVersion,
    request: Request,
) -> None:
    """Moves it to the trash (contracts.delete); refused while child contracts name it."""
    await service.delete_contract(
        session, subject, contract_id, expected_version=version, source=source_of(request)
    )


@router.post(
    "/contracts/{contract_id}/restore",
    summary="Restore a contract from the trash",
    responses=WRITE,
    dependencies=[audited("contract.restored", object_type="contract", object_param="contract_id")],
)
async def restore_contract(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    contract_id: uuid.UUID,
    session: TenantSession,
    subject: View,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> ContractOut:
    """Back from the trash (contracts.delete)."""
    row = await service.restore_contract(
        session, subject, contract_id, expected_version=version, source=source_of(request)
    )
    set_etag(response, row.version)
    return await _out(session, subject, row)


@router.get(
    "/contracts/{contract_id}/items",
    summary="What a contract covers",
    responses={404: {"model": ProblemDetail, "description": "contract_not_found"}},
)
async def list_contract_items(  # noqa: PLR0913, PLR0917 - FastAPI dependencies and the page
    contract_id: uuid.UUID,
    session: TenantSession,
    subject: View,
    kind: Annotated[ContractItemKind | None, Query()] = None,
    cursor: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=service.PAGE_MAX)] = service.PAGE_DEFAULT,
) -> CoveredItemsPage:
    """A page of covered items, newest first; never all at once (REQ-CON-004 AC2)."""
    rows, after = await service.items_page(
        session,
        subject,
        contract_id,
        kind=None if kind is None else kind.value,
        after=_after(cursor),
        limit=limit,
    )
    return CoveredItemsPage(
        items=[
            CoveredItemOut(
                kind=ContractItemKind(r.kind),
                id=r.item.id,
                label=r.item.label,
                name=r.item.name,
                gone=r.item.gone,
                hidden=r.item.hidden,
                added_at=r.added_at,
            )
            for r in rows
        ],
        next_cursor=_cursor(after),
    )


@router.post(
    "/contracts/{contract_id}/items",
    summary="Change what a contract covers",
    responses=WRITE,
    dependencies=[
        audited("contract.items_changed", object_type="contract", object_param="contract_id")
    ],
)
async def change_contract_items(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    contract_id: uuid.UUID,
    body: ContractItemsIn,
    session: TenantSession,
    subject: View,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> ContractOut:
    """Cover more or fewer assets or CIs (contracts.edit; If-Match); only ones you may see."""
    row = await service.change_items(
        session,
        subject,
        contract_id,
        kind=body.kind.value,
        add=body.add,
        remove=body.remove,
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return await _out(session, subject, row)


@router.post(
    "/contracts/{contract_id}/renew",
    summary="Renew a contract",
    status_code=status.HTTP_201_CREATED,
    responses={
        **WRITE,
        409: {"model": ProblemDetail, "description": "version_conflict or contract_cannot_renew"},
    },
    dependencies=[audited("contract.renewed", object_type="contract", object_param="contract_id")],
)
async def renew_contract(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    contract_id: uuid.UUID,
    body: RenewIn,
    session: TenantSession,
    subject: View,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> ContractOut:
    """The next period as a new contract (contracts.edit; If-Match: this one's version).

    This one becomes renewed; covered items carry over (REQ-CON-007 AC2).
    """
    row = await service.renew(
        session,
        subject,
        contract_id,
        ends_on=body.ends_on,
        starts_on=body.starts_on,
        cost=body.cost,
        cost_sent="cost" in body.model_fields_set,
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return await _out(session, subject, row)


@router.get(
    "/contracts/{contract_id}/renewals",
    summary="A contract's periods",
    responses={404: {"model": ProblemDetail, "description": "contract_not_found"}},
)
async def list_contract_renewals(
    contract_id: uuid.UUID, session: TenantSession, subject: View
) -> list[ContractOut]:
    """Every period of its chain, oldest first (REQ-CON-007 AC1); costs for the cost right."""
    rows = await service.renewals(session, subject, contract_id)
    names = await contract_names.names_for(session, subject, rows)
    cost = service.may_see_cost(subject)
    return [ContractOut.of(row, names=names, cost=cost) for row in rows]


# Last: `/{action}` would otherwise catch `/restore` and `/items` (routes match in order).
@router.post(
    "/contracts/{contract_id}/{action}",
    summary="Activate or cancel a contract",
    responses=WRITE,
    dependencies=[
        audited("contract.status_changed", object_type="contract", object_param="contract_id")
    ],
)
async def act_on_contract(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    contract_id: uuid.UUID,
    action: ContractAction,
    body: ContractActionIn,
    session: TenantSession,
    subject: View,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> ContractOut:
    """`activate` (contracts.edit) or `cancel` (contracts.cancel, a reason kept in the history)."""
    row = await service.act(
        session,
        subject,
        contract_id,
        action,
        reason=body.reason,
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return await _out(session, subject, row)
