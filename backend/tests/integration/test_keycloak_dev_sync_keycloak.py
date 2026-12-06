"""`make keycloak-dev-sync` against a real Keycloak (D-151), in a private container.

The realm is made to look like one imported before D-200 (the console's password grant on, no
quick-sign-in client, short sessions); the step adds the client, turns the console's grant off,
and touches nothing else.
"""

import asyncio
from typing import Any

import httpx
import pytest

from tests.integration.keycloak_container import PrivateKeycloak
from tooling import keycloak_dev_sync as sync

pytestmark = pytest.mark.integration


def _admin(keycloak: PrivateKeycloak) -> httpx.Client:
    token = httpx.post(
        f"{keycloak.base_url}/realms/master/protocol/openid-connect/token",
        data={
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": keycloak.admin_user,
            "password": keycloak.admin_password,
        },
        timeout=30,
    ).json()["access_token"]
    return httpx.Client(
        base_url=f"{keycloak.base_url}/admin/realms/supportx",
        headers={"Authorization": f"Bearer {token}"},
        timeout=30,
    )


def _client(admin: httpx.Client, client_id: str) -> dict[str, Any]:
    (found,) = admin.get("/clients", params={"clientId": client_id}).json()
    return dict(found)


def _sync(keycloak: PrivateKeycloak) -> list[str]:
    return asyncio.run(
        sync.run(
            keycloak.base_url,
            user=keycloak.admin_user,
            password=keycloak.admin_password,
            realm="supportx",
            quick_sign_in="true",
            client_secret=keycloak.quick_sign_in_secret,
            wait_seconds=30,
        )
    )


def _grant(keycloak: PrivateKeycloak, client_id: str, secret: str) -> httpx.Response:
    return httpx.post(
        f"{keycloak.issuer}/protocol/openid-connect/token",
        data={
            "grant_type": "password",
            "client_id": client_id,
            "client_secret": secret,
            "username": "tech@demo.test",
            "password": "Tech-Demo-2026!",
            "scope": "openid",
        },
        timeout=30,
    )


def test_an_old_dev_realm_gets_the_quick_sign_in_client_and_keeps_its_users(
    private_keycloak: PrivateKeycloak,
) -> None:
    """D-200 on a realm made before it: console grant on, no quick-sign-in client."""
    with _admin(private_keycloak) as admin:
        for client_id in sync.CLIENTS:  # as D-151 left them
            client = _client(admin, client_id)
            admin.put(
                f"/clients/{client['id']}", json={**client, "directAccessGrantsEnabled": True}
            ).raise_for_status()
        quick = _client(admin, sync.QUICK_SIGN_IN_CLIENT["clientId"])
        admin.delete(f"/clients/{quick['id']}").raise_for_status()
        realm = admin.get("").json()
        admin.put("", json={**realm, "rememberMe": False, "ssoSessionIdleTimeout": 1800})
        users_before = admin.get("/users/count").json()

        changed = _sync(private_keycloak)
        assert "supportx-quick-sign-in: added" in changed
        assert "supportx-console: password grant off" in changed
        assert not any(_client(admin, c)["directAccessGrantsEnabled"] for c in sync.CLIENTS)
        made = _client(admin, "supportx-quick-sign-in")
        assert made["id"] == sync.QUICK_SIGN_IN_CLIENT["id"]
        realm = admin.get("").json()
        assert realm["rememberMe"] is True
        assert realm["ssoSessionIdleTimeout"] >= sync.WEEK
        assert admin.get("/users/count").json() == users_before  # no user touched
    # The password grant: the new client's works, the console's is refused.
    quick_grant = _grant(
        private_keycloak, "supportx-quick-sign-in", private_keycloak.quick_sign_in_secret
    )
    assert quick_grant.status_code == 200, quick_grant.text
    console = _grant(private_keycloak, "supportx-console", private_keycloak.console_secret)
    assert console.status_code in {400, 401}, console.text
    assert _sync(private_keycloak) == []
