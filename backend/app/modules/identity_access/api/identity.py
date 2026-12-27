"""Sign-in and security settings (WP-039; REQ-SEC-013, REQ-SEC-017, REQ-SEC-029; D-094).

Admin > Sign-in and security reads and saves these with `identity.manage`; every change is
audited (D-089 D7) and reaches other open settings pages live.

- `GET /identity/settings`, `PUT` (If-Match; "0" for the first save; fields left out are kept):
  session timeouts for the console and the portal, whether a first sign-in creates the person,
  how long invitations last, the password policy; `POST /identity/settings/password-policy/
  apply` after the worker could not apply it.
- `/identity/sso`: the tenant's SAML and OpenID Connect set-ups (REQ-SEC-007, 008): list, add
  (Idempotency-Key), change, remove (If-Match), a test sign-in, switch on and off. The client
  secret is accepted, never returned.
"""

import ipaddress
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.core.authorization import require_permission
from app.core.config import Settings
from app.core.database import TenantSession, after_commit
from app.core.errors import NotFound, ProblemDetail
from app.core.recent_auth import RecentAuth
from app.modules.audit import AuditNote, audited
from app.modules.identity_access.api.sessions import ListedSessionOut, PlaceOut, listed_out
from app.modules.identity_access.domain import sso as sso_rules
from app.modules.identity_access.domain.client_addresses import FAILING_AFTER
from app.modules.identity_access.domain.network import NetworkApp, address_of
from app.modules.identity_access.domain.place import MAX_SITE_NETWORKS, place_of
from app.modules.identity_access.domain.policy import Subject
from app.modules.identity_access.domain.sign_in import SignInApp, SignInMethod, SignInOutcome
from app.modules.identity_access.domain.sign_in_policy import SsoRequired
from app.modules.identity_access.infra.geoip import GeoIp
from app.modules.identity_access.infra.keycloak_admin import (
    IdentityAdmin,
    IdentityAdminNotConfigured,
)
from app.modules.identity_access.infra.models import (
    MAX_IDLE_SECONDS,
    MIN_IDLE_SECONDS,
    SignInEvent,
    User,
)
from app.modules.identity_access.service import (
    api_keys,
    break_glass,
    client_addresses,
    identity_settings,
    invitations,
    mfa,
    network_rules,
    password_reset,
    quick_sign_in_settings,
    sign_in_log,
    site_networks,
    sso,
    sso_test,
)
from app.modules.identity_access.service.auth import AuthService
from app.modules.organization import get_current_tenant
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.filters import FieldType
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.listing import CursorScope, SortKey, get_cursor_codec
from app.shared.api.ratelimit import client_address, rate_limit
from app.shared.egress import Allowance, installation_allowance

RESPONSES: dict[int | str, dict[str, Any]] = {
    401: {"model": ProblemDetail, "description": "Not signed in."},
    403: {"model": ProblemDetail, "description": "Missing `identity.manage`."},
    404: {"model": ProblemDetail, "description": "No such set-up or test."},
    409: {"model": ProblemDetail, "description": "Stale If-Match."},
    422: {"model": ProblemDetail, "description": "Problems by field, with the limits."},
}
Manage = Annotated[Subject, Depends(require_permission("identity.manage"))]

router = APIRouter(
    prefix="/identity",
    tags=["identity"],
    dependencies=[Depends(rate_limit("identity"))],
    responses=RESPONSES,
)

# The limits are checked by the service, which names them at the field (D-091).
IDLE = Field(description=f"Idle timeout in seconds ({MIN_IDLE_SECONDS} to {MAX_IDLE_SECONDS}).")


class IdentitySettingsBody(BaseModel):
    """Sessions per app, people creation, invitations and the password policy.

    Every field is optional: a field left out keeps its saved value, so each part of the screen
    saves only its own fields. Absolute: at least the idle timeout; at most 7 days for the
    console, 30 for the portal.
    """

    model_config = ConfigDict(extra="forbid")

    console_idle_seconds: Annotated[int | None, IDLE] = None
    console_absolute_seconds: int | None = Field(
        default=None, description="Absolute session length in seconds."
    )
    portal_idle_seconds: Annotated[int | None, IDLE] = None
    portal_absolute_seconds: int | None = Field(
        default=None, description="Absolute session length in seconds."
    )
    create_people_on_sign_in: bool | None = Field(
        default=None, description="A first sign-in creates the person as requester (REQ-SEC-013)."
    )
    invitation_valid_days: int | None = Field(
        default=None, description="How long an invitation link works (1 to 30 days)."
    )
    people_edit_contact: bool | None = Field(
        default=None, description="People change their own phone and mobile (REQ-PRT-013)."
    )
    # REQ-SEC-005: installation-wide; refused on multi-tenant installations.
    password_min_length: int | None = Field(default=None, description="8 to 64 characters.")
    password_upper: bool | None = Field(default=None, description="Needs an upper-case letter.")
    password_lower: bool | None = Field(default=None, description="Needs a lower-case letter.")
    password_digits: bool | None = Field(default=None, description="Needs a digit.")
    password_special: bool | None = Field(default=None, description="Needs a special character.")
    password_history: int | None = Field(
        default=None, description="The last N passwords are refused (0 to 24; 0 = none)."
    )
    password_expiry_days: int | None = Field(
        default=None, description="Days a password lasts (0 to 365; 0 = never expires)."
    )
    password_breached_check: bool | None = Field(
        default=None, description="Refuse passwords on the installation's breached list."
    )
    mfa_grace_days: int | None = Field(
        default=None, description="Days to set up MFA once it is required (0 to 30)."
    )
    people_may_create_keys: bool | None = Field(
        default=None, description="People may make API keys for themselves (REQ-SEC-037)."
    )
    allow_non_expiring_keys: bool | None = Field(
        default=None, description="API keys may be made without an expiry date (D-128)."
    )
    key_max_lifetime_days: int | None = Field(
        default=None, description="New keys last at most this long (1 to 366 days; REQ-SEC-037)."
    )
    keys_require_ip_range: bool | None = Field(
        default=None, description="New keys must name the addresses they may be used from."
    )
    key_unused_days: int | None = Field(
        default=None, description="Keys unused this long are listed to admins (7 to 365 days)."
    )
    preview_minutes: int | None = Field(
        default=None, ge=5, le=30, description="How long a portal preview lasts (PRT-032)."
    )
    preview_notice: bool | None = Field(
        default=None, description='People see "An admin previewed your view" (D-143).'
    )


class IdentitySettingsOut(BaseModel):
    """The settings and their version (0: never saved, the Appendix A defaults)."""

    console_idle_seconds: int
    console_absolute_seconds: int
    portal_idle_seconds: int
    portal_absolute_seconds: int
    create_people_on_sign_in: bool
    invitation_valid_days: int
    password_min_length: int
    password_upper: bool
    password_lower: bool
    password_digits: bool
    password_special: bool
    password_history: int
    password_expiry_days: int
    password_breached_check: bool
    mfa_grace_days: int
    people_edit_contact: bool
    people_may_create_keys: bool = Field(description="People may make API keys for themselves.")
    allow_non_expiring_keys: bool = Field(description="API keys may be made without an expiry.")
    key_max_lifetime_days: int = Field(description="New keys last at most this long (days).")
    keys_require_ip_range: bool = Field(description="New keys must have an IP range.")
    key_unused_days: int = Field(description="Keys unused this long are listed to admins.")
    preview_minutes: int = Field(default=15, description="How long a portal preview lasts.")
    preview_notice: bool = Field(
        default=True, description="People see that an admin previewed their view."
    )
    # REQ-SEC-047 (WP-057 S6b): the mobile app policy.
    mobile_allowed: bool = True
    mobile_refusal_message: dict[str, str] | None = Field(
        default=None, description="Plain text per language (en, ar, ur); none: the built-in."
    )
    mobile_mfa_required: bool = False
    mobile_device_unlock_required: bool = Field(
        default=False, description="Enforced by the app on the device, not by the server."
    )
    mobile_unlock_after_minutes: int = 5
    mobile_idle_seconds: int | None = Field(default=None, description="None: the web app's.")
    mobile_absolute_seconds: int | None = Field(default=None, description="None: the web app's.")
    mobile_clear_on_sign_out: bool = Field(
        default=True, description="Enforced by the app on the device, not by the server."
    )
    password_policy_editable: bool = Field(
        description="False on multi-tenant installations: the platform's policy applies."
    )
    password_policy_state: Literal["default", "applying", "applied", "failed"] = Field(
        description="default: never edited here; applying until written into Keycloak."
    )
    password_policy_error: str | None = Field(
        description="Why the policy was not applied (a code the screen explains)."
    )
    version: int = Field(description="Send back as If-Match.")


def _out(view: identity_settings.IdentitySettingsView, request: Request) -> IdentitySettingsOut:
    return IdentitySettingsOut(
        **view.__dict__, password_policy_editable=not _require_domain_proof(request)
    )


@router.get("/settings", summary="Sign-in settings")
async def get_settings(
    request: Request, session: TenantSession, subject: Manage
) -> IdentitySettingsOut:
    """The tenant's sign-in settings, or the defaults (version 0)."""
    del subject
    return _out(await identity_settings.get_identity_settings(session), request)


@router.put("/settings", summary="Save sign-in settings", dependencies=[RecentAuth])
async def put_settings(  # noqa: PLR0913, PLR0917 - FastAPI parameters: body, version, request, response, session, subject, audit note
    body: IdentitySettingsBody,
    version: ExpectedVersion,
    request: Request,
    response: Response,
    session: TenantSession,
    subject: Manage,
    note: Annotated[
        AuditNote, audited("identity.settings_changed", object_type="identity_settings")
    ],
) -> IdentitySettingsOut:
    """Save the fields sent; the others keep their values.

    Session limits apply to sessions begun from now on; people creation at once; the password
    policy once the worker has written it into Keycloak (`password_policy_state`).
    """
    current = await identity_settings.get_identity_settings(session)
    saved, details = await identity_settings.save_identity_settings(
        session,
        replace(current, **body.model_dump(exclude_none=True)),
        expected_version=version,
        multi_tenant=_require_domain_proof(request),
    )
    note.object_id = str(subject.tenant_id)
    note.details = details
    note.skip = not details
    set_etag(response, saved.version)
    return _out(saved, request)


class QuickSignInIn(BaseModel):
    """Turn the tenant's dev-only quick sign-in on or off (D-245)."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool


class QuickSignInOut(BaseModel):
    """The tenant's dev-only quick sign-in switch (D-245)."""

    enabled: bool
    qa_tenant: bool = Field(
        description="On the installation's list of QA (non-production) tenants."
    )
    version: int = Field(description="Send back as If-Match (0: never saved).")


def _quick_out(state: quick_sign_in_settings.QuickSignInState) -> QuickSignInOut:
    return QuickSignInOut(enabled=state.enabled, qa_tenant=state.qa_tenant, version=state.version)


def _dev_quick_settings(request: Request) -> Settings:
    """The settings, when the dev-only quick sign-in is on; else 404, as if no such page."""
    settings: Settings = request.app.state.settings
    if not settings.dev_quick_sign_in:
        raise NotFound
    return settings


@router.get(
    "/quick-sign-in",
    summary="Quick sign-in switch (dev stack only)",
    description="D-245: a QA tenant's own dev-only quick sign-in switch. 404 unless the "
    "installation runs the local dev stack with the quick sign-in on (never a customer install).",
)
async def get_quick_sign_in(
    request: Request, session: TenantSession, subject: Manage
) -> QuickSignInOut:
    """The tenant's quick sign-in switch (dev stack only; D-245)."""
    settings = _dev_quick_settings(request)
    return _quick_out(await quick_sign_in_settings.get_state(session, settings, subject.tenant_id))


@router.put(
    "/quick-sign-in",
    summary="Switch the quick sign-in (dev stack only)",
    description="D-245: on only for a tenant on the installation's QA list (else 422 "
    "`quick_sign_in_not_qa_tenant`); every switch audited. 404 outside the local dev stack.",
    dependencies=[RecentAuth],
)
async def put_quick_sign_in(  # noqa: PLR0913, PLR0917 - FastAPI parameters, explicit
    body: QuickSignInIn,
    version: ExpectedVersion,
    request: Request,
    response: Response,
    session: TenantSession,
    subject: Manage,
    note: Annotated[AuditNote, audited("identity.quick_sign_in_changed", object_type="tenant")],
) -> QuickSignInOut:
    """Switch it (dev stack only): on only for a tenant on the QA list (422), always audited."""
    settings = _dev_quick_settings(request)
    state, details = await quick_sign_in_settings.set_enabled(
        session, settings, enabled=body.enabled, expected_version=version
    )
    auth: AuthService | None = getattr(request.app.state, "auth", None)
    if details and not body.enabled and auth is not None:
        # Off: the personas' quick sign-in sessions end now (lane C's #1085 review), counted.
        people = await quick_sign_in_settings.persona_user_ids(session)
        details["sessions_ended"] = await auth.end_quick_sign_in_sessions(subject.tenant_id, people)
    note.object_id = str(subject.tenant_id)
    note.details = details
    note.skip = not details
    set_etag(response, state.version)
    return _quick_out(state)


class MobilePolicyIn(BaseModel):
    """The Mobile card's fields, all of them (REQ-SEC-047; WP-057 S6b)."""

    model_config = ConfigDict(extra="forbid")

    allowed: bool
    refusal_message: dict[Literal["en", "ar", "ur"], str] | None = None
    mfa_required: bool
    device_unlock_required: bool
    unlock_after_minutes: int
    idle_seconds: int | None = None
    absolute_seconds: int | None = None
    clear_on_sign_out: bool


@router.put("/settings/mobile", summary="Save the mobile app policy", dependencies=[RecentAuth])
async def put_mobile_policy(  # noqa: PLR0913, PLR0917 - FastAPI parameters
    body: MobilePolicyIn,
    version: ExpectedVersion,
    request: Request,
    response: Response,
    session: TenantSession,
    subject: Manage,
    note: Annotated[
        AuditNote, audited("identity.settings_changed", object_type="identity_settings")
    ],
) -> IdentitySettingsOut:
    """Only these fields change; a stale version is 409, never overwriting another card's."""
    saved, details = await identity_settings.save_mobile_policy(
        session,
        identity_settings.MobileChange(
            allowed=body.allowed,
            refusal_message=None
            if body.refusal_message is None
            else {str(k): v for k, v in body.refusal_message.items()},
            mfa_required=body.mfa_required,
            device_unlock_required=body.device_unlock_required,
            unlock_after_minutes=body.unlock_after_minutes,
            idle_seconds=body.idle_seconds,
            absolute_seconds=body.absolute_seconds,
            clear_on_sign_out=body.clear_on_sign_out,
        ),
        expected_version=version,
    )
    note.object_id = str(subject.tenant_id)
    note.details = details
    note.skip = not details
    changed = details.get("changed_fields")
    if isinstance(changed, list) and "mobile_allowed" in changed and not saved.mobile_allowed:
        # AC1: switched off, every mobile session of the tenant ends now, not at its expiry. After
        # the commit (lane B's #642 note): a mobile sign-in racing the save sees "off" by then,
        # and one that slipped in before is ended by the marker set after it.
        auth = getattr(request.app.state, "auth", None)
        if auth is not None:
            tenant = subject.tenant_id

            async def end_after_commit() -> None:
                await auth.end_mobile_sessions(tenant)

            after_commit(session, end_after_commit)
    set_etag(response, saved.version)
    return _out(saved, request)


# --- the sign-in log (REQ-AUD-015; WP-057 S1a) ---------------------------------------------------

ViewSignIns = Annotated[Subject, Depends(require_permission("identity.view_sign_ins"))]
_LOG_KEYS = (
    SortKey("occurred_at", SignInEvent.occurred_at, FieldType.DATETIME, descending=True),
    SortKey("id", SignInEvent.id, FieldType.UUID, descending=True),
)


class SignInEventOut(BaseModel):
    """One entry: codes the UI labels (outcome, reason, method, app, device), never raw text."""

    id: uuid.UUID
    occurred_at: datetime
    outcome: SignInOutcome
    reason: str | None
    method: SignInMethod
    app: SignInApp
    user_id: uuid.UUID | None
    ip: str | None
    device: str | None
    identity_provider: str | None
    place: PlaceOut | None = Field(
        default=None,
        description="Where the address is, approximately, read now (D-170); none once erased.",
    )


class SignInPersonOut(BaseModel):
    """A person the page names."""

    display_name: str
    email: str | None


class SignInLogPage(BaseModel):
    """A page of the log, newest first, and the people it names."""

    items: list[SignInEventOut]
    people: dict[str, SignInPersonOut]
    next_cursor: str | None


def _geo(request: Request) -> GeoIp:
    """The process's GeoIP reader (the sign-in service's), or one that answers nothing."""
    auth: AuthService | None = getattr(request.app.state, "auth", None)
    return auth.geo if auth is not None else GeoIp(None)


@router.get("/sign-ins", summary="The sign-in log")
async def get_sign_ins(  # noqa: PLR0913, PLR0917 - FastAPI query parameters of one list
    request: Request,
    session: TenantSession,
    subject: ViewSignIns,
    note: Annotated[
        AuditNote, audited("identity.sign_ins_viewed", object_type="identity_settings")
    ],
    outcome: Annotated[list[SignInOutcome] | None, Query()] = None,
    method: Annotated[list[SignInMethod] | None, Query()] = None,
    user_id: uuid.UUID | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    cursor: Annotated[str | None, Query(max_length=2048)] = None,
    limit: Annotated[int, Query(ge=1, le=sign_in_log.PAGE_MAX)] = 50,
) -> SignInLogPage:
    """Every sign-in event of the organisation, newest first (AC2: by outcome and time).

    Reading it is a read of personal data: each call is audited with its filters, never the
    rows (the coordinator).
    """
    note.object_id = str(subject.tenant_id)
    note.details = {
        "outcome": sorted(o.value for o in outcome or ()),
        "method": sorted(m.value for m in method or ()),
        "user_id": str(user_id) if user_id else None,
        "since": since.isoformat() if since else None,
        "until": until.isoformat() if until else None,
        "page": "next" if cursor else "first",
    }
    scope = CursorScope(
        endpoint="identity.sign_ins",
        tenant_id=subject.tenant_id,
        user_id=subject.user_id,
        sort="occurred_at.desc,id.desc",
        # The filters a cursor belongs to: the same list, never another one's page.
        filter_fingerprint=repr(
            (sorted(outcome or ()), sorted(method or ()), user_id, since, until, limit)
        ),
    )
    codec = get_cursor_codec(request)
    before = None
    if cursor is not None:
        at, last = codec.decode(cursor, scope, _LOG_KEYS)
        before = (at, last)
    rows = await sign_in_log.list_events(
        session,
        sign_in_log.LogFilter(
            outcomes=tuple(outcome or ()),
            methods=tuple(method or ()),
            user_id=user_id,
            since=since,
            until=until,
            before=before,
            limit=limit + 1,
        ),
    )
    more = len(rows) > limit
    rows = rows[:limit]
    named = {r.user_id for r in rows if r.user_id is not None}
    people = {
        str(person.id): SignInPersonOut(display_name=person.display_name, email=person.email)
        for person in await session.scalars(select(User).where(User.id.in_(named)))
    }
    # The place is read now from the stored address (never stored itself: erasing the address
    # erases the place), with today's site map and GeoIP file (D-170).
    networks = (await site_networks.get_site_map(session)).networks()
    geo = _geo(request)

    def place(ip: str | None) -> PlaceOut | None:
        found = place_of(ip, networks, geo.lookup) if ip is not None else None
        return None if found is None else PlaceOut.of(found.to_dict())

    last_row = rows[-1] if rows else None
    return SignInLogPage(
        items=[
            SignInEventOut(
                id=r.id,
                occurred_at=r.occurred_at,
                outcome=SignInOutcome(r.outcome),
                reason=r.reason,
                method=SignInMethod(r.method),
                app=SignInApp(r.app),
                user_id=r.user_id,
                ip=str(r.ip) if r.ip is not None else None,
                device=r.device,
                identity_provider=r.identity_provider,
                place=place(str(r.ip) if r.ip is not None else None),
            )
            for r in rows
        ],
        people=people,
        next_cursor=(
            codec.encode(scope, _LOG_KEYS, (last_row.occurred_at, last_row.id))
            if more and last_row is not None
            else None
        ),
    )


# --- single sign-on required and break-glass admins (REQ-SEC-009, REQ-SEC-026; WP-057 S1b) -------


class SsoPolicyBody(BaseModel):
    """For whom single sign-on is required, and whether SupportX asks its own MFA after it."""

    model_config = ConfigDict(extra="forbid")

    sso_required: SsoRequired
    sso_also_require_mfa: bool


class TenantAdminOut(BaseModel):
    """A tenant admin, who may be named a break-glass admin (with MFA set up)."""

    user_id: uuid.UUID
    display_name: str
    mfa_enrolled: bool
    break_glass: bool
    break_glass_ip_exempt: bool
    version: int


class SsoPolicyOut(BaseModel):
    """The policy, the tenant's admins with their break-glass marks, and the version."""

    sso_required: SsoRequired
    sso_also_require_mfa: bool
    break_glass_admins: int
    admins: list[TenantAdminOut]
    version: int


async def _policy_out(session: TenantSession, policy: break_glass.SsoPolicy) -> SsoPolicyOut:
    return SsoPolicyOut(
        sso_required=policy.required,
        sso_also_require_mfa=policy.also_require_mfa,
        break_glass_admins=await break_glass.active_break_glass(session),
        admins=[
            TenantAdminOut(
                user_id=a.user_id,
                display_name=a.display_name,
                mfa_enrolled=a.mfa_enrolled,
                break_glass=a.break_glass,
                break_glass_ip_exempt=a.ip_exempt,
                version=a.version,
            )
            for a in await break_glass.tenant_admins(session)
        ],
        version=policy.version,
    )


@router.get("/sso-policy", summary="Single sign-on policy")
async def get_sso_policy(
    response: Response, session: TenantSession, subject: Manage
) -> SsoPolicyOut:
    """Whether single sign-on is required, for whom, and MFA after it."""
    del subject
    policy = await break_glass.get_sso_policy(session)
    set_etag(response, policy.version)
    return await _policy_out(session, policy)


@router.put("/sso-policy", summary="Save the single sign-on policy", dependencies=[RecentAuth])
async def put_sso_policy(  # noqa: PLR0913, PLR0917 - FastAPI parameters
    body: SsoPolicyBody,
    version: ExpectedVersion,
    request: Request,
    response: Response,
    session: TenantSession,
    subject: Manage,
    note: Annotated[
        AuditNote, audited("identity.sso_policy_changed", object_type="identity_settings")
    ],
) -> SsoPolicyOut:
    """Save it. Requiring single sign-on needs an active break-glass admin first (AC2)."""
    saved, details = await break_glass.save_sso_policy(
        session,
        required=body.sso_required,
        also_require_mfa=body.sso_also_require_mfa,
        expected_version=version,
    )
    changed = details.get("changed_fields")
    if isinstance(changed, list) and "sso_also_require_mfa" in changed:
        # The tenant's own identity providers ask for SupportX's code after sign-in, or stop
        # (REQ-SEC-026). In the same request: if Keycloak refuses, the saved setting rolls back.
        await sso.apply_post_broker_flow(
            session, _admin(request), enabled=body.sso_also_require_mfa
        )
    note.object_id = str(subject.tenant_id)
    note.details = details
    note.skip = not details
    set_etag(response, saved.version)
    return await _policy_out(session, saved)


class BreakGlassBody(BaseModel):
    """Whether the person is a break-glass admin, and also outside the IP allow-lists."""

    model_config = ConfigDict(extra="forbid")

    break_glass: bool
    break_glass_ip_exempt: bool = False


class BreakGlassOut(BaseModel):
    """The person's marks and their record's version."""

    user_id: uuid.UUID
    break_glass: bool
    break_glass_ip_exempt: bool
    version: int


@router.put(
    "/break-glass/{user_id}",
    summary="Mark or unmark a break-glass admin",
    dependencies=[RecentAuth],
)
async def put_break_glass(  # noqa: PLR0913, PLR0917 - FastAPI parameters
    user_id: uuid.UUID,
    body: BreakGlassBody,
    version: ExpectedVersion,
    response: Response,
    session: TenantSession,
    subject: Manage,
    note: Annotated[AuditNote, audited("identity.break_glass_changed", object_type="user")],
) -> BreakGlassOut:
    """Only a tenant admin, for a tenant admin with MFA; never the last one while required."""
    state, details = await break_glass.set_break_glass(
        session,
        subject,
        user_id,
        break_glass=body.break_glass,
        ip_exempt=body.break_glass_ip_exempt,
        expected_version=version,
    )
    note.object_id = str(user_id)
    note.details = details
    note.skip = not details
    set_etag(response, state.version)
    return BreakGlassOut(
        user_id=state.user_id,
        break_glass=state.break_glass,
        break_glass_ip_exempt=state.ip_exempt,
        version=state.version,
    )


# --- IP allow-lists (REQ-SEC-034; WP-057 S1a) ---------------------------------------------------


class NetworkRulesBody(BaseModel):
    """The three lists, each in full (CIDR ranges or single addresses; empty = no restriction)."""

    model_config = ConfigDict(extra="forbid")

    console_ip_allow: list[str] = Field(max_length=200)
    portal_ip_allow: list[str] = Field(max_length=200)
    api_ip_allow: list[str] = Field(max_length=200)


class NetworkRulesOut(BaseModel):
    """The lists as saved, the address this request comes from (to add it), and the version."""

    console_ip_allow: list[str]
    portal_ip_allow: list[str]
    api_ip_allow: list[str]
    your_address: str | None
    version: int


def _rules_out(rules: network_rules.NetworkRules, request: Request) -> NetworkRulesOut:
    here = address_of(client_address(request))
    return NetworkRulesOut(
        console_ip_allow=list(rules.lists[NetworkApp.CONSOLE]),
        portal_ip_allow=list(rules.lists[NetworkApp.PORTAL]),
        api_ip_allow=list(rules.lists[NetworkApp.API]),
        your_address=str(here) if here is not None else None,
        version=rules.version,
    )


@router.get("/network-rules", summary="IP allow-lists")
async def get_network_rules(
    request: Request, response: Response, session: TenantSession, subject: Manage
) -> NetworkRulesOut:
    """Who may sign in to the console and the portal, and call the API, by address."""
    del subject
    rules = await network_rules.get_network_rules(session)
    set_etag(response, rules.version)
    return _rules_out(rules, request)


@router.put("/network-rules", summary="Save the IP allow-lists", dependencies=[RecentAuth])
async def put_network_rules(  # noqa: PLR0913, PLR0917 - FastAPI parameters: body, version, request, response, session, subject, audit note
    body: NetworkRulesBody,
    version: ExpectedVersion,
    request: Request,
    response: Response,
    session: TenantSession,
    subject: Manage,
    note: Annotated[
        AuditNote, audited("identity.network_rules_changed", object_type="identity_settings")
    ],
) -> NetworkRulesOut:
    """Save all three lists. Refused, at the list, when it would shut you out (AC2).

    Applies to sign-ins and tenant switches at once, and to signed-in sessions at their next
    refresh (within minutes).
    """
    saved, details = await network_rules.save_network_rules(
        session,
        {
            NetworkApp.CONSOLE: body.console_ip_allow,
            NetworkApp.PORTAL: body.portal_ip_allow,
            NetworkApp.API: body.api_ip_allow,
        },
        expected_version=version,
        admin_address=address_of(client_address(request)),
        via_api_key=api_keys.bearer(request.headers.get("authorization")) is not None,
    )
    note.object_id = str(subject.tenant_id)
    note.details = details
    note.skip = not details
    set_etag(response, saved.version)
    return _rules_out(saved, request)


class SiteNetworkIn(BaseModel):
    """One address range and the site it means."""

    model_config = ConfigDict(extra="forbid")

    network: str = Field(max_length=64, description="A range such as 10.1.0.0/16, or one address.")
    site_id: uuid.UUID


class SiteNetworksBody(BaseModel):
    """The whole list (replaces what is saved)."""

    model_config = ConfigDict(extra="forbid")

    entries: list[SiteNetworkIn] = Field(max_length=MAX_SITE_NETWORKS)


class SiteNetworksOut(BaseModel):
    """The ranges as saved, most specific first, and the settings version (If-Match)."""

    entries: list[SiteNetworkIn]
    version: int
    geoip_built_at: datetime | None = Field(
        description="When the installed place database was built (D-170), or null without one."
    )


def _site_map_out(saved: site_networks.SiteMap, request: Request) -> SiteNetworksOut:
    return SiteNetworksOut(
        entries=[SiteNetworkIn(network=net, site_id=site) for net, site in saved.entries],
        version=saved.version,
        geoip_built_at=_geo(request).built_at(),
    )


@router.get("/site-networks", summary="Address ranges mapped to sites")
async def get_site_networks(
    request: Request, response: Response, session: TenantSession, subject: Manage
) -> SiteNetworksOut:
    """Which site a sign-in from each range is shown at (D-170); the most specific range wins."""
    del subject
    saved = await site_networks.get_site_map(session)
    set_etag(response, saved.version)
    return _site_map_out(saved, request)


@router.put("/site-networks", summary="Save the address ranges mapped to sites")
async def put_site_networks(  # noqa: PLR0913, PLR0917 - FastAPI parameters: body, version, request, response, session, subject, audit note
    body: SiteNetworksBody,
    version: ExpectedVersion,
    request: Request,
    response: Response,
    session: TenantSession,
    subject: Manage,
    note: Annotated[
        AuditNote, audited("identity.site_networks_changed", object_type="identity_settings")
    ],
) -> SiteNetworksOut:
    """Replace the list. Sign-ins from now on show the site; earlier ones are read the same way."""
    saved, details = await site_networks.save_site_map(
        session,
        [(entry.network, entry.site_id) for entry in body.entries],
        expected_version=version,
    )
    note.object_id = str(subject.tenant_id)
    note.details = details
    note.skip = not details
    set_etag(response, saved.version)
    return _site_map_out(saved, request)


@router.post(
    "/settings/password-policy/apply",
    summary="Apply the password policy again",
    dependencies=[RecentAuth],
)
async def apply_password_policy(
    request: Request,
    session: TenantSession,
    subject: Manage,
    note: Annotated[
        AuditNote,
        audited("identity.password_policy_reapplied", object_type="identity_settings"),
    ],
) -> IdentitySettingsOut:
    """After `failed`: the worker writes the saved policy into Keycloak again."""
    saved = await identity_settings.apply_password_policy_again(
        session, multi_tenant=_require_domain_proof(request)
    )
    note.object_id = str(subject.tenant_id)
    return _out(saved, request)


# --- single sign-on (REQ-SEC-007, REQ-SEC-008) ----------------------------------------------------


def _admin(request: Request) -> IdentityAdmin | None:
    return getattr(request.app.state, "identity_admin", None)


def _fetch_allowance(request: Request) -> Allowance:
    """What a sign-in set-up's check may contact: the installation's list (audit #3).

    Plus loopback where `sso_fetch_allow_loopback` is set in the dev and test profiles (their
    test identity provider runs on the same machine).
    """
    settings = request.app.state.settings
    allowance = installation_allowance(settings)
    if settings.sso_fetch_allow_loopback and settings.profile in {"dev", "test"}:
        loopback = (ipaddress.ip_network("127.0.0.0/8"), ipaddress.ip_network("::1/128"))
        return Allowance(allowance.networks + loopback, allowance.hosts, allowance.ports)
    return allowance


def _require_domain_proof(request: Request) -> bool:
    return bool(request.app.state.settings.multi_tenant)


Admin = Annotated[IdentityAdmin | None, Depends(_admin)]
FetchAllowance = Annotated[Allowance, Depends(_fetch_allowance)]
RequireDomainProof = Annotated[bool, Depends(_require_domain_proof)]


class SsoMappingBody(BaseModel):
    """Which claim (OpenID Connect) or attribute (SAML) carries each field; empty = not used."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=1, max_length=300)
    first_name: str = Field(min_length=1, max_length=300)
    last_name: str = Field(min_length=1, max_length=300)
    department: str | None = Field(default=None, max_length=300)
    site: str | None = Field(default=None, max_length=300)


class SsoGroupsBody(BaseModel):
    """Following the provider's groups (WP-057 S5c-1b; OpenID Connect only)."""

    model_config = ConfigDict(extra="forbid")

    follow: bool
    claim: str = Field(
        default="groups", max_length=128, description="The token claim that lists the groups."
    )


class SsoBody(BaseModel):
    """A set-up.

    OpenID Connect: issuer, client ID and secret (write-only), scopes. SAML: the provider's
    metadata (text or URL), or its sign-in address and certificate.
    """

    model_config = ConfigDict(extra="forbid")

    preset: Literal["entra", "okta", "google", "oidc", "saml"]
    display_name: str = Field(description="Shown on the sign-in button.")
    domains: list[str] = Field(description="The email domains of the people who use it.")
    email_redirect: bool = Field(
        default=False, description="Once on, send people of these domains straight to it."
    )
    mapping: SsoMappingBody | None = None
    issuer: str | None = None
    client_id: str | None = None
    client_secret: str | None = Field(
        default=None, description="Write-only; leave out to keep the saved one."
    )
    scopes: str = sso_rules.DEFAULT_SCOPES
    metadata: str | None = Field(default=None, description="SAML metadata XML (write-only).")
    metadata_url: str | None = None
    sso_url: str | None = None
    slo_url: str | None = None
    certificate: str | None = None
    entity_id: str | None = None
    client_secret_expires_at: datetime | None = Field(
        default=None,
        description="OpenID Connect: when the client secret runs out (admins are told before).",
    )

    groups: SsoGroupsBody | None = Field(
        default=None, description="Follow the provider's groups; left out keeps the setting."
    )

    def values(self) -> sso.SsoInput:
        """The service's input."""
        data = self.model_dump(exclude={"mapping", "groups"})
        mapping = None if self.mapping is None else sso_rules.Mapping(**self.mapping.model_dump())
        groups = (
            None
            if self.groups is None
            else sso_rules.GroupsSetting(follow=self.groups.follow, claim=self.groups.claim)
        )
        return sso.SsoInput(**data, mapping=mapping, groups=groups)


class SsoCheckOut(BaseModel):
    """The last connection check."""

    ok: bool
    problems: list[str] = Field(description="Codes: labels `sso_check.<code>`.")
    checked_at: datetime
    certificate_not_after: datetime | None = None


class SsoOut(BaseModel):
    """A set-up as saved (never the secret)."""

    id: uuid.UUID
    protocol: Literal["oidc", "saml"]
    preset: Literal["entra", "okta", "google", "oidc", "saml"]
    display_name: str
    state: Literal["draft", "tested", "on", "off"]
    domains: list[str]
    email_redirect: bool
    settings: dict[str, Any] = Field(description="Connection settings shown again, and mapping.")
    last_check: SsoCheckOut | None
    tested_at: datetime | None
    switched_on_at: datetime | None
    service_provider_metadata_url: str = Field(
        description="SupportX's SAML metadata for this set-up (give it to the provider)."
    )
    redirect_uri: str = Field(description="Where the provider sends people back (OIDC).")
    client_secret_expires_at: datetime | None = Field(
        default=None, description="OpenID Connect: when the client secret runs out, if entered."
    )
    version: int


class SsoListOut(BaseModel):
    """The tenant's set-ups."""

    items: list[SsoOut]


def _sso_out(request: Request, view: sso.SsoView) -> SsoOut:
    issuer = (request.app.state.settings.oidc_issuer or "").rstrip("/")
    return SsoOut(
        id=view.id,
        protocol=view.protocol,  # type: ignore[arg-type]  # the column holds only these codes
        preset=view.preset,  # type: ignore[arg-type]  # idem
        display_name=view.display_name,
        state=view.state,  # type: ignore[arg-type]  # idem
        domains=view.domains,
        email_redirect=view.email_redirect,
        settings=view.settings,
        last_check=None if view.last_check is None else SsoCheckOut(**view.last_check),
        tested_at=view.tested_at,
        switched_on_at=view.switched_on_at,
        service_provider_metadata_url=issuer + view.service_provider_metadata_path,
        redirect_uri=f"{issuer}/broker/{view.alias}/endpoint",
        client_secret_expires_at=view.client_secret_expires_at,
        version=view.version,
    )


@router.get("/sso", summary="Single sign-on set-ups")
async def list_sso(request: Request, session: TenantSession, subject: Manage) -> SsoListOut:
    """Every set-up of the tenant, oldest first."""
    del subject
    return SsoListOut(items=[_sso_out(request, v) for v in await sso.list_providers(session)])


@router.post(
    "/sso",
    summary="Add a single sign-on set-up",
    status_code=status.HTTP_201_CREATED,
    response_model=SsoOut,
    responses={201: {"model": SsoOut, "description": "Created in draft (or replayed)."}},
    dependencies=[RecentAuth],
)
async def create_sso(  # noqa: PLR0913, PLR0917 - FastAPI parameters
    body: SsoBody,
    request: Request,
    session: TenantSession,
    subject: Manage,
    admin: Admin,
    allowance: FetchAllowance,
    require_domain_proof: RequireDomainProof,
    idempotency: Idempotency,
    note: Annotated[AuditNote, audited("sso.added", object_type="sso_provider")],
) -> Response:
    """Checked and saved in draft: test it, then switch it on."""
    del subject
    note.skip = True

    async def operation() -> Created:
        view = await sso.create_provider(
            session,
            admin,
            body.values(),
            allowance=allowance,
            require_domain_proof=require_domain_proof,
        )
        note.skip = False
        note.object_id = str(view.id)
        note.details = {"preset": view.preset, "domains": view.domains}
        return Created(_sso_out(request, view), {"ETag": f'"{view.version}"'})

    return await idempotency.run(body, operation)


@router.get("/sso/{provider_id}", summary="One single sign-on set-up")
async def get_sso(
    provider_id: uuid.UUID,
    request: Request,
    session: TenantSession,
    subject: Manage,
    response: Response,
) -> SsoOut:
    """The set-up, with its last check."""
    del subject
    view = await sso.get_provider(session, provider_id)
    set_etag(response, view.version)
    return _sso_out(request, view)


@router.put(
    "/sso/{provider_id}",
    summary="Change a single sign-on set-up",
    dependencies=[RecentAuth],
)
async def update_sso(  # noqa: PLR0913, PLR0917 - FastAPI parameters
    provider_id: uuid.UUID,
    body: SsoBody,
    version: ExpectedVersion,
    request: Request,
    response: Response,
    session: TenantSession,
    subject: Manage,
    admin: Admin,
    allowance: FetchAllowance,
    require_domain_proof: RequireDomainProof,
    note: Annotated[
        AuditNote,
        audited("sso.updated", object_type="sso_provider", object_param="provider_id"),
    ],
) -> SsoOut:
    """A connection change sends it back to draft (an "on" set-up: switch it off first)."""
    del subject
    # Which IdP groups grant access is sensitive (lane B, S5c-1b): the entry names the change.
    before = (await sso.get_provider(session, provider_id)).settings.get("groups") or {}
    view = await sso.update_provider(
        session,
        admin,
        provider_id,
        body.values(),
        expected_version=version,
        allowance=allowance,
        require_domain_proof=require_domain_proof,
    )
    after = view.settings.get("groups") or {}
    if after != before:
        note.details = {
            "groups_follow.before": bool(before.get("follow")),
            "groups_follow.after": bool(after.get("follow")),
            "groups_claim.before": before.get("claim"),
            "groups_claim.after": after.get("claim"),
        }
    set_etag(response, view.version)
    return _sso_out(request, view)


@router.post(
    "/sso/{provider_id}/switch-on",
    summary="Switch a single sign-on set-up on",
    dependencies=[
        RecentAuth,
        audited("sso.switched_on", object_type="sso_provider", object_param="provider_id"),
    ],
)
async def switch_on(  # noqa: PLR0913, PLR0917 - FastAPI parameters
    provider_id: uuid.UUID,
    version: ExpectedVersion,
    request: Request,
    response: Response,
    session: TenantSession,
    subject: Manage,
    admin: Admin,
) -> SsoOut:
    """Shown on the tenant's sign-in page (needs a passed test since the last change)."""
    del subject
    view = await sso.switch_provider(session, admin, provider_id, on=True, expected_version=version)
    set_etag(response, view.version)
    return _sso_out(request, view)


@router.post(
    "/sso/{provider_id}/switch-off",
    summary="Switch a single sign-on set-up off",
    dependencies=[
        RecentAuth,
        audited("sso.switched_off", object_type="sso_provider", object_param="provider_id"),
    ],
)
async def switch_off(  # noqa: PLR0913, PLR0917 - FastAPI parameters
    provider_id: uuid.UUID,
    version: ExpectedVersion,
    request: Request,
    response: Response,
    session: TenantSession,
    subject: Manage,
    admin: Admin,
) -> SsoOut:
    """Nobody signs in through it until it is switched on again."""
    del subject
    view = await sso.switch_provider(
        session, admin, provider_id, on=False, expected_version=version
    )
    set_etag(response, view.version)
    return _sso_out(request, view)


@router.delete(
    "/sso/{provider_id}",
    summary="Remove a single sign-on set-up",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        RecentAuth,
        audited("sso.removed", object_type="sso_provider", object_param="provider_id"),
    ],
)
async def remove_sso(
    provider_id: uuid.UUID,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Manage,
    admin: Admin,
) -> Response:
    """Deletes it in Keycloak; the email domains only it claimed are given back."""
    del subject
    await sso.remove_provider(session, admin, provider_id, expected_version=version)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class SsoTestStartedOut(BaseModel):
    """Open `url` in a pop-up; poll the result with `test_id`."""

    test_id: str
    url: str


class SsoTestIdentityOut(BaseModel):
    """What the provider sent for the person who signed in."""

    email: str | None
    name: str | None
    department: str | None = None
    site: str | None = None


class SsoTestResultOut(BaseModel):
    """pending, passed or failed (`reason`: labels `sso_test.<reason>`)."""

    status: Literal["pending", "passed", "failed"]
    reason: str | None
    identity: SsoTestIdentityOut | None


@router.post("/sso/{provider_id}/tests", summary="Start a test sign-in")
async def start_test(
    provider_id: uuid.UUID, request: Request, session: TenantSession, subject: Manage
) -> SsoTestStartedOut:
    """No session and no person are created by the test; the tested sign-in ends at once."""
    auth = getattr(request.app.state, "auth", None)
    if auth is None or _admin(request) is None:
        raise IdentityAdminNotConfigured
    view = await sso.test_target(session, provider_id)
    tenant = await get_current_tenant(session)
    started = await sso_test.start(
        auth,
        tenant_id=subject.tenant_id,
        slug=tenant.slug,
        admin_user_id=subject.user_id,
        provider_id=view.id,
        alias=view.alias,
    )
    return SsoTestStartedOut(test_id=started.test_id, url=started.url)


@router.get("/sso/{provider_id}/tests/{test_id}", summary="Result of a test sign-in")
async def test_result(
    provider_id: uuid.UUID, test_id: str, request: Request, subject: Manage
) -> SsoTestResultOut:
    """Pending until the pop-up comes back (or the provider's answer is refused)."""
    auth = getattr(request.app.state, "auth", None)
    if auth is None:
        raise IdentityAdminNotConfigured
    found = await sso_test.result(
        auth, test_id, tenant_id=subject.tenant_id, provider_id=provider_id
    )
    return SsoTestResultOut.model_validate(found)


# --- invitations and password resets (REQ-SEC-006, REQ-SEC-018..020; D-099) ---------------------

ManagePeople = Annotated[Subject, Depends(require_permission("users.manage"))]


class InvitationIn(BaseModel):
    """Who to invite: a person the tenant knows who has not signed in yet (WP-021)."""

    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID


class InvitationOut(BaseModel):
    """An invitation (`expired`: pending past its expiry; ask for a new one)."""

    id: uuid.UUID
    user_id: uuid.UUID
    email: str
    status: Literal["pending", "accepted", "expired", "revoked"]
    delivery: Literal["email", "existing_account", "link"] = Field(
        description=(
            "existing_account: they already have a password and can sign in now. link: no mail"
            " is set up, so an admin copies a single-use link to them (REQ-SEC-021)."
        )
    )
    sent_at: datetime
    expires_at: datetime
    accepted_at: datetime | None
    sends: int
    earlier_links_work: bool = Field(
        description="Links e-mailed earlier still work until they expire (shown on screen)."
    )
    version: int


class InvitationListOut(BaseModel):
    """The tenant's invitations, newest first."""

    items: list[InvitationOut]


def _invitation_out(view: invitations.InvitationView) -> InvitationOut:
    return InvitationOut(**view.__dict__)


@router.get("/invitations", summary="Invitations")
async def list_invitations(
    session: TenantSession, subject: ManagePeople, user_id: uuid.UUID | None = None
) -> InvitationListOut:
    """Who was invited, when, until when, and what became of it: the newest 200, or one's."""
    del subject
    found = await invitations.list_invitations(session, user_id=user_id)
    return InvitationListOut(items=[_invitation_out(v) for v in found])


@router.post(
    "/invitations",
    summary="Invite a person",
    status_code=status.HTTP_201_CREATED,
    response_model=InvitationOut,
    responses={201: {"model": InvitationOut, "description": "Sent (or replayed)."}},
)
async def create_invitation(  # noqa: PLR0913, PLR0917 - FastAPI parameters
    body: InvitationIn,
    request: Request,
    session: TenantSession,
    subject: ManagePeople,
    admin: Admin,
    idempotency: Idempotency,
    note: Annotated[AuditNote, audited("invitation.sent", object_type="invitation")],
) -> Response:
    """Keycloak sends the set-password e-mail from the tenant's sender, in the person's language."""
    del subject
    note.skip = True

    async def operation() -> Created:
        view = await invitations.invite(session, request.app.state.settings, admin, body.user_id)
        note.skip = False
        note.object_id = str(view.id)
        note.details = {"user_id": str(view.user_id), "delivery": view.delivery}
        return Created(_invitation_out(view), {"ETag": f'"{view.version}"'})

    return await idempotency.run(body, operation)


@router.post(
    "/invitations/{invitation_id}/resend",
    summary="Send an invitation again",
    dependencies=[
        audited("invitation.resent", object_type="invitation", object_param="invitation_id")
    ],
)
async def resend_invitation(  # noqa: PLR0913, PLR0917 - FastAPI parameters
    invitation_id: uuid.UUID,
    version: ExpectedVersion,
    request: Request,
    response: Response,
    session: TenantSession,
    subject: ManagePeople,
    admin: Admin,
) -> InvitationOut:
    """A new e-mail and a new expiry."""
    del subject
    view = await invitations.resend(
        session, request.app.state.settings, admin, invitation_id, expected_version=version
    )
    set_etag(response, view.version)
    return _invitation_out(view)


class InviteLinkOut(BaseModel):
    """A single-use invite link, shown once (REQ-SEC-021): never stored, never shown again."""

    link: str = Field(description="The page to open, the token in its fragment (never sent).")
    expires_at: datetime


@router.post(
    "/invitations/{invitation_id}/link",
    summary="Copy a single-use invite link (no mail set up)",
    dependencies=[
        RecentAuth,
        Depends(rate_limit("invite_link")),
        audited("invitation.link_copied", object_type="invitation", object_param="invitation_id"),
    ],
)
async def copy_invite_link(  # noqa: PLR0913, PLR0917 - FastAPI parameters
    invitation_id: uuid.UUID,
    version: ExpectedVersion,
    request: Request,
    response: Response,
    session: TenantSession,
    subject: ManagePeople,
) -> InviteLinkOut:
    """For an installation with no outgoing mail: a link the admin passes on themselves.

    The token is 32 random bytes, in the link's fragment only (a browser never sends that
    part, so no server or proxy logs it); SupportX keeps only its SHA-256. Each copy replaces
    the last. It works until the invitation expires, at most 7 days from this copy, once.
    """
    del subject
    copied = await invitations.copy_link(
        session,
        request.app.state.settings,
        invitation_id,
        expected_version=version,
        now=datetime.now(UTC),
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["ETag"] = f'"{version + 1}"'
    return InviteLinkOut(link=copied.link, expires_at=copied.expires_at)


@router.post(
    "/invitations/{invitation_id}/revoke",
    summary="Revoke an invitation",
    dependencies=[
        audited("invitation.revoked", object_type="invitation", object_param="invitation_id")
    ],
)
async def revoke_invitation(  # noqa: PLR0913, PLR0917 - FastAPI parameters
    invitation_id: uuid.UUID,
    version: ExpectedVersion,
    response: Response,
    session: TenantSession,
    subject: ManagePeople,
    admin: Admin,
) -> InvitationOut:
    """Its link stops working at once (REQ-SEC-020 AC2)."""
    del subject
    view = await invitations.revoke(session, admin, invitation_id, expected_version=version)
    set_etag(response, view.version)
    return _invitation_out(view)


@router.post(
    "/people/{user_id}/require-new-password",
    summary="Require a new password at the next sign-in",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        audited("user.password_reset_forced", object_type="user", object_param="user_id")
    ],
)
async def require_new_password(
    user_id: uuid.UUID,
    request: Request,
    session: TenantSession,
    subject: ManagePeople,
    admin: Admin,
) -> Response:
    """The person sets a new password at their next sign-in; their sessions end now (SEC-006)."""
    person = await password_reset.signed_in_subject(session, user_id)
    await password_reset.force_reset(admin, person)
    auth = getattr(request.app.state, "auth", None)
    if auth is not None:
        await auth.end_sessions(subject.tenant_id, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- a person's signed-in sessions (ADR-044 item 5) --------------------------------------------


async def _person_auth(request: Request, session: TenantSession, user_id: uuid.UUID) -> AuthService:
    """The auth service, after checking the person is in this tenant (404 otherwise)."""
    person = await session.get(User, user_id)
    if person is None or person.deleted_at is not None:
        raise NotFound(code="user_not_found")
    auth: AuthService | None = getattr(request.app.state, "auth", None)
    if auth is None:
        raise IdentityAdminNotConfigured
    return auth


@router.get("/people/{user_id}/sessions", summary="A person's signed-in browsers and devices")
async def person_sessions(
    user_id: uuid.UUID, request: Request, session: TenantSession, subject: ManagePeople
) -> list[ListedSessionOut]:
    """Every session the person has open in this organisation, most recently used first."""
    auth = await _person_auth(request, session, user_id)
    # Where each session signed in: tenant admins only (lane B's WP-057 S2a condition).
    rows = await auth.listed_sessions(subject.tenant_id, user_id)
    return listed_out(rows, show_where=subject.is_tenant_admin)


@router.delete(
    "/people/{user_id}/sessions/{listed_id}",
    summary="Sign a person out of one browser or device",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[audited("session.ended", object_type="user", object_param="user_id")],
)
async def end_person_session(
    user_id: uuid.UUID,
    listed_id: str,
    request: Request,
    session: TenantSession,
    subject: ManagePeople,
) -> Response:
    """That session ends at once (a lost phone); 404 when it already ended."""
    auth = await _person_auth(request, session, user_id)
    if not await auth.end_listed_session(subject.tenant_id, user_id, listed_id):
        raise NotFound(code="session_not_found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- MFA policy and reset (WP-039 session 3; REQ-SEC-022, 024, 025) -------------------------------


class MfaRoleOut(BaseModel):
    """A role's MFA mode and how many of its holders have set MFA up."""

    role_id: uuid.UUID
    key: str | None = Field(description="System roles: their key (labelled); custom: null.")
    name: str
    mode: Literal["off", "optional", "required"]
    is_default: bool = Field(description="Still the Appendix A default (never saved).")
    holders: int
    enrolled: int
    version: int = Field(description="Send back as If-Match (0: never saved).")


class MfaPolicyOut(BaseModel):
    """Every role's mode; the grace period is `mfa_grace_days` of the sign-in settings."""

    grace_days: int
    roles: list[MfaRoleOut]


class MfaRoleIn(BaseModel):
    """A role's MFA mode."""

    model_config = ConfigDict(extra="forbid")

    mode: str = Field(description="off, optional or required.")


def _mfa_role_out(policy: mfa.RolePolicy) -> MfaRoleOut:
    return MfaRoleOut(**policy.__dict__)


@router.get("/mfa", summary="MFA policy")
async def get_mfa_policy(session: TenantSession, subject: Manage) -> MfaPolicyOut:
    """Every role's MFA mode with its enrolment counts (REQ-SEC-024 AC3)."""
    del subject
    roles = [_mfa_role_out(p) for p in await mfa.list_policies(session)]
    return MfaPolicyOut(grace_days=await mfa.grace_days(session), roles=roles)


@router.put("/mfa/roles/{role_id}", summary="Set a role's MFA mode", dependencies=[RecentAuth])
async def put_mfa_role(  # noqa: PLR0913, PLR0917 - FastAPI parameters
    role_id: uuid.UUID,
    body: MfaRoleIn,
    version: ExpectedVersion,
    response: Response,
    session: TenantSession,
    subject: Manage,
    note: Annotated[AuditNote, audited("identity.mfa_policy_changed", object_type="role")],
) -> MfaRoleOut:
    """Off, optional or required for everyone holding the role; holders' grace starts now."""
    saved, before = await mfa.set_policy(session, role_id, body.mode, expected_version=version)
    note.object_id = str(role_id)
    note.details = {"mode.before": before, "mode.after": saved.mode}
    note.skip = before == saved.mode
    del subject
    set_etag(response, saved.version)
    return _mfa_role_out(saved)


@router.post(
    "/people/{user_id}/reset-mfa",
    summary="Reset a person's MFA",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        RecentAuth,
        audited("user.mfa_reset", object_type="user", object_param="user_id"),
    ],
)
async def reset_mfa(
    user_id: uuid.UUID,
    request: Request,
    session: TenantSession,
    subject: Manage,
    admin: Admin,
) -> Response:
    """Remove their authenticator and recovery codes; they enrol again (never your own)."""
    person = await mfa.reset(session, admin, user_id, actor_id=subject.user_id)
    await mfa.notify_reset(session, request.app.state.settings, person)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- the tenant's sign-in addresses (#579 part 2, D-190) ----------------------------------------

# The organization domain screen's own right: who manages the addresses sees their state.
ManageAddresses = Annotated[Subject, Depends(require_permission("branding.manage"))]


class SignInAddressesOut(BaseModel):
    """Whether the tenant's addresses are registered for sign-in (codes only, never hosts)."""

    state: Literal["pending", "registered", "failed", "refused", "drift"] = Field(
        description="`pending` until the next registration run (at most a few minutes)."
    )
    failing: bool = Field(description="Several runs in a row have failed (an administrator acts).")
    last_run_at: datetime | None


@router.get("/sign-in-addresses", summary="Your sign-in addresses' registration state")
async def sign_in_addresses(session: TenantSession, subject: ManageAddresses) -> SignInAddressesOut:
    """Live: `identity.sign_in_addresses_changed` on the tenant channel when the state moves."""
    del subject
    found = await client_addresses.state_of(session)
    if found is None:  # nothing asked of the job yet: the subdomain alone, registered at deploy
        return SignInAddressesOut(state="registered", failing=False, last_run_at=None)
    state = cast("Literal['pending', 'registered', 'failed', 'refused', 'drift']", found.outcome)
    return SignInAddressesOut(
        state=state,
        failing=found.failures >= FAILING_AFTER,
        last_run_at=found.last_run_at,
    )
