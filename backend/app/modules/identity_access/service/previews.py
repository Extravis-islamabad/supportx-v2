"""Preview the portal as a person (REQ-PRT-032, D-143; lane B's eight conditions).

An admin holding `users.preview`, who confirmed who they are (RecentAuth), previews what a person
is offered in the portal: read-only, for `preview_minutes`, never through the person's session,
tokens or Keycloak.

1. Start (console): the admin may preview the person (`may_preview`, condition 2) -> a preview
   and a one-time handoff (32 random bytes, 60 seconds; only its SHA-256 kept). One live preview
   per admin: a new one ends the old (`replaced`).
2. Claim (portal): the admin's own portal session presents the handoff; it is burnt and the
   preview is bound to that session (only its SHA-256 kept, condition 1).
3. Every request carrying `X-SupportX-Preview: <id>` (`live`): honoured only for the live,
   unexpired preview bound to the current session and its admin; the admin must still hold
   `users.preview` and still may preview the person, else the preview ends (`refused_later`,
   condition 3). The request then runs as the person, read-only (app.core.tenancy).
4. End: the admin's End, the time limit (`expired`, checked on every request, condition 8), or
   signing out of that portal session (`signed_out`).
"""

import hashlib
import secrets
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound, PermissionDenied
from app.modules.identity_access.domain.policy import Subject, may_preview
from app.modules.identity_access.infra.models import IdentitySettings, UserPreview
from app.shared import tenant_defaults

PREVIEW_PERMISSION = "users.preview"
HEADER = "X-SupportX-Preview"
HANDOFF_SECONDS = 60
DEFAULT_MINUTES = 15
ROUTES_SEEN_CAP = 500

NOT_AVAILABLE = "preview_not_available"
NOT_ALLOWED = "preview_not_allowed"
ENDED = "preview_ended"
HANDOFF_INVALID = "preview_handoff_invalid"

# The person's private things, refused in a preview even as a GET (lane B's condition 5): a
# preview shows what the person is offered, never their drafts, inbox, account, security, MFA,
# API keys, reminders or saved filters. The session layer's own routes (/auth/*: me, sessions)
# read the admin's session, never the person's, so the header changes nothing there. Templates
# as routers declare them (no /api/v1); a prefix covers everything under it, a "*" part matches
# any one segment.
# tests/test_preview_personal_areas.py checks each still names real routes.
API_PREFIX = "/api/v1"
UNROUTED = "(unrouted)"  # never a raw path: it can carry record ids (lane B)
PERSONAL_AREAS: tuple[str, ...] = (
    "/account",  # profile, MFA, security activity, preferences
    "/api-keys",
    "/drafts",
    "/my-reminders",
    "/notifications",
    "/*/saved-views",  # saved filters, per record type
    "/*/list-settings",
)


def personal(template: str) -> bool:
    """Whether a route template is one of the person's private areas."""
    parts = template.removeprefix(API_PREFIX).strip("/").split("/")
    for area in PERSONAL_AREAS:
        wanted = area.strip("/").split("/")
        if len(parts) >= len(wanted) and all(
            w in ("*", p) for w, p in zip(wanted, parts, strict=False)
        ):
            return True
    return False


# Compiles a person's subject on the strict side (condition 4): (session, tenant, user) -> Subject.
Compile = Callable[[AsyncSession, uuid.UUID, uuid.UUID], Awaitable[Subject]]


def digest(value: str) -> bytes:
    """The SHA-256 kept in place of a handoff token or a session id."""
    return hashlib.sha256(value.encode()).digest()


@dataclass(frozen=True)
class Started:
    """A new preview and its one-time handoff (shown once, to the console that started it)."""

    preview: UserPreview
    handoff: str


def allowed(admin: Subject, person: Subject) -> bool:
    """Both rules at once: the right to preview, and may_preview (lane C's note 4 on #737)."""
    return admin.holds(PREVIEW_PERMISSION) and may_preview(admin, person)


async def minutes(session: AsyncSession) -> int:
    """The tenant's preview length (5..30, 15 when never set)."""
    value = await session.scalar(select(IdentitySettings.preview_minutes))
    return value if value is not None else DEFAULT_MINUTES


async def _end(
    session: AsyncSession, where: ColumnElement[bool], reason: str, now: datetime
) -> list[UserPreview]:
    ended = await session.scalars(
        update(UserPreview)
        .where(where, UserPreview.ended_at.is_(None))
        .values(
            ended_at=now,
            end_reason=reason,
            handoff_hash=None,
            handoff_expires_at=None,
            version=UserPreview.version + 1,
        )
        .returning(UserPreview)
    )
    return list(ended)


async def start(
    session: AsyncSession, admin: Subject, person_id: uuid.UUID, compile_: Compile, now: datetime
) -> Started:
    """A preview of the portal as `person_id` (403 `preview_not_allowed` when the rules refuse)."""
    person = await compile_(session, admin.tenant_id, person_id)
    if not allowed(admin, person):
        raise PermissionDenied(code=NOT_ALLOWED)
    # The coordinator's ruling: the tenant's defaults are seeded now, in the admin's own writable
    # transaction and before the handoff exists, so the preview's reads only read. A failing
    # seeder fails the start (lane B: never a half-seeded preview).
    await tenant_defaults.seed_all(session)
    await _end(session, UserPreview.admin_id == admin.user_id, "replaced", now)
    handoff = secrets.token_urlsafe(32)
    preview = UserPreview(
        id=uuid.uuid4(),
        tenant_id=admin.tenant_id,
        admin_id=admin.user_id,
        person_id=person_id,
        started_at=now,
        ends_at=now + timedelta(minutes=await minutes(session)),
        handoff_hash=digest(handoff),
        handoff_expires_at=now + timedelta(seconds=HANDOFF_SECONDS),
        created_by=admin.user_id,
        updated_by=admin.user_id,
    )
    session.add(preview)
    await session.flush()
    return Started(preview, handoff)


async def claim(
    session: AsyncSession, admin_id: uuid.UUID, session_id: str, handoff: str, now: datetime
) -> UserPreview:
    """Bind the preview to the admin's portal session; the handoff is burnt (condition 1).

    403 `preview_handoff_invalid` for an unknown, used or expired handoff, or another person's.
    """
    claimed: UserPreview | None = await session.scalar(
        update(UserPreview)
        .where(
            UserPreview.handoff_hash == digest(handoff),
            UserPreview.handoff_expires_at > now,
            UserPreview.admin_id == admin_id,
            UserPreview.ended_at.is_(None),
            UserPreview.ends_at > now,
        )
        .values(
            session_hash=digest(session_id),
            claimed_at=now,
            handoff_hash=None,
            handoff_expires_at=None,
            version=UserPreview.version + 1,
        )
        .returning(UserPreview)
    )
    if claimed is None:
        raise PermissionDenied(code=HANDOFF_INVALID)
    return claimed


async def live(
    session: AsyncSession,
    preview_id: uuid.UUID,
    admin_id: uuid.UUID,
    session_id: str,
    now: datetime,
) -> UserPreview | None:
    """The preview this request names, if live and bound to this session and its admin.

    None otherwise; one past its time is ended here (`expired`, condition 8) and is None too.
    The caller refuses with 403 `preview_ended` after its transaction commits the end.
    """
    preview = await session.scalar(
        select(UserPreview).where(
            UserPreview.id == preview_id,
            UserPreview.admin_id == admin_id,
            UserPreview.session_hash == digest(session_id),
            UserPreview.ended_at.is_(None),
        )
    )
    if preview is not None and preview.ends_at <= now:
        await _end(session, UserPreview.id == preview.id, "expired", now)
        return None
    return preview


async def end(
    session: AsyncSession, admin_id: uuid.UUID, preview_id: uuid.UUID, reason: str, now: datetime
) -> UserPreview:
    """End the admin's own preview (404 for anyone else's or one already ended)."""
    ended = await _end(
        session,
        (UserPreview.id == preview_id) & (UserPreview.admin_id == admin_id),
        reason,
        now,
    )
    if not ended:
        raise NotFound
    return ended[0]


async def end_for_session(session: AsyncSession, session_id: str, now: datetime) -> None:
    """Signing out of a portal session ends the preview bound to it (`signed_out`)."""
    await _end(session, UserPreview.session_hash == digest(session_id), "signed_out", now)


async def note_route(session: AsyncSession, preview_id: uuid.UUID, seen: str) -> None:
    """Add a route template or file id seen (once each, at most 500; never a query string)."""
    await session.execute(
        update(UserPreview)
        .where(
            UserPreview.id == preview_id,
            func.jsonb_array_length(UserPreview.routes_seen) < ROUTES_SEEN_CAP,
            ~UserPreview.routes_seen.contains(func.jsonb_build_array(seen)),
        )
        .values(routes_seen=UserPreview.routes_seen.op("||")(func.jsonb_build_array(seen)))
    )


NOTICE_DAYS = 30
NOTICE_LIMIT = 10


async def of_person(
    session: AsyncSession, person_id: uuid.UUID, now: datetime
) -> list[UserPreview]:
    """The person's recent previews, newest first: "An admin previewed your view" (D-143).

    Empty when the tenant turned the notice off (`preview_notice`, on by default). Only previews
    that were opened in the portal (claimed) count: a started one never shown showed nothing.
    """
    notice = await session.scalar(select(IdentitySettings.preview_notice))
    if notice is False:
        return []
    rows = await session.scalars(
        select(UserPreview)
        .where(
            UserPreview.person_id == person_id,
            UserPreview.claimed_at.is_not(None),
            UserPreview.started_at >= now - timedelta(days=NOTICE_DAYS),
        )
        .order_by(UserPreview.started_at.desc())
        .limit(NOTICE_LIMIT)
    )
    return list(rows)
