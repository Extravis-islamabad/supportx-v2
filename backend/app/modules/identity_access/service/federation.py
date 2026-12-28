"""Directory federation in Keycloak, for the integrations module (WP-040, D-118).

An on-prem customer's AD/LDAP directory is connected in Keycloak's realm. The integrations
module owns the directory record and its bind password. Keycloak is this module's, so the
federation calls stay here, behind a public interface: write or remove one component with its
mappers, or ask for a sync.

Writing and removing the component act as `supportx-federation`, the account with only
manage-realm (product owner, 2026-11-03, D-130). That account exists only where the
installation turned LDAP on, so `FederationNotInstalled` is the answer everywhere else; the
caller audits each use. Reading the people it imported, and asking Keycloak to sync now, are
user management, which `supportx-identity` (manage-users) already does for every other person:
the federation account never gains user rights.
"""

from collections.abc import Callable
from http import HTTPStatus
from typing import Any

from app.core.config import Settings
from app.core.errors import ServiceUnavailable
from app.core.logging import get_logger
from app.modules.identity_access.infra.keycloak_admin import (
    IdentityAdminNotApplied,
    IdentityAdminRefused,
    IdentityAdminUnavailable,
    KeycloakAdmin,
)

log = get_logger(__name__)

# Any: Keycloak's JSON, built by the integrations domain (`integrations.domain.ldap`).
ComponentFor = Callable[[str], dict[str, Any]]  # realm ID -> the component
MappersFor = Callable[[str], list[dict[str, Any]]]  # component ID -> its mappers


# The integrations guard's code too (ldap_directories `_allowed`), labelled `errors.<code>`.
SINGLE_TENANT_ONLY = "ldap_single_tenant_only"


class FederationNotInstalled(ServiceUnavailable):
    """No federation account here: LDAP is not turned on for this installation."""

    code = "ldap_federation_not_installed"


class FederationFailed(Exception):
    """Keycloak could not be reached or refused the change; `code` says which, for the screen."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def federation_installed(settings: Settings) -> bool:
    """Whether this installation has AD/LDAP federation: the API's flag, or the worker's secret.

    The API pod never holds the manage-realm secret (the chart gives it to the consumers worker
    alone), so it knows federation is on from `directory_ldap_enabled`. The Keycloak writes still
    need the secret (`_admin`): a flag-only process can never write to Keycloak (BID-061).
    """
    return settings.directory_ldap_enabled or settings.keycloak_federation_client_secret is not None


def _admin(settings: Settings) -> KeycloakAdmin:
    admin = KeycloakAdmin.federation_from_settings(settings)
    if admin is None:
        raise FederationNotInstalled
    return admin


def _identity(settings: Settings) -> KeycloakAdmin:
    if not federation_installed(settings):
        raise FederationNotInstalled  # only an install with LDAP on reads federated people
    admin = KeycloakAdmin.from_settings(settings)
    if admin is None:
        raise FederationFailed("ldap_federation_keycloak_unavailable")  # noqa: EM101 - a code
    return admin


NOT_APPLIED = "ldap_federation_not_applied"  # Keycloak said yes but didn't store it (read back)


def _failed(exc: Exception) -> FederationFailed:
    if isinstance(exc, IdentityAdminNotApplied):
        # Key names only (never a value: the config holds the bind password). The directory keeps
        # its saved settings and this code; the admin can save again (the worker retries).
        log.warning("ldap_federation_not_applied", keys=exc.keys)
        return FederationFailed(NOT_APPLIED)
    if isinstance(exc, IdentityAdminRefused):
        # The message can name the customer's server; the log keeps it, the screen gets a code.
        log.warning("ldap_federation_refused", status=exc.status, reason=exc.message)
        return FederationFailed("ldap_federation_refused")
    return FederationFailed("ldap_federation_keycloak_unavailable")


async def put_ldap_federation(
    settings: Settings, *, component: ComponentFor, mappers: MappersFor
) -> str:
    """Create or replace the component (found by its name) and exactly its mappers; its ID.

    D-118/D-177: never on a realm serving several tenants. A directory is a realm-wide component
    that Keycloak asks about any username it has no account for, so another tenant's sign-ins
    would reach it. Checked here as well as in the integrations service (defence in depth),
    before Keycloak is touched; the worker records the code on the directory.
    """
    if settings.multi_tenant:
        raise FederationFailed(SINGLE_TENANT_ONLY)
    admin = _admin(settings)
    try:
        component_id = await admin.put_federation_component(component(await admin.realm_id()))
        await admin.replace_federation_mappers(component_id, mappers(component_id))
    except (IdentityAdminUnavailable, IdentityAdminRefused, IdentityAdminNotApplied) as exc:
        raise _failed(exc) from exc
    finally:
        await admin.close()
    return component_id


async def remove_ldap_federation(settings: Settings, component_id: str) -> None:
    """Remove the component and its mappers (Keycloak drops the users it imported from it)."""
    admin = _admin(settings)
    try:
        await admin.delete_federation_component(component_id)
    except (IdentityAdminUnavailable, IdentityAdminRefused) as exc:
        raise _failed(exc) from exc
    finally:
        await admin.close()


# VMQA-70 (BID-061): why Keycloak could not reach the directory, as its LDAP test says. Keycloak's
# sync answers 200 with nobody imported when it can't connect, so its test is asked first.
CERTIFICATE_UNTRUSTED = "ldap_certificate_untrusted"  # add the CA to the trusted list (D-250)
CONNECTION_FAILED = "ldap_connection_failed"  # host, port, network or protocol
BIND_REFUSED = "ldap_bind_refused"  # the bind account or its password
SYNC_FAILED = "ldap_sync_failed"  # Keycloak's sync failed people and changed nobody

# Keycloak 26.8.1's codes (LDAPServerCapabilitiesManager.getErrorCode). A PKIX path failure is an
# SSLHandshakeException under JNDI's CommunicationException: `SSLHandshakeFailed`. Every other
# code, such as `ConnectionFailed`, `UnknownHost` or `SocketReset`, means it was not reached.
_CERTIFICATE_CODES = frozenset({"SSLHandshakeFailed"})
_BIND_CODES = frozenset({"AuthenticationFailure", "InvalidBindDN", "CredentialReentryRequired"})
_KEYCLOAK_CODE_LIMIT = 64  # Keycloak's codes are short words; anything longer is cut in the log


def connection_failure(keycloak_code: str) -> str:
    """The screen's code for a failed LDAP test, from Keycloak's error code."""
    if keycloak_code in _CERTIFICATE_CODES:
        return CERTIFICATE_UNTRUSTED
    if keycloak_code in _BIND_CODES:
        return BIND_REFUSED
    return CONNECTION_FAILED


async def check_ldap_federation(settings: Settings, component_id: str) -> None:
    """Keycloak's own connection and bind test of the directory; `FederationFailed` when it fails.

    Run as the federation account (Keycloak's test needs manage-realm). Keycloak's code goes to
    the log only, never to the caller's screen or audit: the caller gets one of ours.
    """
    admin = _admin(settings)
    try:
        await admin.check_ldap_connection(component_id)
    except IdentityAdminRefused as exc:
        if exc.status != HTTPStatus.BAD_REQUEST:
            raise _failed(exc) from exc
        code = connection_failure(exc.message)
        log.warning(
            "ldap_connection_test_failed",
            component_id=component_id,
            keycloak_code=exc.message[:_KEYCLOAK_CODE_LIMIT],
            code=code,
        )
        raise FederationFailed(code) from exc
    except IdentityAdminUnavailable as exc:
        raise _failed(exc) from exc
    finally:
        await admin.close()


def sync_result(found: dict[str, Any]) -> dict[str, Any]:  # Any: Keycloak's sync result
    """Keycloak's sync counts, or `FederationFailed` when it failed people and changed nobody.

    Its `status` text ("0 imported users, ...") is dropped: never shown, as success or otherwise.
    """
    counts = {key: value for key, value in found.items() if key != "status"}

    def number(key: str) -> int:
        value = counts.get(key)
        return value if isinstance(value, int) and not isinstance(value, bool) else 0

    changed = number("added") + number("updated") + number("removed")
    if number("failed") > 0 and changed == 0:
        log.warning("ldap_sync_failed", failed=number("failed"))
        raise FederationFailed(SYNC_FAILED)
    return counts


async def sync_ldap_federation(
    settings: Settings, component_id: str, *, full: bool
) -> dict[str, Any]:  # Any: Keycloak's sync result (added, updated, removed, failed)
    """Ask Keycloak to read the directory now: the changes only, or everyone.

    Keycloak's LDAP test runs first (VMQA-70): a directory it can't reach or bind to raises
    `FederationFailed` with the reason, and no sync is asked for.
    """
    await check_ldap_federation(settings, component_id)
    admin = _identity(settings)
    try:
        found = await admin.sync_federation(component_id, full=full)
    except (IdentityAdminUnavailable, IdentityAdminRefused) as exc:
        raise _failed(exc) from exc
    finally:
        await admin.close()
    return sync_result(found)


async def federated_users(
    settings: Settings, component_id: str
) -> list[dict[str, Any]]:  # Any: Keycloak's user JSON, read by integrations.domain.ldap
    """Every person the directory's component imported into the realm."""
    admin = _identity(settings)
    try:
        return await admin.federated_users(component_id)
    except (IdentityAdminUnavailable, IdentityAdminRefused) as exc:
        raise _failed(exc) from exc
    finally:
        await admin.close()
