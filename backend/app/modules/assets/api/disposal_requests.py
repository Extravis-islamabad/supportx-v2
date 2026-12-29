"""Disposal approval over HTTP (WP-065 B9; D-232, REQ-AST-064). No business logic.

Registered before the asset record's routes (records.py), so `/assets/settings/disposal-approval`
never reaches `/assets/{asset_id}`. Requests, withdrawals and completions need `assets.manage`
(the service checks it, and the asset's scope); the card needs `assets.view`; the setting is the
asset settings' (`config.assets` to change, If-Match on the settings' version).
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_permission
from app.core.database import TenantSession
from app.core.errors import ProblemDetail
from app.modules.assets.domain.disposal_approval import (
    APPROVERS_MAX,
    PRODUCT_TYPES_MAX,
    STAGES_MAX,
    DisposalApprovalMode,
    DisposalRequestStatus,
    DisposalStage,
)
from app.modules.assets.infra.models import AssetDisposalRequest
from app.modules.assets.service import catalogue
from app.modules.assets.service import disposal_requests as service
from app.modules.assets.service.assets import MANAGE, VIEW
from app.modules.audit import AuditNote, audited
from app.modules.identity_access import Subject
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.ratelimit import rate_limit
from app.shared.history import source_of

router = APIRouter(
    prefix="/assets",
    tags=["assets"],
    dependencies=[Depends(rate_limit("assets"))],
    responses={
        401: {"model": ProblemDetail, "description": "Not signed in."},
        403: {"model": ProblemDetail, "description": "Missing permission, feature or slot."},
    },
)

View = Annotated[Subject, Depends(require_permission(VIEW))]
Manage = Annotated[Subject, Depends(require_permission(MANAGE))]
SettingsView = Annotated[Subject, Depends(require_permission(VIEW, *catalogue.CONFIGURE_ANY))]
Configure = Annotated[Subject, Depends(require_permission(*catalogue.CONFIGURE_ANY))]

_STEP: dict[int | str, dict[str, object]] = {
    404: {
        "model": ProblemDetail,
        "description": "asset_not_found, asset_disposal_request_not_found",
    },
    409: {
        "model": ProblemDetail,
        "description": "version_conflict, asset_disposal_request_closed, "
        "asset_disposal_request_not_approved, or what still holds the asset",
    },
}


# --- the request ------------------------------------------------------------------------------


class DisposalRequestIn(BaseModel):
    """Ask to dispose of an asset: the disposal's values, as the one-step disposal takes them."""

    model_config = ConfigDict(extra="forbid")

    disposed_on: date
    method: Literal["resale", "recycling", "donation", "destruction", "returned_to_vendor", "other"]
    reason: str = Field(min_length=1, max_length=1000)
    cost: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    currency: str | None = Field(default=None, pattern="^[A-Z]{3}$")
    components: Literal["detach", "dispose"] | None = Field(
        default=None,
        description="Its fitted components: detach them, or dispose of them with it (one approval "
        "covers them). Required when it has any (409 asset_has_components, params: count).",
    )


class DisposalRequestOut(BaseModel):
    """A disposal request. Cost and currency only with assets.view_financials."""

    id: uuid.UUID
    asset_id: uuid.UUID
    status: DisposalRequestStatus
    round: int
    requester_id: uuid.UUID
    disposed_on: date
    method: str
    reason: str
    cost: Decimal | None
    currency: str | None
    cost_hidden: bool = Field(description="You lack assets.view_financials: the cost is withheld.")
    components: str | None
    decided_at: datetime | None
    decided_by: uuid.UUID | None
    disposal_id: uuid.UUID | None
    created_at: datetime
    version: int

    @classmethod
    def of(cls, row: AssetDisposalRequest, *, cost_hidden: bool) -> "DisposalRequestOut":
        """The API shape of a request."""
        return cls(
            id=row.id,
            asset_id=row.asset_id,
            status=DisposalRequestStatus(row.status),
            round=row.round,
            requester_id=row.requester_id,
            disposed_on=row.disposed_on,
            method=row.method,
            reason=row.reason,
            cost=None if cost_hidden else row.cost,
            currency=None if cost_hidden else row.currency,
            cost_hidden=cost_hidden,
            components=row.components,
            decided_at=row.decided_at,
            decided_by=row.decided_by,
            disposal_id=row.disposal_id,
            created_at=row.created_at,
            version=row.version,
        )


def _out(row: AssetDisposalRequest, subject: Subject) -> DisposalRequestOut:
    return DisposalRequestOut.of(row, cost_hidden=not subject.holds(catalogue.VIEW_FINANCIALS))


class DisposalApproverOut(BaseModel):
    """One person on a stage; `person_id` null: the approval administrators hold it."""

    person_id: uuid.UUID | None
    on_behalf_of_id: uuid.UUID | None
    state: str = Field(description="pending, approved, rejected, closed or waiting")
    decided_at: datetime | None


class DisposalStageOut(BaseModel):
    """A stage of the latest approval round."""

    number: int
    rule: str
    state: str = Field(description="done, current, waiting, approved, rejected or closed")
    approvers: list[DisposalApproverOut]


class DisposalMineOut(BaseModel):
    """Your own decidable row: POST /approvals/{approval_id}/decision with its version."""

    approval_id: uuid.UUID
    version: int
    comments_required: bool
    on_behalf_of_id: uuid.UUID | None


class DisposalRequestCardOut(BaseModel):
    """The asset's latest disposal request with its approval, for the asset page's card."""

    request: DisposalRequestOut | None = Field(description="None: the asset has had no request.")
    approval_required: bool = Field(
        description="Whether disposing of the asset needs an approved request now (D-232)."
    )
    wipe_required: bool = Field(
        description="Whether disposing of the asset needs a data-wipe record first (D-257): its "
        "type, or one above it, stores data. The record: GET /assets/{asset_id}/disposal-wipe."
    )
    stages: list[DisposalStageOut]
    mine: DisposalMineOut | None
    names: dict[str, str] = Field(description="Display names of the people named, by ID.")


@router.post(
    "/{asset_id}/disposal-requests",
    summary="Ask to dispose of an asset",
    status_code=status.HTTP_201_CREATED,
    response_model=DisposalRequestOut,
    responses={
        404: {"model": ProblemDetail, "description": "asset_not_found"},
        409: {
            "model": ProblemDetail,
            "description": "asset_disposal_approval_not_required, asset_disposal_request_open, "
            "asset_already_disposed, asset_move_not_allowed, asset_has_components, "
            "approvals_unavailable, or what still holds the asset",
        },
    },
    dependencies=[
        audited("asset.disposal_requested", object_type="asset", object_param="asset_id")
    ],
)
async def raise_request(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    asset_id: uuid.UUID,
    body: DisposalRequestIn,
    session: TenantSession,
    subject: Manage,
    idempotency: Idempotency,
    request: Request,
) -> Response:
    """Opens its approval round; the asset is unchanged until the approved request is done.

    Only where the tenant's disposal approval applies to the asset. Send an Idempotency-Key.
    """

    async def run() -> Created:
        row = await service.raise_request(
            session, subject, asset_id, body.model_dump(), source=source_of(request)
        )
        return Created(body=_out(row, subject), headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.get(
    "/{asset_id}/disposal-request",
    summary="An asset's latest disposal request",
    responses={404: {"model": ProblemDetail, "description": "asset_not_found"}},
)
async def current_request(
    asset_id: uuid.UUID, session: TenantSession, subject: View, response: Response
) -> DisposalRequestCardOut:
    """With its approval stages, your own decidable row and the names (never a comment)."""
    found = await service.current_request(session, subject, asset_id)
    if found.request is not None:
        set_etag(response, found.request.version)
    return DisposalRequestCardOut(
        request=None
        if found.request is None
        else DisposalRequestOut.of(found.request, cost_hidden=found.cost_hidden),
        approval_required=found.approval_required,
        wipe_required=found.wipe_required,
        stages=[
            DisposalStageOut(
                number=s.number,
                rule=s.rule,
                state=s.state,
                approvers=[
                    DisposalApproverOut(
                        person_id=a.person_id,
                        on_behalf_of_id=a.on_behalf_of_id,
                        state=a.state,
                        decided_at=a.decided_at,
                    )
                    for a in s.approvers
                ],
            )
            for s in found.stages
        ],
        mine=None
        if found.mine is None
        else DisposalMineOut(
            approval_id=found.mine.approval_id,
            version=found.mine.version,
            comments_required=found.mine.comments_required,
            on_behalf_of_id=found.mine.on_behalf_of_id,
        ),
        names=dict(found.names),
    )


@router.post(
    "/{asset_id}/disposal-requests/{request_id}/withdraw",
    summary="Withdraw a disposal request",
    responses=_STEP,
    dependencies=[
        audited(
            "asset.disposal_request_withdrawn",
            object_type="asset",
            object_param="asset_id",
            detail_params=("request_id",),
        )
    ],
)
async def withdraw(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    asset_id: uuid.UUID,
    request_id: uuid.UUID,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> DisposalRequestOut:
    """If-Match on the request. A pending one's approval round is cancelled."""
    row = await service.withdraw(
        session,
        subject,
        asset_id,
        request_id,
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return _out(row, subject)


@router.post(
    "/{asset_id}/disposal-requests/{request_id}/complete",
    summary="Dispose of an asset as its request was approved",
    responses=_STEP,
)
async def complete(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    asset_id: uuid.UUID,
    request_id: uuid.UUID,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
    request: Request,
    note: Annotated[
        AuditNote,
        audited(
            "asset.disposed",
            object_type="asset",
            object_param="asset_id",
            detail_params=("request_id",),
        ),
    ],
) -> DisposalRequestOut:
    """If-Match on the request. The approved values, locked; the guards are checked again now.

    The disposal record names the final approver. Disposed as approved even if the setting no
    longer asks for approval (the audit entry says so: `approval_no_longer_required`).
    """
    done = await service.complete(
        session,
        subject,
        asset_id,
        request_id,
        expected_version=version,
        source=source_of(request),
    )
    if not done.still_required:
        note.details["approval_no_longer_required"] = True
    set_etag(response, done.request.version)
    return _out(done.request, subject)


# --- the setting ------------------------------------------------------------------------------


class DisposalStageIn(BaseModel):
    """One stage: people, groups or roles (by ID), and how they decide."""

    model_config = ConfigDict(extra="forbid")

    people: list[uuid.UUID] = Field(default_factory=list, max_length=APPROVERS_MAX)
    groups: list[uuid.UUID] = Field(default_factory=list, max_length=APPROVERS_MAX)
    roles: list[uuid.UUID] = Field(default_factory=list, max_length=APPROVERS_MAX)
    rule: Literal["any", "all", "majority"] = "any"


class DisposalStageSettingOut(BaseModel):
    """A stage as saved."""

    people: list[uuid.UUID]
    groups: list[uuid.UUID]
    roles: list[uuid.UUID]
    rule: str = Field(description="any, all or majority (po_approval_rule.<code>)")

    @classmethod
    def of(cls, stage: DisposalStage) -> "DisposalStageSettingOut":
        """From the domain's stage."""
        return cls(
            people=list(stage.people),
            groups=list(stage.groups),
            roles=list(stage.roles),
            rule=stage.rule.value,
        )


class DisposalApprovalSettingsOut(BaseModel):
    """The disposal approval setting (D-232). `version` is the asset settings' version."""

    mode: DisposalApprovalMode
    stages: list[DisposalStageSettingOut]
    owner_first: bool = Field(
        description="The asset's cost-centre owner approves first (skipped when it has none)."
    )
    product_type_ids: list[uuid.UUID] = Field(
        description="product_types mode: these types and every type under them."
    )
    version: int


class DisposalApprovalSettingsIn(BaseModel):
    """The setting's parts to change (only those sent)."""

    model_config = ConfigDict(extra="forbid")

    mode: DisposalApprovalMode | None = None
    stages: list[DisposalStageIn] | None = Field(default=None, max_length=STAGES_MAX)
    owner_first: bool | None = None
    product_type_ids: list[uuid.UUID] | None = Field(default=None, max_length=PRODUCT_TYPES_MAX)


def _settings_out(found: service.ApprovalSettings) -> DisposalApprovalSettingsOut:
    return DisposalApprovalSettingsOut(
        mode=found.mode,
        stages=[DisposalStageSettingOut.of(s) for s in found.stages],
        owner_first=found.owner_first,
        product_type_ids=list(found.product_type_ids),
        version=found.version,
    )


@router.get("/settings/disposal-approval", summary="Disposal approval setting")
async def get_disposal_approval(
    session: TenantSession, subject: SettingsView, response: Response
) -> DisposalApprovalSettingsOut:
    """Off until an admin turns it on."""
    del subject
    found = await service.get_approval_settings(session)
    set_etag(response, found.version)
    return _settings_out(found)


@router.patch(
    "/settings/disposal-approval",
    summary="Change the disposal approval setting",
    responses={409: {"model": ProblemDetail, "description": "version_conflict"}},
    dependencies=[audited("asset.settings_changed", object_type="asset_settings")],
)
async def patch_disposal_approval(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    body: DisposalApprovalSettingsIn,
    session: TenantSession,
    subject: Configure,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> DisposalApprovalSettingsOut:
    """If-Match: the asset settings' version. Open requests keep the stages they were raised with.

    The audit entry is the asset settings' (`asset.settings_changed`), with the history's changes.
    """
    found = await service.update_approval_settings(
        session,
        subject,
        body.model_dump(include=body.model_fields_set, exclude_none=True),
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, found.version)
    return _settings_out(found)
