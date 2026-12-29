"""An asset's data-wipe record over HTTP (B9 data-wipe, D-257). No business logic.

`/assets/{asset_id}/disposal-wipe`: the asset's one live record (before it is disposed of).
Reading needs `assets.view`; recording (POST, Idempotency-Key), changing (PUT, If-Match) and
removing (DELETE, If-Match) need `assets.manage` (the service checks it, and the asset's scope).
"""

import uuid
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_permission
from app.core.database import TenantSession
from app.core.errors import ProblemDetail
from app.modules.assets.domain.disposal_wipe import NOTE_MAX, DataWipeMethod
from app.modules.assets.service import disposal_wipes as service
from app.modules.assets.service.assets import MANAGE, VIEW
from app.modules.audit import audited
from app.modules.identity_access import Subject
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.ratelimit import rate_limit
from app.shared.files.domain.states import FileState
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

PATH = "/{asset_id}/disposal-wipe"
_WRITE: dict[int | str, dict[str, object]] = {
    404: {"model": ProblemDetail, "description": "asset_not_found, asset_disposal_wipe_not_found"},
    409: {"model": ProblemDetail, "description": "version_conflict, asset_already_disposed"},
    422: {
        "model": ProblemDetail,
        "description": "Field problems: asset_wipe_vendor_required, asset_wipe_person_required, "
        "asset_wipe_note_required, asset_wipe_certificate_required, asset_wipe_date_in_future, "
        "asset_wipe_certificate_not_clean, approver_not_active, vendor_not_found, "
        "vendor_inactive, unknown_value",
    },
}


class DisposalWipeIn(BaseModel):
    """How the asset's data was wiped.

    A vendor's service names the vendor (and a person if known); every other method names the
    person; `other` says what was done in `note`.

    `certificate_file_id`: a file you uploaded as a draft (`owner_type=draft`), clean or not
    scanned, or the record's own certificate already.
    """

    model_config = ConfigDict(extra="forbid")

    method: DataWipeMethod
    wiped_on: date
    wiped_by_id: uuid.UUID | None = None
    vendor_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=NOTE_MAX)
    certificate_file_id: uuid.UUID | None = None


class DisposalWipeCertificateOut(BaseModel):
    """The certificate: its file (open it through /files) and its scan state."""

    id: uuid.UUID
    name: str
    state: FileState


class DisposalWipeOut(BaseModel):
    """A data-wipe record.

    Names, never codes alone: the person's and the vendor's (masked as restricted when you may
    not see vendors).
    """

    id: uuid.UUID
    asset_id: uuid.UUID
    method: DataWipeMethod
    wiped_on: date
    wiped_by_id: uuid.UUID | None
    wiped_by_name: str | None
    vendor_id: uuid.UUID | None = Field(description="None when restricted, as the name.")
    vendor_name: str | None
    vendor_restricted: bool = Field(description="You lack vendors.view: the vendor is withheld.")
    note: str | None
    certificate: DisposalWipeCertificateOut | None
    consumed_at: datetime | None = Field(
        description="When the asset's disposal used the record (None: not disposed yet)."
    )
    created_at: datetime
    version: int


class DisposalWipeCardOut(BaseModel):
    """The asset page's data-wipe section."""

    required: bool = Field(
        description="Whether disposing of the asset needs a wipe record now (its type, or one "
        "above it, stores data)."
    )
    record: DisposalWipeOut | None = Field(
        description="The live record, or the one the asset's disposal used; None: neither."
    )


def _out(found: service.WipeView) -> DisposalWipeOut | None:
    row = found.record
    if row is None:
        return None
    return DisposalWipeOut(
        id=row.id,
        asset_id=row.asset_id,
        method=DataWipeMethod(row.method),
        wiped_on=row.wiped_on,
        wiped_by_id=row.wiped_by_id,
        wiped_by_name=found.wiped_by_name,
        vendor_id=None if found.vendor_restricted else row.vendor_id,
        vendor_name=found.vendor_name,
        vendor_restricted=found.vendor_restricted,
        note=row.note,
        certificate=None
        if found.certificate is None
        else DisposalWipeCertificateOut(
            id=found.certificate.id,
            name=found.certificate.name,
            state=FileState(found.certificate.state),
        ),
        consumed_at=row.consumed_at,
        created_at=row.created_at,
        version=row.version,
    )


async def _card(
    session: TenantSession, subject: Subject, asset_id: uuid.UUID
) -> DisposalWipeCardOut:
    found = await service.current_wipe(session, subject, asset_id)
    return DisposalWipeCardOut(required=found.required, record=_out(found))


@router.get(
    PATH,
    summary="An asset's data-wipe record",
    responses={404: {"model": ProblemDetail, "description": "asset_not_found"}},
)
async def get_wipe(
    asset_id: uuid.UUID, session: TenantSession, subject: View, response: Response
) -> DisposalWipeCardOut:
    """Whether one is needed, and the record if any (a 200 either way: the page reads it first)."""
    card = await _card(session, subject, asset_id)
    if card.record is not None and card.record.consumed_at is None:
        set_etag(response, card.record.version)
    return card


@router.post(
    PATH,
    summary="Record how an asset's data was wiped",
    status_code=status.HTTP_201_CREATED,
    response_model=DisposalWipeCardOut,
    responses={
        **_WRITE,
        409: {
            "model": ProblemDetail,
            "description": "asset_disposal_wipe_exists, asset_already_disposed",
        },
    },
    dependencies=[
        audited("asset_disposal_wipe.recorded", object_type="asset", object_param="asset_id")
    ],
)
async def record_wipe(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    asset_id: uuid.UUID,
    body: DisposalWipeIn,
    session: TenantSession,
    subject: Manage,
    idempotency: Idempotency,
    request: Request,
) -> Response:
    """Before the asset is disposed of; one live record per asset. Send an Idempotency-Key."""

    async def run() -> Created:
        row = await service.record_wipe(
            session, subject, asset_id, body.model_dump(), source=source_of(request)
        )
        card = await _card(session, subject, asset_id)
        return Created(body=card, headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.put(
    PATH,
    summary="Change an asset's data-wipe record",
    responses=_WRITE,
    dependencies=[
        audited("asset_disposal_wipe.changed", object_type="asset", object_param="asset_id")
    ],
)
async def change_wipe(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    asset_id: uuid.UUID,
    body: DisposalWipeIn,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> DisposalWipeCardOut:
    """If-Match on the record. The values sent replace the record's."""
    row = await service.change_wipe(
        session,
        subject,
        asset_id,
        body.model_dump(),
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return await _card(session, subject, asset_id)


@router.delete(
    PATH,
    summary="Remove an asset's data-wipe record",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_WRITE,
    dependencies=[
        audited("asset_disposal_wipe.removed", object_type="asset", object_param="asset_id")
    ],
)
async def remove_wipe(
    asset_id: uuid.UUID,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    request: Request,
) -> None:
    """If-Match on the record. Its certificate stays with it; the asset's history says so."""
    await service.remove_wipe(
        session, subject, asset_id, expected_version=version, source=source_of(request)
    )
