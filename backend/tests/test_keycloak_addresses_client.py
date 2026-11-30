"""`supportx-addresses` in the realm bootstrap (#579 part 2, D-190), against a fake Keycloak.

- no realm-management role, ever (extras taken away);
- a short access-token lifespan;
- FGAP v2 on, and exactly one permission: Clients, view and manage, the console and portal only,
  for a policy naming this account alone; restored after a manual edit;
- signed-JWT auth with the public JWKS only (two keys while rotating), ES256 pinned; a switch
  back to a secret or a swapped key is restored and reported as drift;
- the console and portal clients' shipped settings are reset, by key name;
- a second run changes nothing; without the JWKS nothing is made.
The admin-permissions JSON shapes are Keycloak 26's documented authz API; the private-Keycloak
integration run confirms them (the PR lists it).
"""

import json
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app.modules.identity_access.infra.keycloak_addresses import public_jwk
from tests.test_keycloak_identity import BASE, SECRET, FakeKeycloak
from tooling.keycloak_identity import (
    ADDRESSES_CLIENT_ID,
    ADDRESSES_PERMISSION,
    ADDRESSES_POLICY,
    Outcome,
    Target,
    run,
)

KEY = ec.generate_private_key(ec.SECP256R1())
JWKS = json.dumps({"keys": [public_jwk(KEY.public_key())]})


class FgapKeycloak(FakeKeycloak):
    """The base fake plus the console and portal clients and admin-permissions' authz API."""

    def __init__(self) -> None:
        super().__init__()
        self.clients += [
            {"id": "console", "clientId": "supportx-console"},
            {"id": "portal", "clientId": "supportx-portal"},
            {"id": "other", "clientId": "supportx-identity-extra"},
            {"id": "ap", "clientId": "admin-permissions"},
        ]
        self.policies: dict[str, dict[str, Any]] = {}
        self.permissions: dict[str, dict[str, Any]] = {}
        self.mappers: dict[str, list[dict[str, Any]]] = {}

    def handler(self, request: httpx.Request) -> httpx.Response:  # noqa: C901, PLR0911, PLR0912 - the authz part of the fake
        path = request.url.path.removeprefix("/auth")
        authz = "/admin/realms/supportx/clients/ap/authz/resource-server"
        if path.endswith("/token"):
            return super().handler(request)
        body: Any = json.loads(request.content) if request.content else None
        if path.startswith(authz):
            if request.method != "GET":
                self.writes.append(f"{request.method} {path}")
            rest = path.removeprefix(authz)
            name = request.url.params.get("name")
            if rest == "/policy":
                return httpx.Response(
                    200, json=[p for p in self.policies.values() if p["name"] == name]
                )
            if rest == "/permission":
                return httpx.Response(
                    200, json=[p for p in self.permissions.values() if p["name"] == name]
                )
            if rest == "/policy/user" and request.method == "POST":
                made = {**body, "id": f"pol{len(self.policies) + 1}"}
                self.policies[made["id"]] = made
                return httpx.Response(201, json=made)
            if rest == "/permission/scope" and request.method == "POST":
                made = {**body, "id": f"perm{len(self.permissions) + 1}"}
                self.permissions[made["id"]] = made
                return httpx.Response(201, json=made)
            stores = (("/policy/user/", self.policies), ("/permission/scope/", self.permissions))
            for kind, store in stores:
                if rest.startswith(kind):
                    key = rest.removeprefix(kind)
                    if request.method == "PUT":
                        store[key] = body
                        return httpx.Response(201)
                    return httpx.Response(200, json=store[key])
            return httpx.Response(404)
        if path == "/admin/realms/supportx/clients" and request.method == "POST":
            internal = f"c{len(self.clients) + 1}"
            self.clients.append({**body, "id": internal})
            self.secrets[internal] = body.get("secret", "")  # client-jwt: none
            self.writes.append(f"POST {path}")
            return httpx.Response(201)
        parts = path.removeprefix("/admin/realms/supportx/").split("/")
        if parts[0] == "clients" and parts[2:] == ["protocol-mappers", "models"]:
            mappers = self.mappers.setdefault(parts[1], [])
            if request.method == "POST":
                mappers.append(body)
                self.writes.append(f"POST {path}")
                return httpx.Response(201)
            return httpx.Response(200, json=mappers)
        if request.method == "GET" and parts[0] == "clients" and len(parts) == 2:
            return httpx.Response(200, json=next(c for c in self.clients if c["id"] == parts[1]))
        if request.method == "PUT" and parts[0] == "clients" and len(parts) == 2:
            index = next(i for i, c in enumerate(self.clients) if c["id"] == parts[1])
            self.clients[index] = body
            self.secrets[parts[1]] = body.get("secret", self.secrets.get(parts[1], ""))
            self.writes.append(f"PUT {path}")
            return httpx.Response(204)
        return super().handler(request)


async def _run(keycloak: FgapKeycloak, jwks: str = JWKS) -> Outcome:
    result = await run(
        Target(BASE, user="admin", password="right", secret=SECRET, addresses_jwks=jwks),
        wait_seconds=0,
        transport=httpx.MockTransport(keycloak.handler),
        retry_seconds=0,
    )
    return result.outcome


def _permission(keycloak: FgapKeycloak) -> dict[str, Any]:
    [permission] = [p for p in keycloak.permissions.values() if p["name"] == ADDRESSES_PERMISSION]
    return permission


async def test_the_address_account_gets_one_narrow_permission_and_no_role() -> None:
    keycloak = FgapKeycloak()
    assert await _run(keycloak) == Outcome.UPDATED
    account = keycloak.client(ADDRESSES_CLIENT_ID)
    assert account["clientAuthenticatorType"] == "client-jwt"
    assert "secret" not in account  # no shared secret exists
    registered = json.loads(account["attributes"]["jwks.string"])
    assert [k["kid"] for k in registered["keys"]] == [public_jwk(KEY.public_key())["kid"]]
    assert all("d" not in k for k in registered["keys"])  # public keys only
    assert account["attributes"]["token.endpoint.auth.signing.alg"] == "ES256"
    assert account["serviceAccountsEnabled"] is True
    assert account["standardFlowEnabled"] is False
    assert account["directAccessGrantsEnabled"] is False
    assert account["attributes"]["access.token.lifespan"] == "60"
    assert keycloak.held_by.get(f"sa-{account['id']}", []) == []  # no realm-management role
    assert keycloak.realm is not None
    assert keycloak.realm["adminPermissionsEnabled"] is True
    [policy] = [p for p in keycloak.policies.values() if p["name"] == ADDRESSES_POLICY]
    assert policy["users"] == [f"sa-{account['id']}"]
    permission = _permission(keycloak)
    assert permission["resourceType"] == "Clients"
    assert permission["resources"] == ["console", "portal"]  # never another client
    assert permission["scopes"] == ["manage", "view"]
    assert permission["policies"] == [policy["id"]]


async def test_a_second_run_changes_nothing() -> None:
    keycloak = FgapKeycloak()
    await _run(keycloak)
    writes = len(keycloak.writes)
    assert await _run(keycloak) == Outcome.READY
    assert len(keycloak.writes) == writes


async def test_a_widened_permission_and_an_added_role_are_put_back() -> None:
    keycloak = FgapKeycloak()
    await _run(keycloak)
    permission = _permission(keycloak)
    permission["resources"] = ["console", "portal", "other"]
    permission["scopes"] = ["manage", "view", "map-roles"]
    account = keycloak.client(ADDRESSES_CLIENT_ID)
    keycloak.held_by[f"sa-{account['id']}"] = [{"id": "manage-users", "name": "manage-users"}]
    assert await _run(keycloak) == Outcome.UPDATED
    restored = _permission(keycloak)
    assert restored["resources"] == ["console", "portal"]
    assert restored["scopes"] == ["manage", "view"]
    assert keycloak.held_by[f"sa-{account['id']}"] == []


async def test_without_its_jwks_the_account_is_not_made() -> None:
    keycloak = FgapKeycloak()
    await _run(keycloak, jwks="")
    assert not [c for c in keycloak.clients if c["clientId"] == ADDRESSES_CLIENT_ID]
    assert keycloak.permissions == {}


async def test_a_private_key_in_the_jwks_is_refused() -> None:
    """The realm Job registers public keys only; a JWKS carrying `d` stops it."""
    private = {**public_jwk(KEY.public_key()), "d": "c2VjcmV0"}
    with pytest.raises(ValueError, match="public EC keys"):
        await _run(FgapKeycloak(), jwks=json.dumps({"keys": [private]}))


async def test_a_switch_back_to_a_secret_or_a_swapped_key_is_restored_as_drift(
    capsys: pytest.CaptureFixture[str],
) -> None:
    keycloak = FgapKeycloak()
    await _run(keycloak)
    account = keycloak.client(ADDRESSES_CLIENT_ID)
    account["clientAuthenticatorType"] = "client-secret"
    other = ec.generate_private_key(ec.SECP256R1())
    account["attributes"]["jwks.string"] = json.dumps({"keys": [public_jwk(other.public_key())]})
    assert await _run(keycloak) == Outcome.UPDATED
    restored = keycloak.client(ADDRESSES_CLIENT_ID)
    assert restored["clientAuthenticatorType"] == "client-jwt"
    assert json.loads(restored["attributes"]["jwks.string"]) == json.loads(JWKS)
    out = capsys.readouterr().out
    assert "drift on supportx-addresses" in out
    assert "clientAuthenticatorType" in out
    assert "attributes.jwks.string" in out


async def test_two_keys_during_a_rotation_are_both_registered() -> None:
    new = ec.generate_private_key(ec.SECP256R1())
    both = json.dumps({"keys": [public_jwk(KEY.public_key()), public_jwk(new.public_key())]})
    keycloak = FgapKeycloak()
    await _run(keycloak, jwks=both)
    registered = json.loads(keycloak.client(ADDRESSES_CLIENT_ID)["attributes"]["jwks.string"])
    assert len(registered["keys"]) == 2


async def test_the_sign_in_clients_get_their_shipped_settings_back(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Lane C: the baseline is what this Job ships and resets, by key name."""
    keycloak = FgapKeycloak()
    await _run(keycloak)
    console = keycloak.client("supportx-console")
    assert console["standardFlowEnabled"] is True
    console["publicClient"] = True
    console["attributes"]["pkce.code.challenge.method"] = ""
    assert await _run(keycloak) == Outcome.UPDATED
    console = keycloak.client("supportx-console")
    assert console["publicClient"] is False
    assert console["attributes"]["pkce.code.challenge.method"] == "S256"
    assert "drift on supportx-console: attributes.pkce.code.challenge.method, publicClient" in (
        capsys.readouterr().out
    )
