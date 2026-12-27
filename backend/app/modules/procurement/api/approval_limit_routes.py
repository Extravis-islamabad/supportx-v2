"""Purchase order approval limits (WP-065 B2): the bands admins set, per currency.

`purchase_orders.configure` (admins, and any role they give it to). A band is [min_total,
max_total) of an order's total INCLUDING tax, in one currency, with its stages: approvers named
as people, groups or roles, and a rule (any, all, majority). Bands of one currency never overlap.
Changing or removing a band never touches an order already waiting: its stages were fixed when
it was submitted.
"""

import uuid
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_permission
from app.core.database import TenantSession
from app.core.errors import ProblemDetail
from app.modules.audit import audited
from app.modules.identity_access import Subject, user_names
from app.modules.procurement.infra.models import PoApprovalLimit
from app.modules.procurement.service import po_approvals as service
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.ratelimit import rate_limit
from app.shared.history import source_of

router = APIRouter(
    prefix="/procurement",
    tags=["procurement"],
    dependencies=[Depends(rate_limit("procurement"))],
    responses={
        401: {"model": ProblemDetail, "description": "Not signed in."},
        403: {"model": ProblemDetail, "description": "Missing permission or licence feature."},
    },
)

Configure = Annotated[Subject, Depends(require_permission(service.CONFIGURE))]
BASE = "/approval-limits"


class ApprovalApproverIn(BaseModel):
    """A person, a group or a role a stage names."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["person", "group", "role"]
    id: uuid.UUID


class ApprovalStageIn(BaseModel):
    """One stage: who approves (1 to 20), and how they decide."""

    model_config = ConfigDict(extra="forbid")

    approvers: list[ApprovalApproverIn] = Field(min_length=1, max_length=20)
    rule: Literal["any", "all", "majority"] = "any"


class ApprovalLimitIn(BaseModel):
    """A band: its currency, its total range (incl. tax; no maximum = and above) and stages."""

    model_config = ConfigDict(extra="forbid")

    currency: str = Field(min_length=3, max_length=3, description="ISO 4217, e.g. PKR.")
    min_total: Decimal = Field(ge=0, max_digits=16, decimal_places=2)
    max_total: Decimal | None = Field(default=None, gt=0, max_digits=16, decimal_places=2)
    stages: list[ApprovalStageIn] = Field(min_length=1, max_length=5)


class ApprovalLimitPatch(BaseModel):
    """A band's fields to change (only those sent)."""

    model_config = ConfigDict(extra="forbid")

    currency: str | None = Field(default=None, min_length=3, max_length=3)
    min_total: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=2)
    max_total: Decimal | None = Field(default=None, gt=0, max_digits=16, decimal_places=2)
    stages: list[ApprovalStageIn] | None = Field(default=None, min_length=1, max_length=5)


class ApprovalLimitOut(BaseModel):
    """A band as stored."""

    id: uuid.UUID
    position: int
    currency: str
    min_total: Decimal
    max_total: Decimal | None
    stages: list[ApprovalStageIn]
    version: int

    @classmethod
    def of(cls, row: PoApprovalLimit) -> "ApprovalLimitOut":
        """From the stored row."""
        return cls(
            id=row.id,
            position=row.position,
            currency=row.currency,
            min_total=row.min_total,
            max_total=row.max_total,
            stages=[ApprovalStageIn.model_validate(s) for s in row.stages],
            version=row.version,
        )


WRITE: dict[int | str, dict[str, Any]] = {
    404: {"model": ProblemDetail, "description": "approval_limit_not_found"},
    409: {
        "model": ProblemDetail,
        "description": "version_conflict or approval_limit_overlap (params: currency)",
    },
}


class ApprovalLimitsOut(BaseModel):
    """Every band, and the display names of the people they name (groups and roles: their lists)."""

    items: list[ApprovalLimitOut]
    people: dict[str, str] = Field(description="Person ID → display name (never shown as an ID).")


@router.get(BASE, summary="Purchase order approval limits")
async def list_limits(session: TenantSession, subject: Configure) -> ApprovalLimitsOut:
    """Every band, by currency then position, with the named people's display names."""
    rows = await service.list_limits(session, subject)
    person_ids = sorted(
        {
            str(a["id"])
            for r in rows
            for stage in r.stages
            for a in stage.get("approvers", [])
            if a.get("kind") == "person"
        }
    )
    return ApprovalLimitsOut(
        items=[ApprovalLimitOut.of(r) for r in rows],
        people=await user_names(session, person_ids),
    )


@router.post(
    BASE,
    summary="Add an approval limit",
    status_code=status.HTTP_201_CREATED,
    response_model=ApprovalLimitOut,
    responses=WRITE,
    dependencies=[audited("procurement.approval_limit_saved", object_type="po_approval_limit")],
)
async def create_limit(
    body: ApprovalLimitIn,
    session: TenantSession,
    subject: Configure,
    idempotency: Idempotency,
    request: Request,
) -> Response:
    """A new band at the end of its currency's list. Send an Idempotency-Key."""

    async def run() -> Created:
        row = await service.create_limit(
            session, subject, body.model_dump(mode="json"), source=source_of(request)
        )
        return Created(body=ApprovalLimitOut.of(row), headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.patch(
    f"{BASE}/{{limit_id}}",
    summary="Change an approval limit",
    responses=WRITE,
    dependencies=[
        audited(
            "procurement.approval_limit_saved",
            object_type="po_approval_limit",
            object_param="limit_id",
        )
    ],
)
async def update_limit(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    limit_id: uuid.UUID,
    body: ApprovalLimitPatch,
    session: TenantSession,
    subject: Configure,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> ApprovalLimitOut:
    """Change a band (If-Match). Orders already waiting keep their stages."""
    row = await service.update_limit(
        session,
        subject,
        limit_id,
        body.model_dump(mode="json", exclude_unset=True),
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return ApprovalLimitOut.of(row)


@router.delete(
    f"{BASE}/{{limit_id}}",
    summary="Remove an approval limit",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=WRITE,
    dependencies=[
        audited(
            "procurement.approval_limit_removed",
            object_type="po_approval_limit",
            object_param="limit_id",
        )
    ],
)
async def delete_limit(
    limit_id: uuid.UUID,
    session: TenantSession,
    subject: Configure,
    version: ExpectedVersion,
    request: Request,
) -> None:
    """Remove a band (If-Match). Orders already waiting keep their stages."""
    await service.delete_limit(
        session, subject, limit_id, expected_version=version, source=source_of(request)
    )
