"""BFF authentication use cases (architecture.md §11.1, ADR-006, D-009, D-010; WP-006).

Login: GET /auth/login stores a one-time login state (PKCE verifier, nonce, returnTo) and sends
the browser to Keycloak. The callback exchanges the code on the back channel, verifies the ID
token (RS256 signature, issuer, audience, expiry, nonce), maps organization memberships to
tenants, provisions the user just-in-time, and creates a brand-new session (no fixation).

Every later request: the opaque cookie → encrypted session record in Valkey → idle/absolute
expiry checks → CSRF check on state-changing methods → silent token refresh when the access token
expires (if Keycloak refuses, the session ends) → TenantContext for the database.
"""

import hashlib
import hmac
import secrets
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urlencode, urlsplit

import valkey.exceptions
from fastapi import Request
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.core.authorization import AUTHORIZER_STATE
from app.core.config import Settings
from app.core.database import Database
from app.core.errors import (
    AppError,
    BadRequest,
    Conflict,
    PermissionDenied,
    RateLimited,
    ServiceUnavailable,
    Unauthenticated,
)
from app.core.logging import get_logger
from app.core.recent_auth import RECENT_AUTH_WINDOW, SignInFreshness, record_freshness
from app.core.tenancy import PREVIEW_METHODS, AccessSource, AccessSourceKind, TenantContext
from app.modules.audit import WORKER, RequestFacts, record_alone
from app.modules.identity_access.domain import group_mappings as group_rules
from app.modules.identity_access.domain import mfa as mfa_rules
from app.modules.identity_access.domain import mobile as mobile_rules
from app.modules.identity_access.domain import quick_sign_in as quick
from app.modules.identity_access.domain import sso as sso_domain
from app.modules.identity_access.domain.group_mappings import IDP_GROUPS_UNAVAILABLE
from app.modules.identity_access.domain.identity import (
    ClaimsError,
    Identity,
    identity_from,
    safe_return_to,
    validate_claims,
)
from app.modules.identity_access.domain.mobile import (
    HANDOFF_TTL,
    MOBILE_MFA_ENROLMENT_REQUIRED,
    MOBILE_NOT_ALLOWED,
    SESSION_HEADER,
    MobileStart,
    app_return,
    verifier_matches,
)
from app.modules.identity_access.domain.network import NetworkApp, address_of
from app.modules.identity_access.domain.place import place_of
from app.modules.identity_access.domain.session import Session, TenantChoice
from app.modules.identity_access.domain.sign_in import (
    SignInApp,
    SignInMethod,
    SignInOutcome,
    device,
)
from app.modules.identity_access.domain.sign_in_policy import (
    BREAK_GLASS_NEEDS_MFA,
    SSO_REQUIRED,
    judge,
    requires_supportx_mfa,
)
from app.modules.identity_access.domain.sso import DEPARTMENT_ATTRIBUTE, SITE_ATTRIBUTE
from app.modules.identity_access.domain.support_grants import SUPPORT_USER_TYPE
from app.modules.identity_access.events import BreakGlassSignedIn
from app.modules.identity_access.infra.crypto import session_ring
from app.modules.identity_access.infra.device_keys import device_keys
from app.modules.identity_access.infra.geoip import GeoIp
from app.modules.identity_access.infra.keycloak_admin import (
    IdentityAdminNotConfigured,
    IdentityAdminRefused,
    IdentityAdminUnavailable,
)
from app.modules.identity_access.infra.models import SESSION_LIMITS, SsoProvider
from app.modules.identity_access.infra.oidc import (
    ClientCredentials,
    IdentityProviderUnavailable,
    InvalidTokenError,
    OidcClient,
    PkcePair,
    TokenRejectedError,
    TokenSet,
)
from app.modules.identity_access.infra.store import SessionStore, public_id
from app.modules.identity_access.service import (
    api_keys,
    break_glass,
    confirm,
    group_mappings,
    identity_settings,
    known_devices,
    previews,
    quick_sign_in_settings,
    sign_in_log,
    site_networks,
    sso_test,
    support_grants,
)
from app.modules.identity_access.service import mfa as mfa_service
from app.modules.identity_access.service import sso as sso_service
from app.modules.identity_access.service.network_rules import admitted, tenant_network_rules
from app.modules.identity_access.service.users import (
    known_user_id,
    provision_user,
    record_logout,
    requester_only,
    tenant_name,
)
from app.modules.organization import offered_languages
from app.shared.api.ratelimit import client_address
from app.shared.clock import Clock
from app.shared.events import record_event

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from app.modules.identity_access.infra.keycloak_admin import IdentityAdmin

log = get_logger(__name__)
# REQ-SEC-034: the address is outside the tenant's allow-list for this app.
IP_NOT_ALLOWED = "ip_not_allowed"
# A brokered sign-in through a provider no tenant of the person's owns (_provider_tenants).
SSO_PROVIDER_ELSEWHERE = "sso_provider_not_this_tenant"
# Refusals that end Keycloak's own session too: the person is not let in here at all.
SIGN_IN_REFUSALS = frozenset(
    {IP_NOT_ALLOWED, SSO_REQUIRED, BREAK_GLASS_NEEDS_MFA, mfa_rules.MFA_NOT_USED}
)


def _identity_of(session: Session) -> Identity:
    """The person a session stands for, as the policy reads them (no token on a switch)."""
    return Identity(
        subject=session.subject,
        email=session.email,
        display_name=session.display_name,
        locale=session.locale,
        roles=tuple(session.roles),
        memberships=(),
        keycloak_session_id=session.keycloak_session_id,
        identity_provider=session.identity_provider,
    )


def _iso_seconds(epoch: int | None) -> str | None:
    """Seconds since the epoch as an ISO time (UTC), or None."""
    return None if epoch is None else datetime.fromtimestamp(epoch, UTC).isoformat()


def _stored_method(session: Session) -> SignInMethod | None:
    """The method a session began with (None for sessions from before S1b)."""
    return SignInMethod(session.sign_in_method) if session.sign_in_method else None


def sign_in_method(identity: Identity) -> SignInMethod:
    """Single sign-on when the verified token names an identity provider (`sx_idp`).

    Else the password: a directory sign-in is a password one here (LDAP checks it in Keycloak).
    """
    return SignInMethod.SINGLE_SIGN_ON if identity.identity_provider else SignInMethod.PASSWORD


@dataclass(frozen=True)
class Attempt:
    """Where a sign-in comes from, for the allow-list and the sign-in log (WP-057 S1a)."""

    app: "AppName"
    ip: str | None
    user_agent: str | None
    mobile: bool = False
    # The organization alias of the tenant address the sign-in started on (its pending login).
    organization: str | None = None

    def facts(
        self,
        outcome: SignInOutcome,
        user_id: uuid.UUID | None,
        *,
        reason: str | None = None,
        method: SignInMethod | None = None,
        identity_provider: str | None = None,
    ) -> sign_in_log.SignInFacts:
        """The log's facts for this attempt; the method from the verified token where known."""
        return sign_in_log.SignInFacts(
            outcome=outcome,
            app=SignInApp.MOBILE if self.mobile else SignInApp(self.app),
            method=method or (SignInMethod.MOBILE if self.mobile else SignInMethod.UNKNOWN),
            identity_provider=identity_provider,
            user_id=user_id,
            reason=reason,
            ip=self.ip,
            user_agent=self.user_agent,
        )


AppName = Literal["console", "portal"]
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
CSRF_HEADER = "X-CSRF-Token"
CALLBACK_PATH = "/api/v1/auth/callback"
LOGIN_STATE_TTL = timedelta(minutes=10)
REFRESH_LOCK_TTL = timedelta(seconds=15)
TOUCH_INTERVAL = timedelta(seconds=60)
MAX_SESSION = timedelta(seconds=max(limit["max_absolute"] for limit in SESSION_LIMITS.values()))


def _client_app(session: Session) -> AppName:
    return "portal" if session.client == "portal" else "console"


_EPOCH = datetime.fromtimestamp(0, UTC)


def _moment(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and value:
        return datetime.fromisoformat(value)
    return None


# On the person's own channel when their session list changed (ADR-044 item 5).
SESSIONS_CHANGED = "identity_access.sessions_changed"


@dataclass(frozen=True, slots=True)
class ListedSession:
    """One of a person's sessions, as My account and admins see it (never its secret id)."""

    id: str
    client: str
    platform: str | None
    app_version: str | None
    started_at: datetime | None
    last_used_at: datetime | None
    current: bool
    ip: str | None = None
    device: str | None = None
    place: dict[str, Any] | None = None  # domain/place.py's stored form


def user_key(tenant_id: str, user_id: str) -> str:
    """The session store's key for a person in a tenant."""
    return f"{tenant_id}:{user_id}"


def mobile_key(tenant_id: str) -> str:
    """The store's key for "every mobile session of this tenant ended" (WP-057 S6b, AC1)."""
    return f"mobile:{tenant_id}"


@dataclass(frozen=True)
class LoginAddress:
    """A tenant's own address the login started on (WP-017): its host and organization alias."""

    host: str
    organization: str


SIGN_IN_UNAVAILABLE = "sign_in_unavailable"


def sign_in_unavailable() -> ServiceUnavailable:
    """Signing in cannot happen right now (Keycloak or the login state store is down).

    The UI says so and that people already signed in keep working (ADR-051): a browser is sent
    back with `?auth_error=sign_in_unavailable`, an API client gets the 503 problem.
    """
    return ServiceUnavailable(code=SIGN_IN_UNAVAILABLE)


class LoginFailure(Exception):
    """A login that could not complete: which app it was for, and the problem to report."""

    def __init__(
        self,
        app: AppName,
        problem: AppError,
        origin: str | None = None,
        *,
        mobile_return: str | None = None,
    ) -> None:
        super().__init__(problem.instance_code)  # the code is a stable identifier, not prose
        self.app = app
        self.problem = problem
        self.origin = origin  # a tenant's own address the login started on (WP-017), if any
        # A mobile sign-in (ADR-044): the browser goes back to the app with the error code.
        self.mobile_return = mobile_return


# My account's changes, as Keycloak's application-initiated actions (proved on 26.8.1).
ACCOUNT_ACTIONS = {
    "password": "UPDATE_PASSWORD",
    "mfa": "CONFIGURE_TOTP",
    "recovery_codes": "CONFIGURE_RECOVERY_AUTHN_CODES",
}
AccountAction = Literal["password", "mfa", "recovery_codes"]
ACTION_STATUSES = frozenset({"success", "cancelled", "error"})


# A tenant switch into a tenant whose MFA grace has ended for the person (labelled): signing in
# again runs Keycloak's enrol actions, as a sign-in there would.
MFA_ENROLMENT_DUE = "mfa_enrolment_due"


class MfaEnrolmentDue(Exception):
    """The person is past their MFA grace period here: they enrol before they get a session."""


@dataclass(frozen=True)
class EnrolFirst:
    """No session yet: the browser signs in again and Keycloak makes the person enrol MFA."""

    redirect_to: str


@dataclass(frozen=True)
class LoginStarted:
    """Where the browser goes to sign in, and what binds the sign-in to that browser.

    `binding` is a fresh random token for the login-binding cookie (audit row 4): the pending
    login keeps only its SHA-256, and the callback is refused unless the browser presents it.
    None for the mobile app's sign-in, which its S256 challenge binds instead (ADR-044).
    """

    url: str
    state: str
    binding: str | None


def binding_digest(token: str) -> str:
    """The SHA-256 of a login-binding token: what the pending login stores, never the token."""
    return hashlib.sha256(token.encode()).hexdigest()


def _bound_to_this_browser(pending: dict[str, Any], binding: str | None) -> bool:
    """True when the callback's browser holds the token its login started with.

    Login CSRF (audit row 4): without this, anyone could start a sign-in to their own account,
    stop at Keycloak's redirect and send the callback link to someone else, whose browser would
    then be signed in as them. Constant-time compare: the digest is a secret's stand-in.
    """
    expected = pending.get("binding")
    if not isinstance(expected, str) or binding is None:
        return False
    return hmac.compare_digest(expected, binding_digest(binding))


def _check_same_browser(  # noqa: PLR0913 - the callback's facts, keyword-only
    pending: dict[str, Any],
    app: AppName,
    *,
    mobile: bool,
    mobile_return: str | None,
    binding: str | None,
    host: str | None,
) -> None:
    """Refuse a callback that is not finishing where its sign-in started (LoginFailure)."""
    origin = pending.get("origin")
    if not mobile and not _bound_to_this_browser(pending, binding):
        raise LoginFailure(app, BadRequest(code="login_not_this_browser"), origin)
    if origin is not None and urlsplit(origin).netloc != host:
        # Started on another address than it finished on: never move a session across.
        raise LoginFailure(app, BadRequest(code="login_failed"), mobile_return=mobile_return)


@dataclass(frozen=True)
class PortalInstead:
    """A requester signed in on the console: no console session; the portal signs them in.

    REQ-PRT-001 AC1 (WP-028, lane B's review): a requester never lands on the console. Their
    Keycloak session stands, so the portal's own sign-in completes without a second prompt.
    """

    redirect_to: str


class LoginResult:
    """A completed login: the new session and where to send the browser.

    `mobile`: the browser goes back to the app with a one-time hand-off code instead of a
    session cookie (ADR-044); the app exchanges the code for the session ID.
    """

    def __init__(
        self, session_id: str, session: Session, redirect_to: str, *, mobile: bool = False
    ) -> None:
        self.session_id = session_id
        self.session = session
        self.redirect_to = redirect_to
        self.mobile = mobile


def quick_sign_in_secrets(settings: Settings, tenant: str) -> tuple[SecretStr, SecretStr] | None:
    """A demo tenant's own dev-only persona password and TOTP key, or None: not offered (D-242).

    Each tenant has its own pair; one tenant's key is never used for another's personas, so a
    bank without SUPPORTX_BANK_* has no quick sign-in at all rather than the showcase's.
    """
    if tenant == quick.SHOWCASE_SLUG:
        password, key = settings.showcase_password, settings.showcase_totp_key
    elif tenant == quick.BANK_SLUG:
        password, key = settings.bank_password, settings.bank_totp_key
    else:
        return None
    if password is None or key is None:
        return None
    return password, key


class AuthService:
    """Owns login, sessions, logout and tenant switching for one process."""

    def __init__(  # noqa: PLR0913 - collaborators injected for testability
        self,
        *,
        settings: Settings,
        store: SessionStore,
        oidc: OidcClient,
        database: Database | None,
        clock: Clock,
        cookie_name: str,
    ) -> None:
        self.settings = settings
        self.store = store
        self.oidc = oidc
        self.database = database
        self.clock = clock
        self.cookie_name = cookie_name
        # The approximate sign-in place (WP-057 S2b, D-170): the mounted GeoIP file, if any.
        self.geo = GeoIp(settings.geoip_db)
        # Known-device fingerprints (WP-057 S2b-1): their own HMAC keys from the session ring.
        self.device_keys = device_keys(session_ring(settings))
        self.idle = timedelta(seconds=settings.session_idle_timeout_seconds)
        self.absolute = timedelta(seconds=settings.session_absolute_timeout_seconds)
        # Set by the module startup once the policy service exists (WP-016).
        self.on_roles_mapped: Callable[[uuid.UUID], Awaitable[None]] | None = None
        # Set by the module startup: Keycloak's admin API as the identity service account.
        self.identity_admin: IdentityAdmin | None = None
        # Set by the module startup: closes a person's live connections in a tenant (WP-039).
        self.end_realtime: Callable[[uuid.UUID, uuid.UUID], Awaitable[None]] | None = None
        # Set by the module startup: tells the person's open screens their session list changed
        # (ADR-044 item 5), best effort.
        self.sessions_changed: Callable[[uuid.UUID, uuid.UUID], Awaitable[None]] | None = None

    # --- clients and origins -------------------------------------------------------------------

    def base_url(self, app: AppName) -> str:
        """Public base URL of the console or portal, path included (`https://host/portal`)."""
        return (self.settings.console_url if app == "console" else self.settings.portal_url).rstrip(
            "/"
        )

    def origin(self, app: AppName, host: str | None = None) -> str:
        """Scheme and host of the console or portal: where the BFF and its callback live.

        Both UIs may share one host (the portal under /portal, WP-014); the API is always at the
        host's /api, so the callback and the Origin check use the origin, not the base path. A
        tenant's own address (`host`, WP-017) keeps the configured scheme.
        """
        parts = urlsplit(self.base_url(app))
        return f"{parts.scheme}://{host or parts.netloc}"

    def landing(self, app: AppName, return_to: str, origin: str | None = None) -> str:
        """Where the browser goes after login: its own path, else the UI's home.

        `/` (with or without a query or fragment, as the console's hand-off to the portal sends
        `/?from=console`) is the UI's home: under its base path when both UIs share one host
        (`https://host/portal/?from=console`), never the host's root, which is the console's.
        """
        base_origin = origin or self.origin(app)
        parts = urlsplit(return_to)
        if parts.path == "/" and not parts.netloc:
            home = base_origin + urlsplit(self.base_url(app)).path.rstrip("/") + "/"
            query = f"?{parts.query}" if parts.query else ""
            fragment = f"#{parts.fragment}" if parts.fragment else ""
            return home + query + fragment
        return base_origin + return_to

    def client(self, app: AppName, origin: str | None = None) -> ClientCredentials:
        """The confidential OIDC client of the console or portal."""
        if app == "console":
            client_id, secret = (
                self.settings.oidc_console_client_id,
                self.settings.oidc_console_client_secret,
            )
        else:
            client_id, secret = (
                self.settings.oidc_portal_client_id,
                self.settings.oidc_portal_client_secret,
            )
        if secret is None:
            raise ServiceUnavailable(code="auth_not_configured")
        return ClientCredentials(
            client_id, secret.get_secret_value(), (origin or self.origin(app)) + CALLBACK_PATH
        )

    def _quick_credentials(self) -> ClientCredentials | None:
        """The dev-only quick-sign-in client (D-200), or None: off, or not set up here."""
        secret = self.settings.dev_quick_sign_in_client_secret
        if not self.settings.dev_quick_sign_in or secret is None:
            return None
        # A password grant has no browser callback: the client has no redirect URI at all.
        return ClientCredentials(
            self.settings.dev_quick_sign_in_client_id, secret.get_secret_value(), ""
        )

    def session_client(self, session: Session) -> ClientCredentials | None:
        """The client that issued this session's tokens, to refresh and end them with (D-200).

        The console's or portal's own client, or the dev-only quick-sign-in client while the dev
        setting is on. None: the session's tokens are never accepted here (a quick sign-in's with
        the setting off), so it is refreshed and ended by nobody but its own expiry.
        """
        if session.oidc_client is None:
            return self.client(_client_app(session))
        accepted = quick.accepted_client_id(
            session.oidc_client,
            app_client_id=self.client(_client_app(session)).client_id,
            quick_client_id=self.settings.dev_quick_sign_in_client_id,
            dev_quick_sign_in=self.settings.dev_quick_sign_in,
        )
        return None if accepted is None else self._quick_credentials()

    @property
    def allowed_origins(self) -> frozenset[str]:
        """Origins allowed to send state-changing requests with the session cookie."""
        return frozenset({self.origin("console"), self.origin("portal")})

    # --- login ---------------------------------------------------------------------------------

    async def start_login(  # noqa: PLR0913 - the keyword-only options of one login
        self,
        app: AppName,
        return_to: str | None,
        address: LoginAddress | None = None,
        *,
        reauthenticate: bool = False,
        account_action: str | None = None,
        mobile: MobileStart | None = None,
    ) -> LoginStarted:
        """Remember a one-time login state; Keycloak's authorization URL and the browser binding.

        On a tenant's own address (WP-017, REQ-SEC-004) the callback stays on that address and
        Keycloak is asked for that tenant's organization: its sign-in page shows the tenant's
        brand, and the token names only that organization. A hint, never access: someone who is
        not a member gets no organization and the usual `no_organization` refusal.

        `reauthenticate` (a session of this browser timed out, REQ-SEC-029): Keycloak asks for
        the password again instead of reusing its own, longer session.

        `mobile` (ADR-044): the mobile app's S256 challenge, platform and version. The login ends
        with a hand-off code for the app instead of a session cookie, and no browser binding: the
        app's challenge binds it (only the app holds the verifier), and the system browser that
        finishes it may not be the one that started it.
        """
        origin = self.origin(app, address.host) if address is not None else None
        state, nonce, pkce = (
            secrets.token_urlsafe(32),
            secrets.token_urlsafe(32),
            PkcePair.generate(),
        )
        binding = secrets.token_urlsafe(32) if mobile is None else None
        # Keycloak's address first: while it is unreachable (ADR-051) this raises
        # IdentityProviderUnavailable before any login state is stored.
        url = await self.oidc.authorization_url(
            self.client(app, origin),
            state=state,
            nonce=nonce,
            pkce=pkce,
            organization=address.organization if address is not None else None,
            # A password change asks for the current password first (REQ-SEC-028 AC2); setting
            # MFA up too (D-104): only the person may add an authenticator to their account.
            prompt="login" if reauthenticate or account_action is not None else None,
            action=None if account_action is None else ACCOUNT_ACTIONS[account_action],
        )
        await self.store.put_login(
            state,
            {
                "app": app,
                "nonce": nonce,
                "verifier": pkce.verifier,
                "return_to": safe_return_to(return_to),
                "origin": origin,
                "organization": address.organization if address is not None else None,
                "account_action": account_action,
                "binding": binding_digest(binding) if binding is not None else None,
                **(mobile.pending() if mobile is not None else {}),
            },
            LOGIN_STATE_TTL,
        )
        return LoginStarted(url, state, binding)

    async def refused_callback(self, state: str | None, refusal: AppError) -> LoginFailure:
        """A callback the address limit refused, sent back to the app its sign-in started in.

        The pending login is read, never spent: a retry within its 10 minutes still works. Only
        for the rate limit (429), when Valkey has just answered; with Valkey down (503
        `sign_in_unavailable`) the state cannot be read, so the browser goes to the console as
        before, and an unknown state (a scripted flood) does too.
        """
        if not isinstance(refusal, RateLimited) or not state:
            return LoginFailure("console", refusal)
        try:
            pending = await self.store.peek_login(state)
        except (valkey.exceptions.ValkeyError, OSError):
            pending = None
        if pending is None or pending.get("test"):
            return LoginFailure("console", refusal)
        app: AppName = "portal" if pending.get("app") == "portal" else "console"
        mobile = MobileStart.from_pending(pending) is not None
        mobile_return = self.settings.mobile_redirect_uri if mobile else None
        return LoginFailure(app, refusal, pending.get("origin"), mobile_return=mobile_return)

    async def complete_login(  # noqa: PLR0913 - keyword-only parts of the callback
        self,
        *,
        code: str | None,
        state: str | None,
        error: str | None,
        previous_session_id: str | None,
        binding: str | None = None,
        host: str | None = None,
        action_status: str | None = None,
        client_ip: str | None = None,
        user_agent: str | None = None,
    ) -> (
        "LoginResult | EnrolFirst | PortalInstead | sso_test.TestFinished | confirm.ConfirmFinished"
    ):
        """Finish the OIDC callback and create a fresh session (or finish an SSO test).

        Any failure is raised as LoginFailure carrying the app it belongs to, so the BFF can send a
        browser back to the right app with a translatable error code.

        `binding` is the token from the browser's login-binding cookie. A browser sign-in is
        refused with `login_not_this_browser` unless it matches the one its login started with.
        Two sign-ins are not bound: the mobile app's (its S256 challenge binds it, ADR-044) and an
        admin's SSO test, which is opened in a private window by design (WP-039) and creates no
        session.
        """
        pending = await self.store.take_login(state) if state else None
        if pending is None:
            raise LoginFailure("console", BadRequest(code="invalid_login_state"))  # noqa: EM101 - a code, not a message
        if pending.get("test") or pending.get("confirm"):
            return await self._finish_side_flow(
                pending,
                code=code,
                error=error,
                binding=binding,
                host=host,
                current_session_id=previous_session_id,
                client_ip=client_ip,
                user_agent=user_agent,
            )
        app: AppName = "portal" if pending["app"] == "portal" else "console"
        origin = pending.get("origin")
        mobile = MobileStart.from_pending(pending)
        mobile_return = self.settings.mobile_redirect_uri if mobile is not None else None
        _check_same_browser(
            pending,
            app,
            mobile=mobile is not None,
            mobile_return=mobile_return,
            binding=binding,
            host=host,
        )
        if error or not code:
            raise LoginFailure(
                app, BadRequest(code="login_failed"), origin, mobile_return=mobile_return
            )
        try:
            attempt = Attempt(
                app,
                client_ip,
                user_agent,
                mobile=mobile is not None,
                organization=pending.get("organization"),
            )
            session = await self._login(app, code, pending, attempt)
        except MfaEnrolmentDue:
            # Keycloak now holds the enrol actions on the account; signing in again (its own
            # session still stands) runs them before anything else (REQ-SEC-024 AC2).
            return EnrolFirst(self._login_again(app, origin, pending["return_to"], mobile))
        except AppError as exc:
            # The code exchange found Keycloak gone (ADR-051): the sign-in landing says so.
            problem = sign_in_unavailable() if isinstance(exc, IdentityProviderUnavailable) else exc
            raise LoginFailure(app, problem, origin, mobile_return=mobile_return) from exc
        if previous_session_id and mobile is None:
            # Rotation: the browser's pre-login session (if any) dies here. Never on the app's
            # sign-in: the system browser's session is not the app's, and an unbound callback
            # link must not be able to end someone's browser session.
            await self.store.delete_session(previous_session_id)
        if app == "console" and await self._requester_only(session):
            # The console's paths mean nothing in the portal: its home, never return_to.
            log.info("login_sent_to_portal", subject=session.subject, tenant_id=session.tenant_id)
            if mobile is not None:
                # The mobile app serves both (D-160): it signs in again for a portal session.
                # Keycloak's own session stands, so there is no second prompt.
                return PortalInstead(self._login_again("portal", origin, "/", mobile))
            return PortalInstead(self.landing("portal", "/", origin))
        finished = await self._finish_login(session, app, pending, action_status)
        if session.break_glass and self.database is not None:
            # REQ-SEC-009 AC3: the other tenant admins are told, through the outbox.
            async with self.database.tenant_session(
                TenantContext(session.tenant_uuid, session.user_uuid)
            ) as tx:
                await record_event(
                    tx,
                    BreakGlassSignedIn(user_id=session.user_uuid),
                    aggregate_id=session.user_uuid,
                    aggregate_version=1,
                )
        facts = attempt.facts(
            SignInOutcome.SUCCESS,
            session.user_uuid,
            method=_stored_method(session),
            identity_provider=session.identity_provider,
        )
        await sign_in_log.record(self.database, session.tenant_uuid, facts)
        return finished

    async def _finish_side_flow(  # noqa: PLR0913 - the callback's parts, keyword-only
        self,
        pending: dict[str, Any],
        *,
        code: str | None,
        error: str | None,
        binding: str | None,
        host: str | None,
        current_session_id: str | None,
        client_ip: str | None,
        user_agent: str | None,
    ) -> "sso_test.TestFinished | confirm.ConfirmFinished":
        """A callback that creates no session: an admin's SSO test, or a confirmation.

        The SSO test runs in a private window by design (WP-039), so it has no binding. A
        confirmation (REQ-SEC-027) must come from the browser that started it (lane B A3).
        """
        if pending.get("test"):  # an admin's test of a single sign-on set-up (WP-039)
            return await sso_test.finish(self, pending, code=code, error=error)
        app: AppName = "portal" if pending.get("app") == "portal" else "console"
        _check_same_browser(
            pending, app, mobile=False, mobile_return=None, binding=binding, host=host
        )
        return await confirm.finish(
            self,
            pending,
            code=code,
            error=error,
            current_session_id=current_session_id,
            client_ip=client_ip,
            user_agent=user_agent,
        )

    async def _finish_login(
        self, session: Session, app: AppName, pending: dict[str, Any], action_status: str | None
    ) -> LoginResult:
        """Save the new session; say where the browser goes: the app (mobile) or the UI."""
        mobile = MobileStart.from_pending(pending)
        if mobile is not None:  # the person's session list names the phone (ADR-044 item 5)
            session = replace(
                session,
                device_platform=mobile.platform,
                app_version=mobile.app_version,
                mobile=True,
            )
        session_id = await self._save_new(session)
        log.info(
            "login",
            subject=session.subject,
            tenant_id=session.tenant_id,
            client=app,
            via_app=mobile is not None,  # not mobile=: SENSITIVE_KEY_PARTS redacts it
        )
        if mobile is not None:
            handoff = secrets.token_urlsafe(32)
            await self.store.put_handoff(
                handoff, {"session_id": session_id, "challenge": mobile.challenge}, HANDOFF_TTL
            )
            redirect = app_return(self.settings.mobile_redirect_uri, handoff=handoff)
            return LoginResult(session_id, session, redirect, mobile=True)
        origin = pending.get("origin")
        landing = self.landing(app, pending["return_to"], origin)
        if pending.get("account_action"):  # back to My account with Keycloak's result
            outcome = action_status if action_status in ACTION_STATUSES else "error"
            query = urlencode({"account_action": pending["account_action"], "status": outcome})
            landing += ("&" if "?" in landing else "?") + query
        return LoginResult(session_id, session, landing)

    def _login_again(
        self, app: AppName, origin: str | None, return_to: str, mobile: MobileStart | None
    ) -> str:
        """The BFF's own login address for another round (MFA enrolment, console to portal)."""
        params = {"app": app, "returnTo": return_to}
        if mobile is not None:
            params |= mobile.query()
        return f"{origin or self.origin(app)}/api/v1/auth/login?{urlencode(params)}"

    async def exchange_handoff(self, handoff: str, verifier: str) -> tuple[str, Session]:
        """The session a mobile hand-off code stands for (ADR-044), or 401 `handoff_invalid`.

        The code is spent on the first try, right or wrong: a guessed or replayed code never
        gets a second chance. Unknown, expired, used and mismatched codes look the same.
        """
        record = await self.store.take_handoff(handoff)
        if record is None or not verifier_matches(verifier, str(record["challenge"])):
            raise Unauthenticated(code="handoff_invalid")
        session_id = str(record["session_id"])
        data = await self.store.get_session(session_id)
        if data is None:  # ended in the minute between sign-in and exchange
            raise Unauthenticated(code="handoff_invalid")
        return session_id, Session.from_dict(data)

    def presented_session_id(self, request: Request) -> str | None:
        """The session ID a request carries: the browser's cookie, else the mobile header."""
        return request.cookies.get(self.cookie_name) or request.headers.get(SESSION_HEADER)

    async def quick_sign_in(
        self, who: quick.Persona, tenant_id: uuid.UUID, origin: str | None = None
    ) -> "LoginResult":
        """Dev-only quick sign-in (D-151): a demo tenant's persona, via Keycloak, then a session.

        The caller has checked the dev-only setting, the local address and that the host is the
        persona's own tenant's (D-242); `tenant_id` is that tenant.
        The password grant gives real Keycloak tokens; the TOTP code comes from the persona's
        dev-only authenticator secret (never logged). From there the normal path: the ID token
        is checked, the person provisioned, the MFA policy applied, and a session saved.
        Keycloak's refusal is a 403 naming the reason, never a 500 (the page shows it).
        """
        # The persona's own tenant's password and key (D-242), never another tenant's.
        pair = quick_sign_in_secrets(self.settings, who.tenant)
        if pair is None:
            raise ServiceUnavailable(code="quick_sign_in_not_configured")
        password, key = pair
        # Its own dev-only client (D-200): the console and portal never allow the password grant.
        client = self._quick_credentials()
        if client is None:
            raise ServiceUnavailable(code="quick_sign_in_not_configured")
        code: str | None = None
        if who.enrolled:
            step = await self._claim_step(who.email)
            code = quick.totp(quick.totp_value(key.get_secret_value().encode(), who.email), step)
        try:
            tokens = await self.oidc.password_grant(
                client, username=who.email, password=password.get_secret_value(), totp=code
            )
        except TokenRejectedError as exc:
            reason = quick.refusal(exc.error, exc.description)
            log.warning("quick_sign_in_refused", persona=who.code, reason=reason)
            raise PermissionDenied(code="quick_sign_in_refused", params={"reason": reason}) from exc
        identity = await self._identity(tokens, client, nonce=None)
        # Not a member of the persona's own tenant (D-242): `not_showcase` or `not_bank`.
        not_member = {"reason": f"not_{who.tenant}"}
        if not any(m.tenant_id == tenant_id for m in identity.memberships):
            await self._end_keycloak_session(client, tokens.refresh_token)
            raise PermissionDenied(code="quick_sign_in_refused", params=not_member)
        try:
            session = await self._new_session(identity, tokens, who.app, active=tenant_id)
        except MfaEnrolmentDue as exc:
            await self._end_keycloak_session(client, tokens.refresh_token)
            raise PermissionDenied(
                code="quick_sign_in_refused", params={"reason": "mfa_setup_required"}
            ) from exc
        except PermissionDenied as refused:
            # A policy refusal after Keycloak said yes (`mfa_not_used`, say): a quick sign-in has
            # no sign-in attempt to log it against, so say which here, with what the token showed
            # (method names only), and end the Keycloak session it opened.
            log.warning(
                "quick_sign_in_refused",
                persona=who.code,
                reason=refused.instance_code,
                amr=list(identity.amr),
                roles=sorted(identity.roles),
            )
            await self._end_keycloak_session(client, tokens.refresh_token)
            raise
        if session.tenant_id != str(tenant_id):
            await self._end_keycloak_session(client, tokens.refresh_token)
            raise PermissionDenied(code="quick_sign_in_refused", params=not_member)
        # Refreshed and ended through the client that issued its tokens (D-200). F2: the password
        # grant's ID token has no auth_time, so the session records the grant just made as the
        # sign-in (recent auth, REQ-SEC-027). The session only: the MFA decisions above judged
        # the token as Keycloak sent it (lane C's #832 review).
        session = replace(
            session,
            oidc_client=quick.QUICK_SIGN_IN_CLIENT,
            auth_time=session.auth_time
            or _iso_seconds(quick.sign_in_time(identity.auth_time, self.clock.now())),
        )
        session_id = await self._save_new(session)
        log.info("quick_sign_in", persona=who.code, tenant_id=session.tenant_id, client=who.app)
        # `origin`: the app's origin on the host the sign-in came from (F5: the tenant host).
        return LoginResult(session_id, session, self.landing(who.app, "/", origin))

    async def _claim_step(self, email: str) -> int:
        """A TOTP time step no earlier quick sign-in used, or a 409 to wait a moment."""
        ttl = timedelta(seconds=quick.TOTP_PERIOD * 3)
        for step in quick.candidate_steps(quick.time_step(self.clock.now())):
            if await self.store.claim_totp_step(email, step, ttl):
                return step
        # Both codes of this window are used: a wrong code would count toward the lock.
        raise Conflict(code="quick_sign_in_wait", params={"seconds": quick.TOTP_PERIOD})

    async def _requester_only(self, session: Session) -> bool:
        if self.database is None:  # pragma: no cover - a login needs the database
            return False
        return await requester_only(self.database, session.tenant_uuid, session.user_uuid)

    async def _login(
        self, app: AppName, code: str, pending: dict[str, Any], attempt: "Attempt"
    ) -> Session:
        client = self.client(app, pending.get("origin"))
        try:
            tokens = await self.oidc.exchange_code(client, code=code, verifier=pending["verifier"])
        except TokenRejectedError as exc:
            raise BadRequest(code="login_failed") from exc
        identity = await self._identity(tokens, client, nonce=pending["nonce"])
        if not identity.memberships:
            await self._end_keycloak_session(client, tokens.refresh_token)
            raise PermissionDenied(code="no_organization")
        try:
            return await self._new_session(identity, tokens, app, active=None, attempt=attempt)
        except PermissionDenied as exc:
            if exc.instance_code in SIGN_IN_REFUSALS:  # as no_organization: Keycloak's ends too
                await self._end_keycloak_session(client, tokens.refresh_token)
            raise

    async def _identity(
        self, tokens: TokenSet, client: ClientCredentials, *, nonce: str | None
    ) -> Identity:
        try:
            identity, _claims = await self._verified(tokens, client, nonce=nonce)
        except (InvalidTokenError, ClaimsError) as exc:
            log.warning("id_token_rejected", reason=str(exc))
            raise BadRequest(code="login_failed") from exc
        return identity

    async def _verified(
        self, tokens: TokenSet, client: ClientCredentials, *, nonce: str | None
    ) -> tuple[Identity, dict[str, Any]]:
        claims = await self.oidc.verify_id_token(tokens.id_token)
        validate_claims(
            claims, issuer=self.oidc.issuer, client_id=client.client_id, nonce=nonce,
            now=self.clock.now(),
        )  # fmt: skip
        return identity_from(claims), dict(claims)

    async def verified_identity(
        self, tokens: TokenSet, client: ClientCredentials, *, nonce: str
    ) -> tuple[Identity, dict[str, Any]]:
        """The verified, nonce-bound identity and its claims (a confirmation, REQ-SEC-027).

        A token that fails any check is refused (PermissionDenied), never trusted.
        """
        try:
            return await self._verified(tokens, client, nonce=nonce)
        except (InvalidTokenError, ClaimsError) as exc:
            log.warning("id_token_rejected", reason=str(exc))
            raise PermissionDenied(code="reauth_failed") from exc

    async def session_for_confirmed(self, request: Request) -> Session | None:
        """The browser's session as stored now (after a confirmation), or None."""
        session_id = request.cookies.get(self.cookie_name)
        record = await self.store.get_session(session_id) if session_id else None
        return Session.from_dict(record) if record else None

    async def save_existing(self, session_id: str, session: Session) -> bool:
        """Replace a session only if it still exists (never bring back a signed-out one)."""
        return await self._save(session_id, session, only_if_present=True)

    async def end_keycloak_session_quietly(self, session: Session) -> None:
        """End a session's Keycloak session through its refresh token; a failure is logged.

        Through the client that issued its tokens (D-200): a confirmed quick sign-in's old
        tokens are the dev quick-sign-in client's.
        """
        try:
            await self._end_keycloak_session_of(session)
        except IdentityProviderUnavailable:
            log.warning("keycloak_logout_failed", subject=session.subject)

    async def provider_reauthenticates(self, session: Session) -> bool:
        """Whether this session's identity provider re-authenticates on request (REQ-SEC-027).

        OIDC providers SupportX creates pass `prompt` and `max_age` on (sso.py); a SAML provider
        is not proven to, so its people cannot confirm (fail closed, lane B A4). No provider
        (a password sign-in): Keycloak asks for the password itself.
        """
        if session.identity_provider is None:
            return True
        if self.database is None:
            return False
        return (
            await sso_service.provider_protocol(
                self.database, session.tenant_uuid, session.identity_provider
            )
            == "oidc"
        )

    async def _admit(self, tenant_id: uuid.UUID, app: AppName, address: str | None) -> bool:
        """Whether the tenant's allow-list for `app` admits `address` (REQ-SEC-034)."""
        if self.database is None:  # pragma: no cover - a sign-in needs the database
            return True
        rules = await tenant_network_rules(self.database, tenant_id)
        return admitted(rules, NetworkApp(app), address_of(address))

    async def _log_refusal(
        self,
        identity: Identity,
        active: uuid.UUID | None,
        attempt: "Attempt | None",
        reason: str = IP_NOT_ALLOWED,
    ) -> None:
        """A refusal, logged ONLY in the tenant the attempt was aimed at (lane B's #455 review).

        The tenant whose own address (organization) the sign-in started on, else the one asked
        for (a tenant switch or a quick sign-in), else none: never every tenant the person is in,
        which would tell one tenant about attempts on another. The person is named only where
        they exist.
        """
        if attempt is None or self.database is None:
            return
        aimed = next(
            (
                m.tenant_id
                for m in identity.memberships
                if attempt.organization is not None and m.alias == attempt.organization
            ),
            active,
        )
        if aimed is None:
            return
        known = await known_user_id(self.database, aimed, identity.subject)
        facts = attempt.facts(SignInOutcome.FAILED, known, reason=reason)
        await sign_in_log.record(self.database, aimed, facts)

    async def _provider_tenants(
        self, identity: Identity, choices: list[TenantChoice]
    ) -> list[TenantChoice]:
        """The person's tenants a brokered sign-in may open: only the one owning its provider.

        Every tenant shares one realm (ADR-006) and sets up its own identity providers, and a
        provider's sign-in can land on an account that is also a member of other tenants. A
        session through tenant X's provider must never open tenant Y, so it may enter only a
        tenant whose own (live) provider has this alias. A password sign-in is unaffected.
        """
        alias = identity.identity_provider
        if alias is None:
            return choices
        assert self.database is not None  # noqa: S101 - _new_session checked it
        return [
            c
            for c in choices
            if await sso_service.provider_protocol(self.database, uuid.UUID(c.tenant_id), alias)
            is not None
        ]

    async def _choose_tenant(
        self,
        identity: Identity,
        app: AppName,
        active: uuid.UUID | None,
        attempt: "Attempt | None",
    ) -> tuple[list[TenantChoice], TenantChoice]:
        """The person's tenants and the one this session opens (REQ-SEC-034's address check)."""
        assert self.database is not None  # noqa: S101 - _new_session checked it
        client_ip = attempt.ip if attempt is not None else None
        choices: list[TenantChoice] = []
        for membership in identity.memberships:
            name = await tenant_name(self.database, membership.tenant_id)
            if name is not None:
                choices.append(TenantChoice(str(membership.tenant_id), name))
        if not choices:
            raise PermissionDenied(code="tenant_not_provisioned")
        # A brokered sign-in opens only the tenant owning its provider, checked before anyone is
        # looked up or created; the session's tenant list (and so a later switch) holds only it.
        brokered = await self._provider_tenants(identity, choices)
        if not brokered:
            log.warning(
                "sso_provider_outside_tenants", identity_provider=identity.identity_provider
            )
            await self._log_refusal(identity, active, attempt, reason=SSO_PROVIDER_ELSEWHERE)
            raise PermissionDenied(code=SSO_PROVIDER_ELSEWHERE)
        choices = brokered
        # REQ-SEC-034: only a tenant whose allow-list admits this address, checked BEFORE the
        # person is looked up or created, so a refused attempt changes nothing (lane B).
        admitted_choices = [
            c for c in choices if await self._admit(uuid.UUID(c.tenant_id), app, client_ip)
        ]
        if not admitted_choices:
            await self._log_refusal(identity, active, attempt)
            raise PermissionDenied(code=IP_NOT_ALLOWED)
        target = next((c for c in admitted_choices if active and c.tenant_id == str(active)), None)
        if target is None:
            if active is not None:  # asked for one tenant, and that one refuses the address
                await self._log_refusal(identity, active, attempt)
                raise PermissionDenied(code=IP_NOT_ALLOWED)
            target = admitted_choices[0]
        return choices, target

    async def _second_factor(  # noqa: PLR0913 - the sign-in's facts, keyword-only
        self,
        identity: Identity,
        synced: mfa_service.Synced,
        now: datetime,
        *,
        attempt: "Attempt | None",
        tenant_id: uuid.UUID,
        required_here: bool,
        break_glass: bool,
        mobile_mfa: bool = False,
    ) -> bool:
        """The sign-in's MFA rules; True when a factor was added beside another (to notice).

        The identity provider's MFA is trusted after a single sign-on unless the tenant also
        requires SupportX's (REQ-SEC-026, `required_here`); then an SSO user enrols first too.
        WP-057 S6a: MFA counts only when this sign-in's verified token shows a second factor
        (`amr` otp or hwk), never because the person holds one; break-glass always needs it. A
        factor set up during this very sign-in (Keycloak's enrol action) leaves no `amr` entry
        and is not held against it.
        """
        mfa = synced.status
        if required_here and mfa.must_enrol(now):
            if not synced.enforced:
                # Keycloak could not be told: never loop through sign-in, say so instead.
                raise PermissionDenied(code="mfa_enrolment_unavailable")
            raise MfaEnrolmentDue
        # Held before this sign-in: SupportX recorded it at an earlier one, or Keycloak's own
        # creation time is plainly older than this sign-in (#659's e2e: Keycloak may stamp
        # auth_time after the factor it enrolled in this very flow).
        had_factor = synced.enrolled_before or (
            synced.factors_created_ms is not None
            and mfa_rules.set_up_before(synced.factors_created_ms, identity.auth_time)
        )
        refusal = mfa_rules.second_factor_refusal(
            # Break-glass, and a mobile sign-in where the tenant asks for a second factor on
            # mobile (REQ-SEC-047), need it shown in this sign-in's token too.
            required=break_glass or mobile_mfa or (required_here and mfa.mode == "required"),
            had_factor=had_factor,
            used=mfa_rules.mfa_used(identity.amr),
        )
        if refusal is not None:
            if refusal == mfa_rules.MFA_NOT_USED:
                # The recovery-code watch (#798, #872): a sign-in Keycloak let through, refused
                # here for showing no second factor. What the token said, to tell a Keycloak
                # omission from a misreading: method codes and the level only (the request ID
                # and tenant are bound to the log line), never the token, subject or a name.
                log.warning(
                    "mfa_not_used_refusal",
                    amr=list(identity.amr),
                    acr=identity.acr,
                    tenant=str(tenant_id),
                )
            await self._log_policy_refusal(tenant_id, identity, attempt, refusal)
            raise PermissionDenied(code=refusal)
        # Ruling (b): the route audits it and tells the person (`mfa_added_at_sign_in`).
        return synced.credentials is not None and mfa_rules.added_beside_another(
            synced.credentials, identity.auth_time
        )

    async def _new_session(
        self,
        identity: Identity,
        tokens: TokenSet,
        app: AppName,
        *,
        active: uuid.UUID | None,
        attempt: "Attempt | None" = None,
    ) -> Session:
        if self.database is None:
            raise ServiceUnavailable(code="database_not_configured")
        now = self.clock.now()
        choices, target = await self._choose_tenant(identity, app, active, attempt)
        # REQ-SEC-009/026 (WP-057 S1b): how this person may sign in here, judged from the verified
        # token before anyone is created; a refusal ends Keycloak's session too (_login).
        method = sign_in_method(identity)
        rule, person, also_mfa = await break_glass.policy_facts(
            self.database, uuid.UUID(target.tenant_id), identity
        )
        verdict = judge(rule, person, method)
        if verdict.refusal is not None:
            await self._log_policy_refusal(
                uuid.UUID(target.tenant_id), identity, attempt, verdict.refusal
            )
            raise PermissionDenied(code=verdict.refusal)
        # WP-057 S4c-1 (lane B (4)): a vendor support account signs in only within its grant
        # and, when the grant has one, from its address list; before anyone is provisioned.
        support = await support_grants.sign_in_refusal(
            self.database,
            uuid.UUID(target.tenant_id),
            identity.subject,
            attempt.ip if attempt is not None else None,
            identity_provider=identity.identity_provider,
        )
        if support is not None:
            await self._log_policy_refusal(uuid.UUID(target.tenant_id), identity, attempt, support)
            raise PermissionDenied(code=support)
        # WP-057 S6b (REQ-SEC-047 AC1): the tenant's mobile policy, before anyone is provisioned.
        mobile = await self._mobile_policy(uuid.UUID(target.tenant_id), identity, attempt)
        # D-177: whether this person already had an account here, for the link audit below.
        existed = (
            await known_user_id(self.database, uuid.UUID(target.tenant_id), identity.subject)
            if identity.identity_provider is not None
            else None
        )
        user = await provision_user(
            self.database,
            uuid.UUID(target.tenant_id),
            identity,
            now,
            client=app,
            reason="login",
            on_roles_mapped=self.on_roles_mapped,
            directory=self._directory,
        )
        if existed is not None and identity.identity_provider is not None:
            await self._audit_first_link(
                uuid.UUID(target.tenant_id), user.user_id, identity.identity_provider, app, attempt
            )
        # WP-057 S5c-1b (REQ-SEC-014): the roles and groups this sign-in's IdP groups give.
        await self._follow_sign_in_groups(
            uuid.UUID(target.tenant_id), user.user_id, identity, attempt
        )
        synced = await mfa_service.on_sign_in(
            self.database, self.identity_admin, uuid.UUID(target.tenant_id), user.user_id
        )
        mfa = synced.status
        # The tenant asks for a second factor on mobile (REQ-SEC-047): enrol first, no grace.
        if mobile is not None and mobile.mobile_mfa_required and not mfa.enrolled:
            # No grace on mobile: Keycloak is told to make them enrol now, whatever the grace.
            told = synced.enforced or await mfa_service.require_enrolment(
                self.database, self.identity_admin, uuid.UUID(target.tenant_id), user.user_id
            )
            if not told:
                # Keycloak could not be told: never loop through sign-in, say so instead.
                raise PermissionDenied(code="mfa_enrolment_unavailable")
            raise MfaEnrolmentDue
        added = await self._second_factor(
            identity,
            synced,
            now,
            attempt=attempt,
            tenant_id=uuid.UUID(target.tenant_id),
            required_here=requires_supportx_mfa(method, also_require_mfa=also_mfa),
            break_glass=verdict.break_glass,
            mobile_mfa=mobile is not None and mobile.mobile_mfa_required,
        )
        built = Session(
            mfa_due_at=None if mfa.due_at is None else mfa.due_at.isoformat(),
            subject=identity.subject,
            user_id=str(user.user_id),
            tenant_id=target.tenant_id,
            tenant_name=user.tenant_name,
            tenants=choices,
            email=identity.email,
            display_name=identity.display_name,
            locale=identity.locale,
            user_type=user.user_type,  # the stored type, not the token's (D-029)
            roles=list(identity.roles),
            client=app,
            csrf_token=secrets.token_urlsafe(32),
            created_at=now,
            last_seen_at=now,
            access_expires_at=now + timedelta(seconds=tokens.expires_in),
            access_token=tokens.access_token,
            refresh_token=tokens.refresh_token,
            id_token=tokens.id_token,
            keycloak_session_id=identity.keycloak_session_id,
            idle_seconds=user.session_idle_seconds
            if mobile is None
            else mobile.mobile_session_limits(app)[0],
            absolute_seconds=user.session_absolute_seconds
            if mobile is None
            else mobile.mobile_session_limits(app)[1],
            sign_in_method=method.value,
            identity_provider=identity.identity_provider,
            break_glass=verdict.break_glass,
            mfa_used=mfa_rules.mfa_used(identity.amr),
            mfa_added_at_sign_in=added,
            # Where and on what it signed in (REQ-SEC-030), and when the person last proved who
            # they are (REQ-SEC-027): the verified ID token's auth_time, at login only.
            sign_in_ip=attempt.ip if attempt is not None else None,
            device=device(attempt.user_agent) if attempt is not None else None,
            auth_time=_iso_seconds(identity.auth_time),
            place=await self.place_at(
                uuid.UUID(target.tenant_id), attempt.ip if attempt is not None else None
            ),
        )
        if attempt is not None:
            # REQ-SEC-033: a browser or device they have not used before tells the person.
            await known_devices.on_sign_in(
                self.database,
                tenant_id=uuid.UUID(target.tenant_id),
                user_id=user.user_id,
                keys=self.device_keys,
                device=built.device,
                ip=attempt.ip,
                place=built.place,
                now=now,
            )
        if user.user_type == SUPPORT_USER_TYPE:
            # The engineer finished Keycloak's required actions: the grant is in use (lane B (7)).
            await support_grants.mark_first_use(
                self.database, uuid.UUID(target.tenant_id), user.user_id
            )
        return built

    async def place_at(self, tenant_id: uuid.UUID, ip: str | None) -> dict[str, Any] | None:
        """The approximate place of `ip` in `tenant_id` (its site map, then GeoIP), stored form.

        Help for the person reading their sessions or sign-ins, never a reason to fail one: no
        address, no database or no match is simply no place.
        """
        if ip is None or self.database is None:
            return None
        networks = await site_networks.tenant_site_networks(self.database, tenant_id)
        found = place_of(ip, networks, self.geo.lookup)
        return None if found is None else found.to_dict()

    async def _audit_first_link(
        self,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        identity_provider: str,
        app: AppName,
        attempt: "Attempt | None",
    ) -> None:
        """D-177: an existing account's first sign-in through a provider is a link, audited once.

        Keycloak links a provider's person to an existing account only after that account proved
        itself (`trustEmail` off); SupportX records when the link is first used, in the account's
        own tenant, naming the provider. A brand-new account is no link and is not recorded.
        """
        assert self.database is not None  # noqa: S101 - _new_session checked it
        if await sign_in_log.signed_in_through(
            self.database, tenant_id, user_id, identity_provider
        ):
            return
        facts = replace(
            WORKER,
            client=type(WORKER.client)(app),
            ip=attempt.ip if attempt is not None else None,
            user_agent=attempt.user_agent if attempt is not None else None,
        )
        await record_alone(
            self.database,
            TenantContext(tenant_id, user_id),
            action_code="identity_provider.account_linked",
            facts=facts,
            object_type="user",
            object_id=user_id,
            details={"identity_provider": identity_provider},
        )

    async def _mobile_policy(
        self, tenant_id: uuid.UUID, identity: Identity, attempt: "Attempt | None"
    ) -> "identity_settings.IdentitySettingsView | None":
        """A mobile sign-in's settings (None for the web apps); refused when the app is off.

        AC1: refused before anyone is provisioned or any session exists, with the tenant's own
        message in the person's language (else the tenant's default; else the app's built-in
        text), cleaned to plain text. Logged in the sign-in log as any policy refusal.
        """
        if attempt is None or not attempt.mobile:
            return None
        assert self.database is not None  # noqa: S101 - _new_session checked it
        async with self.database.tenant_session(TenantContext(tenant_id)) as session:
            found = await identity_settings.get_identity_settings(session)
            _offered, default = await offered_languages(session)
        if found.mobile_allowed:
            return found
        await self._log_policy_refusal(tenant_id, identity, attempt, MOBILE_NOT_ALLOWED)
        text = mobile_rules.refusal_message(found.mobile_policy(), identity.locale, default)
        raise PermissionDenied(
            code=MOBILE_NOT_ALLOWED, params={} if text is None else {"tenant_message": text}
        )

    async def _log_policy_refusal(
        self,
        tenant_id: uuid.UUID,
        identity: Identity,
        attempt: "Attempt | None",
        reason: str,
    ) -> None:
        """A single sign-on refusal in the tenant being entered, naming the person if known."""
        if attempt is None or self.database is None:
            return
        known = await known_user_id(self.database, tenant_id, identity.subject)
        facts = attempt.facts(
            SignInOutcome.FAILED,
            known,
            reason=reason,
            method=sign_in_method(identity),
            identity_provider=identity.identity_provider,
        )
        await sign_in_log.record(self.database, tenant_id, facts)

    async def _follow_sign_in_groups(
        self,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        identity: Identity,
        attempt: "Attempt | None",
    ) -> None:
        """Follow this sign-in's groups through the tenant's own provider (WP-057 S5c-1b).

        Only a brokered sign-in through this tenant's provider (S1b's verified `sx_idp`, the
        row this tenant owns) that follows groups (OIDC). Under the person's lock: read and
        clear that provider's four attributes, judge them, then follow, in one transaction
        whose commit invalidates compiled permissions before the session exists (lane B (5)).
        - Seen absent, an overage, or a list out of bounds: no change, `idp_groups_unverified`.
        - An admin-API failure at the read or clear, or a failed follow: the sign-in is refused
          (`idp_groups_unavailable`), nothing applied (lane B's condition 4). Break-glass sign-ins
          are password sign-ins and never come here.
        """
        alias = identity.identity_provider
        if alias is None or self.identity_admin is None:
            return
        assert self.database is not None  # noqa: S101 - _new_session checked it
        names = sso_domain.group_attributes(alias)
        async with self.database.tenant_session(TenantContext(tenant_id)) as session:
            provider = (
                await session.execute(
                    select(SsoProvider.id, SsoProvider.protocol, SsoProvider.settings).where(
                        SsoProvider.alias == alias, SsoProvider.deleted_at.is_(None)
                    )
                )
            ).one_or_none()
            if provider is None or provider.protocol != "oidc":
                return
            if sso_service.following_claim(provider.settings) is None:
                return
            await group_mappings.lock_person(session, user_id)
            try:
                values = await self.identity_admin.take_attributes(identity.subject, names.all())
            except (IdentityAdminUnavailable, IdentityAdminNotConfigured, IdentityAdminRefused):
                await self._log_policy_refusal(tenant_id, identity, attempt, IDP_GROUPS_UNAVAILABLE)
                raise PermissionDenied(code=IDP_GROUPS_UNAVAILABLE) from None
            judged = group_rules.judge_sign_in_groups(
                values,
                group_rules.GroupAttributeNames(
                    groups=names.groups,
                    seen=names.seen,
                    overage=names.overage,
                    hasgroups=names.hasgroups,
                ),
            )
            if judged.groups is None:
                # Nothing to trust: what the person holds stays as it is (G2).
                log.warning("idp_groups_unverified", reason=judged.reason, alias=alias)
                return
            try:
                await group_mappings.follow(
                    session,
                    source_kind=group_rules.SourceKind.SSO,
                    source_id=provider.id,
                    user_id=user_id,
                    group_ids=judged.groups,
                )
            except AppError:
                await self._log_policy_refusal(tenant_id, identity, attempt, IDP_GROUPS_UNAVAILABLE)
                raise PermissionDenied(code=IDP_GROUPS_UNAVAILABLE) from None

    async def _directory(self, subject: str) -> dict[str, str | None]:
        """Department and site the person's identity provider sent (best effort, WP-039)."""
        if self.identity_admin is None:
            return {}
        try:
            attributes = await self.identity_admin.user_attributes(subject)
        except (IdentityAdminUnavailable, IdentityAdminNotConfigured):
            log.warning("directory_attributes_unavailable")
            return {}
        found: dict[str, str | None] = {}
        for key, name in (("department", DEPARTMENT_ATTRIBUTE), ("site", SITE_ATTRIBUTE)):
            values = attributes.get(name) or []
            found[key] = values[0] if values else None
        return found

    async def _save_new(self, session: Session) -> str:
        session_id = secrets.token_urlsafe(32)
        await self._save(session_id, session)
        await self._sessions_changed(session.tenant_uuid, session.user_uuid)
        return session_id

    async def _sessions_changed(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> None:
        if self.sessions_changed is not None:
            await self.sessions_changed(tenant_id, user_id)

    def _limits(self, session: Session) -> tuple[timedelta, timedelta]:
        """How long a session may sit idle and live in all.

        D-255: a quick sign-in (demo) session gets 2 hours idle and 8 in all, whatever the
        installation's own limits, so a demo's pauses never sign the persona out. The dev-only
        gates decide whether such a session can exist at all (bff/quick.py).
        """
        return quick.session_limits(session.oidc_client, self.idle, self.absolute)

    async def _save(
        self, session_id: str, session: Session, *, only_if_present: bool = False
    ) -> bool:
        """Store the session; with `only_if_present`, False (nothing written) if it is gone."""
        idle, absolute = self._limits(session)
        ttl = session.ttl(self.clock.now(), idle=idle, absolute=absolute)
        return await self.store.put_session(
            session_id, session.to_dict(), ttl, only_if_present=only_if_present
        )

    # --- every request -------------------------------------------------------------------------

    async def _admit_or_end(self, session_id: str, session: Session, request: Request) -> None:
        """The allow-list again at every refresh (REQ-SEC-034).

        A changed list, or a session carried to another network, ends within one access
        token's life. It is checked even when another request holds the refresh, because this
        request's own address counts too.
        """
        if not await self._admit(
            session.tenant_uuid, _client_app(session), client_address(request)
        ):
            await self.store.delete_session(session_id)
            raise PermissionDenied(code=IP_NOT_ALLOWED)

    async def session_for(self, request: Request) -> tuple[str, Session] | None:
        """The request's valid session (refreshed if needed), None without a cookie or record.

        The mobile app sends its session ID in a header instead of a cookie (ADR-044); the rest
        (expiry, CSRF on writes, refresh) is the same.
        """
        session_id = self.presented_session_id(request)
        if not session_id:
            return None
        data = await self.store.get_session(session_id)
        if data is None:
            return None
        session = Session.from_dict(data)
        now = self.clock.now()
        idle, absolute = self._limits(session)
        if session.expiry(now, idle=idle, absolute=absolute) is not None:
            await self.store.delete_session(session_id)
            raise Unauthenticated(code="session_expired")
        await self._refuse_ended(session_id, session)
        await self._refuse_quick_off(session_id, session)
        if request.method not in SAFE_METHODS:
            self._check_csrf(request, session)
        if session.needs_refresh(now):
            # The allow-list first: an address about to be refused never costs a token rotation.
            await self._admit_or_end(session_id, session, request)
            refreshed = await self._refresh(session_id, session)
            if refreshed is None:
                # Another request holds the refresh: answer with what we read, but never save it.
                # With refresh-token rotation (the realm's revokeRefreshToken, audit row 26) a
                # save here could put back the token the other request has just spent.
                return session_id, session
            session = refreshed
        if session.needs_refresh(now) or now - session.last_seen_at >= TOUCH_INTERVAL:
            session = session.touched(now)
            if not await self._save(session_id, session, only_if_present=True):
                raise Unauthenticated(code="session_expired")  # signed out meanwhile
        return session_id, session

    async def listed_sessions(
        self, tenant_id: uuid.UUID, user_id: uuid.UUID, *, current: str | None = None
    ) -> list["ListedSession"]:
        """A person's live sessions, newest use first (ADR-044 item 5); `current`: this one."""
        mine = public_id(current) if current else None
        rows = await self.store.user_sessions(user_key(str(tenant_id), str(user_id)))
        found = [
            ListedSession(
                id=sid,
                client=str(meta.get("client") or ""),
                platform=meta.get("platform"),
                app_version=meta.get("app_version"),
                started_at=_moment(meta.get("created_at")),
                last_used_at=_moment(meta.get("last_seen_at")),
                current=sid == mine,
                ip=meta.get("ip"),
                device=meta.get("device"),
                place=meta.get("place") if isinstance(meta.get("place"), dict) else None,
            )
            for sid, meta in rows
        ]
        return sorted(found, key=lambda s: s.last_used_at or s.started_at or _EPOCH, reverse=True)

    async def end_listed_session(
        self,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        session: str,
        *,
        keep_keycloak_session: str | None = None,
    ) -> bool:
        """End one of a person's sessions by its listed id; its next call answers 401.

        Its Keycloak session ends too (WP-057 S2a, the coordinator's rule), so its refresh token
        is spent, unless it is `keep_keycloak_session`: the caller's own, shared by the console and
        portal of one browser, which only ends locally. Their live connections in the tenant are
        cut too, so the ended one can't keep listening; the others reconnect with their own
        sessions (as after a sign-out).
        """
        ended = await self._take_and_end(
            user_key(str(tenant_id), str(user_id)), session, keep_keycloak_session
        )
        if ended:
            await self._sessions_changed(tenant_id, user_id)
            if self.end_realtime is not None:
                await self.end_realtime(tenant_id, user_id)
        return ended

    async def end_quick_sign_in_sessions(
        self, tenant_id: uuid.UUID, user_ids: Sequence[uuid.UUID]
    ) -> int:
        """End these people's quick sign-in sessions in the tenant now; how many (D-245).

        Only sessions the quick sign-in's own client issued: the same person signed in the normal
        way (the 8 Jan demo types its passwords) keeps that session. Each ends as a listed
        session does: its Keycloak session too, and its live connections are cut.
        """
        count = 0
        for user_id in user_ids:
            key = user_key(str(tenant_id), str(user_id))
            for listed in await self.store.listed_by_client(key, quick.QUICK_SIGN_IN_CLIENT):
                if await self.end_listed_session(tenant_id, user_id, listed):
                    count += 1
        return count

    async def _refuse_quick_off(self, session_id: str, session: Session) -> None:
        """A quick sign-in session whose tenant has it off now ends (D-245: switch, or list)."""
        if session.oidc_client != quick.QUICK_SIGN_IN_CLIENT or self.database is None:
            return
        async with self.database.tenant_session(TenantContext(session.tenant_uuid)) as db:
            on = await quick_sign_in_settings.enabled_for(db, self.settings, session.tenant_uuid)
        if not on:
            await self.store.delete_session(session_id)
            raise Unauthenticated(code="session_expired")

    async def end_other_sessions(self, session_id: str, session: Session) -> int:
        """Sign out everywhere else (REQ-SEC-030 AC2): every other session in this tenant ends.

        This one stays working. Each ended session's Keycloak session ends too, except a twin
        sharing this one's Keycloak session (the console and portal of this browser), which ends
        here only, so signing out the others never signs this browser out. How many ended.
        """
        mine = public_id(session_id)
        key = user_key(session.tenant_id, session.user_id)
        ended = 0
        for listed, _meta in await self.store.user_sessions(key):
            if listed == mine:
                continue
            if await self._take_and_end(key, listed, session.keycloak_session_id):
                ended += 1
        if ended:
            await self._sessions_changed(session.tenant_uuid, session.user_uuid)
            if self.end_realtime is not None:
                await self.end_realtime(session.tenant_uuid, session.user_uuid)
        return ended

    async def _take_and_end(self, key: str, listed: str, keep_keycloak_session: str | None) -> bool:
        """End one listed session here and, unless it shares the kept one, at Keycloak."""
        record = await self.store.take_listed_session(key, listed)
        if record is None:
            return False
        try:
            ended = Session.from_dict(record) if record else None
        except (KeyError, TypeError, ValueError):
            ended = None  # unreadable: it is gone here, and its token expires on its own
        if ended is None or not ended.refresh_token:
            return True
        if keep_keycloak_session is not None and ended.keycloak_session_id == keep_keycloak_session:
            return True  # this browser's own Keycloak session: ended here only
        try:
            await self._end_keycloak_session_of(ended)
        except IdentityProviderUnavailable:
            log.warning("keycloak_logout_failed", subject=ended.subject)
        return True

    async def end_sessions(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> None:
        """End every session of a person in a tenant, now (REQ-SEC-031).

        Their next request gets 401, and their live connections in the tenant close at once
        (AC1: within 5 seconds). The marker outlives the longest possible session (a tenant's
        limits can exceed the platform default). Their Keycloak sessions stay: Keycloak's user is
        shared by every tenant they belong to (D-094), and signing in again here is refused.
        """
        await self.store.end_user_sessions(
            user_key(str(tenant_id), str(user_id)), self.clock.now(), MAX_SESSION
        )
        if self.end_realtime is not None:
            await self.end_realtime(tenant_id, user_id)

    async def _refuse_ended(self, session_id: str, session: Session) -> None:
        """401 for a session ended since it began: the person's, or the tenant's mobile ones."""
        ended = await self.store.user_sessions_ended(user_key(session.tenant_id, session.user_id))
        if ended is not None and session.created_at <= ended:
            # Deactivated or sign-in turned off since (REQ-ADM-010 AC1): over at once.
            await self.store.delete_session(session_id)
            raise Unauthenticated(code="session_expired")
        if session.mobile:
            # The tenant switched the mobile app off since (REQ-SEC-047 AC1): its sessions end.
            off = await self.store.user_sessions_ended(mobile_key(session.tenant_id))
            if off is not None and session.created_at <= off:
                await self.store.delete_session(session_id)
                raise Unauthenticated(code=MOBILE_NOT_ALLOWED)

    async def end_mobile_sessions(self, tenant_id: uuid.UUID) -> None:
        """End every mobile app session of the tenant now: the app was switched off (AC1).

        The app's next request gets 401 `mobile_not_allowed`; its next sign-in is refused with
        the tenant's message. The marker outlives the longest mobile session.
        """
        await self.store.end_user_sessions(
            mobile_key(str(tenant_id)), self.clock.now(), MAX_SESSION
        )

    async def check_address(self, request: Request) -> None:
        """Refuse a signed-in request from outside its tenant's list for its app (REQ-SEC-034).

        For what turns a session into more access between refreshes: the realtime tokens
        (lane B's condition 3). An API key's call was checked when the key was (api_keys.py).
        """
        session_id = self.presented_session_id(request)
        data = await self.store.get_session(session_id) if session_id else None
        if data is None:
            return
        session = Session.from_dict(data)
        address = client_address(request)
        if not await self._admit(session.tenant_uuid, _client_app(session), address):
            raise PermissionDenied(code=IP_NOT_ALLOWED)
        if session.user_type == SUPPORT_USER_TYPE and self.database is not None:
            # No realtime token once a support grant has ended (lane B (4)): its open connections
            # were cut when it ended, and none can start again.
            refusal = await support_grants.request_refusal(
                self.database, session.tenant_uuid, session.user_uuid, address
            )
            if refusal is not None:
                raise PermissionDenied(code=refusal.reason)

    async def resolve(self, request: Request) -> TenantContext | None:
        """`SessionResolver` for app.core.tenancy: an API key's call, or the session's user.

        A key in `Authorization: Bearer sxk_…` is checked first and alone: no cookie, so no CSRF
        either (D-128). A request carrying both is the key's call.
        """
        key = api_keys.bearer(request.headers.get("authorization"))
        if key is not None:
            if self.database is None:
                raise ServiceUnavailable(code="api_keys_unavailable")
            # A key can never confirm who holds it (REQ-SEC-027): sensitive routes refuse it.
            record_freshness(
                request, SignInFreshness(interactive=False, recent=False, api_key=True)
            )
            return await api_keys.authenticate(
                self.database, self.settings, key, RequestFacts.of(request), self.clock.now()
            )
        found = await self.session_for(request)
        if found is None:
            return None
        session_id, session = found
        grant_id, masked, names_masked = None, False, False
        if session.user_type == SUPPORT_USER_TYPE:
            await self._check_support(request, session_id, session)
            # Lane B (7): its every audited write names the grant ("Extravis support"); people's
            # e-mail and phone are always masked (D-180); names only on the grant's tick (0188).
            grant_id, _unmasked = support_grants.judged_grant(
                session.tenant_uuid, session.user_uuid
            )
            names_masked = support_grants.judged_names_masked(
                session.tenant_uuid, session.user_uuid
            )
            if grant_id is None:
                # Admitted with no grant to name: never a support request audited as a plain
                # person (lane B's #561 review, (1)). Refused like an ended grant.
                raise Unauthenticated(code=support_grants.INACTIVE)
            masked = True
        record_freshness(request, self._freshness(session))
        context = TenantContext(
            tenant_id=session.tenant_uuid,
            user_id=session.user_uuid,
            roles=frozenset(session.roles),
            support_grant_id=grant_id,
            mask_contacts=masked,
            mask_names=names_masked,
            access_source=access_source_of(session),
        )
        named = request.headers.get(previews.HEADER)
        if named is None:
            return context
        if grant_id is not None:  # a vendor support session never previews (condition 4)
            raise PermissionDenied(code=previews.ENDED)
        return await self._previewing(request, session_id, context, named)

    async def _previewing(
        self, request: Request, session_id: str, admin: TenantContext, named: str
    ) -> TenantContext:
        """The request as the previewed person, read-only (PRT-032; lane B's conditions 1-8).

        The preview must be live, bound to this very session and its admin, and in time; the
        admin must still hold `users.preview` and still may preview the person (condition 3,
        both subjects cached), else it ends `refused_later`. Its route template is noted (8).
        """
        policy = getattr(request.app.state, AUTHORIZER_STATE, None)
        if self.database is None or policy is None or admin.user_id is None:
            raise PermissionDenied(code=previews.ENDED)
        try:
            preview_id = uuid.UUID(named)
        except ValueError:
            raise PermissionDenied(code=previews.ENDED) from None
        now = self.clock.now()
        hidden = False
        async with self.database.tenant_session(admin) as db:
            preview = await previews.live(db, preview_id, admin.user_id, session_id, now)
            if preview is not None:
                admin_subject = await policy.subject(
                    admin.tenant_id, admin.user_id, db, source=admin.access_source
                )
                person_subject = await policy.subject(admin.tenant_id, preview.person_id, db)
                route = request.scope.get("route")
                seen = getattr(route, "path", None) or previews.UNROUTED
                if not previews.allowed(admin_subject, person_subject):
                    await previews.end(db, admin.user_id, preview.id, "refused_later", now)
                    preview = None
                elif previews.personal(seen):
                    hidden = True  # condition 5: the person's private things, even as GETs
                elif request.method in PREVIEW_METHODS:  # a refused write was never seen
                    await previews.note_route(db, preview.id, seen)
        # Refused only now, so an end written above (expired, refused_later) is committed.
        if preview is None:
            raise PermissionDenied(code=previews.ENDED)
        if hidden:
            raise PermissionDenied(code=previews.NOT_AVAILABLE)
        return TenantContext(
            tenant_id=admin.tenant_id,
            user_id=preview.person_id,
            previewed_by=admin.user_id,
            preview_id=preview.id,
        )

    async def _check_support(self, request: Request, session_id: str, session: Session) -> None:
        """A vendor support session's every request: its grant in time and its address allowed.

        WP-057 S4c-1 (lane B (4), (6)): a refusal deletes the session, so the client's next call
        has none and the refusal is logged once, not per retry. The address is the same one the
        REQ-SEC-034 check reads (trusted proxies only).
        """
        if self.database is None:
            raise Unauthenticated(code=support_grants.INACTIVE)
        refusal = await support_grants.request_refusal(
            self.database, session.tenant_uuid, session.user_uuid, client_address(request)
        )
        if refusal is None:
            return
        await self.store.delete_session(session_id)
        # One security entry per refused session (the session is gone, so its client's next call
        # has none to refuse again): the reason and the grant, the address as the log keeps it.
        await record_alone(
            self.database,
            TenantContext(session.tenant_uuid, session.user_uuid),
            action_code="support_grant.request_refused",
            facts=RequestFacts.of(request),
            object_type="support_grant",
            object_id=refusal.grant_id,
            details={"reason": refusal.reason},
        )
        raise Unauthenticated(code=refusal.reason)

    def _freshness(self, session: Session) -> SignInFreshness:
        """For RecentAuth (REQ-SEC-027): a browser session, and whether it confirmed recently.

        The mobile app cannot confirm in a pop-up, so it is not interactive for these routes.
        """
        interactive = session.device_platform is None
        confirmed = _moment(session.auth_time)
        recent = confirmed is not None and self.clock.now() - confirmed <= RECENT_AUTH_WINDOW
        return SignInFreshness(interactive=interactive, recent=interactive and recent)

    def _check_csrf(self, request: Request, session: Session) -> None:
        """Synchronizer token: the header must equal the token stored in the server-side session."""
        sent = request.headers.get(CSRF_HEADER, "")
        if not sent or not hmac.compare_digest(sent, session.csrf_token):
            raise PermissionDenied(code="csrf_failed")
        origin = request.headers.get("origin")
        if origin is not None and not self._origin_allowed(origin.rstrip("/"), request):
            raise PermissionDenied(code="csrf_failed")

    def _origin_allowed(self, origin: str, request: Request) -> bool:
        """The UIs' configured origins, or the request's own host (a tenant address, WP-017).

        A same-origin request cannot be forged by another site (browsers set Origin), and the
        session cookie is bound to the host it was set on, so the host's own origin is safe.
        """
        if origin in self.allowed_origins:
            return True
        schemes = {urlsplit(self.base_url(app)).scheme for app in ("console", "portal")}
        parts = urlsplit(origin)
        return parts.scheme in schemes and parts.netloc == request.headers.get("host")

    async def _refresh(self, session_id: str, session: Session) -> Session | None:
        """Silent refresh. Keycloak refusing ends the session; Keycloak being down does not.

        None while another request is refreshing this session. Keycloak rotates refresh tokens
        (revokeRefreshToken, refreshTokenMaxReuse 0; audit row 26): every refresh stores the new
        token, and a spent one is never sent again.
        """
        client = self.session_client(session)
        if client is None:
            # Tokens from a client this API no longer accepts (D-200): the session ends.
            await self.store.delete_session(session_id)
            log.info("session_ended_by_refresh", subject=session.subject)
            raise Unauthenticated(code="session_expired")
        held = await self.store.lock(session_id, REFRESH_LOCK_TTL)
        if held is None:
            return None
        try:
            stored = await self.store.get_session(session_id)
            if stored is None:
                # Signed out (or ended) since this request read it: never bring it back.
                raise Unauthenticated(code="session_expired")
            latest = Session.from_dict(stored)
            if latest.refresh_token != session.refresh_token:
                # Another request refreshed between our read and the lock: ours is spent.
                return latest
            tokens = await self.oidc.refresh(client, session.refresh_token)
            identity = await self._identity(tokens, client, nonce=None)
        except (TokenRejectedError, BadRequest) as exc:
            await self.store.delete_session(session_id)
            log.info("session_ended_by_refresh", subject=session.subject)
            raise Unauthenticated(code="session_expired") from exc
        except IdentityProviderUnavailable:
            log.warning("token_refresh_deferred", reason="identity_provider_unavailable")
            return session
        finally:
            await self.store.unlock(session_id, held)
        if session.tenant_uuid not in {m.tenant_id for m in identity.memberships}:
            # Removed from the organization in Keycloak: access to this tenant ends now.
            await self.store.delete_session(session_id)
            raise Unauthenticated(code="session_expired")
        refreshed = replace(
            session,
            access_token=tokens.access_token,
            refresh_token=tokens.refresh_token,
            id_token=tokens.id_token,
            access_expires_at=self.clock.now() + timedelta(seconds=tokens.expires_in),
            roles=list(identity.roles),
        )
        # Conditional (SET XX): a sign-out during the in-flight refresh deleted the record after
        # the lock was released; writing it back would revive the session with fresh tokens.
        if not await self._save(session_id, refreshed, only_if_present=True):
            raise Unauthenticated(code="session_expired")
        return refreshed

    # --- logout and tenant switch ----------------------------------------------------------------

    async def logout(
        self, session_id: str, session: Session, *, attempt: Attempt | None = None
    ) -> bool:
        """End the local session and the Keycloak SSO session (back channel).

        Never waits for Keycloak (ADR-051): the SupportX session ends first, whatever Keycloak
        does. When Keycloak cannot be reached, `keycloak_session.end_pending` goes into the
        outbox with the sign-out and the consumers worker ends Keycloak's session once it
        answers (service/keycloak_logout.py). True when Keycloak could not be reached, so its
        own session may still stand for a while.
        """
        if attempt is not None:  # the sign-in log (REQ-AUD-015): a sign-out
            facts = attempt.facts(
                SignInOutcome.SIGNED_OUT, session.user_uuid, method=_stored_method(session)
            )
            await sign_in_log.record(self.database, session.tenant_uuid, facts)
        await self.store.delete_session(session_id)
        if self.database is not None:
            # PRT-032: signing out of a portal session ends the preview bound to it.
            async with self.database.tenant_session(
                TenantContext(session.tenant_uuid, session.user_uuid)
            ) as db:
                await previews.end_for_session(db, session_id, self.clock.now())
        await self._sessions_changed(session.tenant_uuid, session.user_uuid)
        pending: str | None = None
        unreachable = False
        try:
            await self._end_keycloak_session_of(session)
        except IdentityProviderUnavailable:
            log.warning("keycloak_logout_failed", subject=session.subject)
            unreachable = True
            pending = session.keycloak_session_id
            if pending is None:  # an old session without Keycloak's ID: its idle timeout ends it
                log.warning("keycloak_logout_not_retried", subject=session.subject)
        # Last, and never fatal: the session is already gone, which is what the user asked for.
        # The session lives in Valkey, so this event cannot share a transaction with it.
        if self.database is not None:
            try:
                await record_logout(
                    self.database,
                    session.tenant_uuid,
                    session.user_uuid,
                    _client_app(session),
                    keycloak_session_to_end=pending,
                )
            except (SQLAlchemyError, OSError):
                log.exception("logout_event_not_recorded", subject=session.subject)
        return unreachable

    async def end_session(self, session_id: str, session: Session) -> None:
        """End only this SupportX session, recorded as a logout; Keycloak's own session stays.

        For a console session that may not exist (D-129): the person keeps their portal sign-in.
        """
        await self.store.delete_session(session_id)
        await self._sessions_changed(session.tenant_uuid, session.user_uuid)
        if self.database is not None:
            try:
                await record_logout(
                    self.database, session.tenant_uuid, session.user_uuid, _client_app(session)
                )
            except (SQLAlchemyError, OSError):
                log.exception("logout_event_not_recorded", subject=session.subject)

    async def withdraw_sign_in(self, session_id: str, session: Session) -> None:
        """Undo a sign-in refused after its session was made: ours and Keycloak's both end.

        As the other refusals (SIGN_IN_REFUSALS), so the person is asked again next time rather
        than walked straight back in by Keycloak's still-open session (lane B, #459).
        """
        await self.store.delete_session(session_id)
        try:
            await self._end_keycloak_session_of(session)
        except IdentityProviderUnavailable:
            log.warning("keycloak_logout_failed", subject=session.subject)

    async def _end_keycloak_session_of(self, session: Session) -> None:
        """End a session's Keycloak session through the client that issued its tokens (D-200)."""
        client = self.session_client(session)
        if client is None:  # tokens this API no longer accepts: Keycloak's expiry ends them
            log.warning("keycloak_logout_skipped", subject=session.subject)
            return
        await self._end_keycloak_session(client, session.refresh_token)

    async def _end_keycloak_session(self, client: ClientCredentials, refresh_token: str) -> None:
        if not await self.oidc.end_session(client, refresh_token):
            log.warning("keycloak_logout_refused")

    async def switch_tenant(
        self,
        session_id: str,
        session: Session,
        tenant_id: uuid.UUID,
        *,
        client_ip: str | None = None,
    ) -> tuple[str, Session]:
        """Move to another of the user's tenants under a brand-new session ID."""
        if str(tenant_id) not in {c.tenant_id for c in session.tenants}:
            raise PermissionDenied(code="not_a_member")
        if self.database is None:
            raise ServiceUnavailable(code="database_not_configured")
        # A brokered session's tenant list already holds only its provider's tenant; checked
        # again here so no older session (or list) can carry it into another tenant.
        if (
            session.identity_provider is not None
            and await sso_service.provider_protocol(
                self.database, tenant_id, session.identity_provider
            )
            is None
        ):
            raise PermissionDenied(code=SSO_PROVIDER_ELSEWHERE)
        if not await self._admit(tenant_id, _client_app(session), client_ip):
            attempt = Attempt(_client_app(session), client_ip, None)
            facts = attempt.facts(SignInOutcome.FAILED, None, reason=IP_NOT_ALLOWED)
            known = await known_user_id(self.database, tenant_id, session.subject)
            await sign_in_log.record(self.database, tenant_id, replace(facts, user_id=known))
            raise PermissionDenied(code=IP_NOT_ALLOWED)  # before the person is looked up
        # REQ-SEC-009 there too, judged by how this session began (lane B's condition 2: a switch
        # has no new token). A session from before S1b counts as a password one.
        method = _stored_method(session) or SignInMethod.PASSWORD
        rule, person, also_mfa = await break_glass.policy_facts(
            self.database, tenant_id, _identity_of(session)
        )
        verdict = judge(rule, person, method)
        if verdict.refusal is not None:
            raise PermissionDenied(code=verdict.refusal)
        identity = Identity(
            subject=session.subject,
            email=session.email,
            display_name=session.display_name,
            locale=session.locale,
            roles=tuple(session.roles),
            memberships=(),
            keycloak_session_id=session.keycloak_session_id,
        )
        # WP-057 S6b (lane B's #642 review): the app's session switching tenant meets the target's
        # mobile policy as a sign-in does, before anyone is provisioned there.
        mobile = (
            await self._mobile_policy(
                tenant_id, identity, Attempt(_client_app(session), client_ip, None, mobile=True)
            )
            if session.mobile
            else None
        )
        user = await provision_user(
            self.database,
            tenant_id,
            identity,
            self.clock.now(),
            client=_client_app(session),
            reason="tenant_switch",
            on_roles_mapped=self.on_roles_mapped,
        )
        # WP-057 S6a there too: the tenant entered judges the second factor of the session's own
        # sign-in (a switch has no new token), against what SupportX knows the person holds.
        # Past the grace period without a factor, the tenant's policy holds here as at a sign-in
        # (lane B, #S6a review 2): Keycloak is told to make them enrol, and the switch is refused.
        synced = await mfa_service.on_sign_in(
            self.database, self.identity_admin, tenant_id, user.user_id
        )
        status = synced.status
        supportx_mfa = requires_supportx_mfa(method, also_require_mfa=also_mfa)
        refusal: str | None = None
        if supportx_mfa and status.must_enrol(self.clock.now()):
            refusal = MFA_ENROLMENT_DUE if synced.enforced else "mfa_enrolment_unavailable"
        else:
            refusal = mfa_rules.second_factor_refusal(
                required=verdict.break_glass
                or (mobile is not None and mobile.mobile_mfa_required)
                or (supportx_mfa and status.mode == "required"),
                had_factor=status.enrolled,
                used=bool(session.mfa_used),
            )
        # REQ-SEC-047 there too: a tenant asking for a second factor on mobile needs it held.
        if (
            refusal is None
            and mobile is not None
            and mobile.mobile_mfa_required
            and not status.enrolled
        ):
            refusal = MOBILE_MFA_ENROLMENT_REQUIRED
        if refusal is not None:
            # In the tenant's sign-in log, as a refused sign-in there (lane B, #658 review 2; the
            # mobile one too, lane B's #642 note).
            attempt = Attempt(_client_app(session), client_ip, None)
            facts = attempt.facts(SignInOutcome.FAILED, user.user_id, reason=refusal, method=method)
            await sign_in_log.record(self.database, tenant_id, facts)
            raise PermissionDenied(code=refusal)
        switched = replace(
            session,
            tenant_id=str(tenant_id),
            tenant_name=user.tenant_name,
            user_id=str(user.user_id),
            csrf_token=secrets.token_urlsafe(32),
            # The new tenant's limits, counted from now: a new session in all but its tokens.
            created_at=self.clock.now(),
            idle_seconds=user.session_idle_seconds
            if mobile is None
            else mobile.mobile_session_limits(_client_app(session))[0],
            absolute_seconds=user.session_absolute_seconds
            if mobile is None
            else mobile.mobile_session_limits(_client_app(session))[1],
            # The new tenant maps its own address ranges to its own sites.
            place=await self.place_at(tenant_id, session.sign_in_ip),
        )
        await self.store.delete_session(session_id)
        return await self._save_new(switched), switched

    @staticmethod
    def describe(session: Session) -> dict[str, Any]:
        """What the browser may know about its session (never tokens)."""
        return {
            "user": {
                "id": session.user_id,
                "email": session.email,
                "display_name": session.display_name,
                "locale": session.locale,
                "user_type": session.user_type,
                "roles": session.roles,
            },
            "tenant": {"id": session.tenant_id, "name": session.tenant_name},
            "tenants": [{"id": c.tenant_id, "name": c.name} for c in session.tenants],
            "csrf_token": session.csrf_token,
            "mfa_due_at": session.mfa_due_at,
        }


def access_source_of(session: Session) -> AccessSource:
    """The session's source for access managed from outside SupportX (WP-057 S5c-1b, D-188).

    Only what the sign-in stored: the verified broker claim (`identity_provider`, S1b) and the
    break-glass mark, kept for the session's life (a tenant switch has no new token). Nothing a
    request sends can change it (lane B's condition 3). A session from before S1b has no method:
    judged a password sign-in, the strict side.
    """
    if session.break_glass:
        return AccessSource(AccessSourceKind.BREAK_GLASS)
    if session.identity_provider:
        return AccessSource(AccessSourceKind.SSO, session.identity_provider)
    return AccessSource(AccessSourceKind.PASSWORD)
