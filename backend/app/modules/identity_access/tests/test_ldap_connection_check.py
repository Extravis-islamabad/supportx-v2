"""VMQA-70 (BID-061): Keycloak's own LDAP test before a directory sync, against a fake admin API.

Keycloak's sync answers 200 with nobody imported when it can't reach the directory (an untrusted
certificate shows only in its log). So the test runs first: a failure stops the sync, and the
caller gets one of our codes (certificate untrusted, cannot connect, bind refused), never
Keycloak's text. A sync whose own counts report failures and no change is not a success either.
"""

import json
import secrets
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.modules.identity_access.infra.keycloak_admin import KeycloakAdmin
from app.modules.identity_access.service import federation
from app.modules.identity_access.service.federation import (
    BIND_REFUSED,
    CERTIFICATE_UNTRUSTED,
    CONNECTION_FAILED,
    SYNC_FAILED,
    FederationFailed,
    check_ldap_federation,
    connection_failure,
    sync_ldap_federation,
    sync_result,
)
from app.modules.identity_access.tests.test_keycloak_federation import BASE, FakeRealm

BIND_PASSWORD = secrets.token_urlsafe(18)  # made at run time: never a literal secret


class LdapTestRealm(FakeRealm):
    """The fake realm, with Keycloak's `testLDAPConnection`: 204, or 400 with its error code."""

    def __init__(self, refusal: str | None = None, sync: dict[str, Any] | None = None) -> None:
        super().__init__()
        self.refusal = refusal  # Keycloak's code (`SSLHandshakeFailed`, ...), None for a pass
        self.sync = sync  # Any: Keycloak's sync result; None keeps the fake's default counts
        self.tests: list[dict[str, Any]] = []  # Any: the bodies sent to the test endpoint

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/auth")
        if path == "/admin/realms/supportx/testLDAPConnection" and request.method == "POST":
            self.calls.append(f"POST {path}")
            self.tests.append(json.loads(request.content))
            if self.refusal is None:
                return httpx.Response(204)
            return httpx.Response(400, json={"errorMessage": self.refusal})
        if self.sync is not None and path.endswith("/sync"):
            self.calls.append(f"POST {path}")
            self.synced.append(request.url.params["action"])
            return httpx.Response(200, json=self.sync)
        return super().handler(request)


def _admin(realm: FakeRealm) -> KeycloakAdmin:
    return KeycloakAdmin(
        BASE,
        "supportx",
        client_id="supportx-x",
        client_secret="s",
        transport=httpx.MockTransport(realm.handler),
    )


def _settings() -> Settings:
    return Settings.load(
        env_file=None, profile="test", oidc_issuer="http://kc.test/auth/realms/supportx"
    ).model_copy(
        update={
            "keycloak_federation_client_secret": SecretStr("s" * 24),
            "keycloak_identity_client_secret": SecretStr("i" * 24),
            "multi_tenant": False,
        }
    )


async def _component(realm: FakeRealm) -> str:
    setup = _admin(realm)
    try:
        return await setup.put_federation_component(
            {
                "name": "supportx-dir",
                "providerId": "ldap",
                "providerType": "org.keycloak.storage.UserStorageProvider",
                "parentId": "realm-1",
                "config": {
                    "connectionUrl": ["ldaps://dc1.corp.example:636"],
                    "bindDn": ["CN=svc,DC=corp,DC=example"],
                    "bindCredential": [BIND_PASSWORD],
                    "authType": ["simple"],
                    "useTruststoreSpi": ["always"],
                    "connectionTimeout": ["10000"],
                    "startTls": ["false"],
                },
            }
        )
    finally:
        await setup.close()


@pytest.fixture
def realm_in_use(monkeypatch: pytest.MonkeyPatch) -> list[LdapTestRealm]:
    """Both of the service's Keycloak accounts talk to the realm the test puts here."""
    holder: list[LdapTestRealm] = []
    monkeypatch.setattr(federation, "_admin", lambda _settings: _admin(holder[0]))
    monkeypatch.setattr(federation, "_identity", lambda _settings: _admin(holder[0]))
    return holder


@pytest.mark.parametrize(
    ("keycloak_code", "code"),
    [
        ("SSLHandshakeFailed", CERTIFICATE_UNTRUSTED),  # a PKIX path failure (untrusted CA)
        ("ConnectionFailed", CONNECTION_FAILED),
        ("UnknownHost", CONNECTION_FAILED),
        ("NoRouteToHost", CONNECTION_FAILED),
        ("SocketReset", CONNECTION_FAILED),
        ("CommunicationError", CONNECTION_FAILED),
        ("ServiceUnavailable", CONNECTION_FAILED),
        ("UnknownError", CONNECTION_FAILED),
        ("AuthenticationFailure", BIND_REFUSED),
        ("InvalidBindDN", BIND_REFUSED),
        ("CredentialReentryRequired", BIND_REFUSED),
    ],
)
def test_keycloaks_test_codes_map_to_the_screens_codes(keycloak_code: str, code: str) -> None:
    assert connection_failure(keycloak_code) == code


async def test_the_test_asks_keycloak_to_bind_with_its_stored_password() -> None:
    """The body names the component and sends the mask Keycloak read back, never the password."""
    realm = LdapTestRealm()
    component_id = await _component(realm)
    admin = _admin(realm)
    try:
        await admin.check_ldap_connection(component_id)
    finally:
        await admin.close()
    assert realm.tests == [
        {
            "action": "testAuthentication",
            "componentId": component_id,
            "connectionUrl": "ldaps://dc1.corp.example:636",
            "authType": "simple",
            "bindDn": "CN=svc,DC=corp,DC=example",
            "bindCredential": "**********",
            "useTruststoreSpi": "always",
            "connectionTimeout": "10000",
            "startTls": "false",
        }
    ]
    assert BIND_PASSWORD not in json.dumps(realm.tests)


@pytest.mark.parametrize(
    ("keycloak_code", "code"),
    [
        ("SSLHandshakeFailed", CERTIFICATE_UNTRUSTED),
        ("ConnectionFailed", CONNECTION_FAILED),
        ("AuthenticationFailure", BIND_REFUSED),
    ],
)
async def test_a_failed_test_stops_the_sync_with_our_code(
    realm_in_use: list[LdapTestRealm], keycloak_code: str, code: str
) -> None:
    realm = LdapTestRealm(refusal=keycloak_code)
    realm_in_use.append(realm)
    component_id = await _component(realm)
    with pytest.raises(FederationFailed) as caught:
        await sync_ldap_federation(_settings(), component_id, full=True)
    assert caught.value.code == code
    assert realm.synced == []  # no sync was asked for
    assert not any(call.endswith("/sync") for call in realm.calls)
    assert keycloak_code not in str(caught.value)  # Keycloak's code stays in the log


async def test_check_alone_raises_the_code_and_passes_quietly(
    realm_in_use: list[LdapTestRealm],
) -> None:
    realm = LdapTestRealm(refusal="SSLHandshakeFailed")
    realm_in_use.append(realm)
    component_id = await _component(realm)
    with pytest.raises(FederationFailed) as caught:
        await check_ldap_federation(_settings(), component_id)
    assert caught.value.code == CERTIFICATE_UNTRUSTED
    realm.refusal = None
    await check_ldap_federation(_settings(), component_id)  # a pass raises nothing


async def test_a_missing_component_is_a_federation_refusal_not_a_connection_code(
    realm_in_use: list[LdapTestRealm],
) -> None:
    realm_in_use.append(LdapTestRealm())
    with pytest.raises(FederationFailed) as caught:
        await check_ldap_federation(_settings(), "cmp-gone")
    assert caught.value.code == "ldap_federation_refused"


async def test_a_passing_test_then_syncs(realm_in_use: list[LdapTestRealm]) -> None:
    realm = LdapTestRealm()
    realm_in_use.append(realm)
    component_id = await _component(realm)
    counts = await sync_ldap_federation(_settings(), component_id, full=False)
    assert counts["added"] == 3
    assert realm.synced == ["triggerChangedUsersSync"]
    test_at = realm.calls.index("POST /admin/realms/supportx/testLDAPConnection")
    sync_at = next(i for i, call in enumerate(realm.calls) if call.endswith("/sync"))
    assert test_at < sync_at  # the test first


async def test_a_sync_that_failed_everyone_and_changed_nobody_is_not_a_success(
    realm_in_use: list[LdapTestRealm],
) -> None:
    realm = LdapTestRealm(
        sync={
            "ignored": False,
            "added": 0,
            "updated": 0,
            "removed": 0,
            "failed": 4,
            "status": "0 imported users, 0 updated users, 4 users failed sync!",
        }
    )
    realm_in_use.append(realm)
    component_id = await _component(realm)
    with pytest.raises(FederationFailed) as caught:
        await sync_ldap_federation(_settings(), component_id, full=True)
    assert caught.value.code == SYNC_FAILED


def test_sync_counts_drop_keycloaks_status_text_and_keep_a_partial_run() -> None:
    partial = sync_result(
        {"added": 2, "updated": 0, "removed": 0, "failed": 1, "status": "2 imported users"}
    )
    assert partial == {"added": 2, "updated": 0, "removed": 0, "failed": 1}
    assert sync_result({"added": 0, "failed": 0, "status": "0 imported users"}) == {
        "added": 0,
        "failed": 0,
    }
    with pytest.raises(FederationFailed):
        sync_result({"added": 0, "updated": 0, "removed": 0, "failed": 1})
