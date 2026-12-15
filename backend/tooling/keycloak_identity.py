"""`python -m tooling.keycloak_identity`: the service account SupportX manages identity with.

WP-039 (D-089 D7, D-094, ADR-036): tenant admins set up single sign-on, sessions and (later)
MFA and passwords in SupportX screens; SupportX carries them out through Keycloak's admin API as
the confidential client `supportx-identity` (client credentials only, no browser flow). This step
makes the realm ready for that, on fresh and upgraded installations alike:

- the client exists, with the secret from the installation's secrets (set again when it differs,
  so rotating the secret is a deploy);
- its service account holds exactly the least-privileged admin roles in ROLES (nothing else is
  removed from it by hand without this step putting the list back);
- login events are recorded, kept 7 days: at least the types SupportX reads (sign-ins through
  identity providers and their errors); types or listeners an operator chose are kept (a realm
  that never chose any records every type, as Keycloak does);
- the realm's SSO session lasts at least the platform's longest SupportX session, so SupportX's
  own per-tenant timeouts decide (REQ-SEC-029); shorter realm values are raised, longer kept;
- the realm's SMTP server is the installation's mail settings (D-099: one place to configure
  mail), so Keycloak's password and invitation e-mails leave from the same sender; a realm
  without mail settings keeps whatever it has. In Compose Keycloak reaches the mail server by
  another name than the API does (`SUPPORTX_KEYCLOAK_SMTP_HOST`/`_PORT`);
- the realm's e-mails use the SupportX e-mail theme (tenant brand, en/ar/ur) when it has no
  theme of its own; a chosen theme is never replaced;
- a second client, `supportx-realm`, holds only manage-realm: the password policy (REQ-SEC-005)
  is a realm setting. Its secret goes to the consumers worker alone, which applies the policy
  tenant admins save; no API process can change the realm. Without its secret
  (SUPPORTX_KEYCLOAK_REALM_CLIENT_SECRET) the client is not made and the policy stays as the
  deploy left it;
- a third client, `supportx-federation`, holds only manage-realm for directory federation
  (WP-040, D-118, product owner 2026-11-03): SupportX writes an on-prem customer's AD/LDAP
  connection into the realm with it. It exists only where LDAP is enabled: the chart passes its
  secret (SUPPORTX_KEYCLOAK_FEDERATION_CLIENT_SECRET) only on an on-prem install that turned
  LDAP on, never on SaaS. Without the secret an existing client is switched off, never deleted,
  so nothing can use it; the identity account never gets manage-realm;
- the console and portal clients put the identity provider a person signed in through into the
  ID and access tokens as `sx_idp` (WP-057 S1b, lane B's review): a user-session note only
  Keycloak's broker writes, never a user attribute and never userinfo, so a password, LDAP or
  direct-grant token never carries it. SupportX's "single sign-on required" reads it;
- the flow `supportx-otp-after-broker` exists (one REQUIRED OTP-form step): a tenant that also
  requires SupportX's MFA after single sign-on (REQ-SEC-026) has its identity providers point at
  it; nobody else's do;
- a realm still on the password policy SupportX shipped before WP-039 gets the new default
  (Appendix A, with the breached list); a policy anyone chose is never touched;
- the browser flow offers recovery codes as a second step (REQ-SEC-025): Keycloak ships that
  step disabled; it is turned to "alternative" beside the code generator, once (an operator who
  set it to anything else keeps their choice);
- likewise a realm still on the lock-out SupportX shipped before WP-039 session 3 gets the new
  one (REQ-SEC-005 AC2, D-104): 5 failures, then 15 minutes, 15 more for each failure after
  that, at most an hour; failures remembered 12 hours. Keycloak cannot double the wait
  (measured on 26.8.1), so it grows in equal steps;
- refresh tokens rotate (audit row 26): `revokeRefreshToken` on with `refreshTokenMaxReuse` 0,
  so each refresh token works once and a stolen, already-used one is refused. The BFF stores
  the new token after every refresh and serialises refreshes per session, so nobody notices.
  Set again on every run: this is a security baseline, not an operator choice;
- the user profile declares the attributes single sign-on brings (department and site, read by
  SupportX at a person's first sign-in, REQ-SEC-007 AC3): Keycloak 26 drops undeclared ones.
  Only admins see or change them; the realm's other attributes are kept as they are.
- passkeys and security keys (WP-057 S6a, REQ-SEC-023; lane C's step-0 capture on 26.8.1):
  security-key registration stays enabled and password-free passkey registration stays disabled
  until password-free sign-in works (ruling (c), 2026-12-01); in the realm's bound browser flow (a
  custom bound flow is skipped and logged) the WebAuthn second step is turned from Keycloak's
  DISABLED to ALTERNATIVE beside the code generator (a REQUIRED one an operator chose is kept:
  stronger, never weakened), and each step reports its `amr` value (password `pwd`, code `otp`,
  security key `hwk`) for the session's life (`maxAge`), put back if changed; the passwordless
  policy wants a discoverable credential (resident key), user verification and no attestation, set
  again on every run as a security baseline; its RP ID is set only when the realm has none (empty:
  the realm's own host) and is never changed after, since a passkey is bound to it (one that differs
  is logged and kept); and the console and portal clients put the sign-in's authentication
  methods in the ID token as `amr` (never the access token or userinfo), set back when changed
  (S6a point 1);
- undeclared attributes are kept for admins only (`unmanagedAttributePolicy` ADMIN_EDIT, D-187):
  an identity provider's groups arrive in per-alias attributes whose names can't be declared
  ahead. Set again on every run: ENABLED would let a person write their own groups;

It is never part of the realm import file: a placeholder without its value would leave a
guessable secret. Run by the chart's `keycloak-identity` Job on every Helm revision and by
`make keycloak-identity` for the Compose dev stack. Signs in as the bootstrap admin like
`tooling.keycloak_theme`; when that admin is no longer accepted, it says so and exits 0 (the
operator then creates the client by hand once: docs/architecture/identity.md).

Environment: SUPPORTX_KEYCLOAK_URL, SUPPORTX_KEYCLOAK_ADMIN_USER (default admin),
SUPPORTX_KEYCLOAK_ADMIN_PASSWORD, SUPPORTX_KEYCLOAK_REALM (default supportx),
SUPPORTX_KEYCLOAK_IDENTITY_CLIENT_SECRET, SUPPORTX_KEYCLOAK_REALM_CLIENT_SECRET (optional),
SUPPORTX_KEYCLOAK_EVENTS_CLIENT_SECRET (optional, WP-057 S1b),
SUPPORTX_KEYCLOAK_FEDERATION_CLIENT_SECRET (optional: on-prem installs with LDAP only),
SUPPORTX_KEYCLOAK_WAIT_SECONDS (default 300).
"""

import asyncio
import json
import logging
import os
import sys
import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import asyncpg
import httpx

from app.core.config import CONSOLE_CLIENT_UUID, PORTAL_CLIENT_UUID
from app.modules.identity_access.domain.client_addresses import (
    SHIPPED_CLIENT_ATTRIBUTES,
    SHIPPED_MAPPERS,
    shipped_client_keys,
)
from app.modules.identity_access.domain.password_policy import PasswordPolicy, to_keycloak
from app.modules.identity_access.domain.security_notice_import import LOCKOUT as LOCKOUT_POLICY
from app.modules.identity_access.domain.security_notice_import import NOTICE_TYPES
from app.modules.identity_access.domain.sso import POST_BROKER_FLOW
from tooling.keycloak_theme import KeycloakUnavailableError, admin_token

CLIENT_ID = "supportx-identity"
# The admin API rights SupportX needs and nothing more (verified on Keycloak 26.8.1): people
# (sessions, credentials, required actions), identity providers, organizations (members,
# domains, provider links) and reading login events (why a test sign-in failed). No realm,
# client or master-realm rights: it cannot change the realm's settings or reach the console.
ROLES = ("manage-users", "manage-identity-providers", "manage-organizations", "view-events")
# D-187: IdP group attributes are per alias, so undeclared; kept for admins only (never ENABLED).
UNMANAGED_POLICY = "ADMIN_EDIT"
REALM_CLIENT_ID = "supportx-realm"
REALM_ROLES = ("manage-realm",)  # the password policy; held by the consumers worker only
FEDERATION_CLIENT_ID = "supportx-federation"
FEDERATION_ROLES = ("manage-realm",)  # the LDAP user-federation component (D-118); nothing else
EVENTS_CLIENT_ID = "supportx-events"
# D-190 (#579 part 2): the sign-in address job's account. No realm-management role at all: one
# fine-grained (FGAP v2) permission, view and manage on the console and portal clients only.
ADDRESSES_CLIENT_ID = "supportx-addresses"
ADDRESSES_TARGETS = ("supportx-console", "supportx-portal")
# Each sign-in client's fixed internal ID (#655): the chart value an operator sets it with.
CLIENT_ID_VALUES = {
    "supportx-console": "keycloak.clientIds.console",
    "supportx-portal": "keycloak.clientIds.portal",
}
CLIENT_ID_ENV = {
    "supportx-console": "SUPPORTX_KEYCLOAK_CONSOLE_CLIENT_UUID",
    "supportx-portal": "SUPPORTX_KEYCLOAK_PORTAL_CLIENT_UUID",
}


class ResetNotTakenError(RuntimeError):
    """Keycloak answered a reset but kept the old value.

    #655 run 4: Keycloak 26.8.1 ignores a null in a client PUT. The message names the client and
    the keys, never a value.
    """


class ClientIdMismatchError(RuntimeError):
    """An existing sign-in client's internal ID isn't the configured one (#655).

    The realm Job never recreates or replaces a client to force its ID (live sessions and the
    client's secret would break); the operator sets the chart value to the existing ID instead.
    The message names each client's current internal ID (not a secret) and the value to set.
    """


ADDRESSES_TOKEN_SECONDS = "60"  # noqa: S105 - seconds, not a secret: each run uses one token once
ADDRESSES_ALGORITHM = "ES256"
ADDRESSES_POLICY = "supportx-addresses account"
ADDRESSES_PERMISSION = "supportx-addresses: sign-in clients"
EVENTS_ROLES = ("view-events",)  # the sign-in log import (WP-057 S1b); nothing else (lane B)
# Lock-out (REQ-SEC-005 AC2, D-104): one copy in the domain, which the lock-out notice's earliest
# reopening time also reads (REQ-SEC-033 part 2).
LOCKOUT = LOCKOUT_POLICY.realm()
RECOVERY_CODE_STEP = "auth-recovery-authn-code-form"
# WP-057 S6a (REQ-SEC-023), from lane C's step-0 capture on Keycloak 26.8.1.
WEBAUTHN_STEP = "webauthn-authenticator"  # the second step, beside the OTP form
WEBAUTHN_ACTIONS = ("webauthn-register", "webauthn-register-passwordless")
# Registering a password-free passkey stays OFF until password-free sign-in works (the coordinator's
# ruling (c), 2026-12-01): the username form offers no passkey yet, so such a key would be a
# person's only "factor" while Keycloak's second step ignores it. Switched off on every run; the
# follow-up turns it on with password-free sign-in (item 30). A security key (`webauthn-register`)
# stays enabled.
PASSWORDLESS_REGISTRATION = False
PASSWORDLESS_POLICY = {  # a security baseline: set again on every run
    # The current key (lane C's pair run): the old `…RequireResidentKey` is deprecated in 26.x.
    # Allowed: "not specified", "required", "preferred", "discouraged".
    "webAuthnPolicyPasswordlessResidentKey": "required",
    "webAuthnPolicyPasswordlessUserVerificationRequirement": "required",
    "webAuthnPolicyPasswordlessAttestationConveyancePreference": "none",
}
# Set once, never again (lane C's #653 review): a passkey is bound to its RP ID, so changing it
# orphans every key people registered. Empty means the realm's own host (S6a point 2).
RP_ID_KEY = "webAuthnPolicyPasswordlessRpId"
RP_ID = ""
DEFAULT_BROWSER_FLOW = "browser"
# The `amr` value each step reports (`default.reference.value`, RFC 8176), restored if changed.
# The passwordless step's value is pinned in the pair run (docs/architecture/identity.md).
AMR_REFERENCES = {
    "auth-username-password-form": "pwd",
    "auth-otp-form": "otp",
    WEBAUTHN_STEP: "hwk",
    # A recovery code is a one-time password (RFC 8176 `otp`): without a reference, a sign-in
    # with one carried no `amr` and S6a refused it as no second factor (#659's e2e, 2026-12-01).
    RECOVERY_CODE_STEP: "otp",
    # The direct-grant flow (dev quick sign-in, D-151): password plus a TOTP code. Without these,
    # its token carried an empty `amr`, so #658's rule refused every persona holding a factor
    # (lane C's spike on 26.8.1, 2026-12-01: `[]` before, `["pwd", "otp"]` after).
    "direct-grant-validate-password": "pwd",
    "direct-grant-validate-otp": "otp",
}
DEFAULT_DIRECT_GRANT_FLOW = "direct grant"
AMR_REFERENCE_KEY = "default.reference.value"
# How long a completed step counts in `amr`, in seconds. Keycloak keeps a step only while
# `step time + maxAge >= now` (AmrUtils.isAmrValid) and the default is 0: the token had to be
# issued in the same second the step finished. Every sign-in whose code exchange crossed a second
# boundary carried `amr: []` and was refused as no second factor (the recovery-code flake on
# #798, #872, #888 and #936, captured 2026-12-15 as `acr=1 amr=[]`). `amr` says how the session
# signed in, so it counts for the session's whole life (`amr_window`). Recency is never read
# from `amr`: step-up uses `auth_time` (confirm.py, app/core/recent_auth.py).
AMR_MAX_AGE_KEY = "default.reference.maxAge"
log = logging.getLogger(__name__)


class RealmSettingIgnoredError(RuntimeError):
    """Keycloak answered a realm write but kept the old value: never pass silently (#653)."""

    def __init__(self, key: str) -> None:
        super().__init__(f"Keycloak ignored the realm setting {key}")
        self.key = key  # the setting's name only, never its value


# What the realm import shipped before WP-039 session 3.
OLD_LOCKOUT = {"waitIncrementSeconds": 60, "maxFailureWaitSeconds": 900, "failureFactor": 5}
# What the realm import shipped before WP-039 session 2 (Keycloak stores it this way).
OLD_DEFAULT_POLICY = (
    "length(12) and upperCase(1) and lowerCase(1) and digits(1) and specialChars(1)"
    " and notUsername(undefined) and notEmail(undefined) and passwordHistory(3)"
)
EVENT_TYPES = (
    "LOGIN",
    "LOGIN_ERROR",
    "IDENTITY_PROVIDER_LOGIN",
    "IDENTITY_PROVIDER_LOGIN_ERROR",
    "IDENTITY_PROVIDER_FIRST_LOGIN",
    "IDENTITY_PROVIDER_FIRST_LOGIN_ERROR",
    "IDENTITY_PROVIDER_POST_LOGIN",
    "IDENTITY_PROVIDER_POST_LOGIN_ERROR",
    *NOTICE_TYPES,  # a lock-out, a password or MFA change: the person is told (REQ-SEC-033)
)
EVENTS_EXPIRATION_SECONDS = 7 * 86400
# The longest SupportX sessions (Appendix A caps: portal 30 days absolute; 24 hours idle at most).
SSO_IDLE_SECONDS = 24 * 3600
SSO_MAX_SECONDS = 30 * 86400
# One use per refresh token (audit row 26); also in the realm import files.
REFRESH_ROTATION = {"revokeRefreshToken": True, "refreshTokenMaxReuse": 0}
RETRY_SECONDS = 5.0
EMAIL_THEME = "supportx"
# What identity provider mappers store on a person (domain/sso.py DEPARTMENT/SITE_ATTRIBUTE).
PROFILE_ATTRIBUTES = {
    "sx_department": "Department (from single sign-on)",
    "sx_site": "Site (from single sign-on)",
    # The brand of Keycloak's e-mails (D-099), set by SupportX right before it asks for one.
    "sx_mail_kind": "E-mail kind (SupportX)",
    "sx_brand_name": "Organisation name in e-mails (SupportX)",
    "sx_brand_logo": "Organisation logo in e-mails (SupportX)",
    "sx_brand_colour": "Organisation colour in e-mails (SupportX)",
}
MIN_SECRET_LENGTH = 16


class Outcome(StrEnum):
    """What the step found or did."""

    READY = "ready"  # everything was already in place
    UPDATED = "updated"
    NO_REALM = "no_realm"
    ADMIN_REFUSED = "admin_refused"


@dataclass(frozen=True)
class Result:
    """The outcome and what changed (for the log)."""

    outcome: Outcome
    changes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Target:
    """Which Keycloak and realm, as whom, and the client secret to set."""

    base_url: str
    user: str
    password: str = field(repr=False)
    secret: str = field(repr=False, default="")
    realm: str = "supportx"
    realm_secret: str = field(repr=False, default="")  # supportx-realm; empty = not made
    events_secret: str = field(repr=False, default="")  # supportx-events; empty = not made
    # supportx-federation: only on an on-prem install with LDAP on; empty = off (never deleted).
    federation_secret: str = field(repr=False, default="")
    # supportx-addresses (D-190): its PUBLIC JWKS (the job holds the private key); empty = not made.
    addresses_jwks: str = ""
    # The platform audit chain (ADR-054), as supportx_addresses: drift found here is appended.
    platform_audit_url: str = field(repr=False, default="")
    smtp: dict[str, str] | None = field(repr=False, default=None)  # Keycloak's smtpServer
    # The sign-in clients' configured internal IDs (clientId -> ID, #655); empty = not checked.
    client_ids: dict[str, str] = field(default_factory=dict)


CLIENT_TEXTS = {
    CLIENT_ID: (
        "SupportX identity administration",
        "Service account SupportX uses for SSO, sessions and MFA (WP-039).",
    ),
    REALM_CLIENT_ID: (
        "SupportX realm settings",
        "Service account the SupportX worker applies the password policy with (WP-039).",
    ),
    FEDERATION_CLIENT_ID: (
        "SupportX directory federation",
        "Service account SupportX writes the on-prem AD/LDAP connection with (WP-040, D-118).",
    ),
    EVENTS_CLIENT_ID: (
        "SupportX sign-in log",
        "Service account the SupportX worker reads login events with (WP-057 S1b).",
    ),
    ADDRESSES_CLIENT_ID: (
        "SupportX sign-in addresses",
        "Service account the SupportX address job registers tenant sign-in addresses with (D-190).",
    ),
}


def _client_body(client_id: str, secret: str) -> dict[str, Any]:
    name, description = CLIENT_TEXTS[client_id]
    return {
        "clientId": client_id,
        "name": name,
        "description": description,
        "enabled": True,
        "publicClient": False,
        "clientAuthenticatorType": "client-secret",
        "secret": secret,
        "serviceAccountsEnabled": True,
        "standardFlowEnabled": False,
        "implicitFlowEnabled": False,
        "directAccessGrantsEnabled": False,
        "frontchannelLogout": False,
    }


async def _ensure_client(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    realm: str,
    secret: str,
    client_id: str = CLIENT_ID,
) -> tuple[str, list[str]]:
    """The client's internal ID; created, or its secret and flows put back."""
    base = f"/admin/realms/{realm}/clients"
    found = await client.get(base, headers=headers, params={"clientId": client_id})
    found.raise_for_status()
    body = _client_body(client_id, secret)
    if not found.json():
        (await client.post(base, headers=headers, json=body)).raise_for_status()
        found = await client.get(base, headers=headers, params={"clientId": client_id})
        found.raise_for_status()
        return str(found.json()[0]["id"]), [f"client {client_id} created"]
    current = found.json()[0]
    internal = str(current["id"])
    changes: list[str] = []
    stored = await client.get(f"{base}/{internal}/client-secret", headers=headers)
    stored.raise_for_status()
    drifted = any(current.get(key) != value for key, value in body.items() if key != "secret")
    if drifted or stored.json().get("value") != secret:
        update = await client.put(f"{base}/{internal}", headers=headers, json={**current, **body})
        update.raise_for_status()
        changes.append(f"client {client_id} settings or secret set")
    return internal, changes


async def _ensure_roles(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    realm: str,
    internal: str,
    roles: tuple[str, ...] = ROLES,
) -> list[str]:
    """Exactly `roles` of realm-management on the service account (extras removed)."""
    admin = f"/admin/realms/{realm}"
    account = await client.get(f"{admin}/clients/{internal}/service-account-user", headers=headers)
    account.raise_for_status()
    user_id = account.json()["id"]
    management = await client.get(
        f"{admin}/clients", headers=headers, params={"clientId": "realm-management"}
    )
    management.raise_for_status()
    management_id = management.json()[0]["id"]
    mappings = f"{admin}/users/{user_id}/role-mappings/clients/{management_id}"
    held = await client.get(mappings, headers=headers)
    held.raise_for_status()
    held_names = {role["name"]: role for role in held.json()}
    available = await client.get(f"{admin}/clients/{management_id}/roles", headers=headers)
    available.raise_for_status()
    by_name = {role["name"]: role for role in available.json()}
    missing = [by_name[name] for name in roles if name not in held_names]
    extra = [role for name, role in held_names.items() if name not in roles]
    changes: list[str] = []
    if missing:
        (await client.post(mappings, headers=headers, json=missing)).raise_for_status()
        changes.append("roles granted: " + ", ".join(role["name"] for role in missing))
    if extra:
        removed = await client.request("DELETE", mappings, headers=headers, json=extra)
        removed.raise_for_status()
        changes.append("roles removed: " + ", ".join(role["name"] for role in extra))
    return changes


async def _ensure_events(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str
) -> list[str]:
    """Login events on, with SupportX's types; an operator's additions are kept."""
    path = f"/admin/realms/{realm}/events/config"
    current = await client.get(path, headers=headers)
    current.raise_for_status()
    config = current.json()
    types = list(config.get("enabledEventTypes") or [])
    wanted = types + [kind for kind in EVENT_TYPES if kind not in types]
    expiration = config.get("eventsExpiration") or 0
    if config.get("eventsEnabled") and wanted == types and expiration >= EVENTS_EXPIRATION_SECONDS:
        return []
    update = {
        **config,
        "eventsEnabled": True,
        "enabledEventTypes": wanted,
        "eventsExpiration": max(expiration, EVENTS_EXPIRATION_SECONDS),
    }
    (await client.put(path, headers=headers, json=update)).raise_for_status()
    return ["login events on"]


IDP_CLAIM_MAPPER: dict[str, Any] = {
    "name": "sign-in-identity-provider",
    "protocol": "openid-connect",
    "protocolMapper": "oidc-usersessionmodel-note-mapper",
    "consentRequired": False,
    "config": {
        "user.session.note": "identity_provider",
        "claim.name": "sx_idp",
        "jsonType.label": "String",
        "id.token.claim": "true",
        "access.token.claim": "true",
        "introspection.token.claim": "true",
        "userinfo.token.claim": "false",
    },
}
APP_CLIENTS = ("supportx-console", "supportx-portal")
AMR_MAPPER: dict[str, Any] = {
    "name": "authentication-methods",
    "protocol": "openid-connect",
    "protocolMapper": "oidc-amr-mapper",
    "consentRequired": False,
    "config": {  # the ID token only (lane C's capture): the BFF reads it at sign-in
        "id.token.claim": "true",
        "access.token.claim": "false",
        "introspection.token.claim": "false",
        "userinfo.token.claim": "false",
    },
}


async def _ensure_mapper(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    realm: str,
    mapper: dict[str, Any],
    what: str,
) -> list[str]:
    """`mapper` on each app client: added when missing, put back exactly when changed."""
    changes: list[str] = []
    base = f"/admin/realms/{realm}/clients"
    for client_id in APP_CLIENTS:
        found = await client.get(base, headers=headers, params={"clientId": client_id})
        found.raise_for_status()
        if not found.json():
            continue  # a realm without the app client (a bare test realm): nothing to add to
        internal = str(found.json()[0]["id"])
        mappers = await client.get(f"{base}/{internal}/protocol-mappers/models", headers=headers)
        mappers.raise_for_status()
        current = next((m for m in mappers.json() if m.get("name") == mapper["name"]), None)
        if current is None:
            made = await client.post(
                f"{base}/{internal}/protocol-mappers/models", headers=headers, json=mapper
            )
            made.raise_for_status()
            changes.append(f"{client_id}: {what} added")
        elif (
            current.get("config") != mapper["config"]
            or current.get("protocolMapper") != mapper["protocolMapper"]
        ):
            # Drifted (say userinfo turned on by hand): put back exactly what SupportX trusts.
            fixed = await client.put(
                f"{base}/{internal}/protocol-mappers/models/{current['id']}",
                headers=headers,
                json={**mapper, "id": current["id"]},
            )
            fixed.raise_for_status()
            changes.append(f"{client_id}: {what} set back")
    return changes


async def _ensure_idp_claim(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str
) -> list[str]:
    """The `sx_idp` mapper on the app clients (the realm import has it; older realms get it)."""
    return await _ensure_mapper(
        client, headers, realm, IDP_CLAIM_MAPPER, "sign-in identity provider claim"
    )


async def _ensure_amr_claim(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str
) -> list[str]:
    """The `amr` mapper on the app clients (WP-057 S6a): how the person signed in, ID token only."""
    return await _ensure_mapper(client, headers, realm, AMR_MAPPER, "authentication methods claim")


async def _ensure_post_broker_flow(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str
) -> list[str]:
    """The flow SupportX puts after a single sign-on when a tenant also requires its MFA.

    REQ-SEC-026 AC2 (WP-057 S1b): one REQUIRED step, Keycloak's OTP form. A person with a code
    generator is asked for a code; one without is made to set it up first (the form adds the
    required action), so nobody passes untested (lane B). Made once, never duplicated; the
    tenant's identity providers point at it only while their tenant asks for it (sso.py).
    """
    base = f"/admin/realms/{realm}/authentication/flows"
    flows = await client.get(base, headers=headers)
    flows.raise_for_status()
    changes: list[str] = []
    if not any(f.get("alias") == POST_BROKER_FLOW for f in flows.json()):
        made = await client.post(
            base,
            headers=headers,
            json={
                "alias": POST_BROKER_FLOW,
                "description": "SupportX: a code after single sign-on (REQ-SEC-026)",
                "providerId": "basic-flow",
                "topLevel": True,
                "builtIn": False,
            },
        )
        made.raise_for_status()
        changes.append("post-broker MFA flow created")
    executions_path = f"{base}/{POST_BROKER_FLOW}/executions"
    executions = await client.get(executions_path, headers=headers)
    executions.raise_for_status()
    otp = next((e for e in executions.json() if e.get("providerId") == "auth-otp-form"), None)
    if otp is None:
        added = await client.post(
            f"{executions_path}/execution", headers=headers, json={"provider": "auth-otp-form"}
        )
        added.raise_for_status()
        executions = await client.get(executions_path, headers=headers)
        executions.raise_for_status()
        otp = next(e for e in executions.json() if e.get("providerId") == "auth-otp-form")
        changes.append("post-broker MFA flow: code step added")
    if otp.get("requirement") != "REQUIRED":
        required = {**otp, "requirement": "REQUIRED"}
        put = await client.put(executions_path, headers=headers, json=required)
        put.raise_for_status()
        changes.append("post-broker MFA flow: code step required")
    return changes


async def _ensure_sso_session(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str
) -> list[str]:
    """The realm's SSO session at least as long as SupportX's longest; never shortened."""
    path = f"/admin/realms/{realm}"
    current = await client.get(path, headers=headers)
    current.raise_for_status()
    found = current.json()
    update: dict[str, int] = {}
    if (found.get("ssoSessionIdleTimeout") or 0) < SSO_IDLE_SECONDS:
        update["ssoSessionIdleTimeout"] = SSO_IDLE_SECONDS
    if (found.get("ssoSessionMaxLifespan") or 0) < SSO_MAX_SECONDS:
        update["ssoSessionMaxLifespan"] = SSO_MAX_SECONDS
    if not update:
        return []
    # A partial representation: Keycloak updates only the fields it is given.
    (await client.put(path, headers=headers, json=update)).raise_for_status()
    return ["SSO session raised to the SupportX maximum"]


async def _ensure_refresh_rotation(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str
) -> list[str]:
    """Refresh tokens used once each, on fresh and upgraded realms alike (audit row 26)."""
    path = f"/admin/realms/{realm}"
    current = await client.get(path, headers=headers)
    current.raise_for_status()
    found = current.json()
    if all(found.get(key) == value for key, value in REFRESH_ROTATION.items()):
        return []
    (await client.put(path, headers=headers, json=REFRESH_ROTATION)).raise_for_status()
    return ["refresh-token rotation on"]


async def _ensure_untrusted_provider_emails(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str
) -> list[str]:
    """D-177: no identity provider in the realm trusts its e-mail, existing ones included.

    A trusted e-mail lets Keycloak's "first broker login" link a provider's person to an account
    that already exists on the e-mail alone. Untrusted, the account must prove itself first. Each
    provider still trusting it is read whole and written back with only that changed.
    """
    path = f"/admin/realms/{realm}/identity-provider/instances"
    listed = await client.get(path, headers=headers)
    listed.raise_for_status()
    changes: list[str] = []
    for provider in listed.json():
        alias = str(provider.get("alias", ""))
        if not alias or provider.get("trustEmail") is not True:
            continue
        one = await client.get(f"{path}/{alias}", headers=headers)
        one.raise_for_status()
        whole = one.json()
        if whole.get("trustEmail") is not True:
            continue
        whole["trustEmail"] = False
        (await client.put(f"{path}/{alias}", headers=headers, json=whole)).raise_for_status()
        changes.append(f"identity provider {alias}: e-mail no longer trusted")
    return changes


async def _ensure_user_profile(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str
) -> list[str]:
    """Declared SSO attributes, and undeclared ones kept for admins only (D-187).

    An identity provider's groups land in per-alias attributes (`sx_groups_<alias>` ...), whose
    names can't be declared ahead; Keycloak 26 drops undeclared attributes unless the realm's
    `unmanagedAttributePolicy` keeps them. It is set to ADMIN_EDIT on every run: kept, visible
    and editable by admins (and the broker's mappers) only. Never ENABLED, which would let a
    person write their own groups; a security baseline, not an operator choice.
    """
    path = f"/admin/realms/{realm}/users/profile"
    current = await client.get(path, headers=headers)
    current.raise_for_status()
    profile = current.json()
    attributes = list(profile.get("attributes") or [])
    known = {attribute["name"] for attribute in attributes}
    missing = [name for name in PROFILE_ATTRIBUTES if name not in known]
    unmanaged = profile.get("unmanagedAttributePolicy") != UNMANAGED_POLICY
    if not missing and not unmanaged:
        return []
    attributes += [
        {
            "name": name,
            "displayName": PROFILE_ATTRIBUTES[name],
            "permissions": {"view": ["admin"], "edit": ["admin"]},
            "multivalued": False,
        }
        for name in missing
    ]
    body = {**profile, "attributes": attributes, "unmanagedAttributePolicy": UNMANAGED_POLICY}
    (await client.put(path, headers=headers, json=body)).raise_for_status()
    changed = ["user profile: " + ", ".join(missing)] if missing else []
    if unmanaged:
        changed.append(f"user profile: unmanaged attributes {UNMANAGED_POLICY}")
    return changed


async def _ensure_smtp(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str, smtp: dict[str, str] | None
) -> list[str]:
    """The realm's SMTP server from the installation's mail settings (kept when none)."""
    if smtp is None:
        return []
    path = f"/admin/realms/{realm}"
    current = await client.get(path, headers=headers)
    current.raise_for_status()
    found = current.json().get("smtpServer") or {}
    # Keycloak masks a stored password: compare the rest; a set password is always written.
    same = all(found.get(k) == v for k, v in smtp.items() if k != "password")
    if same and "password" not in smtp:
        return []
    (await client.put(path, headers=headers, json={"smtpServer": smtp})).raise_for_status()
    return [] if same else ["SMTP set from the mail settings"]


def smtp_from_env(env: dict[str, str]) -> dict[str, str] | None:
    """Keycloak's smtpServer from the SUPPORTX_MAIL_* settings; None when not configured."""
    host = env.get("SUPPORTX_KEYCLOAK_SMTP_HOST") or env.get("SUPPORTX_MAIL_SMTP_HOST")
    sender = env.get("SUPPORTX_MAIL_FROM_ADDRESS")
    if not host or not sender:
        return None
    security = env.get("SUPPORTX_MAIL_SMTP_SECURITY", "starttls")
    port = env.get("SUPPORTX_KEYCLOAK_SMTP_PORT") or env.get("SUPPORTX_MAIL_SMTP_PORT", "587")
    smtp = {
        "host": host,
        "port": port,
        "from": sender,
        "fromDisplayName": env.get("SUPPORTX_MAIL_FROM_NAME", "SupportX"),
        "ssl": "true" if security == "tls" else "false",
        "starttls": "true" if security == "starttls" else "false",
        "auth": "true" if env.get("SUPPORTX_MAIL_SMTP_USERNAME") else "false",
    }
    if env.get("SUPPORTX_MAIL_SMTP_USERNAME"):
        smtp["user"] = env["SUPPORTX_MAIL_SMTP_USERNAME"]
        smtp["password"] = env.get("SUPPORTX_MAIL_SMTP_PASSWORD", "")
    return smtp


async def _ensure_email_theme(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str
) -> list[str]:
    """The SupportX e-mail theme (D-099) on a realm without one; a chosen theme is kept."""
    path = f"/admin/realms/{realm}"
    current = await client.get(path, headers=headers)
    current.raise_for_status()
    if current.json().get("emailTheme"):
        return []
    (await client.put(path, headers=headers, json={"emailTheme": EMAIL_THEME})).raise_for_status()
    return ["e-mail theme set"]


async def _ensure_realm_client(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str, secret: str
) -> list[str]:
    """`supportx-realm` with exactly REALM_ROLES, when its secret is given."""
    if not secret:
        return []
    internal, changes = await _ensure_client(client, headers, realm, secret, REALM_CLIENT_ID)
    return changes + await _ensure_roles(client, headers, realm, internal, REALM_ROLES)


async def _ensure_events_client(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str, secret: str
) -> list[str]:
    """`supportx-events` with exactly EVENTS_ROLES (view-events), when its secret is given.

    The sign-in log's import reads Keycloak's login events with it (WP-057 S1b): a client of
    its own, as supportx-identity holds far more than reading events (lane B: least privilege).
    Client credentials only; any other role on its service account is taken away every run.
    """
    if not secret:
        return []
    internal, changes = await _ensure_client(client, headers, realm, secret, EVENTS_CLIENT_ID)
    return changes + await _ensure_roles(client, headers, realm, internal, EVENTS_ROLES)


async def _first_id(
    client: httpx.AsyncClient, headers: dict[str, str], path: str, **params: str
) -> str | None:
    found = await client.get(path, headers=headers, params=params)
    found.raise_for_status()
    items = found.json()
    return str(items[0]["id"]) if items else None


def _explicit(body: dict[str, Any]) -> dict[str, Any]:
    """A reset body with no null anywhere, or refused before any PUT.

    Keycloak ignores a null in a PUT and keeps the old value, so an unset value must be written
    as its type's empty value instead. Every shipped value is explicit (tested).
    """
    nulls = [k for k, v in body.items() if v is None]
    nulls += [f"attributes.{k}" for k, v in (body.get("attributes") or {}).items() if v is None]
    if nulls:
        msg = f"keycloak identity: a reset body holds nulls ({', '.join(sorted(nulls))})"
        raise ValueError(msg)
    return body


async def _read_back(
    client: httpx.AsyncClient, headers: dict[str, str], path: str, label: str, body: dict[str, Any]
) -> None:
    """After a reset: every key of `body` must now hold its value, or fail loudly (keys only)."""
    fresh = await client.get(path, headers=headers)
    fresh.raise_for_status()
    left = _changed_keys(fresh.json(), body)
    if left:
        msg = (
            f"keycloak identity: the reset of {label} did not take for: {', '.join(left)}"
            " (Keycloak kept the old value)"
        )
        raise ResetNotTakenError(msg)


async def _names(
    client: httpx.AsyncClient, headers: dict[str, str], path: str, key: str
) -> list[str]:
    """One field of each item a Keycloak list endpoint returns, sorted."""
    found = await client.get(path, headers=headers)
    found.raise_for_status()
    return sorted(str(item.get(key)) for item in found.json())


def _addresses_body(jwks: str) -> dict[str, Any]:
    """`supportx-addresses` as shipped: signed-JWT auth (no secret), its public keys pinned."""
    name, description = CLIENT_TEXTS[ADDRESSES_CLIENT_ID]
    return {
        "clientId": ADDRESSES_CLIENT_ID,
        "name": name,
        "description": description,
        "enabled": True,
        "publicClient": False,
        "clientAuthenticatorType": "client-jwt",
        "serviceAccountsEnabled": True,
        "standardFlowEnabled": False,
        "implicitFlowEnabled": False,
        "directAccessGrantsEnabled": False,
        "frontchannelLogout": False,
        "attributes": {
            "use.jwks.url": "false",
            "use.jwks.string": "true",
            "jwks.string": jwks,
            # Keycloak refuses an assertion signed any other way (lane C).
            "token.endpoint.auth.signing.alg": ADDRESSES_ALGORITHM,
            "access.token.lifespan": ADDRESSES_TOKEN_SECONDS,
        },
    }


def _changed_keys(current: dict[str, Any], body: dict[str, Any]) -> list[str]:
    """Key names whose shipped value differs (attributes by name); never the values."""
    changed = [k for k, v in body.items() if k != "attributes" and current.get(k) != v]
    held = current.get("attributes") or {}
    changed += [
        f"attributes.{k}" for k, v in (body.get("attributes") or {}).items() if held.get(k) != v
    ]
    return sorted(changed)


def _public_jwks(text: str) -> str:
    """The JWKS the realm Job registers: public EC keys only (it never holds a private key)."""
    parsed = json.loads(text)
    keys = parsed.get("keys") if isinstance(parsed, dict) else None
    if not isinstance(keys, list) or not keys or len(keys) > 2:  # noqa: PLR2004 - one, or two while rotating
        msg = "the sign-in address JWKS must hold one or two keys"
        raise ValueError(msg)
    for key in keys:
        if not isinstance(key, dict) or key.get("kty") != "EC" or "d" in key or not key.get("kid"):
            msg = "the sign-in address JWKS must hold public EC keys with a kid"
            raise ValueError(msg)
    return json.dumps({"keys": keys}, sort_keys=True, separators=(",", ":"))


async def _ensure_addresses_client(  # noqa: C901, PLR0912, PLR0915 - one account and its one permission
    client: httpx.AsyncClient,
    headers: dict[str, str],
    realm: str,
    jwks: str,
    drift: list[dict[str, Any]],
) -> list[str]:
    """`supportx-addresses` (D-190), when its public JWKS is given; restored if changed.

    - signed-JWT client authentication (`client-jwt`, ES256 pinned), the public JWKS inline: the
      realm Job never holds the private key (lane C, #655);
    - no realm-management role (extras taken away, as for every account here);
    - a short access-token lifespan, as each job run uses its token once;
    - Keycloak's fine-grained admin permissions v2 on for the realm (D-186);
    - one permission in `admin-permissions`: resource type Clients, scopes view and manage, on the
      console and portal clients only, for a user policy naming this account alone.
    A reset of its own auth settings (a switch back to a secret, a swapped key) is drift.
    """
    if not jwks:
        return []
    admin = f"/admin/realms/{realm}"
    body = _addresses_body(_public_jwks(jwks))
    changes: list[str] = []
    listed = await client.get(
        f"{admin}/clients", headers=headers, params={"clientId": ADDRESSES_CLIENT_ID}
    )
    listed.raise_for_status()
    if not listed.json():
        (await client.post(f"{admin}/clients", headers=headers, json=body)).raise_for_status()
        listed = await client.get(
            f"{admin}/clients", headers=headers, params={"clientId": ADDRESSES_CLIENT_ID}
        )
        listed.raise_for_status()
        changes.append(f"client {ADDRESSES_CLIENT_ID} created")
        internal = str(listed.json()[0]["id"])
    else:
        internal = str(listed.json()[0]["id"])
        current = await client.get(f"{admin}/clients/{internal}", headers=headers)
        current.raise_for_status()
        held = current.json()
        moved = _changed_keys(held, body)
        if moved:
            attributes = {**(held.get("attributes") or {}), **body["attributes"]}
            put = await client.put(
                f"{admin}/clients/{internal}",
                headers=headers,
                json=_explicit({**held, **body, "attributes": attributes}),
            )
            put.raise_for_status()
            await _read_back(
                client, headers, f"{admin}/clients/{internal}", ADDRESSES_CLIENT_ID, body
            )
            changes.append(f"{ADDRESSES_CLIENT_ID}: settings restored ({', '.join(moved)})")
            drift.append({"source": "realm_job", "client_id": ADDRESSES_CLIENT_ID, "keys": moved})
    changes += await _ensure_roles(client, headers, realm, internal, ())
    realm_body = await client.get(admin, headers=headers)
    realm_body.raise_for_status()
    if realm_body.json().get("adminPermissionsEnabled") is not True:
        (
            await client.put(admin, headers=headers, json={"adminPermissionsEnabled": True})
        ).raise_for_status()
        changes.append("fine-grained admin permissions (v2) on")
    account = await client.get(f"{admin}/clients/{internal}/service-account-user", headers=headers)
    account.raise_for_status()
    user_id = str(account.json()["id"])
    permissions_client = await _first_id(
        client, headers, f"{admin}/clients", clientId="admin-permissions"
    )
    if permissions_client is None:  # FGAP v2 makes it when switched on; a retry finds it
        msg = "admin-permissions client missing after enabling FGAP v2"
        raise KeycloakUnavailableError(msg)
    targets = []
    for client_id in ADDRESSES_TARGETS:
        found = await _first_id(client, headers, f"{admin}/clients", clientId=client_id)
        if found is None:
            msg = f"{client_id} missing"
            raise KeycloakUnavailableError(msg)
        targets.append(found)
    authz = f"{admin}/clients/{permissions_client}/authz/resource-server"
    policy = {"name": ADDRESSES_POLICY, "users": [user_id], "logic": "POSITIVE"}
    policy_id = await _first_id(
        client, headers, f"{authz}/policy", name=ADDRESSES_POLICY, exact="true"
    )
    if policy_id is None:
        made = await client.post(f"{authz}/policy/user", headers=headers, json=policy)
        made.raise_for_status()
        policy_id = str(made.json()["id"])
        changes.append("address account policy made")
    else:
        held = await client.get(f"{authz}/policy/user/{policy_id}", headers=headers)
        held.raise_for_status()
        if sorted(held.json().get("users") or []) != [user_id]:
            (
                await client.put(
                    f"{authz}/policy/user/{policy_id}",
                    headers=headers,
                    json={**held.json(), **policy, "id": policy_id},
                )
            ).raise_for_status()
            await _read_back(
                client, headers, f"{authz}/policy/user/{policy_id}", ADDRESSES_POLICY,
                {"users": [user_id]},
            )  # fmt: skip
            changes.append("address account policy restored")
    permission = {
        "name": ADDRESSES_PERMISSION,
        "resourceType": "Clients",
        "resources": sorted(targets),
        "scopes": ["manage", "view"],
        "policies": [policy_id],
        "decisionStrategy": "UNANIMOUS",
    }
    permission_id = await _first_id(
        client, headers, f"{authz}/permission", name=ADDRESSES_PERMISSION, exact="true"
    )
    if permission_id is None:
        made = await client.post(f"{authz}/permission/scope", headers=headers, json=permission)
        made.raise_for_status()
        changes.append("address account permission made")
    else:
        held = await client.get(f"{authz}/permission/scope/{permission_id}", headers=headers)
        held.raise_for_status()
        now = held.json()
        if await _permission_moved(client, headers, authz, permission_id, permission):
            (
                await client.put(
                    f"{authz}/permission/scope/{permission_id}",
                    headers=headers,
                    json={**now, **permission, "id": permission_id},
                )
            ).raise_for_status()
            left = await _permission_moved(client, headers, authz, permission_id, permission)
            if left:
                msg = (
                    f"keycloak identity: the reset of {ADDRESSES_PERMISSION} did not take for:"
                    f" {', '.join(left)} (Keycloak kept the old value)"
                )
                raise ResetNotTakenError(msg)
            changes.append("address account permission restored")
    return changes


async def _permission_moved(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    authz: str,
    permission_id: str,
    permission: dict[str, Any],
) -> list[str]:
    """Which of the permission's resources, scopes and policies differ (names only).

    Keycloak's permission representation carries none of them: each is its own endpoint
    (resource names are the clients' internal IDs; #655 run 2 found the old comparison
    "restored" the permission on every run).
    """
    held = {
        "resources": await _names(
            client, headers, f"{authz}/permission/{permission_id}/resources", "name"
        ),
        "scopes": await _names(
            client, headers, f"{authz}/permission/{permission_id}/scopes", "name"
        ),
        "policies": await _names(
            client, headers, f"{authz}/policy/{permission_id}/associatedPolicies", "id"
        ),
    }
    return [k for k, v in held.items() if v != permission[k]]


def mismatch_message(found: dict[str, str], configured: dict[str, str]) -> str:
    """The operator's one-step fix: each client's current ID and the chart value to set (#655)."""
    lines = [
        (
            "keycloak identity: REFUSED: the sign-in clients' internal IDs differ from the"
            " configured ones. The address job reads these clients by ID, so set the chart values"
            " to the existing IDs and upgrade again (never recreate a client: its sessions and"
            " secret would break):"
        )
    ]
    for client_id in sorted(found):
        app_env = f"SUPPORTX_OIDC_{client_id.removeprefix('supportx-').upper()}_CLIENT_UUID"
        lines.append(
            f'  {CLIENT_ID_VALUES[client_id]}: "{found[client_id]}"'
            f"   # {client_id}; configured {configured[client_id]};"
            f" on a local dev stack: {app_env}={found[client_id]} in backend/.env"
        )
    return "\n".join(lines)


async def _check_client_ids(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str, configured: dict[str, str]
) -> None:
    """Refuse when an existing sign-in client's internal ID isn't the configured one (#655)."""
    if not configured:
        return
    wrong: dict[str, str] = {}
    for client_id, wanted in configured.items():
        found = await client.get(
            f"/admin/realms/{realm}/clients", headers=headers, params={"clientId": client_id}
        )
        found.raise_for_status()
        if found.json() and str(found.json()[0]["id"]) != wanted:
            wrong[client_id] = str(found.json()[0]["id"])
    if wrong:
        raise ClientIdMismatchError(mismatch_message(wrong, {k: configured[k] for k in wrong}))


async def _ensure_sign_in_clients(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    realm: str,
    drift: list[dict[str, Any]],
) -> list[str]:
    """The console and portal clients' shipped settings, reset on every run (lane C, #655).

    The same baseline on every install (D-200): the password grant is off on both, the dev stack
    included. Only these two clients, by clientId: the dev realm's `supportx-quick-sign-in` is not
    a sign-in client this step owns, so it is never read, reset or created here.

    The keys the address job judges drift by (`SHIPPED_CLIENT_KEYS`, the PKCE attribute); a reset
    is logged and audited by key name. Extra protocol mappers are reported, never deleted here
    (an operator's mapper may be deliberate): the address job refuses to write while they exist.
    """
    admin = f"/admin/realms/{realm}"
    changes: list[str] = []
    for client_id in ADDRESSES_TARGETS:
        found = await client.get(
            f"{admin}/clients", headers=headers, params={"clientId": client_id}
        )
        found.raise_for_status()
        if not found.json():
            continue
        held = found.json()[0]
        shipped_attributes: dict[str, str] = dict(SHIPPED_CLIENT_ATTRIBUTES)
        body: dict[str, Any] = {
            **shipped_client_keys(),
            "attributes": shipped_attributes,
        }
        moved = _changed_keys(held, body)
        mappers = {str(m.get("name")) for m in held.get("protocolMappers") or []}
        if mappers - SHIPPED_MAPPERS:
            changes.append(f"{client_id}: protocol mappers SupportX doesn't ship")
            drift.append(
                {"source": "realm_job", "client_id": client_id, "keys": ["protocolMappers"]}
            )
        if not moved:
            continue
        attributes = {**(held.get("attributes") or {}), **shipped_attributes}
        put = await client.put(
            f"{admin}/clients/{held['id']}",
            headers=headers,
            json=_explicit({**held, **body, "attributes": attributes}),
        )
        put.raise_for_status()
        await _read_back(client, headers, f"{admin}/clients/{held['id']}", client_id, body)
        changes.append(f"{client_id}: shipped settings restored ({', '.join(moved)})")
        drift.append({"source": "realm_job", "client_id": client_id, "keys": moved})
    return changes


# The platform audit chain (ADR-054) isn't migrated yet: the only append failures kept quiet.
CHAIN_NOT_MIGRATED = (
    asyncpg.UndefinedFunctionError,  # platform_audit_append comes with migration 0213
    asyncpg.UndefinedTableError,
    asyncpg.InvalidSchemaNameError,
)
# Never a privilege error: before 0213 the function doesn't exist (UndefinedFunction), so a denied
# EXECUTE means the chain is migrated but the role lost its grant, and drift resets would go
# unaudited (ADR-054). That stays loud (lane C's #655 review).


async def _audit_drift(url: str, drift: list[dict[str, Any]]) -> None:
    """Each drift this run reset, into the platform audit chain (ADR-054), key names only."""
    for entry in drift:
        sys.stdout.write(
            f"keycloak identity: drift on {entry['client_id']}: {', '.join(entry['keys'])}\n"
        )
    if not url or not drift:
        return
    try:
        connection = await asyncpg.connect(url)
    except (OSError, asyncpg.PostgresError, ValueError):
        # An install without the job role's password yet: the reset still stands and is logged
        # above; never fail an upgrade over it (said once, without the URL).
        sys.stderr.write("keycloak identity: drift not audited (no platform audit database)\n")
        return
    try:
        for entry in drift:
            await connection.execute(
                "SELECT platform_audit_append('identity.sign_in_client_drift', $1::jsonb)",
                json.dumps(entry),
            )
    except CHAIN_NOT_MIGRATED:
        # Before `db-migrate` (a fresh dev or CI stack runs this step first, #655): the chain's
        # function (migration 0213), table or schema isn't there yet. Treated like no
        # database; any other database error still fails the step.
        sys.stderr.write(
            "keycloak identity: drift not audited (the platform audit chain isn't migrated yet)\n"
        )
    finally:
        await connection.close()


async def _ensure_federation_client(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str, secret: str
) -> list[str]:
    """`supportx-federation` with exactly FEDERATION_ROLES when LDAP is on; switched off if not."""
    if secret:
        internal, changes = await _ensure_client(
            client, headers, realm, secret, FEDERATION_CLIENT_ID
        )
        return changes + await _ensure_roles(client, headers, realm, internal, FEDERATION_ROLES)
    base = f"/admin/realms/{realm}/clients"
    found = await client.get(base, headers=headers, params={"clientId": FEDERATION_CLIENT_ID})
    found.raise_for_status()
    current = next(iter(found.json()), None)
    if current is None or current.get("enabled") is False:
        return []
    off = await client.put(
        f"{base}/{current['id']}", headers=headers, json={**current, "enabled": False}
    )
    off.raise_for_status()
    return [f"client {FEDERATION_CLIENT_ID} switched off (LDAP not enabled)"]


async def _upgrade_password_policy(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str
) -> list[str]:
    """The old shipped default becomes the new one; any other policy is kept."""
    path = f"/admin/realms/{realm}"
    current = await client.get(path, headers=headers)
    current.raise_for_status()
    if current.json().get("passwordPolicy") != OLD_DEFAULT_POLICY:
        return []
    policy = {"passwordPolicy": to_keycloak(PasswordPolicy())}
    (await client.put(path, headers=headers, json=policy)).raise_for_status()
    return ["password policy: the new default (breached list on)"]


async def _upgrade_lockout(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str
) -> list[str]:
    """The old shipped lock-out becomes the new one; values anyone chose are kept."""
    path = f"/admin/realms/{realm}"
    current = await client.get(path, headers=headers)
    current.raise_for_status()
    found = current.json()
    if any(found.get(key) != value for key, value in OLD_LOCKOUT.items()):
        return []
    (await client.put(path, headers=headers, json=LOCKOUT)).raise_for_status()
    return ["lock-out: 15 minutes, growing, at most an hour"]


async def _enable_recovery_codes(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str
) -> list[str]:
    """The browser flow's recovery-code step from Keycloak's DISABLED to ALTERNATIVE."""
    flow = await client.get(
        f"/admin/realms/{realm}/authentication/flows/browser/executions", headers=headers
    )
    if flow.status_code == httpx.codes.NOT_FOUND:
        return []
    flow.raise_for_status()
    step = next(
        (e for e in flow.json() if e.get("providerId") == RECOVERY_CODE_STEP),
        None,
    )
    if step is None or step.get("requirement") != "DISABLED":
        return []
    update = {"id": step["id"], "requirement": "ALTERNATIVE"}
    (
        await client.put(
            f"/admin/realms/{realm}/authentication/flows/browser/executions",
            headers=headers,
            json=update,
        )
    ).raise_for_status()
    return ["recovery codes offered at sign-in"]


async def _ensure_webauthn_actions(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str
) -> list[str]:
    """Security-key registration enabled; password-free passkey registration as ruled (S6a).

    `webauthn-register` (a security key for the second step) stays enabled. The password-free
    one follows `PASSWORDLESS_REGISTRATION`: off until password-free sign-in works, so no person
    can make a passkey their only key while it is not a second factor.
    """
    wanted = {WEBAUTHN_ACTIONS[0]: True, WEBAUTHN_ACTIONS[1]: PASSWORDLESS_REGISTRATION}
    changes: list[str] = []
    for alias, enabled in wanted.items():
        path = f"/admin/realms/{realm}/authentication/required-actions/{alias}"
        found = await client.get(path, headers=headers)
        if found.status_code == httpx.codes.NOT_FOUND:
            continue  # not offered by this Keycloak: nothing to switch (logged by the caller)
        found.raise_for_status()
        action = found.json()
        if action.get("enabled") is enabled:
            continue
        (
            await client.put(path, headers=headers, json={**action, "enabled": enabled})
        ).raise_for_status()
        # Read back: Keycloak 26.8.1 has answered 204 and kept the old value (#655, #657), and
        # ruling (c) rests on the password-free action really being off (lane B, #658).
        kept = await client.get(path, headers=headers)
        kept.raise_for_status()
        if kept.json().get("enabled") is not enabled:
            ignored = f"required action {alias}"
            raise RealmSettingIgnoredError(ignored)
        changes.append(f"{alias}: {'enabled' if enabled else 'disabled'}")
    return changes


async def _bound_browser_flow(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str
) -> str | None:
    """The realm's bound browser flow, or None (logged) when it's a custom one SupportX skips."""
    found = await client.get(f"/admin/realms/{realm}", headers=headers)
    found.raise_for_status()
    alias = str(found.json().get("browserFlow") or DEFAULT_BROWSER_FLOW)
    if alias != DEFAULT_BROWSER_FLOW:
        # An operator's own flow: its steps are theirs to arrange (lane C's #653 review).
        log.warning("custom browser flow %s: SupportX's sign-in steps skipped", alias)
        return None
    return alias


async def _bound_direct_grant_flow(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str
) -> str | None:
    """The realm's bound direct-grant flow, or None (logged) when it's a custom one."""
    found = await client.get(f"/admin/realms/{realm}", headers=headers)
    found.raise_for_status()
    alias = str(found.json().get("directGrantFlow") or DEFAULT_DIRECT_GRANT_FLOW)
    if alias != DEFAULT_DIRECT_GRANT_FLOW:
        log.warning("custom direct grant flow %s: its amr references skipped", alias)
        return None
    return alias


async def _flow_steps(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str, flow: str
) -> list[dict[str, Any]] | None:
    found = await client.get(
        f"/admin/realms/{realm}/authentication/flows/{flow}/executions", headers=headers
    )
    if found.status_code == httpx.codes.NOT_FOUND:
        return None
    found.raise_for_status()
    steps: list[dict[str, Any]] = found.json()
    return steps


async def _enable_webauthn_step(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str
) -> list[str]:
    """The bound browser flow's WebAuthn second step from DISABLED to ALTERNATIVE, every run.

    Unlike recovery codes, a switched-off step is turned back on: SupportX offers security keys
    (REQ-SEC-023) and gates them per tenant itself. A REQUIRED step an operator chose is kept
    (stronger, never weakened). A custom bound flow is skipped.
    """
    flow = await _bound_browser_flow(client, headers, realm)
    steps = None if flow is None else await _flow_steps(client, headers, realm, flow)
    if flow is None or steps is None:
        return []
    step = next((e for e in steps if e.get("providerId") == WEBAUTHN_STEP), None)
    if step is None or step.get("requirement") != "DISABLED":
        return []
    update = {"id": step["id"], "requirement": "ALTERNATIVE"}
    (
        await client.put(
            f"/admin/realms/{realm}/authentication/flows/{flow}/executions",
            headers=headers,
            json=update,
        )
    ).raise_for_status()
    return ["security keys offered as a second step"]


def amr_max_age(config: dict[str, Any]) -> int:
    """A step config's maxAge as Keycloak reads it (missing or unreadable: 0)."""
    try:
        return int(config.get(AMR_MAX_AGE_KEY) or 0)
    except ValueError:
        return 0


def amr_window(realm: dict[str, Any]) -> int:
    """How long a step counts in `amr`: the longest a session of this realm may live.

    SupportX's own maximum, or the realm's when an operator set it longer, and remember-me's
    when remember-me is on (lane A's #967 review): a later token of a long session keeps it.
    """
    lifespans = [SSO_MAX_SECONDS, int(realm.get("ssoSessionMaxLifespan") or 0)]
    if realm.get("rememberMe"):
        lifespans.append(int(realm.get("ssoSessionMaxLifespanRememberMe") or 0))
    return max(lifespans)


def amr_counts(step_time: int, now: int, max_age: int) -> bool:
    """Keycloak 26's rule for a completed step in `amr` (AmrUtils.isAmrValid), in seconds."""
    return step_time + max_age >= now


async def _ensure_amr_references(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str
) -> list[str]:
    """Each sign-in step's `amr` value (pwd, otp, hwk), added or put back (S6a), with a maxAge.

    The maxAge is raised to the longest a session may live (`amr_window`) when missing or
    shorter (a shorter one drops the step from `amr` while the session lives); a longer one is
    kept.

    The bound browser flow's steps, and the direct-grant flow's (dev quick sign-in): a token
    from either says truthfully which factors were checked.

    A step Keycloak won't configure (it may report `configurable: false`) is logged and left;
    the deploy goes on. A custom bound flow is skipped.
    """
    found_realm = await client.get(f"/admin/realms/{realm}", headers=headers)
    found_realm.raise_for_status()
    window = amr_window(found_realm.json())
    steps: list[dict[str, Any]] = []
    for flow in (
        await _bound_browser_flow(client, headers, realm),
        await _bound_direct_grant_flow(client, headers, realm),
    ):
        listed = None if flow is None else await _flow_steps(client, headers, realm, flow)
        steps += listed or []
    changes: list[str] = []
    auth = f"/admin/realms/{realm}/authentication"
    for step in steps:
        provider = step.get("providerId")
        wanted = AMR_REFERENCES.get(str(provider))
        if wanted is None:
            continue
        config_id = step.get("authenticationConfig")
        if config_id is None:
            made = await client.post(
                f"{auth}/executions/{step['id']}/config",
                headers=headers,
                json={
                    "alias": f"sx-amr-{provider}",
                    "config": {AMR_REFERENCE_KEY: wanted, AMR_MAX_AGE_KEY: str(window)},
                },
            )
            if made.is_client_error:
                log.warning(
                    "%s: Keycloak refused its amr reference (%s)", provider, made.status_code
                )
                continue
            made.raise_for_status()
            changes.append(f"{provider}: amr {wanted}")
            continue
        found = await client.get(f"{auth}/config/{config_id}", headers=headers)
        found.raise_for_status()
        current = found.json()
        config = dict(current.get("config") or {})
        fixes: list[str] = []
        if config.get(AMR_REFERENCE_KEY) != wanted:
            config[AMR_REFERENCE_KEY] = wanted
            fixes.append(f"{provider}: amr {wanted} set back")
        if amr_max_age(config) < window:
            config[AMR_MAX_AGE_KEY] = str(window)
            fixes.append(f"{provider}: amr kept for the session")
        if not fixes:
            continue
        # Put back only these two; any other setting on the step's config is kept.
        update = {**current, "config": config}
        (
            await client.put(f"{auth}/config/{config_id}", headers=headers, json=update)
        ).raise_for_status()
        changes += fixes
    return changes


async def _ensure_passwordless_policy(
    client: httpx.AsyncClient, headers: dict[str, str], realm: str
) -> list[str]:
    """The passwordless WebAuthn policy SupportX relies on (S6a).

    Resident key, user verification and attestation are set again on every run. The RP ID is set
    only when the realm has none; one that differs from SupportX's is logged and kept, since
    changing it would orphan every registered passkey.

    Keycloak 26.8.1 ignores a partial realm PUT of these keys (lane C's pair run), so the whole
    realm representation goes back with only these keys changed, and is read back: a key that
    didn't take fails the run with `RealmSettingIgnoredError` (its name, never its value).
    """
    path = f"/admin/realms/{realm}"
    current = await client.get(path, headers=headers)
    current.raise_for_status()
    found: dict[str, Any] = current.json()
    update = {key: value for key, value in PASSWORDLESS_POLICY.items() if found.get(key) != value}
    if RP_ID_KEY not in found:
        update[RP_ID_KEY] = RP_ID
    elif found[RP_ID_KEY] != RP_ID:
        log.warning("%s differs from SupportX's and is kept", RP_ID_KEY)
    if not update:
        return []
    (await client.put(path, headers=headers, json={**found, **update})).raise_for_status()
    after = await client.get(path, headers=headers)
    after.raise_for_status()
    for key, value in update.items():
        if after.json().get(key) != value:
            raise RealmSettingIgnoredError(key)
    return ["passkey policy: discoverable, user-verified, no attestation"]


async def ensure_identity_admin(client: httpx.AsyncClient, target: Target) -> Result:
    """Everything in the module docstring, idempotent."""
    token = await admin_token(client, target.user, target.password)
    if token is None:
        return Result(Outcome.ADMIN_REFUSED)
    headers = {"Authorization": f"Bearer {token}"}
    realm = await client.get(f"/admin/realms/{target.realm}", headers=headers)
    if realm.status_code == httpx.codes.NOT_FOUND:
        return Result(Outcome.NO_REALM)
    realm.raise_for_status()
    # First, before any change: the address job's fixed client IDs hold (#655).
    await _check_client_ids(client, headers, target.realm, target.client_ids)
    internal, changes = await _ensure_client(client, headers, target.realm, target.secret)
    changes += await _ensure_roles(client, headers, target.realm, internal)
    changes += await _ensure_realm_client(client, headers, target.realm, target.realm_secret)
    changes += await _ensure_events_client(client, headers, target.realm, target.events_secret)
    drift: list[dict[str, Any]] = []
    changes += await _ensure_addresses_client(
        client, headers, target.realm, target.addresses_jwks, drift
    )
    changes += await _ensure_federation_client(
        client, headers, target.realm, target.federation_secret
    )
    changes += await _upgrade_password_policy(client, headers, target.realm)
    changes += await _upgrade_lockout(client, headers, target.realm)
    changes += await _enable_recovery_codes(client, headers, target.realm)
    changes += await _ensure_webauthn_actions(client, headers, target.realm)
    changes += await _enable_webauthn_step(client, headers, target.realm)
    changes += await _ensure_passwordless_policy(client, headers, target.realm)
    changes += await _ensure_amr_references(client, headers, target.realm)
    changes += await _ensure_events(client, headers, target.realm)
    changes += await _ensure_idp_claim(client, headers, target.realm)
    changes += await _ensure_amr_claim(client, headers, target.realm)
    changes += await _ensure_post_broker_flow(client, headers, target.realm)
    changes += await _ensure_sso_session(client, headers, target.realm)
    changes += await _ensure_refresh_rotation(client, headers, target.realm)
    changes += await _ensure_untrusted_provider_emails(client, headers, target.realm)
    changes += await _ensure_user_profile(client, headers, target.realm)
    changes += await _ensure_smtp(client, headers, target.realm, target.smtp)
    changes += await _ensure_email_theme(client, headers, target.realm)
    # After the mappers above: the sign-in clients' shipped settings (the address job's baseline).
    changes += await _ensure_sign_in_clients(client, headers, target.realm, drift)
    await _audit_drift(target.platform_audit_url, drift)
    return Result(Outcome.UPDATED if changes else Outcome.READY, tuple(changes))


async def run(
    target: Target,
    *,
    wait_seconds: float,
    transport: httpx.AsyncBaseTransport | None = None,
    retry_seconds: float = RETRY_SECONDS,
) -> Result:
    """`ensure_identity_admin`, retried while Keycloak is starting (connection errors, 5xx)."""
    deadline = time.monotonic() + wait_seconds
    async with httpx.AsyncClient(
        base_url=target.base_url, timeout=10, transport=transport
    ) as client:
        while True:
            try:
                return await ensure_identity_admin(client, target)
            except (httpx.TransportError, httpx.HTTPStatusError) as error:
                retryable = isinstance(error, httpx.TransportError) or (
                    error.response.status_code >= httpx.codes.INTERNAL_SERVER_ERROR
                )
                if not retryable or time.monotonic() >= deadline:
                    raise KeycloakUnavailableError(str(error)) from error
            await asyncio.sleep(retry_seconds)


def main() -> int:  # pragma: no cover - thin CLI over tested functions
    """Read the environment, run the step, report."""
    env = os.environ
    realm = env.get("SUPPORTX_KEYCLOAK_REALM", "supportx")
    secret = env.get("SUPPORTX_KEYCLOAK_IDENTITY_CLIENT_SECRET", "")
    if len(secret) < MIN_SECRET_LENGTH:
        sys.stderr.write("keycloak identity: SUPPORTX_KEYCLOAK_IDENTITY_CLIENT_SECRET is not set\n")
        return 1
    target = Target(
        env["SUPPORTX_KEYCLOAK_URL"],
        user=env.get("SUPPORTX_KEYCLOAK_ADMIN_USER", "admin"),
        password=env["SUPPORTX_KEYCLOAK_ADMIN_PASSWORD"],
        secret=secret,
        realm=realm,
        realm_secret=env.get("SUPPORTX_KEYCLOAK_REALM_CLIENT_SECRET", ""),
        events_secret=env.get("SUPPORTX_KEYCLOAK_EVENTS_CLIENT_SECRET", ""),
        addresses_jwks=env.get("SUPPORTX_KEYCLOAK_ADDRESSES_JWKS", ""),
        platform_audit_url=env.get("SUPPORTX_PLATFORM_AUDIT_DATABASE_URL", ""),
        federation_secret=env.get("SUPPORTX_KEYCLOAK_FEDERATION_CLIENT_SECRET", ""),
        smtp=smtp_from_env(dict(env)),
        client_ids={
            # Empty or unset: the defaults (make keycloak-identity passes backend/.env's values).
            client_id: env.get(CLIENT_ID_ENV[client_id]) or str(default)
            for client_id, default in (
                ("supportx-console", CONSOLE_CLIENT_UUID),
                ("supportx-portal", PORTAL_CLIENT_UUID),
            )
        },
    )
    try:
        result = asyncio.run(
            run(target, wait_seconds=float(env.get("SUPPORTX_KEYCLOAK_WAIT_SECONDS", "300")))
        )
    except KeycloakUnavailableError as error:
        sys.stderr.write(f"keycloak identity: Keycloak unavailable: {error}\n")
        return 1
    except (ClientIdMismatchError, ResetNotTakenError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    except RealmSettingIgnoredError as error:
        sys.stderr.write(f"keycloak identity: FAILED, {error} (it kept its old value)\n")
        return 1
    messages = {
        Outcome.READY: f"keycloak identity: realm {realm} ready, nothing changed",
        Outcome.UPDATED: f"keycloak identity: realm {realm}: " + "; ".join(result.changes),
        Outcome.NO_REALM: f"keycloak identity: realm {realm} does not exist yet, nothing to do",
        Outcome.ADMIN_REFUSED: (
            "keycloak identity: SKIPPED, the bootstrap admin was refused; create the "
            f"{CLIENT_ID} client by hand (docs/architecture/identity.md)"
        ),
    }
    sys.stdout.write(messages[result.outcome] + "\n")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    sys.exit(main())
