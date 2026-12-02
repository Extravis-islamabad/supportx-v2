"""`make keycloak-dev-sync` (D-151, D-200): only the local dev realm, only the quick sign-in's."""

import asyncio
import json
from typing import Any

import httpx
import pytest

from app.core.config import DEV_QUICK_SIGN_IN_CLIENT_ID as QUICK
from app.core.config import DEV_QUICK_SIGN_IN_CLIENT_UUID
from tooling import keycloak_dev_sync as sync

LOCAL = "http://localhost:28080"


def _client(
    client_id: str, uri: str = "http://localhost:5173/api/v1/auth/callback"
) -> dict[str, Any]:
    return {"id": f"id-{client_id}", "clientId": client_id, "redirectUris": [uri]}


def test_only_this_machine_with_the_quick_sign_in_on() -> None:
    sync.check_local(LOCAL, "true")
    sync.check_local("http://127.0.0.1:28080", "TRUE")
    for url, flag in (
        ("https://id.customer.example", "true"),
        ("http://10.0.0.5:8080", "true"),
        (LOCAL, None),
        (LOCAL, "false"),
    ):
        with pytest.raises(sync.RefusedError):
            sync.check_local(url, flag)


def test_a_realm_whose_clients_leave_localhost_is_not_the_dev_realm() -> None:
    sync.check_clients({c: _client(c) for c in sync.CLIENTS})
    with pytest.raises(sync.RefusedError, match="outside localhost"):
        sync.check_clients(
            {
                "supportx-console": _client("supportx-console"),
                "supportx-portal": _client("supportx-portal", "https://portal.bank.example/cb"),
            }
        )
    with pytest.raises(sync.RefusedError, match="no supportx-portal"):
        sync.check_clients({"supportx-console": _client("supportx-console")})


def test_session_values_are_raised_never_lowered() -> None:
    assert sync.realm_changes({"rememberMe": False, "ssoSessionIdleTimeout": 1800}) == {
        "rememberMe": True,
        **dict.fromkeys(sync.SESSION_VALUES, sync.WEEK),
    }
    longer = {"rememberMe": True, **dict.fromkeys(sync.SESSION_VALUES, sync.WEEK * 2)}
    assert sync.realm_changes(longer) == {}


SECRET = "quick-secret-" + "s" * 20


def test_its_client_secret_comes_from_the_dev_env() -> None:
    assert sync.check_secret(SECRET) == SECRET
    for missing in (None, "", "short"):
        with pytest.raises(sync.RefusedError, match="KEYCLOAK_QUICK_SIGN_IN_CLIENT_SECRET"):
            sync.check_secret(missing)


class FakeKeycloak:
    """The admin API calls the step makes, recorded; users are never asked for.

    Like Keycloak, a client PUT carrying a null is answered 204 and ignored (memory: silent
    no-op writes), so the step must send whole representations.
    """

    def __init__(self, uri: str = "http://localhost:5173/api/v1/auth/callback") -> None:
        self.clients: dict[str, dict[str, Any]] = {
            c: {**_client(c, uri), "directAccessGrantsEnabled": True} for c in sync.CLIENTS
        }
        self.secrets: dict[str, str] = {}
        self.mappers: dict[str, list[dict[str, Any]]] = {}
        self.realm: dict[str, Any] = {"realm": "supportx", "rememberMe": False}
        self.calls: list[tuple[str, str]] = []
        self.ignore_partial_realm = True

    def _by_id(self, internal: str) -> dict[str, Any]:
        return next(c for c in self.clients.values() if c["id"] == internal)

    def handle(self, request: httpx.Request) -> httpx.Response:  # noqa: C901, PLR0911, PLR0912 - one branch per endpoint
        path = request.url.path
        self.calls.append((request.method, path))
        assert "/users" not in path  # never users or credentials
        base = "/admin/realms/supportx"
        if path.endswith("/openid-connect/token"):
            return httpx.Response(200, json={"access_token": "t"})
        if path == base:
            if request.method == "GET":
                return httpx.Response(200, json=self.realm)
            body = json.loads(request.content)
            if self.ignore_partial_realm and "realm" not in body:
                return httpx.Response(204)  # Keycloak 26.8.1: 204, old values kept
            self.realm.update(body)
            return httpx.Response(204)
        if path == f"{base}/clients":
            if request.method == "GET":
                wanted = request.url.params["clientId"]
                found = self.clients.get(wanted)
                return httpx.Response(200, json=[] if found is None else [found])
            body = json.loads(request.content)
            mappers = body.pop("protocolMappers", [])
            self.secrets[body["id"]] = body.pop("secret")
            self.clients[body["clientId"]] = body
            self.mappers[body["id"]] = [{**m, "id": f"m-{i}"} for i, m in enumerate(mappers)]
            return httpx.Response(201)
        parts = path.removeprefix(f"{base}/clients/").split("/")
        internal = parts[0]
        if len(parts) == 1:
            if request.method == "GET":
                return httpx.Response(200, json=self._by_id(internal))
            body = json.loads(request.content)
            if any(v is None for v in body.values()):
                return httpx.Response(204)  # ignored
            if "secret" in body:
                self.secrets[internal] = body.pop("secret")
            self.clients[body["clientId"]] = body
            return httpx.Response(204)
        if parts[1] == "client-secret":
            return httpx.Response(200, json={"type": "secret", "value": self.secrets.get(internal)})
        if parts[1] == "protocol-mappers":
            held = self.mappers.setdefault(internal, [])
            if request.method == "GET":
                return httpx.Response(200, json=held)
            body = json.loads(request.content)
            if request.method == "POST":
                held.append({**body, "id": f"m-{len(held)}"})
                return httpx.Response(201)
            held[:] = [body if m["id"] == parts[-1] else m for m in held]
            return httpx.Response(204)
        return httpx.Response(404)


def _run(fake: FakeKeycloak, secret: str = SECRET, url: str = LOCAL) -> list[str]:
    transport = httpx.MockTransport(fake.handle)
    original = httpx.AsyncClient.__init__

    def patched(self: httpx.AsyncClient, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401 - httpx options
        kwargs["transport"] = transport
        original(self, *args, **kwargs)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(httpx.AsyncClient, "__init__", patched)
        return asyncio.run(
            sync.run(
                url,
                user="admin",
                password="x",
                realm="supportx",
                quick_sign_in="true",
                client_secret=secret,
                wait_seconds=0,
            )
        )


def test_an_old_dev_realm_gets_the_quick_client_and_loses_the_console_grant() -> None:
    """D-200 on a realm made before it: console grant on, no quick-sign-in client."""
    fake = FakeKeycloak()
    first = _run(fake)
    assert f"{QUICK}: added" in first
    assert "supportx-console: password grant off" in first
    assert "supportx-portal: password grant off" in first
    assert not any(fake.clients[c]["directAccessGrantsEnabled"] for c in sync.CLIENTS)
    quick = fake.clients[QUICK]
    assert quick["id"] == str(DEV_QUICK_SIGN_IN_CLIENT_UUID)  # the realm file's fixed ID
    assert (quick["directAccessGrantsEnabled"], quick["standardFlowEnabled"]) == (True, False)
    assert quick["redirectUris"] == []
    assert fake.secrets[quick["id"]] == SECRET
    assert [m["name"] for m in fake.mappers[quick["id"]]] == [
        m["name"] for m in sync.QUICK_SIGN_IN_MAPPERS
    ]
    assert fake.realm["rememberMe"] is True  # a whole-realm PUT, never the ignored partial one
    assert fake.realm["ssoSessionMaxLifespan"] == sync.WEEK
    before = len(fake.calls)
    assert _run(fake) == []  # the second run changes nothing, and writes nothing
    assert not [c for c in fake.calls[before:] if c[0] in {"PUT", "POST"} and "token" not in c[1]]


def test_a_changed_quick_client_and_secret_are_put_back() -> None:
    fake = FakeKeycloak()
    _run(fake)
    quick = fake.clients[QUICK]
    quick["standardFlowEnabled"] = True
    quick["redirectUris"] = ["http://localhost:9999/*"]
    fake.mappers[quick["id"]].pop()  # the amr mapper gone
    again = _run(fake, secret=SECRET + "-new")
    assert f"{QUICK}: set back (redirectUris, standardFlowEnabled)" in again
    assert f"{QUICK}: mapper authentication-methods" in again
    assert f"{QUICK}: secret set from the dev .env" in again
    assert fake.clients[QUICK]["standardFlowEnabled"] is False
    assert fake.secrets[quick["id"]] == SECRET + "-new"
    assert _run(fake, secret=SECRET + "-new") == []


def test_a_non_local_realm_is_refused_before_any_change() -> None:
    fake = FakeKeycloak(uri="https://console.customer.example/api/v1/auth/callback")
    with pytest.raises(sync.RefusedError):
        _run(fake)
    assert not [c for c in fake.calls if c[0] in {"PUT", "POST"} and "token" not in c[1]]
    assert QUICK not in fake.clients  # never created on a real installation's realm


def test_a_keycloak_not_on_loopback_is_refused_before_any_call() -> None:
    fake = FakeKeycloak()
    with pytest.raises(sync.RefusedError, match="loopback"):
        _run(fake, url="https://id.bank.example")
    assert fake.calls == []


def test_without_the_secret_nothing_is_called() -> None:
    fake = FakeKeycloak()
    with pytest.raises(sync.RefusedError):
        _run(fake, secret="")
    assert fake.calls == []
