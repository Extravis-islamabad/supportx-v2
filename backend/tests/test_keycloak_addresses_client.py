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

from app.modules.identity_access.domain.client_addresses import (
    SHIPPED_CLIENT_ATTRIBUTES,
    shipped_client_keys,
)
from app.modules.identity_access.infra.keycloak_addresses import public_jwk
from tests.test_keycloak_identity import BASE, SECRET, FakeKeycloak
from tooling.keycloak_identity import (
    ADDRESSES_CLIENT_ID,
    ADDRESSES_PERMISSION,
    ADDRESSES_POLICY,
    ClientIdMismatchError,
    Outcome,
    ResetNotTakenError,
    Target,
    _addresses_body,
    _explicit,
    mismatch_message,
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

    def handler(self, request: httpx.Request) -> httpx.Response:  # noqa: C901, PLR0911, PLR0912, PLR0915 - the authz part of the fake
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
            # As Keycloak: a permission's resources, scopes and policies are their own endpoints
            # (resource names are the clients' internal IDs), never in its representation.
            parts = rest.strip("/").split("/")
            if request.method == "GET" and len(parts) == 3:
                kind, key, listing = parts
                if kind == "permission" and listing == "resources":
                    held = self.permissions[key]["resources"]
                    return httpx.Response(200, json=[{"_id": f"r-{n}", "name": n} for n in held])
                if kind == "permission" and listing == "scopes":
                    held = self.permissions[key]["scopes"]
                    return httpx.Response(200, json=[{"id": f"s-{n}", "name": n} for n in held])
                if kind == "policy" and listing == "associatedPolicies":
                    held = self.permissions[key]["policies"]
                    return httpx.Response(200, json=[{"id": p, "type": "user"} for p in held])
            if request.method == "GET" and rest.startswith("/permission/scope/"):
                held = self.permissions[rest.removeprefix("/permission/scope/")]
                hidden = ("resources", "scopes", "policies")
                return httpx.Response(200, json={k: v for k, v in held.items() if k not in hidden})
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
            # As Keycloak 26.8.1 (#655 run 4): a null in a client PUT keeps the old value.
            kept = {k: v for k, v in body.items() if v is not None and k not in self.ignored}
            self.clients[index] = {**self.clients[index], **kept}
            self.secrets[parts[1]] = body.get("secret", self.secrets.get(parts[1], ""))
            self.writes.append(f"PUT {path}")
            return httpx.Response(204)
        return super().handler(request)


async def _run(
    keycloak: FgapKeycloak, jwks: str = JWKS, client_ids: dict[str, str] | None = None
) -> Outcome:
    result = await run(
        Target(
            BASE,
            user="admin",
            password="right",
            secret=SECRET,
            addresses_jwks=jwks,
            client_ids=client_ids or {},
        ),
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


# --- the sign-in clients' fixed internal IDs (#655) ----------------------------------------------


async def test_matching_client_ids_pass_and_a_second_run_writes_nothing() -> None:
    """The permission is compared through its own endpoints, so a second run changes nothing."""
    keycloak = FgapKeycloak()
    ids = {"supportx-console": "console", "supportx-portal": "portal"}
    assert await _run(keycloak, client_ids=ids) == Outcome.UPDATED
    writes = list(keycloak.writes)
    assert await _run(keycloak, client_ids=ids) == Outcome.READY
    assert keycloak.writes == writes


async def test_other_client_ids_are_refused_before_any_change() -> None:
    keycloak = FgapKeycloak()
    wanted = {
        "supportx-console": "8de88900-7d39-4e6b-98e0-afcb031951dc",
        "supportx-portal": "portal",
    }
    with pytest.raises(ClientIdMismatchError) as refused:
        await _run(keycloak, client_ids=wanted)
    assert keycloak.writes == []  # nothing made, nothing recreated
    assert [c["id"] for c in keycloak.clients if c["clientId"] == "supportx-console"] == ["console"]
    message = str(refused.value)
    assert 'keycloak.clientIds.console: "console"' in message  # the value to set, in one step
    assert "8de88900-7d39-4e6b-98e0-afcb031951dc" in message  # what was configured
    assert "keycloak.clientIds.portal" not in message  # the portal matched


def test_the_mismatch_message_names_both_ids_and_the_key_paths_and_no_secret() -> None:
    message = mismatch_message(
        {"supportx-console": "c-now", "supportx-portal": "p-now"},
        {"supportx-console": "c-want", "supportx-portal": "p-want"},
    )
    for part in (
        'keycloak.clientIds.console: "c-now"',
        'keycloak.clientIds.portal: "p-now"',
        "c-want",
        "p-want",
        "SUPPORTX_OIDC_CONSOLE_CLIENT_UUID",
        "SUPPORTX_OIDC_PORTAL_CLIENT_UUID",
        "never recreate",
    ):
        assert part in message
    assert SECRET not in message
    assert "right" not in message  # the admin password in these tests


# --- resets must take (#655 run 4: Keycloak 26.8.1 ignores a null in a client PUT) --------------


def test_every_shipped_reset_value_is_explicit_never_null() -> None:
    """A null would be ignored by Keycloak and the reset reported as done: none is shipped."""
    for password_grant in (False, True):
        assert None not in shipped_client_keys(password_grant=password_grant).values()
    assert None not in SHIPPED_CLIENT_ATTRIBUTES.values()
    body = _addresses_body(JWKS)
    assert None not in body.values()
    assert None not in body["attributes"].values()
    with pytest.raises(ValueError, match=r"nulls \(attributes.x, rootUrl\)"):
        _explicit({"rootUrl": None, "attributes": {"x": None}})


async def test_a_reset_is_read_back_and_one_that_did_not_take_fails_loudly(
    capsys: pytest.CaptureFixture[str],
) -> None:
    keycloak = FgapKeycloak()
    await _run(keycloak)
    console = keycloak.client("supportx-console")
    console["publicClient"] = True
    console["standardFlowEnabled"] = False
    # Keycloak answers the PUT but keeps publicClient: the old code reported it "restored".
    keycloak.ignored = {"publicClient"}
    with pytest.raises(ResetNotTakenError) as refused:
        await _run(keycloak)
    message = str(refused.value)
    assert "supportx-console" in message
    assert "publicClient" in message
    assert "standardFlowEnabled" not in message  # that one took
    assert "True" not in message  # key names only, never a value
    assert "restored" not in capsys.readouterr().out
    keycloak.ignored = set()  # a Keycloak that takes the write: restored, then read back clean
    assert await _run(keycloak) == Outcome.UPDATED
    assert keycloak.client("supportx-console")["publicClient"] is False
