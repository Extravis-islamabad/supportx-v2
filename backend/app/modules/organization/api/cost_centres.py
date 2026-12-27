"""Cost centres over HTTP under /api/v1/organization/cost-centres (WP-065 B7; D-231).

Reading the active ones needs only being signed in (every form with a cost centre picks from
them); the retired ones and every change need `cost_centres.manage`. Writes use
If-Match; creates take an Idempotency-Key.
"""

import uuid
from typing import Annotated, Protocol

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authorization import require_permission, require_signed_in
from app.core.database import TenantSession
from app.core.errors import PermissionDenied, ProblemDetail
from app.modules.audit import audited
from app.modules.organization.infra.models import CostCentre
from app.modules.organization.service import cost_centres as service
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.ratelimit import rate_limit
from app.shared.history import source_of

router = APIRouter(
    prefix="/organization/cost-centres",
    tags=["organization"],
    dependencies=[Depends(rate_limit("organization"))],
    responses={
        401: {"model": ProblemDetail, "description": "Not signed in."},
        403: {"model": ProblemDetail, "description": "Missing permission."},
    },
)


class Subject(Protocol):
    """The signed-in person as these routes use them.

    identity_access's Subject: organization never imports identity_access, which imports it.
    """

    @property
    def user_id(self) -> uuid.UUID:
        """The person."""
        ...

    def holds(self, permission: str) -> bool:
        """Whether they hold the permission."""
        ...


SignedIn = Annotated[Subject, Depends(require_signed_in())]
Manage = Annotated[Subject, Depends(require_permission(service.MANAGE))]
WRITE: dict[int | str, dict[str, object]] = {
    404: {"model": ProblemDetail, "description": "cost_centre_not_found"},
    409: {"model": ProblemDetail, "description": "version_conflict or cost_centre_in_use"},
}


class CostCentreOut(BaseModel):
    """A cost centre: its code, names per language and financial owner (D-231)."""

    id: uuid.UUID
    code: str
    names: dict[str, str] = Field(description="en (always), ar, ur.")
    owner_id: uuid.UUID | None = Field(description="The financial owner, a person.")
    is_active: bool
    version: int

    @classmethod
    def of(cls, row: CostCentre) -> "CostCentreOut":
        """From the row."""
        return cls(
            id=row.id,
            code=row.code,
            names=dict(row.names or {}),
            owner_id=row.owner_id,
            is_active=row.is_active,
            version=row.version,
        )


class CostCentreIn(BaseModel):
    """A new cost centre."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=service.CODE_MAX)
    names: dict[str, str] = Field(description="en (required), ar, ur.")
    owner_id: uuid.UUID | None = None


class CostCentrePatch(BaseModel):
    """What to change (only what is sent; owner_id null removes the owner)."""

    model_config = ConfigDict(extra="forbid")

    code: str | None = Field(default=None, min_length=1, max_length=service.CODE_MAX)
    names: dict[str, str] | None = None
    owner_id: uuid.UUID | None = None
    is_active: bool | None = Field(default=None, description="false retires it: off new records.")


@router.get("", summary="Cost centres")
async def list_cost_centres(
    session: TenantSession,
    subject: SignedIn,
    retired: Annotated[bool, Query(description="Retired ones too (manage only).")] = False,  # noqa: FBT002 - a query flag (FastAPI)
) -> list[CostCentreOut]:
    """The active cost centres by code; with `retired`, every live one (the admin screen)."""
    if retired and not subject.holds(service.MANAGE):
        raise PermissionDenied(params={"permission": service.MANAGE})
    rows = await service.list_cost_centres(session, include_retired=retired)
    return [CostCentreOut.of(row) for row in rows]


@router.post(
    "",
    summary="Add a cost centre",
    status_code=status.HTTP_201_CREATED,
    response_model=CostCentreOut,
    dependencies=[audited("cost_centre.created", object_type="cost_centre")],
)
async def create_cost_centre(
    body: CostCentreIn,
    session: TenantSession,
    subject: Manage,
    idempotency: Idempotency,
    request: Request,
) -> Response:
    """A new cost centre (cost_centres.manage). Send an Idempotency-Key."""

    async def run() -> Created:
        row = await service.create_cost_centre(
            session,
            holds_manage=True,
            by=subject.user_id,
            values=body.model_dump(exclude_none=True),
            source=source_of(request),
        )
        return Created(body=CostCentreOut.of(row), headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.patch(
    "/{cost_centre_id}",
    summary="Change a cost centre",
    responses=WRITE,
    dependencies=[
        audited("cost_centre.updated", object_type="cost_centre", object_param="cost_centre_id")
    ],
)
async def update_cost_centre(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    cost_centre_id: uuid.UUID,
    body: CostCentrePatch,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> CostCentreOut:
    """Recode, rename, set the owner, retire or bring back (If-Match)."""
    sent = body.model_dump(include=body.model_fields_set)
    values = {k: v for k, v in sent.items() if v is not None or k == "owner_id"}
    row = await service.update_cost_centre(
        session,
        cost_centre_id,
        holds_manage=True,
        by=subject.user_id,
        values=values,
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return CostCentreOut.of(row)


@router.delete(
    "/{cost_centre_id}",
    summary="Remove a cost centre",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=WRITE,
    dependencies=[
        audited("cost_centre.deleted", object_type="cost_centre", object_param="cost_centre_id")
    ],
)
async def delete_cost_centre(
    cost_centre_id: uuid.UUID,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    request: Request,
) -> None:
    """One no record names (else retire it: 409 cost_centre_in_use with the count)."""
    await service.delete_cost_centre(
        session,
        cost_centre_id,
        holds_manage=True,
        by=subject.user_id,
        expected_version=version,
        in_use=await _in_use(session, cost_centre_id),
        source=source_of(request),
    )


async def _in_use(session: AsyncSession, cost_centre_id: uuid.UUID) -> int:
    await service.get_cost_centre(session, cost_centre_id)  # 404 first
    return await service.usage_of(session, cost_centre_id)
