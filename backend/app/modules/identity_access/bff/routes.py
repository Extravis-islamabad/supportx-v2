"""BFF endpoints under /api/v1/auth (D-009). Tokens never leave the server."""

import uuid
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Annotated, Any, Literal
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from starlette.background import BackgroundTask

from app.core.authorization import Scope, public_route
from app.core.entitlements import entitlement_exempt
from app.core.errors import (
    BadRequest,
    NotFound,
    PermissionDenied,
    RateLimited,
    ServiceUnavailable,
    Unauthenticated,
    app_error_response,
)
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules.audit import RequestFacts, record, record_alone
from app.modules.identity_access.api.sessions import ListedSessionOut, listed_out
from app.modules.identity_access.bff.cookies import (
    clear_login_cookie,
    clear_session_cookie,
    login_cookie_name,
    set_login_cookie,
    set_session_cookie,
)
from app.modules.identity_access.domain import quick_sign_in as quick
from app.modules.identity_access.domain.identity import (
    DEFAULT_TEXT_SCALE,
    Digits,
    FormDensity,
    NavLayout,
    ThemeMode,
    TimeFormat,
    UrduScript,
    UserType,
    WeekStart,
)
from app.modules.identity_access.domain.mobile import (
    MOBILE_NOT_ALLOWED,
    SESSION_HEADER,
    MobileStart,
    app_return,
    clean_message,
    valid_app_version,
    valid_challenge,
)
from app.modules.identity_access.domain.session import Session
from app.modules.identity_access.domain.support_grants import SUPPORT_USER_TYPE
from app.modules.identity_access.infra.models import SupportGrant, User, UserPreview
from app.modules.identity_access.infra.oidc import IdentityProviderUnavailable
from app.modules.identity_access.service import confirm as confirm_service
from app.modules.identity_access.service import identity_settings, previews, sso
from app.modules.identity_access.service import mfa as mfa_service
from app.modules.identity_access.service import password_reset as password_reset_service
from app.modules.identity_access.service.auth import (
    LOGIN_STATE_TTL,
    SIGN_IN_UNAVAILABLE,
    AccountAction,
    Attempt,
    AuthService,
    EnrolFirst,
    LoginAddress,
    LoginFailure,
    LoginResult,
    LoginStarted,
    PortalInstead,
    access_source_of,
    sign_in_unavailable,
)
from app.modules.identity_access.service.confirm import ConfirmFinished
from app.modules.identity_access.service.sso_test import TestFinished
from app.modules.identity_access.service.users import requester_only
from app.modules.organization import (
    RegionalDefaults,
    offered_languages,
    regional_defaults,
    tenant_for_host,
)
from app.shared.api.ratelimit import AddressLimit, client_address, ip_rate_limit, rate_limit
from app.shared.history import CLIENT_HEADER
from app.shared.realtime import (
    CENTRIFUGO_STATE,
    SESSION_ENDED,
    CentrifugoClient,
    CentrifugoError,
    realtime_user,
)

if TYPE_CHECKING:
    from app.core.config import Settings
    from app.core.database import Database
    from app.modules.identity_access.infra.keycloak_admin import IdentityAdmin
    from app.modules.identity_access.infra.store import SessionStore
    from app.modules.identity_access.service.policy import PolicyService

router = APIRouter(prefix="/auth", tags=["auth"])
log = get_logger(__name__)

# Per client address (audit row 14). Generous on purpose: an office behind one NAT address signs
# many people in at nine, and a sign-in is one /login and one /callback (two of each with an MFA
# enrolment or the console-to-portal hand-off). They stop scripted floods, which would otherwise
# fill Valkey with login states and hammer Keycloak. Fail closed: with Valkey down the sign-in
# could not work anyway (its state lives there), so 503 `sign_in_unavailable`, never unlimited.
LOGINS_PER_ADDRESS = 60  # a minute
CALLBACKS_PER_ADDRESS = 60  # a minute
BREAK_GLASS_PER_ADDRESS = 10  # a minute: far below a normal sign-in's budget
_BREAK_GLASS_LIMIT = ip_rate_limit(
    "auth_break_glass", BREAK_GLASS_PER_ADDRESS, fail_closed_code=SIGN_IN_UNAVAILABLE, defer=True
)
LoginLimit = Annotated[
    AddressLimit,
    Depends(
        ip_rate_limit(
            "auth_login", LOGINS_PER_ADDRESS, fail_closed_code=SIGN_IN_UNAVAILABLE, defer=True
        )
    ),
]
CallbackLimit = Annotated[
    AddressLimit,
    Depends(
        ip_rate_limit(
            "auth_callback",
            CALLBACKS_PER_ADDRESS,
            fail_closed_code=SIGN_IN_UNAVAILABLE,
            defer=True,
        )
    ),
]


def get_auth(request: Request) -> AuthService:
    """The process AuthService; 503 `auth_not_configured` when login is not set up."""
    service: AuthService | None = getattr(request.app.state, "auth", None)
    if service is None:
        raise ServiceUnavailable(code="auth_not_configured")
    return service


Auth = Annotated[AuthService, Depends(get_auth)]


async def current_session(request: Request, auth: Auth) -> tuple[str, Session]:
    """The request's valid session (CSRF-checked for state-changing methods) or 401."""
    found = await auth.session_for(request)
    if found is None:
        raise Unauthenticated
    return found


CurrentSession = Annotated[tuple[str, Session], Depends(current_session)]


class UserOut(BaseModel):
    """The logged-in user (in the active tenant). `roles`: SupportX role keys."""

    id: uuid.UUID
    email: str
    display_name: str
    locale: Literal["en", "ar", "ur"] = Field(
        description="UI language: the one picked in the app, else the identity provider's."
    )
    user_type: UserType
    roles: list[str]
    nav_layout: NavLayout = Field(
        default=NavLayout.SIDE, description="The user's navigation layout preference."
    )
    form_density: FormDensity = Field(
        default=FormDensity.COMFORTABLE, description="The user's record form layout preference."
    )
    time_zone: str | None = Field(
        default=None,
        description="Time zone (IANA): the person's own, else their site's, else the tenant's.",
    )
    # WP-042 (REQ-ADM-058, 059, 062): what to apply, the person's choice or else the default
    # read now; `chosen` lists the ones the person set themselves (the rest follow the default).
    theme_mode: ThemeMode | None = Field(
        default=None, description="Null: not chosen, the browser decides."
    )
    text_scale: int = Field(default=DEFAULT_TEXT_SCALE, description="Text size in percent.")
    week_start: WeekStart = Field(default="monday", description="First day of the week.")
    # A pattern shown as written (dd/mm/yyyy), not a code with a label: a plain string.
    date_format: str = Field(default="dd/mm/yyyy", description="How dates are written.")
    time_format: TimeFormat = Field(default="24h", description="12 or 24 hours.")
    digits: Digits = Field(default="western", description="Digits on screen (D-135).")
    urdu_script: UrduScript = Field(default="naskh", description="How Urdu is set (D-137).")
    chosen: list[str] = Field(
        default_factory=list, description="The preferences the person set (not defaults)."
    )
    # QA-BID-006 (Haider: H1): the top bar names the person's job, as their profile says
    # ("Finance controller"), else their most senior built-in role. Profile data: here only,
    # never in a realtime payload or a log.
    job_title: str | None = Field(
        default=None, description="The job title on the person's profile; null when none."
    )


# Preferences a person may leave to the default (WP-042): applied at read time, never copied.
_PERSONAL = (
    "theme_mode",
    "text_scale",
    "week_start",
    "date_format",
    "time_format",
    "digits",
    "urdu_script",
)
# Their `chosen` entries too: NULL since 0071 means the default (side bar, comfortable).
_LAYOUT = ("nav_layout", "form_density")


def _personal(row: Any, regional: RegionalDefaults) -> dict[str, Any]:  # noqa: ANN401 - a Row
    """The time zone, theme, text size and formats to apply, and which the person chose."""
    own: dict[str, Any] = {} if row is None else {n: getattr(row, n) for n in _PERSONAL}
    own["time_zone"] = row.time_zone if row is not None else None
    defaults = {
        "theme_mode": None,
        "text_scale": DEFAULT_TEXT_SCALE,
        "week_start": regional.week_start,
        "date_format": regional.date_format,
        "time_format": regional.time_format,
        "digits": "western",
        "urdu_script": "naskh",
        "time_zone": regional.time_zone,
    }
    applied = {n: own[n] if own.get(n) is not None else d for n, d in defaults.items()}
    layout = {} if row is None else {n: getattr(row, n) for n in _LAYOUT}
    applied["chosen"] = sorted(n for n, v in {**own, **layout}.items() if v is not None)
    return applied


class TenantOut(BaseModel):
    """A tenant the user belongs to."""

    id: uuid.UUID
    name: str


class EffectivePermission(BaseModel):
    """A permission the user holds (WP-016), for showing and hiding UI. The server enforces it."""

    key: str
    scope: Scope = Field(description="The broadest scope held.")
    scopes: list[Scope]
    conditional: bool = Field(description="Some grants only apply to records matching a rule.")


class SupportSessionOut(BaseModel):
    """What the console's support banner needs: the grant, its level and its end. No contact."""

    grant_id: uuid.UUID
    access: Literal["view", "view_and_change"]
    ends_at: datetime
    contacts_masked: bool = Field(
        description="People's e-mail addresses and phones are withheld (always, D-180)."
    )
    names_masked: bool = Field(
        default=False, description="People's names are withheld too (the grant's tick, D-180)."
    )


class PreviewPersonOut(BaseModel):
    """Whom the portal is previewed as (PRT-032): id and display name only."""

    id: uuid.UUID
    display_name: str


class MePreviewOut(BaseModel):
    """The preview this portal tab runs (PRT-032): `user` and `permissions` are the person's."""

    id: uuid.UUID
    ends_at: datetime
    person: PreviewPersonOut


class MeResponse(BaseModel):
    """Session summary for the UI.

    `csrf_token` must be sent as X-CSRF-Token on every POST/PUT/PATCH/DELETE; it is tied to this
    session and changes when the session does. `user.roles` are the user's SupportX role keys
    (D-029: SupportX, not Keycloak, decides access); `permissions` their effective permissions.
    """

    user: UserOut
    tenant: TenantOut
    tenants: list[TenantOut]
    csrf_token: str
    permissions: list[EffectivePermission] = Field(default_factory=list)
    support: SupportSessionOut | None = Field(
        default=None,
        description="A vendor support session's grant (WP-057 S4c-3); null for everyone else.",
    )
    idle_timeout_seconds: int | None = Field(
        default=None,
        description="Signed out after this long without activity (warned 2 minutes ahead).",
    )
    mfa_due_at: datetime | None = Field(
        default=None,
        description="MFA is required here and not set up yet: set it up by then (a reminder).",
    )
    demo_session: bool = Field(
        default=False,
        description="D-245: signed in through the dev-only quick sign-in (a QA tenant's demo "
        "persona); the console and portal show a Demo session tag.",
    )
    preview: MePreviewOut | None = Field(
        default=None,
        description="A portal preview (PRT-032, with X-SupportX-Preview): `user` (id, name, "
        "type, roles) and `permissions` are then the person's; the session's own fields (CSRF "
        "token, limits) stay the admin's. Null otherwise.",
    )


class SwitchTenantRequest(BaseModel):
    """Which of the user's tenants to make active."""

    tenant_id: uuid.UUID


@router.get(
    "/login",
    summary="Start login",
    status_code=status.HTTP_302_FOUND,
    response_class=RedirectResponse,
)
@entitlement_exempt
@public_route
async def login(  # noqa: PLR0913, PLR0917 - FastAPI query parameters of one sign-in
    request: Request,
    auth: Auth,
    limited: LoginLimit,
    app: Annotated[Literal["console", "portal"], Query()] = "console",
    return_to: Annotated[str | None, Query(alias="returnTo", max_length=2048)] = None,
    mobile_challenge: Annotated[str | None, Query(max_length=43)] = None,
    mobile_platform: Annotated[Literal["ios", "android"] | None, Query()] = None,
    mobile_version: Annotated[str | None, Query(max_length=24)] = None,
) -> Response:
    """Redirect the browser to Keycloak (authorization code + PKCE, state, nonce).

    `returnTo` must be a same-origin relative path; anything else lands on `/`. On a tenant's
    own address (subdomain or verified custom domain) the sign-in is for that tenant (WP-017).

    `mobile_challenge` (ADR-044): the mobile app's S256 challenge (base64url SHA-256 of a
    random verifier the app keeps). The sign-in then ends in the app with a one-time code on its
    verified return link. `mobile_platform` and `mobile_version` name the phone in the person's
    session list (ADR-044 item 5); they are ignored without a challenge.
    """
    if limited.refusal is not None:  # too many sign-ins from this address, or Valkey is down
        mobile_return = auth.settings.mobile_redirect_uri if mobile_challenge else None
        address = await _address(request)
        origin = auth.origin(app, address.host) if address is not None else None
        failure = LoginFailure(app, limited.refusal, origin, mobile_return=mobile_return)
        return await _failure_response(request, auth, failure)
    mobile: MobileStart | None = None
    if mobile_challenge is not None:
        if not valid_challenge(mobile_challenge):
            raise BadRequest(code="invalid_mobile_challenge")
        version = mobile_version if mobile_version and valid_app_version(mobile_version) else None
        mobile = MobileStart(mobile_challenge, mobile_platform, version)
    # This browser still holds a session cookie whose session is gone (timed out or ended):
    # Keycloak's own session must not sign it back in without the password (REQ-SEC-029).
    previous = request.cookies.get(auth.cookie_name)
    timed_out = previous is not None and await auth.store.get_session(previous) is None
    address = await _address(request)
    try:
        started = await auth.start_login(
            app, return_to, address, reauthenticate=timed_out, mobile=mobile
        )
    except IdentityProviderUnavailable:
        # Keycloak is unreachable (or just was: the breaker, ADR-051). Say so on the sign-in
        # landing rather than sending the browser to a dead page; signed-in people keep working.
        origin = auth.origin(app, address.host) if address is not None else None
        mobile_return = auth.settings.mobile_redirect_uri if mobile is not None else None
        failure = LoginFailure(app, sign_in_unavailable(), origin, mobile_return=mobile_return)
        return await _failure_response(request, auth, failure)
    response = _to_keycloak(auth, started)
    response.headers.update(limited.headers)  # a returned Response gets no injected headers
    return response


def _to_keycloak(auth: AuthService, started: LoginStarted) -> RedirectResponse:
    """Send the browser to Keycloak, holding its login-binding cookie (audit row 4).

    Every browser start of a sign-in goes through here, so every callback can be checked
    against the browser that started it. The app's sign-in has no binding (ADR-044).
    """
    response = RedirectResponse(started.url, status_code=status.HTTP_302_FOUND)
    if started.binding is not None:
        max_age = int(LOGIN_STATE_TTL.total_seconds())
        set_login_cookie(response, auth.settings, started.state, started.binding, max_age)
    return response


@router.get(
    "/callback",
    summary="Finish login",
    status_code=status.HTTP_302_FOUND,
    response_class=RedirectResponse,
)
@entitlement_exempt
@public_route
async def callback(  # noqa: PLR0913, PLR0917 - FastAPI parameters: the callback's query
    request: Request,
    auth: Auth,
    limited: CallbackLimit,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    kc_action_status: str | None = None,
) -> Response:
    """Keycloak sends the browser here. Creates a new session and sets the session cookie.

    Failures are RFC 9457 problems for API clients. A browser navigation (Accept: text/html) is
    sent back to its app with `?auth_error=<code>` instead, which the app shows as a translated
    message (CLAUDE.md rule d: no raw codes or JSON on screen).

    The browser must hold the login-binding cookie its sign-in started with (audit row 4); the
    cookie is spent here, whether the sign-in succeeds or fails.
    """
    if limited.refusal is not None:  # the state is left alone: a retry in its 10 minutes works
        failure = await auth.refused_callback(state, limited.refusal)
        return await _failure_response(request, auth, failure)
    response = await _finish_callback(request, auth, code, state, error, kc_action_status)
    response.headers.update(limited.headers)  # a returned Response gets no injected headers
    if state and login_cookie_name(auth.settings, state) in request.cookies:
        clear_login_cookie(response, auth.settings, state)
    return response


async def _finish_callback(  # noqa: PLR0913, PLR0917 - the callback's parts, passed on
    request: Request,
    auth: AuthService,
    code: str | None,
    state: str | None,
    error: str | None,
    kc_action_status: str | None,
) -> Response:
    binding = request.cookies.get(login_cookie_name(auth.settings, state)) if state else None
    try:
        result = await auth.complete_login(
            code=code,
            state=state,
            error=error,
            previous_session_id=request.cookies.get(auth.cookie_name),
            binding=binding,
            host=request.headers.get("host"),
            action_status=kc_action_status,
            client_ip=client_address(request),  # REQ-SEC-034: before anyone is looked up
            user_agent=request.headers.get("user-agent"),  # the sign-in log's device
        )
    except LoginFailure as failure:
        return await _failure_response(request, auth, failure)
    if not isinstance(result, LoginResult):
        return await _without_new_session(request, auth, result)
    if result.session.break_glass:
        # A break-glass password sign-in is rarer than any other: its own, stricter budget per
        # address (lane B's review), closed when Valkey is down. Over it, the session it just
        # made ends, Keycloak's too, and the sign-in is refused like any other.
        counted = await _BREAK_GLASS_LIMIT(request, Response())
        if counted.refusal is not None:
            await auth.withdraw_sign_in(result.session_id, result.session)
            app: Literal["console", "portal"] = (
                "portal" if result.session.client == "portal" else "console"
            )
            return await _failure_response(request, auth, LoginFailure(app, counted.refusal))
    await _audit_session(request, result.session, "session.signed_in")
    if result.session.break_glass:
        # A break-glass admin past "single sign-on required" (REQ-SEC-009 AC3): its own entry;
        # the BreakGlassSignedIn event alerts the other tenant admins.
        await _audit_session(request, result.session, "session.break_glass_sign_in")
    if result.session.mfa_added_at_sign_in:
        # Ruling (b), WP-057 S6a: a second factor added at this sign-in beside a credential the
        # person already held: audited, and they are told by a security notice.
        await _audit_session(request, result.session, mfa_service.ADDED_AT_SIGN_IN)
        await _notify_added(request, auth, result.session)
    response = RedirectResponse(result.redirect_to, status_code=status.HTTP_302_FOUND)
    if not result.mobile:  # the app gets a hand-off code in the address instead (ADR-044)
        set_session_cookie(response, auth.settings, result.session_id)
    return response


async def _notify_added(request: Request, auth: AuthService, session: Session) -> None:
    """The ruling (b) notice; a mail failure is logged, never a failed sign-in."""
    database: Database | None = getattr(request.app.state, "db", None)
    if database is None:
        return
    try:
        await mfa_service.notify_added_at_sign_in(
            database, auth.settings, session.tenant_uuid, session.user_uuid
        )
    except Exception:
        log.exception("mfa_added_notice_failed")


async def _failure_response(request: Request, auth: AuthService, failure: LoginFailure) -> Response:
    """A failed sign-in: back to the app (mobile), back to the UI with a code, or a problem.

    A problem response, not a raised error: the callback still adds its cookie clearing to it.
    """
    if failure.mobile_return is not None:  # back to the app, which shows the label
        returned = {"auth_error": failure.problem.instance_code}
        # REQ-SEC-047 AC1: the tenant's own words when the app is switched off, cleaned again
        # here (plain text, one line, capped); the app shows it as text, never as markup.
        said = (failure.problem.params or {}).get("tenant_message")
        text = clean_message(said) if isinstance(said, str) else ""
        if failure.problem.instance_code == MOBILE_NOT_ALLOWED and text:
            returned["auth_message"] = text
        target = app_return(failure.mobile_return, **returned)
        return RedirectResponse(target, status_code=status.HTTP_303_SEE_OTHER)
    if "text/html" not in request.headers.get("accept", ""):
        return await app_error_response(request, failure.problem)
    query = urlencode({"auth_error": failure.problem.instance_code})
    base = auth.base_url(failure.app)
    if failure.origin is not None:  # back to the tenant's own address (WP-017)
        base = failure.origin + urlsplit(base).path.rstrip("/")
    target = f"{base}/?{query}"
    return RedirectResponse(target, status_code=status.HTTP_303_SEE_OTHER)


class MobileExchangeIn(BaseModel):
    """The one-time code the sign-in handed to the app, and the verifier of its challenge."""

    handoff: str = Field(min_length=1, max_length=128)
    verifier: str = Field(min_length=43, max_length=128)


class MobileSessionOut(BaseModel):
    """The mobile app's session: its ID goes in the `X-SupportX-Session` header of every call."""

    session_id: str


# A hand-off code has 256 bits and works once: the cap only keeps noise down.
EXCHANGES_PER_NETWORK = (30, timedelta(minutes=1))


@router.post("/mobile/exchange", summary="Exchange a mobile sign-in code for its session")
@entitlement_exempt
@public_route
async def mobile_exchange(body: MobileExchangeIn, request: Request, auth: Auth) -> MobileSessionOut:
    """The mobile app's last sign-in step (ADR-044): code and verifier in, session ID out.

    The code is spent on the first try. A wrong, used or expired code, or a verifier that does
    not match the challenge the app started with, is 401 `handoff_invalid`. No cookie is set:
    the app keeps the ID in the phone's secure storage and sends it in a header.
    """
    network = request.client.host if request.client else "unknown"
    limit, window = EXCHANGES_PER_NETWORK
    if await auth.store.hit("handoff-network", network, window) > limit:
        raise RateLimited
    session_id, _session = await auth.exchange_handoff(body.handoff, body.verifier)
    return MobileSessionOut(session_id=session_id)


class MobilePolicyOut(BaseModel):
    """What the app enforces on the device (REQ-SEC-047 AC2): policy only, never a secret.

    Client-enforced: the server cannot prove a device unlock happened or local data was cleared;
    it states the tenant's policy and the app applies it.
    """

    device_unlock_required: bool
    unlock_after_minutes: int = Field(description="In the background longer than this: unlock.")
    clear_on_sign_out: bool


@router.get(
    "/mobile/policy",
    summary="The tenant's mobile app policy, for the app",
    dependencies=[Depends(rate_limit("auth_sessions"))],
)
@entitlement_exempt
@public_route  # like /me: the BFF's own session check (CurrentSession) answers 401 without one
async def mobile_policy(found: CurrentSession, auth: Auth) -> MobilePolicyOut:
    """A mobile session's own tenant only; 401 without one, 403 from a web session."""
    _session_id, session = found
    if not session.mobile:
        raise PermissionDenied(code="mobile_session_required")
    if auth.database is None:  # pragma: no cover - the app always has its database
        raise ServiceUnavailable(code="sign_in_unavailable")
    async with auth.database.tenant_session(TenantContext(session.tenant_uuid)) as db:
        policy = (await identity_settings.get_identity_settings(db)).mobile_policy()
    return MobilePolicyOut(
        device_unlock_required=policy.device_unlock_required,
        unlock_after_minutes=policy.unlock_after_minutes,
        clear_on_sign_out=policy.clear_on_sign_out,
    )


class PasswordResetIn(BaseModel):
    """The address of the account whose password was forgotten."""

    email: str = Field(max_length=320)


@router.post(
    "/password-reset",
    summary="Forgot password: send a reset e-mail",
    status_code=status.HTTP_202_ACCEPTED,
)
@entitlement_exempt
@public_route
async def password_reset(body: PasswordResetIn, request: Request, auth: Auth) -> Response:
    """Always 202, whatever the address: nothing can be learned about accounts.

    Within the limits (5 per address and 20 per network address per hour) Keycloak sends its
    set-password e-mail in the tenant's brand, valid 60 minutes, once (REQ-SEC-006, 035; D-099).
    """
    database: Database | None = getattr(request.app.state, "db", None)
    if database is None:
        return Response(status_code=status.HTTP_202_ACCEPTED)
    address = await _address(request)
    tenant = await _address_tenant(request, address)
    # The work runs after the answer is sent: an unknown address, a support account (refused,
    # D-177) and a real one all answer equally fast (lane B's condition 7 on #566).
    return Response(
        status_code=status.HTTP_202_ACCEPTED,
        background=BackgroundTask(
            _reset_after_answer,
            database,
            request.app.state.settings,
            auth.store,
            auth.identity_admin,
            password_reset_service.ResetRequest(
                email=body.email,
                network=request.client.host if request.client else None,
                tenant_id=tenant,
            ),
        ),
    )


async def _reset_after_answer(
    database: "Database",
    settings: "Settings",
    store: "SessionStore",
    admin: "IdentityAdmin | None",
    reset: password_reset_service.ResetRequest,
) -> None:
    """The reset's work, after the 202: a failure is logged, never shown (lane B on #566)."""
    try:
        await password_reset_service.request_reset(database, settings, store, admin, reset)
    except Exception:
        log.exception("password_reset_failed")


async def _address_tenant(request: Request, address: LoginAddress | None) -> uuid.UUID | None:
    """The tenant whose own address this is (its brand for the reset e-mail), else None."""
    if address is None:
        return None
    database: Database | None = getattr(request.app.state, "db", None)
    host = request.headers.get("host")
    if database is None or host is None:
        return None
    found = await tenant_for_host(database, host, request.app.state.settings.tenant_base_domain)
    return None if found is None else found.tenant_id


async def _without_new_session(
    request: Request,
    auth: AuthService,
    result: "EnrolFirst | PortalInstead | TestFinished | ConfirmFinished",
) -> Response:
    """A callback that ends without a new session: where the browser goes next.

    MFA enrolment first (past the grace period, Keycloak makes them enrol); a requester on the
    console (the portal instead); an admin's SSO test (back to the pop-up); a confirmation of
    this browser's session (REQ-SEC-027), audited when it confirmed.
    """
    if isinstance(result, TestFinished):
        await _record_sso_test(request, result)
    if isinstance(result, ConfirmFinished) and result.confirmed:
        confirmed = await auth.session_for_confirmed(request)
        if confirmed is not None:
            await _audit_session(request, confirmed, "session.confirmed")
    return RedirectResponse(result.redirect_to, status_code=status.HTTP_303_SEE_OTHER)


async def _record_sso_test(request: Request, finished: TestFinished) -> None:
    """A passed test marks the set-up tested; every test is audited, in the tenant, as the admin."""
    database: Database | None = getattr(request.app.state, "db", None)
    if database is None:
        return
    context = TenantContext(finished.tenant_id, finished.admin_user_id)
    async with database.tenant_session(context) as session:
        if finished.passed:
            await sso.mark_tested(session, finished.provider_id, finished.admin_user_id)
        await record(
            session,
            action_code="sso.tested",
            facts=RequestFacts.of(request, client="console"),
            object_type="sso_provider",
            object_id=finished.provider_id,
            details={"passed": finished.passed},
        )


async def _address(request: Request) -> LoginAddress | None:
    """The tenant whose own address this is (REQ-SEC-004), as a sign-in hint; else None."""
    database: Database | None = getattr(request.app.state, "db", None)
    host = request.headers.get("host")
    if database is None or host is None:
        return None
    try:
        found = await tenant_for_host(database, host, request.app.state.settings.tenant_base_domain)
    except SQLAlchemyError:
        log.warning("tenant_for_host_failed")  # the sign-in still works, unbranded
        return None
    return LoginAddress(host, found.slug) if found is not None else None


async def _audit_session(
    request: Request,
    session: Session,
    action_code: str,
    reason: str | None = None,
    *,
    details: dict[str, object] | None = None,
) -> None:
    """Audit a sign-in, sign-out or tenant switch (REQ-AUD-002) in its own transaction.

    A failure to write the entry is logged as an error but does not lock people out.
    """
    database: Database | None = getattr(request.app.state, "db", None)
    if database is None:
        return
    context = TenantContext(uuid.UUID(session.tenant_id), uuid.UUID(session.user_id))
    try:
        await record_alone(
            database,
            context,
            action_code=action_code,
            facts=RequestFacts.of(request, client=session.client),
            object_type="user",
            object_id=session.user_id,
            details={**({} if reason is None else {"reason": reason}), **(details or {})} or None,
        )
    except Exception:
        log.exception("audit_session_entry_failed", action=action_code)


@router.get("/me", summary="Current session")
@entitlement_exempt
@public_route
async def me(found: CurrentSession, request: Request) -> MeResponse:
    """The logged-in user, active tenant, switchable tenants, CSRF token and permissions."""
    session_id, session = found
    described = await _describe(request, session)
    if request.headers.get(previews.HEADER) is not None:
        # PRT-032 (lane B's conditions 1-3): only this route honours the header among /auth/*,
        # through the very resolver every request uses (the same checks, the same 403).
        return await _as_previewed(request, described)
    console = session.client == "console"
    if console or request.headers.get(CLIENT_HEADER, "").lower() == "console":
        await _refuse_requester_only(request, session_id, session, end=console)
    return described


async def _as_previewed(request: Request, described: MeResponse) -> MeResponse:
    """The portal's view of the previewed person; the session's own fields stay the admin's.

    The person's id, display name, type, roles and permissions (their strict-side subject, as the
    resolver compiles it); never their e-mail, MFA, sessions or security (condition 2).
    """
    auth: AuthService = request.app.state.auth
    context = await auth.resolve(request)  # raises 403 preview_ended unless live and bound here
    policy: PolicyService | None = getattr(request.app.state, "policy", None)
    database: Database | None = getattr(request.app.state, "db", None)
    if context is None or context.preview_id is None or policy is None or database is None:
        raise PermissionDenied(code=previews.ENDED)
    person_id = context.user_id
    assert person_id is not None  # noqa: S101 - a preview always names its person
    async with database.tenant_session(
        TenantContext(context.tenant_id, context.previewed_by)
    ) as db:
        person = await db.get(User, person_id)
        row = await db.get(UserPreview, context.preview_id)
        subject = await policy.subject(context.tenant_id, person_id, db)
    if person is None or row is None:
        raise PermissionDenied(code=previews.ENDED)
    user = described.user.model_copy(
        update={
            "id": person.id,
            "email": "",  # never the person's (condition 2), nor the admin's beside their name
            "display_name": person.display_name,
            "user_type": person.user_type,
            "roles": sorted(subject.role_keys),
        }
    )
    return described.model_copy(
        update={
            "user": user,
            "permissions": [
                EffectivePermission.model_validate(
                    {
                        "key": key,
                        "scope": subject.broadest_scope(key),
                        "scopes": sorted({g.scope for g in grants}),
                        "conditional": all(g.condition is not None for g in grants),
                    }
                )
                for key, grants in subject.grants.items()
            ],
            "mfa_due_at": None,
            "preview": MePreviewOut(
                id=row.id,
                ends_at=row.ends_at,
                person=PreviewPersonOut(id=person.id, display_name=person.display_name),
            ),
        }
    )


async def _refuse_requester_only(
    request: Request, session_id: str, session: Session, *, end: bool
) -> None:
    """D-129: requester-only people never use the console (the same rule as at sign-in).

    A console session of theirs (made before the rule, or before their last staff role went)
    ends here, recorded and audited. Where both apps share a host the portal's cookie reaches
    the console too: the console's calls are refused and the portal session stays. Fails closed:
    with no database to ask, the console is refused.
    """
    database: Database | None = getattr(request.app.state, "db", None)
    if database is not None and not await requester_only(
        database, session.tenant_uuid, session.user_uuid
    ):
        return
    if end:
        auth: AuthService = request.app.state.auth
        await auth.end_session(session_id, session)
        await _audit_session(
            request, session, "session.signed_out", reason="console_requester_only"
        )
        # The cookie goes with the session. Left behind, the portal's sign-in would take the
        # ended session for a timed-out one and make Keycloak ask for the password again
        # (REQ-SEC-029's rule), although their Keycloak session stands (PortalInstead).
        cleared = Response()
        clear_session_cookie(cleared, auth.settings)
        raise Unauthenticated(
            code="console_requester_only", headers={"set-cookie": cleared.headers["set-cookie"]}
        )
    raise Unauthenticated(code="console_requester_only")


async def _describe(request: Request, session: Session) -> MeResponse:
    """Session summary plus the user's SupportX roles and effective permissions."""
    described = AuthService.describe(session)
    # D-245: a session the quick sign-in's own client issued is a demo persona's, shown as such.
    described["demo_session"] = session.oidc_client == quick.QUICK_SIGN_IN_CLIENT
    auth: AuthService | None = getattr(request.app.state, "auth", None)
    if auth is not None:  # this session's own limit (its tenant's, when it began; REQ-SEC-029)
        idle, _ = session.limits(idle=auth.idle, absolute=auth.absolute)
        described["idle_timeout_seconds"] = int(idle.total_seconds())
    # Preferences live in the users row (they change after login, on any device).
    database: Database | None = getattr(request.app.state, "db", None)
    if database is not None:
        context = TenantContext(session.tenant_uuid, session.user_uuid)
        async with database.tenant_session(context) as db:
            row = (
                await db.execute(
                    select(
                        User.nav_layout,
                        User.form_density,
                        User.time_zone,
                        User.ui_locale,
                        User.site_id,
                        User.job_title,
                        *(getattr(User, name) for name in _PERSONAL),
                    ).where(User.id == session.user_uuid)
                )
            ).first()
            offered, default = await offered_languages(db)
            regional = await regional_defaults(db, row.site_id if row else None)
            if session.user_type == SUPPORT_USER_TYPE:
                grant = (
                    await db.execute(
                        select(
                            SupportGrant.id,
                            SupportGrant.access,
                            SupportGrant.ends_at,
                            SupportGrant.unmask_personal,
                            SupportGrant.mask_names,
                        )
                        .where(SupportGrant.support_user_id == session.user_uuid)
                        .order_by(SupportGrant.created_at.desc())
                        .limit(1)
                    )
                ).first()
                if grant is not None:
                    described["support"] = {
                        "grant_id": grant.id,
                        "access": grant.access,
                        "ends_at": grant.ends_at,
                        "contacts_masked": True,  # D-180: always, whatever unmask_personal says
                        "names_masked": grant.mask_names,  # D-180: the grant's tick (0188)
                    }
        described["user"]["nav_layout"] = (row.nav_layout if row else None) or NavLayout.SIDE
        title = (row.job_title or "").strip() if row is not None else ""
        described["user"]["job_title"] = title or None  # blank reads as none
        described["user"]["form_density"] = (
            row.form_density if row else None
        ) or FormDensity.COMFORTABLE
        described["user"].update(_personal(row, regional))
        # The language picked in the app wins over Keycloak's (QA BUG-04): it follows the user.
        if row is not None and row.ui_locale is not None:
            described["user"]["locale"] = row.ui_locale
        # A language the tenant switched off falls back to its default (WP-042, REQ-ADM-052).
        if described["user"].get("locale") not in offered:
            described["user"]["locale"] = default
    policy: PolicyService | None = getattr(request.app.state, "policy", None)
    if policy is None:
        described["user"]["roles"] = []
        return MeResponse.model_validate(described)
    # The session's own access (WP-057 S5c-1b, D-188): an action the server would refuse in this
    # session is never offered (managed access from another sign-in does not count).
    subject = await policy.subject(
        session.tenant_uuid, session.user_uuid, source=access_source_of(session)
    )
    described["user"]["roles"] = sorted(subject.role_keys)
    described["permissions"] = [
        {
            "key": key,
            "scope": subject.broadest_scope(key),
            "scopes": sorted({g.scope for g in grants}),
            "conditional": all(g.condition is not None for g in grants),
        }
        for key, grants in subject.grants.items()
    ]
    return MeResponse.model_validate(described)


async def _end_realtime(request: Request, session: Session) -> None:
    """Cut the user's realtime connections in the session's tenant (best effort, WP-011).

    Their tokens would otherwise keep a socket open until they expire. Other browsers of the same
    user in that tenant reconnect on their own, with tokens from their own sessions.
    """
    client: CentrifugoClient | None = getattr(request.app.state, CENTRIFUGO_STATE, None)
    if client is None:
        return
    try:
        await client.disconnect(
            realtime_user(session.tenant_uuid, session.user_uuid), SESSION_ENDED, "session ended"
        )
    except CentrifugoError:
        log.warning("realtime_disconnect_failed", exc_info=True)


@router.get(
    "/account-action",
    summary="Change password or MFA on the sign-in service's pages",
    status_code=status.HTTP_302_FOUND,
    response_class=RedirectResponse,
)
@entitlement_exempt
@public_route
async def account_action(
    found: CurrentSession,
    request: Request,
    auth: Auth,
    action: Annotated[AccountAction, Query()],
    return_to: Annotated[str | None, Query(alias="returnTo", max_length=2048)] = None,
) -> RedirectResponse:
    """From My account (REQ-SEC-028): Keycloak asks for the password, then shows its page.

    `password` changes the password, `mfa` sets up an authenticator app, `recovery_codes` makes
    new recovery codes. The browser comes back to `returnTo` with `account_action` and `status`
    (success, cancelled, error) and a fresh session; the password never passes through SupportX.
    """
    _session_id, session = found
    address = await _address(request)
    app: Literal["console", "portal"] = "portal" if session.client == "portal" else "console"
    started = await auth.start_login(app, return_to, address, account_action=action)
    return _to_keycloak(auth, started)


@router.get("/sessions", summary="Your signed-in browsers and devices")
@entitlement_exempt
@public_route  # like /me: the BFF's own session check (CurrentSession) answers 401 without one
async def my_sessions(found: CurrentSession, auth: Auth) -> list[ListedSessionOut]:
    """Every session you have open in this organisation, the one you use now marked."""
    session_id, session = found
    rows = await auth.listed_sessions(
        uuid.UUID(session.tenant_id), uuid.UUID(session.user_id), current=session_id
    )
    return listed_out(rows)


@router.delete(
    "/sessions/{listed_id}",
    summary="Sign out one of your browsers or devices",
    status_code=status.HTTP_204_NO_CONTENT,
)
@entitlement_exempt
@public_route  # CurrentSession: a valid session (CSRF-checked, a DELETE) or 401
async def end_my_session(
    listed_id: str, found: CurrentSession, auth: Auth, request: Request
) -> Response:
    """That session ends at once: its next request answers 401. 404 if it isn't yours or live."""
    _session_id, session = found
    ended = await auth.end_listed_session(
        uuid.UUID(session.tenant_id),
        uuid.UUID(session.user_id),
        listed_id,
        # This browser's other app shares its Keycloak session: ended here only (WP-057 S2a).
        keep_keycloak_session=session.keycloak_session_id,
    )
    if not ended:
        raise NotFound(code="session_not_found")
    await _audit_session(request, session, "session.ended", reason="by_you")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class EndedOthersOut(BaseModel):
    """How many of your other sessions ended."""

    ended: int


@router.post(
    "/sessions/end-others",
    summary="Sign out everywhere else",
    dependencies=[Depends(rate_limit("auth_sessions"))],
)
@entitlement_exempt
@public_route  # CurrentSession: a valid session (CSRF-checked, a POST) or 401
async def end_other_sessions(found: CurrentSession, auth: Auth, request: Request) -> EndedOthersOut:
    """Every other session you have in this organisation ends; this one keeps working (AC2).

    Their Keycloak sessions end too, so no refresh token of theirs works again, except this
    browser's other app, which shares this session's Keycloak session and ends here only.
    """
    session_id, session = found
    ended = await auth.end_other_sessions(session_id, session)
    if ended:
        # The count only: never which devices or addresses (lane B).
        await _audit_session(request, session, "session.ended_others", details={"ended": ended})
    return EndedOthersOut(ended=ended)


@router.get(
    "/confirm",
    summary="Confirm it is you",
    status_code=status.HTTP_302_FOUND,
    response_class=RedirectResponse,
    dependencies=[Depends(rate_limit("auth_confirm"))],
)
@entitlement_exempt
@public_route  # CurrentSession: only a signed-in browser confirms (REQ-SEC-027)
async def confirm_identity(
    found: CurrentSession,
    auth: Auth,
    return_to: Annotated[str | None, Query(alias="returnTo", max_length=2048)] = None,
    attempt: Annotated[str | None, Query(max_length=64)] = None,
) -> Response:
    """Ask Keycloak to authenticate you again now, then come back to this session.

    For the console's pop-up: a sensitive action answered 403 `reauth_required`. Keycloak asks for
    the password (or your identity provider does, `kc_idp_hint`) with `prompt=login` and
    `max_age=0`; the callback refreshes this session, never makes a new one. Where confirming is
    not possible (the mobile app, or an identity provider not proven to re-authenticate on
    request), the pop-up lands on its result page with `status=unavailable`.
    """
    session_id, session = found
    app: Literal["console", "portal"] = "portal" if session.client == "portal" else "console"
    try:
        started = await confirm_service.start(
            auth,
            session_id,
            session,
            return_to,
            can_reauthenticate_at_provider=await auth.provider_reauthenticates(session),
            attempt=attempt,
        )
    except PermissionDenied:
        target = confirm_service.confirmed_landing(
            auth, app, "unavailable", return_to=return_to, attempt=attempt
        )
        return RedirectResponse(target, status_code=status.HTTP_303_SEE_OTHER)
    return _to_keycloak(auth, started)


@router.post("/logout", summary="Log out", status_code=status.HTTP_204_NO_CONTENT)
@entitlement_exempt
@public_route
async def logout(found: CurrentSession, auth: Auth, request: Request) -> Response:
    """End this session and the Keycloak session; clears the cookie.

    The session ends even when Keycloak cannot be reached (ADR-051); Keycloak's own session is
    then ended in the background. Meanwhile the cookie is left in place, naming a session that no
    longer exists: the next sign-in from this browser then asks for the password again
    (REQ-SEC-029) instead of being let in by Keycloak's still-open session.
    """
    session_id, session = found
    keycloak_unreachable = await auth.logout(
        session_id,
        session,
        attempt=Attempt(
            "portal" if session.client == "portal" else "console",
            client_address(request),
            request.headers.get("user-agent"),
            mobile=request.headers.get(SESSION_HEADER) is not None,
        ),
    )
    await _audit_session(request, session, "session.signed_out")
    await _end_realtime(request, session)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    if not keycloak_unreachable:
        clear_session_cookie(response, auth.settings)
    return response


@router.post("/switch-tenant", summary="Switch active tenant")
@entitlement_exempt
@public_route
async def switch_tenant(
    body: SwitchTenantRequest,
    found: CurrentSession,
    auth: Auth,
    response: Response,
    request: Request,
) -> MeResponse:
    """Make another of the user's tenants active. Issues a new session ID and CSRF token."""
    session_id, session = found
    new_id, switched = await auth.switch_tenant(
        session_id, session, body.tenant_id, client_ip=client_address(request)
    )
    await _audit_session(request, switched, "session.tenant_switched")
    if request.cookies.get(auth.cookie_name) is None and request.headers.get(SESSION_HEADER):
        # The mobile app (ADR-044): the new ID in the header only. A cookie would be kept by
        # the phone's HTTP stack and quietly win over the header the app sends.
        response.headers[SESSION_HEADER] = new_id
    else:
        set_session_cookie(response, auth.settings, new_id)
    await _end_realtime(request, session)  # the old tenant's connection
    return await _describe(request, switched)
