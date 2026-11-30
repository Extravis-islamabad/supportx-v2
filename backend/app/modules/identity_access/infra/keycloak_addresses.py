"""The sign-in address job's Keycloak client: two clients' representations, nothing else (D-190).

`supportx-addresses` holds one fine-grained (FGAP v2) permission: view and manage on the
`supportx-console` and `supportx-portal` clients. Its secret reaches only the registration job's
pod, as a read-only file (lane C's #579 Q3): read once here, kept in memory, never logged.

- TLS is verified with the system bundle (and the installation's CA through the usual
  `SSL_CERT_FILE`); redirects are never followed, so the secret can't be sent to another host.
- The job, not this client, decides what changes: it hands back a representation whose only
  differences are the two address lists (`domain.client_addresses.other_keys_changed`).
"""

from pathlib import Path
from typing import Any

import httpx

from app.core.config import Settings
from app.modules.identity_access.infra.keycloak_admin import admin_base

ADDRESSES_CLIENT_ID = "supportx-addresses"
_TIMEOUT_SECONDS = 10.0


class AddressAdminUnavailable(Exception):
    """Keycloak couldn't be reached or refused the account (a code only, never a body)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def read_secret_file(path: str | None) -> str | None:
    """The client secret from its mounted file; None when no file is configured or it's empty."""
    if not path:
        return None
    try:
        value = Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return value or None


class KeycloakClientRepresentations:
    """Reads and replaces one OIDC client's representation, as `supportx-addresses`."""

    def __init__(
        self,
        base_url: str,
        realm: str,
        *,
        secret: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.realm = realm
        self._secret = secret
        self._http = httpx.AsyncClient(
            base_url=base_url,
            timeout=_TIMEOUT_SECONDS,
            follow_redirects=False,  # lane C: the secret never goes to a redirected host
            verify=True,
            transport=transport,
        )
        self._token: str | None = None

    @classmethod
    def from_settings(
        cls, settings: Settings, secret_file: str | None
    ) -> "KeycloakClientRepresentations | None":
        """The client for this installation, or None without a realm URL or a secret file."""
        found = admin_base(settings)
        secret = read_secret_file(secret_file)
        if found is None or secret is None:
            return None
        base, realm = found
        return cls(base, realm, secret=secret)

    async def close(self) -> None:
        """Close the connection pool."""
        await self._http.aclose()

    async def _bearer(self) -> str:
        if self._token is not None:  # one run, one short-lived token (about 60 s, the bootstrap)
            return self._token
        try:
            response = await self._http.post(
                f"/realms/{self.realm}/protocol/openid-connect/token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": ADDRESSES_CLIENT_ID,
                    "client_secret": self._secret,
                },
            )
        except httpx.TransportError as exc:
            raise AddressAdminUnavailable("keycloak_unreachable") from exc  # noqa: EM101 - a code, not a message
        if response.status_code != httpx.codes.OK:
            raise AddressAdminUnavailable("keycloak_refused_sign_in")  # noqa: EM101 - a code, not a message
        self._token = str(response.json()["access_token"])
        return self._token

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:  # noqa: ANN401 - httpx's keyword arguments
        headers = {"Authorization": f"Bearer {await self._bearer()}"}
        try:
            response = await self._http.request(
                method, f"/admin/realms/{self.realm}{path}", headers=headers, **kwargs
            )
        except httpx.TransportError as exc:
            raise AddressAdminUnavailable("keycloak_unreachable") from exc  # noqa: EM101 - a code, not a message
        if response.is_redirect or response.status_code >= httpx.codes.BAD_REQUEST:
            raise AddressAdminUnavailable(f"keycloak_status_{response.status_code}")  # noqa: EM102 - a code, not a message
        return response

    async def read(self, client_id: str) -> dict[str, Any]:  # Any: Keycloak's JSON
        """The full representation of the client with this `clientId`."""
        found = (await self._request("GET", "/clients", params={"clientId": client_id})).json()
        if not isinstance(found, list) or len(found) != 1 or not isinstance(found[0], dict):
            raise AddressAdminUnavailable("keycloak_client_missing")  # noqa: EM101 - a code, not a message
        return dict(found[0])

    async def write(self, representation: dict[str, Any]) -> None:  # Any: Keycloak's JSON
        """Replace the client (PUT the full representation, as Keycloak requires)."""
        await self._request("PUT", f"/clients/{representation['id']}", json=representation)


__all__ = [
    "ADDRESSES_CLIENT_ID",
    "AddressAdminUnavailable",
    "KeycloakClientRepresentations",
    "read_secret_file",
]
