"""`make keycloak-dev-sync`: bring an existing LOCAL dev realm up to what the quick sign-in needs.

DEV ONLY (D-151, D-200). Keycloak imports the dev realm file only when the realm does not exist
yet, so a dev stack whose realm was made earlier lacks what the dev quick sign-in needs now, and
the only other way to get it is deleting the realm (`make dev-reset`), which wipes the dev and
showcase data (rule 5h). This step sets exactly these through the admin API, and nothing else:

- the quick sign-in's own client, `supportx-quick-sign-in` (D-200): added when missing, with the
  dev realm file's settings and mappers and its fixed internal ID; its settings, mappers and
  secret (the dev `.env`'s) put back when they differ;
- the password grant OFF on the console and portal clients (D-200: never on any install, the dev
  stack included; D-151 had it on);
- the realm's remember-me, and its SSO idle and max lifespans (with their remember-me twins)
  raised to at least the dev realm file's 7 days. A longer value is kept.

Every write sends the whole representation it read with only these keys changed, then reads it
back: Keycloak answers 204 to some writes it ignores (a partial realm PUT, a null in a client
PUT). A write that didn't take fails loudly, naming the key, never a value.

It never touches users, credentials, roles or data, prints no secret, and is idempotent.

It refuses unless this is the local dev stack:
- Keycloak's address is loopback;
- the quick sign-in is switched on for this stack (SUPPORTX_DEV_QUICK_SIGN_IN=true, which
  `make dev-quick-sign-in` writes);
- every redirect address of the console and portal clients is a localhost one.
A realm on any real installation fails the last check, as the chart's realm has the
installation's own addresses. Neither the chart's realm Job nor the address job ever creates,
reads or resets the quick-sign-in client: only this dev step does.

Environment: SUPPORTX_KEYCLOAK_URL, SUPPORTX_KEYCLOAK_ADMIN_USER (default admin),
SUPPORTX_KEYCLOAK_ADMIN_PASSWORD, SUPPORTX_KEYCLOAK_REALM (default supportx),
SUPPORTX_DEV_QUICK_SIGN_IN, SUPPORTX_DEV_QUICK_SIGN_IN_CLIENT_SECRET (the dev .env's
KEYCLOAK_QUICK_SIGN_IN_CLIENT_SECRET), SUPPORTX_KEYCLOAK_WAIT_SECONDS (default 60).
"""

import asyncio
import ipaddress
import os
import sys
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.core.config import DEV_QUICK_SIGN_IN_CLIENT_ID, DEV_QUICK_SIGN_IN_CLIENT_UUID
from tooling.keycloak_theme import admin_token

CLIENTS = ("supportx-console", "supportx-portal")
WEEK = (
    7 * 24 * 3600
)  # the dev realm file's session values (deploy/helm/.../dev/supportx-realm.json)
SESSION_VALUES = (
    "ssoSessionIdleTimeout",
    "ssoSessionMaxLifespan",
    "ssoSessionIdleTimeoutRememberMe",
    "ssoSessionMaxLifespanRememberMe",
)
MIN_SECRET_LENGTH = 16

# The claims the console session needs, exactly as the dev realm file's console and portal carry
# them, plus the `amr` mapper the realm Job adds to those two (it never touches this client).
QUICK_SIGN_IN_MAPPERS: list[dict[str, Any]] = [
    {
        "name": "organization-membership",
        "protocol": "openid-connect",
        "protocolMapper": "oidc-organization-membership-mapper",
        "consentRequired": False,
        "config": {
            "claim.name": "supportx_organizations",
            "jsonType.label": "JSON",
            "multivalued": "true",
            "addOrganizationAttributes": "true",
            "addOrganizationId": "true",
            "id.token.claim": "true",
            "access.token.claim": "true",
            "introspection.token.claim": "true",
            "userinfo.token.claim": "true",
        },
    },
    {
        "name": "realm-roles",
        "protocol": "openid-connect",
        "protocolMapper": "oidc-usermodel-realm-role-mapper",
        "consentRequired": False,
        "config": {
            "claim.name": "supportx_roles",
            "jsonType.label": "String",
            "multivalued": "true",
            "id.token.claim": "true",
            "access.token.claim": "true",
            "introspection.token.claim": "true",
            "userinfo.token.claim": "false",
        },
    },
    {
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
    },
    {
        "name": "authentication-methods",
        "protocol": "openid-connect",
        "protocolMapper": "oidc-amr-mapper",
        "consentRequired": False,
        "config": {  # the ID token only, as the realm Job's AMR_MAPPER (a test pins them equal)
            "id.token.claim": "true",
            "access.token.claim": "false",
            "introspection.token.claim": "false",
            "userinfo.token.claim": "false",
        },
    },
]
# The client as the dev realm file has it, without its secret (tests/test_keycloak_realm.py pins
# the two equal). Confidential, the password grant only: no browser flow, no redirect address.
QUICK_SIGN_IN_CLIENT: dict[str, Any] = {
    "id": str(DEV_QUICK_SIGN_IN_CLIENT_UUID),
    "clientId": DEV_QUICK_SIGN_IN_CLIENT_ID,
    "name": "SupportX dev quick sign-in",
    "description": (
        "DEV ONLY (D-200): the showcase personas' quick sign-in (password grant)."
        " Never in a realm the chart renders."
    ),
    "enabled": True,
    "protocol": "openid-connect",
    "publicClient": False,
    "clientAuthenticatorType": "client-secret",
    "standardFlowEnabled": False,
    "implicitFlowEnabled": False,
    "directAccessGrantsEnabled": True,
    "serviceAccountsEnabled": False,
    "frontchannelLogout": False,
    "redirectUris": [],
    "webOrigins": [],
    "attributes": {
        "backchannel.logout.session.required": "true",
        "use.refresh.tokens": "true",
        "oauth2.device.authorization.grant.enabled": "false",
    },
    "protocolMappers": QUICK_SIGN_IN_MAPPERS,
}
# The keys compared and put back on an existing client (its ID is fixed; mappers go one by one).
_QUICK_KEYS = tuple(k for k in QUICK_SIGN_IN_CLIENT if k not in {"id", "protocolMappers"})


class RefusedError(RuntimeError):
    """Not the local dev stack, or not set up for it: nothing was changed."""


class NotTakenError(RuntimeError):
    """Keycloak answered a write but kept the old value (named by key, never by value)."""


def local_host(host: str | None) -> bool:
    """Loopback or a .localhost name (the local dev stack only)."""
    if not host:
        return False
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def check_local(keycloak_url: str, quick_sign_in: str | None) -> None:
    """Refuse unless Keycloak is on this machine and the stack switched the quick sign-in on."""
    if not local_host(urlsplit(keycloak_url).hostname):
        msg = "Keycloak is not on this machine (its address is not loopback)"
        raise RefusedError(msg)
    if (quick_sign_in or "").strip().lower() != "true":
        msg = "the dev quick sign-in is not switched on here (run make dev-quick-sign-in)"
        raise RefusedError(msg)


def check_secret(secret: str | None) -> str:
    """The quick-sign-in client's secret from the dev .env, or refuse (never printed)."""
    if not secret or len(secret) < MIN_SECRET_LENGTH:
        msg = (
            "KEYCLOAK_QUICK_SIGN_IN_CLIENT_SECRET is missing or short in deploy/compose/.env"
            " (run make dev-quick-sign-in)"
        )
        raise RefusedError(msg)
    return secret


def check_clients(clients: Mapping[str, Mapping[str, Any]]) -> None:
    """Refuse unless both clients exist and send people back to localhost addresses only."""
    for client_id in CLIENTS:
        client = clients.get(client_id)
        if client is None:
            msg = f"the realm has no {client_id} client"
            raise RefusedError(msg)
        uris: Sequence[str] = client.get("redirectUris") or ()
        if not uris or not all(local_host(urlsplit(uri).hostname) for uri in uris):
            msg = f"{client_id} redirects outside localhost: not the local dev realm"
            raise RefusedError(msg)


def realm_changes(realm: Mapping[str, Any]) -> dict[str, Any]:
    """The realm settings to set: remember-me on, session values raised to at least a week."""
    found: dict[str, Any] = {}
    if realm.get("rememberMe") is not True:
        found["rememberMe"] = True
    for name in SESSION_VALUES:
        current = realm.get(name)
        if not isinstance(current, int) or current < WEEK:
            found[name] = WEEK
    return found


def quick_client_changes(held: Mapping[str, Any]) -> dict[str, Any]:
    """The quick-sign-in client's settings that differ from the dev realm file's (to set)."""
    changes: dict[str, Any] = {}
    for key in _QUICK_KEYS:
        wanted = QUICK_SIGN_IN_CLIENT[key]
        if key == "attributes":
            current = held.get("attributes") or {}
            if any(current.get(k) != v for k, v in wanted.items()):
                changes["attributes"] = {**current, **wanted}
        elif held.get(key) != wanted:
            changes[key] = wanted
    return changes


def mapper_changes(held: Sequence[Mapping[str, Any]]) -> list[tuple[dict[str, Any], str | None]]:
    """Each wanted mapper that is missing (None) or differs (its ID), to add or put back."""
    by_name = {str(m.get("name")): m for m in held}
    found: list[tuple[dict[str, Any], str | None]] = []
    for mapper in QUICK_SIGN_IN_MAPPERS:
        current = by_name.get(mapper["name"])
        if current is None:
            found.append((mapper, None))
        elif (
            current.get("protocolMapper") != mapper["protocolMapper"]
            or current.get("config") != mapper["config"]
        ):
            found.append((mapper, str(current["id"])))
    return found


async def _find(http: httpx.AsyncClient, realm: str, client_id: str) -> dict[str, Any] | None:
    response = await http.get(f"/admin/realms/{realm}/clients", params={"clientId": client_id})
    response.raise_for_status()
    rows = [c for c in response.json() if c.get("clientId") == client_id]
    return dict(rows[0]) if rows else None


async def _clients(http: httpx.AsyncClient, realm: str) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for client_id in CLIENTS:
        client = await _find(http, realm, client_id)
        if client is not None:
            found[client_id] = client
    return found


async def _put_client(
    http: httpx.AsyncClient, realm: str, client_id: str, internal: str, changes: dict[str, Any]
) -> None:
    """Whole representation back with only `changes` set, then read back each changed key."""
    url = f"/admin/realms/{realm}/clients/{internal}"
    full = await http.get(url)
    full.raise_for_status()
    # No nulls: Keycloak answers 204 to a client PUT with one and keeps the old values.
    body = {k: v for k, v in {**full.json(), **changes}.items() if v is not None}
    put = await http.put(url, json=body)
    put.raise_for_status()
    after = await http.get(url)
    after.raise_for_status()
    held = after.json()
    for key, value in changes.items():
        if key == "secret":
            continue  # read back through its own endpoint
        current = held.get(key)
        if key == "attributes":
            current = {k: (held.get("attributes") or {}).get(k) for k in value}
        if current != value:
            msg = f"{client_id}: Keycloak kept the old {key}"
            raise NotTakenError(msg)


async def _ensure_secret(http: httpx.AsyncClient, realm: str, internal: str, secret: str) -> bool:
    """The client's secret is the dev .env's; True when it had to be set."""
    url = f"/admin/realms/{realm}/clients/{internal}/client-secret"
    held = await http.get(url)
    held.raise_for_status()
    if held.json().get("value") == secret:
        return False
    await _put_client(http, realm, DEV_QUICK_SIGN_IN_CLIENT_ID, internal, {"secret": secret})
    after = await http.get(url)
    after.raise_for_status()
    if after.json().get("value") != secret:
        msg = f"{DEV_QUICK_SIGN_IN_CLIENT_ID}: Keycloak kept the old secret"
        raise NotTakenError(msg)
    return True


async def _ensure_quick_client(http: httpx.AsyncClient, realm: str, secret: str) -> list[str]:
    """The quick sign-in's own client (D-200): added, or its settings and secret put back."""
    name = DEV_QUICK_SIGN_IN_CLIENT_ID
    changed: list[str] = []
    held = await _find(http, realm, name)
    added = held is None
    if held is None:
        made = await http.post(
            f"/admin/realms/{realm}/clients", json={**QUICK_SIGN_IN_CLIENT, "secret": secret}
        )
        made.raise_for_status()
        held = await _find(http, realm, name)
        if held is None:
            msg = f"{name}: Keycloak did not keep the new client"
            raise NotTakenError(msg)
        changed.append(f"{name}: added")
    internal = str(held["id"])
    if internal != QUICK_SIGN_IN_CLIENT["id"]:
        # Made by hand with another ID: kept (its sessions would break), just said.
        changed.append(f"{name}: internal ID is not the realm file's (kept)")
    settings = quick_client_changes(held)
    if settings:
        await _put_client(http, realm, name, internal, settings)
        changed.append(f"{name}: set back ({', '.join(sorted(settings))})")
    models = f"/admin/realms/{realm}/clients/{internal}/protocol-mappers/models"
    current = await http.get(models)
    current.raise_for_status()
    for mapper, mapper_id in mapper_changes(current.json()):
        if mapper_id is None:
            response = await http.post(models, json=mapper)
        else:
            response = await http.put(f"{models}/{mapper_id}", json={**mapper, "id": mapper_id})
        response.raise_for_status()
        changed.append(f"{name}: mapper {mapper['name']}")
    after = await http.get(models)
    after.raise_for_status()
    if mapper_changes(after.json()):
        msg = f"{name}: Keycloak kept the old mappers"
        raise NotTakenError(msg)
    if await _ensure_secret(http, realm, internal, secret) and not added:
        changed.append(f"{name}: secret set from the dev .env")
    return changed


async def _ensure_realm(http: httpx.AsyncClient, realm: str) -> list[str]:
    url = f"/admin/realms/{realm}"
    found = await http.get(url)
    found.raise_for_status()
    held = found.json()
    settings = realm_changes(held)
    if not settings:
        return []
    put = await http.put(url, json={**held, **settings})  # whole: a partial PUT may be ignored
    put.raise_for_status()
    after = await http.get(url)
    after.raise_for_status()
    for key, value in settings.items():
        if after.json().get(key) != value:
            msg = f"realm: Keycloak kept the old {key}"
            raise NotTakenError(msg)
    return ["realm: " + ", ".join(sorted(settings))]


async def run(  # noqa: PLR0913 - every input of the step, keyword-only
    base_url: str,
    *,
    user: str,
    password: str,
    realm: str,
    quick_sign_in: str | None,
    client_secret: str | None,
    wait_seconds: float,
) -> list[str]:
    """Apply the deltas; returns what changed (empty: nothing to do). Raises RefusedError."""
    check_local(base_url, quick_sign_in)
    secret = check_secret(client_secret)
    async with httpx.AsyncClient(base_url=base_url, timeout=30) as http:
        deadline = asyncio.get_running_loop().time() + wait_seconds
        while True:
            try:
                token = await admin_token(http, user, password)
                break
            except httpx.TransportError:
                if asyncio.get_running_loop().time() > deadline:
                    raise
                await asyncio.sleep(2)
        if token is None:
            msg = "the bootstrap admin was refused"
            raise RefusedError(msg)
        http.headers["Authorization"] = f"Bearer {token}"
        found = await http.get(f"/admin/realms/{realm}")
        if found.status_code == httpx.codes.NOT_FOUND:
            msg = f"realm {realm} does not exist (the stack imports it on first start)"
            raise RefusedError(msg)
        found.raise_for_status()
        clients = await _clients(http, realm)
        check_clients(clients)  # before any change
        # The quick client first: should a later step fail, the quick sign-in still works.
        changed = await _ensure_quick_client(http, realm, secret)
        for client_id, client in clients.items():
            if client.get("directAccessGrantsEnabled") is not False:
                await _put_client(
                    http, realm, client_id, str(client["id"]), {"directAccessGrantsEnabled": False}
                )
                changed.append(f"{client_id}: password grant off")
        changed += await _ensure_realm(http, realm)
        return changed


def main() -> int:  # pragma: no cover - thin CLI over tested functions
    """Read the environment, run the step, report (never a secret)."""
    env = os.environ
    realm = env.get("SUPPORTX_KEYCLOAK_REALM", "supportx")
    try:
        changed = asyncio.run(
            run(
                env["SUPPORTX_KEYCLOAK_URL"],
                user=env.get("SUPPORTX_KEYCLOAK_ADMIN_USER", "admin"),
                password=env.get("SUPPORTX_KEYCLOAK_ADMIN_PASSWORD", ""),
                realm=realm,
                quick_sign_in=env.get("SUPPORTX_DEV_QUICK_SIGN_IN"),
                client_secret=env.get("SUPPORTX_DEV_QUICK_SIGN_IN_CLIENT_SECRET"),
                wait_seconds=float(env.get("SUPPORTX_KEYCLOAK_WAIT_SECONDS", "60")),
            )
        )
    except RefusedError as error:
        sys.stderr.write(f"keycloak dev sync: REFUSED, nothing changed: {error}\n")
        return 1
    except NotTakenError as error:
        sys.stderr.write(f"keycloak dev sync: FAILED, {error}\n")
        return 1
    except httpx.HTTPError as error:
        sys.stderr.write(
            f"keycloak dev sync: Keycloak unavailable or refused: {type(error).__name__}\n"
        )
        return 1
    if changed:
        sys.stdout.write(f"keycloak dev sync: realm {realm}: " + "; ".join(changed) + "\n")
    else:
        sys.stdout.write(f"keycloak dev sync: realm {realm} already has the dev settings\n")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    sys.exit(main())
