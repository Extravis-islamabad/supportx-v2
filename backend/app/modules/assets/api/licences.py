"""Software licences and licence types under /api/v1/software (WP-065 L2; REQ-SAM-009..011).

No business logic. Reading needs `software.view`; licences `software.manage`; licence types
`software.configure`; revealing keys `software.reveal_keys` (the service checks each). Writes use
If-Match; creates take an Idempotency-Key. A licence's purchase cost is money (D-164): absent
without `assets.view_financials`, never null or 0, and refused on write. Keys are never returned
by anything but the audited reveal: lists and records show how many there are (REQ-SAM-011).
"""

import uuid
from datetime import date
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

from app.core.authorization import require_permission
from app.core.config import Settings
from app.core.database import TenantSession
from app.core.errors import ProblemDetail, ServiceUnavailable
from app.core.recent_auth import RecentAuth
from app.modules.assets.domain.licences import KEY_MAX, MAX_KEYS, MAX_OPTIONS, OPTION_MAX
from app.modules.assets.infra.models import SoftwareLicence, SoftwareLicenceType
from app.modules.assets.service import licence_expiry
from app.modules.assets.service import licences as service
from app.modules.audit import AuditNote, audited
from app.modules.identity_access import Subject
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.listing import ListQuery, Page, list_query, paginate
from app.shared.api.ratelimit import rate_limit
from app.shared.history import source_of

Responses = dict[int | str, dict[str, object]]
RESPONSES: Responses = {
    401: {"model": ProblemDetail, "description": "Not signed in."},
    403: {"model": ProblemDetail, "description": "Missing permission or licence feature."},
}
WRITE: Responses = {
    404: {"model": ProblemDetail, "description": "No such record."},
    409: {"model": ProblemDetail, "description": "version_conflict, a name taken, or in use."},
}

router = APIRouter(
    prefix="/software",
    tags=["software"],
    dependencies=[Depends(rate_limit("assets"))],
    responses=RESPONSES,
)
View = Annotated[Subject, Depends(require_permission(service.VIEW))]
Manage = Annotated[Subject, Depends(require_permission(service.MANAGE))]
Configure = Annotated[Subject, Depends(require_permission(service.CONFIGURE))]
Reveal = Annotated[Subject, Depends(require_permission(service.REVEAL))]


def _settings(request: Request) -> Settings:
    """The running app's settings: the field keys the licence keys are sealed with (ADR-050)."""
    settings: Settings = request.app.state.settings
    return settings


AppSettings = Annotated[Settings, Depends(_settings)]
LicencesQuery = Annotated[
    ListQuery,
    Depends(
        list_query(
            service.LICENCE_LIST_FIELDS,
            extra_parameters=frozenset(
                {"title_id", "purchase_order_id", "expiring_within", "trash"}
            ),
        )
    ),
]
TrackedBy = Literal["computer", "user", "user_or_device"]
Allowance = Literal["single", "volume", "unlimited", "oem", "per_user", "concurrent"]
Kind = Literal["standard", "upgrade"]
Renewal = Literal["monthly", "quarterly", "half_yearly", "annual", "custom"]


def _sent(body: BaseModel) -> dict[str, Any]:
    """The fields the client sent (`null` clears an optional one), as the service takes them."""
    return {k: getattr(body, k) for k in body.model_fields_set}


# --- licence types -------------------------------------------------------------------------------


class SoftwareLicenceTypeOut(BaseModel):
    """A licence type (REQ-SAM-009). A built-in one has a `code` (shown by its label), no name."""

    id: uuid.UUID
    code: str | None
    name: str | None
    manufacturer_id: uuid.UUID | None
    tracked_by: TrackedBy
    allowance: Allowance
    perpetual: bool
    free: bool
    options: list[str]
    system: bool
    version: int

    @classmethod
    def of(cls, row: SoftwareLicenceType) -> "SoftwareLicenceTypeOut":
        """From the row."""
        return cls(
            id=row.id,
            code=row.code,
            name=row.name,
            manufacturer_id=row.manufacturer_id,
            tracked_by=row.tracked_by,  # type: ignore[arg-type]  # a checked code (0254)
            allowance=row.allowance,  # type: ignore[arg-type]  # a checked code (0254)
            perpetual=row.perpetual,
            free=row.free,
            options=list(row.options),
            system=row.system,
            version=row.version,
        )


class SoftwareLicenceTypeIn(BaseModel):
    """An admin's own licence type."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    manufacturer_id: uuid.UUID | None = None
    tracked_by: TrackedBy
    allowance: Allowance
    perpetual: bool = True
    free: bool = False
    options: list[str] = Field(default_factory=list, max_length=MAX_OPTIONS)


class SoftwareLicenceTypePatch(BaseModel):
    """The fields to change; a built-in type changes only its options."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    manufacturer_id: uuid.UUID | None = None
    tracked_by: TrackedBy | None = None
    allowance: Allowance | None = None
    perpetual: bool | None = None
    free: bool | None = None
    options: list[Annotated[str, Field(max_length=OPTION_MAX)]] | None = Field(
        default=None, max_length=MAX_OPTIONS
    )


@router.get("/licence-types", summary="List software licence types")
async def list_licence_types(session: TenantSession, subject: View) -> list[SoftwareLicenceTypeOut]:
    """The 11 built-in types (seeded on first use) and the admins' own."""
    return [SoftwareLicenceTypeOut.of(t) for t in await service.licence_types(session, subject)]


@router.post(
    "/licence-types",
    summary="Add a software licence type",
    status_code=status.HTTP_201_CREATED,
    response_model=SoftwareLicenceTypeOut,
    dependencies=[audited("software.licence_type_saved", object_type="software_licence_type")],
)
async def create_licence_type(
    body: SoftwareLicenceTypeIn,
    session: TenantSession,
    subject: Configure,
    idempotency: Idempotency,
) -> Response:
    """A new type. Send an Idempotency-Key."""

    async def run() -> Created:
        row = await service.create_licence_type(session, subject, body.model_dump())
        out = SoftwareLicenceTypeOut.of(row)
        return Created(body=out, headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.patch(
    "/licence-types/{type_id}",
    summary="Change a software licence type",
    responses=WRITE,
    dependencies=[
        audited(
            "software.licence_type_saved",
            object_type="software_licence_type",
            object_param="type_id",
        )
    ],
)
async def patch_licence_type(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    type_id: uuid.UUID,
    body: SoftwareLicenceTypePatch,
    session: TenantSession,
    subject: Configure,
    version: ExpectedVersion,
    response: Response,
) -> SoftwareLicenceTypeOut:
    """Change the fields sent (If-Match)."""
    row = await service.update_licence_type(
        session, subject, type_id, _sent(body), expected_version=version
    )
    set_etag(response, row.version)
    return SoftwareLicenceTypeOut.of(row)


@router.delete(
    "/licence-types/{type_id}",
    summary="Remove a software licence type",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=WRITE,
    dependencies=[
        audited(
            "software.licence_type_deleted",
            object_type="software_licence_type",
            object_param="type_id",
        )
    ],
)
async def delete_licence_type(
    type_id: uuid.UUID, session: TenantSession, subject: Configure, version: ExpectedVersion
) -> Response:
    """Refused for a built-in type or one a licence uses (REQ-SAM-009 AC3)."""
    await service.delete_licence_type(session, subject, type_id, expected_version=version)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- licences ------------------------------------------------------------------------------------


class SoftwareLicenceOut(BaseModel):
    """A licence (REQ-SAM-010). `key_count` only: keys come from the audited reveal (SAM-011)."""

    id: uuid.UUID
    display_id: str
    title_id: uuid.UUID
    licence_type_id: uuid.UUID
    kind: Kind
    upgrades_id: uuid.UUID | None
    name: str | None
    option: str | None
    quantity: int | None = Field(description="Installations or users bought; null: unlimited.")
    key_count: int = Field(description="How many keys the licence holds; never the keys.")
    org_wide: bool
    site_id: uuid.UUID | None
    renewal: Renewal | None
    renewal_months: int | None
    acquired_on: date | None
    expires_on: date | None
    purchase_cost: Decimal | None = Field(
        default=None,
        description="Absent without assets.view_financials (D-164); null: no cost set.",
    )
    currency: str | None
    vendor_id: uuid.UUID | None
    department_id: uuid.UUID | None
    owner_id: uuid.UUID | None
    cost_centre_id: uuid.UUID | None
    purchase_order_line_id: uuid.UUID | None
    purchase_order_id: uuid.UUID | None
    contract_id: uuid.UUID | None
    description: str | None
    version: int
    created_at: str
    updated_at: str

    _cost_withheld: bool = PrivateAttr(default=False)

    # Unannotated on purpose, as SoftwareTitleOut: Pydantic then keeps the model's own schema.
    @model_serializer(mode="wrap")
    def _without_withheld_cost(self, handler: SerializerFunctionWrapHandler):  # type: ignore[no-untyped-def]  # noqa: ANN202 - see above
        """Leave `purchase_cost` out when the reader may not see it: absent, never null or 0."""
        data: dict[str, Any] = handler(self)
        if self._cost_withheld:
            data.pop("purchase_cost", None)
        return data

    @classmethod
    def of(cls, row: SoftwareLicence, *, cost: bool) -> "SoftwareLicenceOut":
        """From the row; `cost`: the reader holds assets.view_financials."""
        out = cls(
            id=row.id,
            display_id=row.display_id,
            title_id=row.title_id,
            licence_type_id=row.licence_type_id,
            kind=row.kind,  # type: ignore[arg-type]  # a checked code (0254)
            upgrades_id=row.upgrades_id,
            name=row.name,
            option=row.option,
            quantity=row.quantity,
            key_count=row.key_count,
            org_wide=row.org_wide,
            site_id=row.site_id,
            renewal=row.renewal,  # type: ignore[arg-type]  # a checked code (0254)
            renewal_months=row.renewal_months,
            acquired_on=row.acquired_on,
            expires_on=row.expires_on,
            purchase_cost=row.purchase_cost if cost else None,
            currency=row.currency,
            vendor_id=row.vendor_id,
            department_id=row.department_id,
            owner_id=row.owner_id,
            cost_centre_id=row.cost_centre_id,
            purchase_order_line_id=row.purchase_order_line_id,
            purchase_order_id=row.purchase_order_id,
            contract_id=row.contract_id,
            description=row.description,
            version=row.version,
            created_at=row.created_at.isoformat(),
            updated_at=row.updated_at.isoformat(),
        )
        out._cost_withheld = not cost
        return out


class SoftwareLicenceListItem(SoftwareLicenceOut):
    """A licence as the list shows it, with its title's, vendor's and order's names.

    The design target's table. `vendor_restricted` / `purchase_order_restricted`: the reader may
    not see vendors / orders, so the name or number is left out (never shown, only "restricted").
    """

    title_name: str | None
    title_version: str | None
    manufacturer_name: str | None
    vendor_name: str | None
    vendor_restricted: bool
    purchase_order_display_id: str | None
    purchase_order_restricted: bool
    # BID-046: who owns it, and its contract (restricted: the reader may not see contracts).
    owner_name: str | None = None
    contract_name: str | None = None
    contract_restricted: bool = False

    @classmethod
    def named(
        cls, row: SoftwareLicence, names: service.LicenceNames | None, *, cost: bool
    ) -> "SoftwareLicenceListItem":
        """The licence with its names (`names` None when the page had none for it)."""
        found = names or service.LicenceNames()
        base = SoftwareLicenceOut.of(row, cost=cost)
        out = cls(
            **base.model_dump(exclude={"purchase_cost"}),
            purchase_cost=base.purchase_cost,
            title_name=found.title,
            title_version=found.version_label,
            manufacturer_name=found.manufacturer,
            vendor_name=found.vendor,
            vendor_restricted=found.vendor_restricted,
            purchase_order_display_id=found.purchase_order_display_id,
            purchase_order_restricted=found.po_restricted,
            owner_name=found.owner,
            contract_name=found.contract,
            contract_restricted=found.contract_restricted,
        )
        out._cost_withheld = not cost
        return out


class _LicenceFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Kind | None = None
    upgrades_id: uuid.UUID | None = None
    name: str | None = Field(default=None, max_length=200)
    option: str | None = Field(default=None, max_length=100)
    quantity: int | None = Field(default=None, ge=1, le=10_000_000)
    keys: list[Annotated[str, Field(max_length=KEY_MAX)]] | None = Field(
        default=None,
        max_length=MAX_KEYS,
        description="Write-only: replaces every key. Never returned (REQ-SAM-011).",
    )
    org_wide: bool | None = None
    site_id: uuid.UUID | None = None
    renewal: Renewal | None = None
    renewal_months: int | None = Field(default=None, ge=1, le=120)
    acquired_on: date | None = None
    expires_on: date | None = None
    purchase_cost: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    vendor_id: uuid.UUID | None = None
    department_id: uuid.UUID | None = None
    owner_id: uuid.UUID | None = None
    purchase_order_line_id: uuid.UUID | None = None
    contract_id: uuid.UUID | None = None
    cost_centre_id: uuid.UUID | None = None
    description: str | None = Field(default=None, max_length=4000)


class SoftwareLicenceIn(_LicenceFields):
    """A new licence: its title and type, and what was bought."""

    title_id: uuid.UUID
    licence_type_id: uuid.UUID


class SoftwareLicencePatch(_LicenceFields):
    """The fields to change (only those sent). `keys` replaces every key."""

    title_id: uuid.UUID | None = None
    licence_type_id: uuid.UUID | None = None


class SoftwareLicenceKeysOut(BaseModel):
    """A licence's keys in clear: the audited reveal (REQ-SAM-011 AC2)."""

    keys: list[str]


@router.get("/licences", summary="List software licences")
async def list_licences(  # noqa: PLR0913, PLR0917 - FastAPI dependencies and filters
    session: TenantSession,
    subject: View,
    query: LicencesQuery,
    title_id: uuid.UUID | None = None,
    purchase_order_id: uuid.UUID | None = None,
    expiring_within: Annotated[
        int | None, Query(ge=0, le=service.EXPIRING_MAX_DAYS, description="Ending within n days.")
    ] = None,
    trash: Annotated[  # noqa: FBT002 - a FastAPI query parameter, never called positionally
        bool, Query(description="The trashed licences instead (software.manage); BID-046.")
    ] = False,
) -> Page[SoftwareLicenceListItem]:
    """The live licences, named for the list: of one title, from one order, or ending soon."""
    rows = service.licence_rows(
        subject,
        title_id=title_id,
        purchase_order_id=purchase_order_id,
        expiring_within=expiring_within,
        trash=trash,
    )
    page = await paginate(session, rows, query)
    cost = service.sees_money(subject)
    names = await service.licence_names(session, subject, page.rows)
    return Page[SoftwareLicenceListItem](
        items=[
            SoftwareLicenceListItem.named(row, names.get(row.id), cost=cost) for row in page.rows
        ],
        next_cursor=page.next_cursor,
        has_more=page.has_more,
        estimated_total=page.estimated_total,
    )


@router.get(
    "/licences/{licence_id}", summary="Read a software licence", responses={404: WRITE[404]}
)
async def get_licence(
    licence_id: uuid.UUID, session: TenantSession, subject: View, response: Response
) -> SoftwareLicenceOut:
    """One licence; its ETag is the version to send back with If-Match."""
    row = await service.licence(session, subject, licence_id)
    set_etag(response, row.version)
    return SoftwareLicenceOut.of(row, cost=service.sees_money(subject))


@router.post(
    "/licences",
    summary="Add a software licence",
    status_code=status.HTTP_201_CREATED,
    response_model=SoftwareLicenceOut,
    dependencies=[audited("software.licence_saved", object_type="software_licence")],
)
async def create_licence(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    body: SoftwareLicenceIn,
    session: TenantSession,
    subject: Manage,
    idempotency: Idempotency,
    request: Request,
    settings: AppSettings,
) -> Response:
    """A new licence. Send an Idempotency-Key."""

    async def run() -> Created:
        row = await service.create_licence(
            session,
            subject,
            body.model_dump(exclude_unset=True),
            source=source_of(request),
            settings=settings,
        )
        out = SoftwareLicenceOut.of(row, cost=service.sees_money(subject))
        return Created(body=out, headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.patch(
    "/licences/{licence_id}",
    summary="Change a software licence",
    responses=WRITE,
    dependencies=[
        audited("software.licence_saved", object_type="software_licence", object_param="licence_id")
    ],
)
async def patch_licence(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    licence_id: uuid.UUID,
    body: SoftwareLicencePatch,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
    request: Request,
    settings: AppSettings,
) -> SoftwareLicenceOut:
    """Change the fields sent (If-Match)."""
    row = await service.update_licence(
        session, subject, licence_id, _sent(body), expected_version=version,
        source=source_of(request), settings=settings,
    )  # fmt: skip
    set_etag(response, row.version)
    return SoftwareLicenceOut.of(row, cost=service.sees_money(subject))


@router.delete(
    "/licences/{licence_id}",
    summary="Remove a software licence",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=WRITE,
    dependencies=[
        audited(
            "software.licence_deleted", object_type="software_licence", object_param="licence_id"
        )
    ],
)
async def delete_licence(
    licence_id: uuid.UUID,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    request: Request,
) -> Response:
    """Moved out of sight (If-Match); refused while an upgrade names it."""
    await service.delete_licence(
        session, subject, licence_id, expected_version=version, source=source_of(request)
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/licences/{licence_id}/restore",
    summary="Restore a software licence from the trash",
    responses=WRITE,
    dependencies=[
        audited(
            "software.licence_restored", object_type="software_licence", object_param="licence_id"
        )
    ],
)
async def restore_licence(
    licence_id: uuid.UUID,
    session: TenantSession,
    subject: Manage,
    request: Request,
    response: Response,
) -> SoftwareLicenceOut:
    """Back as it was (BID-046); refused while its title, type or upgraded licence is gone."""
    row = await service.restore_licence(session, subject, licence_id, source=source_of(request))
    set_etag(response, row.version)
    return SoftwareLicenceOut.of(row, cost=service.sees_money(subject))


class SoftwareLicenceRenewIn(BaseModel):
    """A renewal (WP-065 L6; REQ-SAM-019 AC2): the new expiry date, or one renewal period on."""

    model_config = ConfigDict(extra="forbid")

    expires_on: date | None = Field(
        default=None,
        description="The new expiry date, later than the current one. Omitted: the current date"
        " moved on by the licence's renewal period (monthly, quarterly, half-yearly, annual or"
        " its custom months).",
    )


class SoftwareLicenceReminderOut(BaseModel):
    """An expiry reminder recorded for the licence's current expiry date."""

    days: int = Field(description="The lead time: 60, 30 or 7 days before expiry.")
    sent: bool = Field(description="False: passed over (already past when the date was set).")


@router.post(
    "/licences/{licence_id}/renew",
    summary="Renew a software licence",
    responses=WRITE,
    dependencies=[
        audited(
            "software.licence_renewed", object_type="software_licence", object_param="licence_id"
        )
    ],
)
async def renew_licence(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    licence_id: uuid.UUID,
    body: SoftwareLicenceRenewIn,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> SoftwareLicenceOut:
    """Move the expiry date on (If-Match); the history keeps the previous one."""
    row = await licence_expiry.renew(
        session, subject, licence_id, body.expires_on, expected_version=version,
        source=source_of(request),
    )  # fmt: skip
    set_etag(response, row.version)
    return SoftwareLicenceOut.of(row, cost=service.sees_money(subject))


@router.get(
    "/licences/{licence_id}/reminders",
    summary="A software licence's expiry reminders for its current expiry date",
    responses={404: WRITE[404]},
)
async def licence_reminders(
    licence_id: uuid.UUID, session: TenantSession, subject: View
) -> list[SoftwareLicenceReminderOut]:
    """Longest lead time first; empty without an expiry date or before the first is reached."""
    row = await service.licence(session, subject, licence_id)
    found = await licence_expiry.reminders_of(session, row)
    return [
        SoftwareLicenceReminderOut(days=days, sent=sent)
        for days, sent in sorted(found.items(), reverse=True)
    ]


@router.post(
    "/licences/{licence_id}/keys/reveal",
    summary="Reveal a software licence's keys",
    responses={404: WRITE[404], 503: {"model": ProblemDetail, "description": "Keys unreadable."}},
    # REQ-SEC-027 (lane B's #993 review): a secret, so a recent confirmation, as API keys.
    dependencies=[RecentAuth],
)
async def reveal_licence_keys(  # noqa: PLR0913, PLR0917 - the route's dependencies
    licence_id: uuid.UUID,
    session: TenantSession,
    subject: Reveal,
    response: Response,
    settings: AppSettings,
    note: Annotated[
        AuditNote,
        audited(
            "software.licence_keys_revealed",
            object_type="software_licence",
            object_param="licence_id",
        ),
    ],
) -> SoftwareLicenceKeysOut:
    """The keys in clear, for `software.reveal_keys`; every reveal is audited (REQ-SAM-011).

    D-239: the entry names who, when, the licence and WHICH keys were shown, by position
    (1-based, of how many): never a key or anything derived from one.
    """
    keys = await service.reveal_keys(session, subject, licence_id, settings=settings)
    if keys is None:
        raise ServiceUnavailable(code="software_licence_keys_unreadable")
    note.details = {"key_positions": list(range(1, len(keys) + 1)), "key_count": len(keys)}
    response.headers["Cache-Control"] = "no-store"  # a secret: never kept by a browser or proxy
    return SoftwareLicenceKeysOut(keys=keys)
