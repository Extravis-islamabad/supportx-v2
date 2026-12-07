"""D-209 pieces with no database: Keycloak's offline sessions and the sign-in refusal."""

from datetime import UTC, datetime

import httpx
import pytest

from app.core.errors import PermissionDenied
from app.modules.identity_access.infra.keycloak_admin import KeycloakAdmin
from app.modules.identity_access.infra.models import User
from app.modules.identity_access.service.users import _refuse_sign_in

BASE = "http://keycloak.test"
REALM = "/admin/realms/supportx"


class FakeKeycloak:
    """The admin API's consents of one user: two clients hold an offline token."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.consents = ["supportx-mobile", "supportx console"]

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append(f"{request.method} {path}")
        if path.endswith("/protocol/openid-connect/token"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 300})
        if path == f"{REALM}/users/kc-1/consents" and request.method == "GET":
            return httpx.Response(200, json=[{"clientId": c} for c in self.consents])
        if path.startswith(f"{REALM}/users/kc-1/consents/") and request.method == "DELETE":
            self.consents.remove(httpx.URL(request.url).path.rsplit("/", 1)[-1].replace("%20", " "))
            return httpx.Response(204)
        return httpx.Response(404)


async def test_offline_sessions_are_revoked_client_by_client() -> None:
    keycloak = FakeKeycloak()
    admin = KeycloakAdmin(
        BASE,
        "supportx",
        client_id="supportx-identity",
        client_secret="s",
        transport=httpx.MockTransport(keycloak.handler),
    )
    try:
        assert await admin.revoke_offline_sessions("kc-1") == 2
    finally:
        await admin.close()
    assert keycloak.consents == []  # every client's consent, and its offline tokens, gone
    # A user Keycloak no longer has: nothing to revoke, no error.
    other = KeycloakAdmin(
        BASE,
        "supportx",
        client_id="supportx-identity",
        client_secret="s",
        transport=httpx.MockTransport(keycloak.handler),
    )
    try:
        assert await other.revoke_offline_sessions("gone") == 0
    finally:
        await other.close()


def test_a_blocked_person_is_refused_at_sign_in_whatever_else_holds() -> None:
    person = User(status="active", can_sign_in=True, sign_in_blocked_at=None)
    _refuse_sign_in(person)  # signs in
    person.sign_in_blocked_at = datetime.now(UTC)
    with pytest.raises(PermissionDenied) as refused:
        _refuse_sign_in(person)
    assert refused.value.instance_code == "sign_in_blocked"
