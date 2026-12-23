"""Installations and licence allocation over HTTP (WP-065 L4; REQ-SAM-005, REQ-SAM-013).

`software.view` reads; `software.manage` adds, uninstalls, allocates and releases. Creates take
an Idempotency-Key; uninstall and release take If-Match. The cap is the service's (a full
licence answers 409 `software_licence_full` with `{allowed}`).
"""

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_permission
from app.core.database import TenantSession
from app.core.errors import ProblemDetail
from app.modules.assets.infra.models import SoftwareAllocation, SoftwareInstallation
from app.modules.assets.service import installations as service
from app.modules.assets.service.software import MANAGE, VIEW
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
    409: {
        "model": ProblemDetail,
        "description": "version_conflict, already installed or allocated, or the licence is full.",
    },
}

router = APIRouter(
    prefix="/software",
    tags=["software"],
    dependencies=[Depends(rate_limit("assets"))],
    responses=RESPONSES,
)
View = Annotated[Subject, Depends(require_permission(VIEW))]
Manage = Annotated[Subject, Depends(require_permission(MANAGE))]
InstallationsQuery = Annotated[
    ListQuery,
    Depends(
        list_query(
            service.INSTALLATION_LIST_FIELDS, extra_parameters=frozenset({"title_id", "asset_id"})
        )
    ),
]


class SoftwareInstallationOut(BaseModel):
    """A title on an asset; `licence_id` set when one of its seats covers it."""

    id: uuid.UUID
    asset_id: uuid.UUID
    title_id: uuid.UUID
    title_version: str | None
    user_id: uuid.UUID | None
    source: Literal["manual", "import"]
    installed_on: date | None
    asset_tag: str | None = None
    asset_name: str | None = None
    title_name: str | None = None
    licence_id: uuid.UUID | None = None
    licence_display_id: str | None = None
    allocation_id: uuid.UUID | None = None
    version: int
    created_at: datetime

    @classmethod
    def of(
        cls,
        row: SoftwareInstallation,
        allocated: tuple[SoftwareAllocation, str] | None = None,
        asset: tuple[str | None, str] | None = None,
        title: str | None = None,
    ) -> "SoftwareInstallationOut":
        """The installation, with its live allocation's licence when it has one."""
        held, display = allocated if allocated is not None else (None, None)
        return cls(
            id=row.id, asset_id=row.asset_id, title_id=row.title_id,
            title_version=row.title_version, user_id=row.user_id,
            source=row.source,  # type: ignore[arg-type]  # the column's check keeps it to the two
            installed_on=row.installed_on, version=row.version, created_at=row.created_at,
            licence_id=None if held is None else held.licence_id, licence_display_id=display,
            allocation_id=None if held is None else held.id,
            asset_tag=None if asset is None else asset[0],
            asset_name=None if asset is None else asset[1],
            title_name=title,
        )  # fmt: skip


class SoftwareInstallationIn(BaseModel):
    """A title added by hand to an asset (REQ-SAM-005 AC2)."""

    model_config = ConfigDict(extra="forbid")

    asset_id: uuid.UUID
    title_id: uuid.UUID
    title_version: str | None = Field(default=None, max_length=service.VERSION_MAX)
    user_id: uuid.UUID | None = None
    installed_on: date | None = None


class SoftwareAllocationOut(BaseModel):
    """One seat of a licence, given to an installation or a person."""

    id: uuid.UUID
    licence_id: uuid.UUID
    installation_id: uuid.UUID | None
    user_id: uuid.UUID | None
    version: int
    created_at: datetime

    @classmethod
    def of(cls, row: SoftwareAllocation) -> "SoftwareAllocationOut":
        """The allocation as the API shows it."""
        return cls(
            id=row.id, licence_id=row.licence_id, installation_id=row.installation_id,
            user_id=row.user_id, version=row.version, created_at=row.created_at,
        )  # fmt: skip


class SoftwareAllocationIn(BaseModel):
    """Exactly one of the two: an installation (computer-tracked) or a person (user-tracked)."""

    model_config = ConfigDict(extra="forbid")

    installation_id: uuid.UUID | None = None
    user_id: uuid.UUID | None = None


class LicenceAllocationsOut(BaseModel):
    """A licence's live allocations and how many it allows (null: unlimited)."""

    items: list[SoftwareAllocationOut]
    allowed: int | None


class AutoAllocatedOut(BaseModel):
    """What auto-allocate did."""

    allocated: int
    unlicensed: int


@router.get("/installations", summary="List software installations")
async def list_installations(
    session: TenantSession,
    subject: View,
    query: InstallationsQuery,
    title_id: uuid.UUID | None = None,
    asset_id: uuid.UUID | None = None,
) -> Page[SoftwareInstallationOut]:
    """The live installations of a title or on an asset, each with its licence if allocated."""
    rows = service.installation_rows(subject, title_id=title_id, asset_id=asset_id)
    page = await paginate(session, rows, query)
    held = await service.allocations_of(session, [r.id for r in page.rows])
    named = await service.asset_names(session, [r.asset_id for r in page.rows])
    titled = await service.title_names(session, [r.title_id for r in page.rows])
    return Page[SoftwareInstallationOut](
        items=[
            SoftwareInstallationOut.of(
                r, held.get(r.id), named.get(r.asset_id), titled.get(r.title_id)
            )
            for r in page.rows
        ],
        next_cursor=page.next_cursor,
        has_more=page.has_more,
        estimated_total=page.estimated_total,
    )


@router.post(
    "/installations",
    summary="Add a software installation by hand",
    status_code=status.HTTP_201_CREATED,
    response_model=SoftwareInstallationOut,
    responses=WRITE,
    dependencies=[audited("software.installation_added", object_type="software_installation")],
)
async def create_installation(
    body: SoftwareInstallationIn,
    session: TenantSession,
    subject: Manage,
    idempotency: Idempotency,
    request: Request,
) -> Response:
    """Never refused for want of a seat: it stays unlicensed until a licence covers it."""

    async def run() -> Created:
        row = await service.add_installation(
            session, subject, **body.model_dump(), source=source_of(request)
        )
        return Created(body=SoftwareInstallationOut.of(row), headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.post(
    "/installations/{installation_id}/uninstall",
    summary="Uninstall: ends the installation and frees its seats",
    responses=WRITE,
    dependencies=[
        audited(
            "software.installation_uninstalled",
            object_type="software_installation",
            object_param="installation_id",
        )
    ],
)
async def uninstall_installation(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    installation_id: uuid.UUID,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> SoftwareInstallationOut:
    """If-Match; its allocations are released in the same transaction (REQ-SAM-013 AC3)."""
    row = await service.uninstall(
        session, subject, installation_id, expected_version=version, source=source_of(request)
    )
    set_etag(response, row.version)
    return SoftwareInstallationOut.of(row)


@router.get("/licences/{licence_id}/allocations", summary="A licence's allocations")
async def list_allocations(
    licence_id: uuid.UUID, session: TenantSession, subject: View
) -> LicenceAllocationsOut:
    """Live allocations, oldest first, and the uses the licence allows ("allocated n of m")."""
    rows, allowed = await service.licence_allocations(session, subject, licence_id)
    return LicenceAllocationsOut(items=[SoftwareAllocationOut.of(r) for r in rows], allowed=allowed)


@router.post(
    "/licences/{licence_id}/allocations",
    summary="Allocate a seat of a licence",
    status_code=status.HTTP_201_CREATED,
    response_model=SoftwareAllocationOut,
    responses=WRITE,
    dependencies=[
        audited(
            "software.licence_allocated", object_type="software_licence", object_param="licence_id"
        )
    ],
)
async def create_allocation(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    licence_id: uuid.UUID,
    body: SoftwareAllocationIn,
    session: TenantSession,
    subject: Manage,
    idempotency: Idempotency,
    request: Request,
) -> Response:
    """Refused beyond the licence's allowed uses (409 software_licence_full, REQ-SAM-013 AC2)."""

    async def run() -> Created:
        row = await service.allocate(
            session, subject, licence_id, **body.model_dump(), source=source_of(request)
        )
        return Created(body=SoftwareAllocationOut.of(row), headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.post(
    "/allocations/{allocation_id}/release",
    summary="Release a seat",
    responses=WRITE,
    dependencies=[
        audited(
            "software.allocation_released",
            object_type="software_allocation",
            object_param="allocation_id",
        )
    ],
)
async def release_allocation(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    allocation_id: uuid.UUID,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> SoftwareAllocationOut:
    """If-Match."""
    row = await service.release(
        session, subject, allocation_id, expected_version=version, source=source_of(request)
    )
    set_etag(response, row.version)
    return SoftwareAllocationOut.of(row)


@router.post(
    "/titles/{title_id}/auto-allocate",
    summary="Auto-allocate free seats to a title's unlicensed installations",
    response_model=AutoAllocatedOut,
    responses=WRITE,
    dependencies=[
        audited("software.auto_allocated", object_type="software_title", object_param="title_id")
    ],
)
async def auto_allocate(
    title_id: uuid.UUID,
    session: TenantSession,
    subject: Manage,
    idempotency: Idempotency,
    request: Request,
) -> Response:
    """The most specific licence first: the site's, the department's, then the organisation's."""

    async def run() -> Created:
        done = await service.auto_allocate(session, subject, title_id, source=source_of(request))
        return Created(body=AutoAllocatedOut(allocated=done.allocated, unlicensed=done.unlicensed))

    return await idempotency.run(None, run, status_code=status.HTTP_200_OK)
