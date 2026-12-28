"""The software catalogue's HTTP API under /api/v1/software (WP-065 L1; REQ-SAM-001..004).

No business logic. Reading needs `software.view`; titles and suites `software.manage`;
manufacturers, categories and types `software.configure` (the service checks each). Writes use
If-Match; creates take an Idempotency-Key. A title's cost is money (D-164): absent without
`assets.view_financials`, never null or 0, and refused on write.
"""

import uuid
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    SerializerFunctionWrapHandler,
    model_serializer,
)
from sqlalchemy import select

from app.core.authorization import require_permission
from app.core.database import TenantSession
from app.core.errors import ProblemDetail
from app.modules.assets.infra.models import (
    SoftwareCategory,
    SoftwareManufacturer,
    SoftwareTitle,
    SoftwareType,
)
from app.modules.assets.service import software as service
from app.modules.audit import audited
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
TitlesQuery = Annotated[
    ListQuery,
    Depends(list_query(service.TITLE_LIST_FIELDS, extra_parameters=frozenset({"view", "q"}))),
]


# --- titles --------------------------------------------------------------------------------------


class SoftwareTitleOut(BaseModel):
    """A software title (REQ-SAM-001)."""

    id: uuid.UUID
    name: str
    version_label: str | None = Field(description='The product version ("2024"), if any.')
    manufacturer_id: uuid.UUID | None
    category_id: uuid.UUID | None
    type_id: uuid.UUID
    is_suite: bool
    description: str | None
    cost: Decimal | None = Field(
        default=None,
        description="Absent without assets.view_financials (D-164); null: no cost set.",
    )
    version: int
    created_at: str
    updated_at: str

    _cost_withheld: bool = PrivateAttr(default=False)

    # Unannotated on purpose: with a return annotation Pydantic takes the response schema from
    # it (a bare object); without one it keeps the model's own schema (as ContractOut does).
    @model_serializer(mode="wrap")
    def _without_withheld_cost(self, handler: SerializerFunctionWrapHandler):  # type: ignore[no-untyped-def]  # noqa: ANN202 - see above
        """Leave `cost` out entirely when the reader may not see it: absent, never null or 0."""
        data: dict[str, Any] = handler(self)
        if self._cost_withheld:
            data.pop("cost", None)
        return data

    @classmethod
    def of(cls, row: SoftwareTitle, *, cost: bool) -> "SoftwareTitleOut":
        """From the row; `cost`: the reader holds assets.view_financials."""
        out = cls(
            id=row.id,
            name=row.name,
            version_label=row.version_label,
            manufacturer_id=row.manufacturer_id,
            category_id=row.category_id,
            type_id=row.type_id,
            is_suite=row.is_suite,
            description=row.description,
            cost=row.cost if cost else None,
            version=row.version,
            created_at=row.created_at.isoformat(),
            updated_at=row.updated_at.isoformat(),
        )
        out._cost_withheld = not cost
        return out


class SoftwareTitleIn(BaseModel):
    """A new title. Without a type it is "unidentified" until someone classifies it."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=300)
    version_label: str | None = Field(default=None, max_length=100)
    manufacturer_id: uuid.UUID | None = None
    category_id: uuid.UUID | None = None
    type_id: uuid.UUID | None = None
    is_suite: bool = False
    description: str | None = Field(default=None, max_length=10_000)
    cost: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)


class SoftwareTitlePatch(BaseModel):
    """The fields to change (only those sent)."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=300)
    version_label: str | None = Field(default=None, max_length=100)
    manufacturer_id: uuid.UUID | None = None
    category_id: uuid.UUID | None = None
    type_id: uuid.UUID | None = None
    is_suite: bool | None = None
    description: str | None = Field(default=None, max_length=10_000)
    cost: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)


class SuiteMembersIn(BaseModel):
    """A suite's member titles, replacing the ones it had (REQ-SAM-004)."""

    model_config = ConfigDict(extra="forbid")

    member_ids: list[uuid.UUID] = Field(max_length=50)


def _sent(body: BaseModel) -> dict[str, Any]:
    """The fields the client sent (`null` clears an optional one), as the service takes them."""
    return {k: getattr(body, k) for k in body.model_fields_set}


@router.get("/titles", summary="List software titles")
async def list_titles(
    session: TenantSession,
    subject: View,
    query: TitlesQuery,
    view: Annotated[service.TitleView, Query(description="A built-in view.")] = "all",
    q: Annotated[str | None, Query(max_length=100, description="Part of a name.")] = None,
) -> Page[SoftwareTitleOut]:
    """The titles of one view, narrowed by a name search: also the PO line editor's picker."""
    page = await paginate(session, service.title_rows(subject, view, q), query)
    cost = service.sees_money(subject)
    return Page[SoftwareTitleOut](
        items=[SoftwareTitleOut.of(row, cost=cost) for row in page.rows],
        next_cursor=page.next_cursor,
        has_more=page.has_more,
        estimated_total=page.estimated_total,
    )


@router.get("/titles/{title_id}", summary="Read a software title", responses={404: WRITE[404]})
async def get_title(
    title_id: uuid.UUID, session: TenantSession, subject: View, response: Response
) -> SoftwareTitleOut:
    """One title; its ETag is the version to send back with If-Match."""
    row = await service.title(session, subject, title_id)
    set_etag(response, row.version)
    return SoftwareTitleOut.of(row, cost=service.sees_money(subject))


@router.post(
    "/titles",
    summary="Add a software title",
    status_code=status.HTTP_201_CREATED,
    response_model=SoftwareTitleOut,
    dependencies=[audited("software.title_saved", object_type="software_title")],
)
async def create_title(
    body: SoftwareTitleIn,
    session: TenantSession,
    subject: Manage,
    idempotency: Idempotency,
    request: Request,
) -> Response:
    """A new title. Send an Idempotency-Key."""

    async def run() -> Created:
        row = await service.create_title(
            session,
            subject,
            body.model_dump(exclude_unset=True),
            source=source_of(request),
        )
        out = SoftwareTitleOut.of(row, cost=service.sees_money(subject))
        return Created(body=out, headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.patch(
    "/titles/{title_id}",
    summary="Change a software title",
    responses=WRITE,
    dependencies=[
        audited("software.title_saved", object_type="software_title", object_param="title_id")
    ],
)
async def patch_title(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    title_id: uuid.UUID,
    body: SoftwareTitlePatch,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> SoftwareTitleOut:
    """Change the fields sent (If-Match), its type or into a suite too."""
    row = await service.update_title(
        session,
        subject,
        title_id,
        _sent(body),
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return SoftwareTitleOut.of(row, cost=service.sees_money(subject))


@router.delete(
    "/titles/{title_id}",
    summary="Remove a software title",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=WRITE,
    dependencies=[
        audited("software.title_deleted", object_type="software_title", object_param="title_id")
    ],
)
async def delete_title(
    title_id: uuid.UUID,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    request: Request,
) -> Response:
    """Moved out of sight (If-Match); its history stays."""
    await service.delete_title(
        session, subject, title_id, expected_version=version, source=source_of(request)
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class SuiteMemberOut(BaseModel):
    """A suite's member title, named (BID-045)."""

    id: uuid.UUID
    name: str
    version_label: str | None


@router.get(
    "/titles/{title_id}/members",
    summary="A suite's member titles",
    responses={404: WRITE[404]},
)
async def get_members(
    title_id: uuid.UUID, session: TenantSession, subject: View
) -> list[SuiteMemberOut]:
    """The suite's live members by name; a title that isn't a suite has none (BID-045)."""
    rows = await service.suite_members(session, subject, title_id)
    return [SuiteMemberOut(id=r.id, name=r.name, version_label=r.version_label) for r in rows]


@router.put(
    "/titles/{title_id}/members",
    summary="Set a suite's member titles",
    responses=WRITE,
    dependencies=[
        audited("software.title_saved", object_type="software_title", object_param="title_id")
    ],
)
async def set_members(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    title_id: uuid.UUID,
    body: SuiteMembersIn,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> SoftwareTitleOut:
    """Replace a suite's members (If-Match); a suite never holds another suite."""
    row = await service.set_suite_members(
        session,
        subject,
        title_id,
        body.member_ids,
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return SoftwareTitleOut.of(row, cost=service.sees_money(subject))


# --- manufacturers, categories and types ---------------------------------------------------------


class SoftwareManufacturerOut(BaseModel):
    """A software manufacturer; `merged_into_id` names the survivor once merged."""

    id: uuid.UUID
    name: str
    display_name: str | None
    description: str | None
    merged_into_id: uuid.UUID | None
    version: int


class SoftwareManufacturerIn(BaseModel):
    """A new manufacturer."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    display_name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=10_000)


class SoftwareMergeIn(BaseModel):
    """The manufacturer to merge into this one (it moves every title, with history)."""

    model_config = ConfigDict(extra="forbid")

    merged_id: uuid.UUID
    merged_version: int = Field(ge=1, description="The merged manufacturer's version.")


class SoftwareMergeOut(BaseModel):
    """How many titles moved to the survivor."""

    moved: int


class SoftwareCategoryOut(BaseModel):
    """A software category."""

    id: uuid.UUID
    name: str
    description: str | None
    version: int


class SoftwareCategoryIn(BaseModel):
    """A new category."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=10_000)


class SoftwareTypeOut(BaseModel):
    """A software type: a built-in one has no name (its meaning's label shows)."""

    id: uuid.UUID
    name: str | None
    meaning: str = Field(description="The fixed meaning (managed, prohibited, freeware ...).")
    system: bool
    version: int


class SoftwareTypeIn(BaseModel):
    """An admin's own type, with one of the fixed meanings."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    meaning: str


def _manufacturer(row: SoftwareManufacturer) -> SoftwareManufacturerOut:
    return SoftwareManufacturerOut(
        id=row.id,
        name=row.name,
        display_name=row.display_name,
        description=row.description,
        merged_into_id=row.merged_into_id,
        version=row.version,
    )


@router.get("/manufacturers", summary="List software manufacturers")
async def list_manufacturers(
    session: TenantSession, subject: View
) -> list[SoftwareManufacturerOut]:
    """The live manufacturers, merged ones left out, by name."""
    del subject  # software.view, checked by the dependency
    rows = await session.scalars(
        select(SoftwareManufacturer)
        .where(
            SoftwareManufacturer.deleted_at.is_(None),
            SoftwareManufacturer.merged_into_id.is_(None),
        )
        .order_by(SoftwareManufacturer.name, SoftwareManufacturer.id)
    )
    return [_manufacturer(row) for row in rows]


@router.post(
    "/manufacturers",
    summary="Add a software manufacturer",
    status_code=status.HTTP_201_CREATED,
    response_model=SoftwareManufacturerOut,
    dependencies=[audited("software.manufacturer_saved", object_type="software_manufacturer")],
)
async def create_manufacturer(
    body: SoftwareManufacturerIn,
    session: TenantSession,
    subject: Configure,
    idempotency: Idempotency,
) -> Response:
    """A new manufacturer. Send an Idempotency-Key."""

    async def run() -> Created:
        row = await service.create_manufacturer(session, subject, body.model_dump())
        return Created(body=_manufacturer(row), headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.post(
    "/manufacturers/{manufacturer_id}/merge",
    summary="Merge another manufacturer into this one",
    responses=WRITE,
    dependencies=[
        audited(
            "software.manufacturers_merged",
            object_type="software_manufacturer",
            object_param="manufacturer_id",
        )
    ],
)
async def merge_manufacturer(
    manufacturer_id: uuid.UUID,
    body: SoftwareMergeIn,
    session: TenantSession,
    subject: Configure,
    request: Request,
) -> SoftwareMergeOut:
    """Move every title of `merged_id` here, with history (REQ-SAM-003 AC1)."""
    moved = await service.merge_manufacturers(
        session,
        subject,
        manufacturer_id,
        body.merged_id,
        expected_version=body.merged_version,
        source=source_of(request),
    )
    return SoftwareMergeOut(moved=moved)


@router.get("/categories", summary="List software categories")
async def list_categories(session: TenantSession, subject: View) -> list[SoftwareCategoryOut]:
    """The live categories, by name."""
    del subject  # software.view, checked by the dependency
    rows = await session.scalars(
        select(SoftwareCategory)
        .where(SoftwareCategory.deleted_at.is_(None))
        .order_by(SoftwareCategory.name, SoftwareCategory.id)
    )
    return [
        SoftwareCategoryOut(id=r.id, name=r.name, description=r.description, version=r.version)
        for r in rows
    ]


@router.post(
    "/categories",
    summary="Add a software category",
    status_code=status.HTTP_201_CREATED,
    response_model=SoftwareCategoryOut,
    dependencies=[audited("software.category_saved", object_type="software_category")],
)
async def create_category(
    body: SoftwareCategoryIn,
    session: TenantSession,
    subject: Configure,
    idempotency: Idempotency,
) -> Response:
    """A new category. Send an Idempotency-Key."""

    async def run() -> Created:
        row = await service.create_category(session, subject, body.model_dump())
        out = SoftwareCategoryOut(
            id=row.id, name=row.name, description=row.description, version=row.version
        )
        return Created(body=out, headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.delete(
    "/categories/{category_id}",
    summary="Remove a software category",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=WRITE,
    dependencies=[
        audited(
            "software.category_deleted",
            object_type="software_category",
            object_param="category_id",
        )
    ],
)
async def delete_category(
    category_id: uuid.UUID, session: TenantSession, subject: Configure, version: ExpectedVersion
) -> Response:
    """Refused while titles use it, with how many (REQ-SAM-003 AC2)."""
    await service.delete_category(session, subject, category_id, expected_version=version)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/types", summary="List software types")
async def list_types(session: TenantSession, subject: View) -> list[SoftwareTypeOut]:
    """The built-in types (one per meaning, seeded first if needed) and the admins' own."""
    del subject  # software.view, checked by the dependency
    await service.ensure_system_types(session)
    rows = await session.scalars(
        select(SoftwareType)
        .where(SoftwareType.deleted_at.is_(None))
        .order_by(SoftwareType.system.desc(), SoftwareType.meaning, SoftwareType.name)
    )
    return [
        SoftwareTypeOut(id=r.id, name=r.name, meaning=r.meaning, system=r.system, version=r.version)
        for r in rows
    ]


@router.post(
    "/types",
    summary="Add a software type",
    status_code=status.HTTP_201_CREATED,
    response_model=SoftwareTypeOut,
    dependencies=[audited("software.type_saved", object_type="software_type")],
)
async def create_type(
    body: SoftwareTypeIn,
    session: TenantSession,
    subject: Configure,
    idempotency: Idempotency,
) -> Response:
    """An admin's own type with a fixed meaning. Send an Idempotency-Key."""

    async def run() -> Created:
        row = await service.create_type(session, subject, body.model_dump())
        out = SoftwareTypeOut(
            id=row.id, name=row.name, meaning=row.meaning, system=row.system, version=row.version
        )
        return Created(body=out, headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.delete(
    "/types/{type_id}",
    summary="Remove a software type",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=WRITE,
    dependencies=[
        audited("software.type_deleted", object_type="software_type", object_param="type_id")
    ],
)
async def delete_type(
    type_id: uuid.UUID, session: TenantSession, subject: Configure, version: ExpectedVersion
) -> Response:
    """An admin's own type while no title uses it; a built-in one is never removed."""
    await service.delete_type(session, subject, type_id, expected_version=version)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
