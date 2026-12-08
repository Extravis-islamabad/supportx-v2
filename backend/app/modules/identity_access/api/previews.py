"""Preview the portal as a person (REQ-PRT-032, D-143; lane B's eight conditions).

- `POST /identity/previews` (console): `users.preview` and a recent sign-in; 403
  `preview_not_allowed` when the person may not be previewed. Answers the preview and its
  one-time handoff, never cached; the console opens `<portal>/preview#<handoff>`.
- `POST /identity/previews/claim` (portal): the same admin's own portal session, signed in
  recently, presents the handoff; the preview is bound to that session.
- `POST /identity/previews/{id}/end`: the admin ends it (from either app; never under the
  preview header, which refuses every write).

Each is audited as the admin. While previewing, the portal sends `X-SupportX-Preview: <id>`
and the request runs as the person, read-only (service/auth.py, app.core.tenancy).
"""

import json
import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_permission, require_signed_in
from app.core.config import get_settings
from app.core.database import TenantSession
from app.core.errors import Unauthenticated
from app.core.recent_auth import RecentAuth
from app.modules import organization
from app.modules.audit import AuditNote, audited
from app.modules.identity_access.domain.policy import Subject
from app.modules.identity_access.infra.models import User, UserPreview
from app.modules.identity_access.service import previews as service
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.ratelimit import rate_limit

Previewer = Annotated[Subject, Depends(require_permission(service.PREVIEW_PERMISSION))]
SignedIn = Annotated[Subject, Depends(require_signed_in())]
NO_STORE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}

router = APIRouter(
    prefix="/identity/previews", tags=["previews"], dependencies=[Depends(rate_limit("identity"))]
)


class UserPreviewStartIn(BaseModel):
    """Whom to preview."""

    model_config = ConfigDict(extra="forbid")

    person_id: uuid.UUID


class UserPreviewOut(BaseModel):
    """A preview as its admin sees it (never the handoff's or the session's hash)."""

    id: uuid.UUID
    person_id: uuid.UUID
    started_at: datetime
    ends_at: datetime
    ended_at: datetime | None
    end_reason: str | None = Field(
        description="ended, expired, signed_out, refused_later or replaced; null while live."
    )

    @classmethod
    def of(cls, row: UserPreview) -> "UserPreviewOut":
        """From the stored preview."""
        return cls(
            id=row.id,
            person_id=row.person_id,
            started_at=row.started_at,
            ends_at=row.ends_at,
            ended_at=row.ended_at,
            end_reason=row.end_reason,
        )


class UserPreviewPersonOut(BaseModel):
    """Whom the preview shows: id and display name only (lane B's condition 4)."""

    id: uuid.UUID
    display_name: str


class UserPreviewClaimedOut(UserPreviewOut):
    """The preview now bound to this session, whom it shows, and the server's time.

    `server_time` lets the portal count down from `ends_at` without trusting the browser's clock
    (lane C); the server's own 403 at the end stays the authority.
    """

    person: UserPreviewPersonOut
    server_time: datetime


class UserPreviewStartedOut(UserPreviewOut):
    """A new preview and its one-time handoff (60 s; only in its own answer, null in a replay)."""

    handoff: str | None
    open_url: str = Field(
        description="The tenant's portal preview page; the console adds '#<handoff>'. Built on "
        "the server from the tenant's portal address, never the request's host."
    )


class UserPreviewClaimIn(BaseModel):
    """The handoff the console passed in the address's fragment."""

    model_config = ConfigDict(extra="forbid")

    handoff: str = Field(min_length=20, max_length=100)


def _now(request: Request) -> datetime:
    """The session layer's clock, the one every preview request is checked against."""
    now: datetime = request.app.state.auth.clock.now()
    return now


def _audit_people(note: AuditNote, row: UserPreview) -> None:
    note.object_id = str(row.id)
    note.details = {"person_id": str(row.person_id), "ends_at": row.ends_at.isoformat()}


@router.post(
    "",
    summary="Preview the portal as a person",
    status_code=status.HTTP_201_CREATED,
    response_model=UserPreviewStartedOut,
    dependencies=[RecentAuth],
)
async def start_preview(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    body: UserPreviewStartIn,
    request: Request,
    session: TenantSession,
    subject: Previewer,
    idempotency: Idempotency,
    note: Annotated[
        AuditNote, audited("identity_access.preview_started", object_type="user_preview")
    ],
) -> Response:
    """Start a preview (recent sign-in; Idempotency-Key; 403 `preview_not_allowed`).

    One live preview per admin. The handoff is only in this request's own answer: a replay of
    the key answers the preview without it (start again for a new one), as API keys (D-128).
    """
    handoff: list[str] = []

    async def go() -> Created:
        policy = request.app.state.authorizer
        started = await service.start(
            session, subject, body.person_id, policy.compile, _now(request)
        )
        handoff.append(started.handoff)
        _audit_people(note, started.preview)
        brand = await organization.email_branding(session, get_settings(), subject.tenant_id, "en")
        out = UserPreviewStartedOut(
            **UserPreviewOut.of(started.preview).model_dump(),
            handoff=None,
            open_url=f"{brand.portal_url}preview",
        )
        return Created(body=out.model_dump(mode="json"))

    response = await idempotency.run(body, go, status_code=status.HTTP_201_CREATED)
    answer: dict[str, Any] = json.loads(bytes(response.body))
    if handoff:
        answer["handoff"] = handoff[0]
    return JSONResponse(answer, status_code=response.status_code, headers=NO_STORE)


@router.post("/claim", summary="Open a preview in this portal session", dependencies=[RecentAuth])
async def claim_preview(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    body: UserPreviewClaimIn,
    request: Request,
    response: Response,
    session: TenantSession,
    subject: SignedIn,
    note: Annotated[
        AuditNote, audited("identity_access.preview_claimed", object_type="user_preview")
    ],
) -> UserPreviewClaimedOut:
    """Bind the preview to this session (403 `preview_handoff_invalid`); the handoff is burnt."""
    found = await request.app.state.auth.session_for(request)
    if found is None:
        raise Unauthenticated
    now = _now(request)
    row = await service.claim(session, subject.user_id, found[0], body.handoff, now)
    _audit_people(note, row)
    person = await session.get(User, row.person_id)
    response.headers.update(NO_STORE)
    return UserPreviewClaimedOut(
        **UserPreviewOut.of(row).model_dump(),
        person=UserPreviewPersonOut(
            id=row.person_id, display_name=person.display_name if person else ""
        ),
        server_time=now,
    )


@router.post("/{preview_id}/end", summary="End a preview")
async def end_preview(
    preview_id: uuid.UUID,
    request: Request,
    session: TenantSession,
    subject: SignedIn,
    note: Annotated[
        AuditNote,
        audited(
            "identity_access.preview_ended", object_type="user_preview", object_param="preview_id"
        ),
    ],
) -> UserPreviewOut:
    """End your own preview (404 for another's, or one already ended)."""
    row = await service.end(session, subject.user_id, preview_id, "ended", _now(request))
    _audit_people(note, row)
    note.details = {**note.details, "end_reason": "ended"}
    return UserPreviewOut.of(row)
