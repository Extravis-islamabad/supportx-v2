"""The sign-in address job's Keycloak client: two clients' representations, nothing else (D-190).

`supportx-addresses` holds one fine-grained (FGAP v2) permission: view and manage on the
`supportx-console` and `supportx-portal` clients. It authenticates with a **signed JWT**
(`client-jwt`, RFC 7523): no shared secret exists anywhere. The job holds the **private key**, an
EC P-256 key mounted only into its own pods as a read-only file (lane C, #655); Keycloak holds
only the public JWKS (the realm Job registers it). The assertion:
- ES256, `kid` = the key's RFC 7638 thumbprint (two keys may be registered during a rotation);
- `iss` and `sub` = the client ID, `aud` = the realm issuer URL, a unique `jti`, `exp` 60 s ahead.
TLS is verified and redirects are never followed, so the assertion can't go to another host. The
key is read once, kept in memory, never logged.
"""

import base64
import hashlib
import json
import time
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from app.core.config import Settings
from app.modules.identity_access.infra.keycloak_admin import admin_base

ADDRESSES_CLIENT_ID = "supportx-addresses"
ASSERTION_TYPE = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
ASSERTION_SECONDS = 60
_TIMEOUT_SECONDS = 10.0
_P256_BYTES = 32


class AddressAdminUnavailable(Exception):
    """Keycloak couldn't be reached or refused the account (a code only, never a body)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def public_jwk(key: ec.EllipticCurvePublicKey) -> dict[str, str]:
    """The public key as a JWK (EC P-256), with its RFC 7638 thumbprint as `kid`."""
    numbers = key.public_numbers()
    core = {
        "crv": "P-256",
        "kty": "EC",
        "x": _b64(numbers.x.to_bytes(_P256_BYTES, "big")),
        "y": _b64(numbers.y.to_bytes(_P256_BYTES, "big")),
    }
    thumbprint = hashlib.sha256(
        json.dumps(core, sort_keys=True, separators=(",", ":")).encode()
    ).digest()
    return {**core, "kid": _b64(thumbprint), "alg": "ES256", "use": "sig"}


def read_private_key(path: str | None) -> ec.EllipticCurvePrivateKey | None:
    """The job's private key from its mounted file; None when absent, unreadable or not P-256."""
    if not path:
        return None
    try:
        key = serialization.load_pem_private_key(Path(path).read_bytes(), password=None)
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(key, ec.EllipticCurvePrivateKey) or key.curve.name != "secp256r1":
        return None
    return key


def client_assertion(
    key: ec.EllipticCurvePrivateKey, *, audience: str, now: float | None = None
) -> str:
    """A signed client assertion (RFC 7523): ES256, unique `jti`, 60 s lifetime."""
    issued = int(now if now is not None else time.time())
    header = {"alg": "ES256", "typ": "JWT", "kid": public_jwk(key.public_key())["kid"]}
    claims = {
        "iss": ADDRESSES_CLIENT_ID,
        "sub": ADDRESSES_CLIENT_ID,
        "aud": audience,
        "jti": str(uuid.uuid4()),
        "iat": issued,
        "exp": issued + ASSERTION_SECONDS,
    }
    signing_input = (
        _b64(json.dumps(header, separators=(",", ":")).encode())
        + "."
        + _b64(json.dumps(claims, separators=(",", ":")).encode())
    )
    der = key.sign(signing_input.encode("ascii"), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)  # JOSE wants the raw r ‖ s, not DER
    signature = r.to_bytes(_P256_BYTES, "big") + s.to_bytes(_P256_BYTES, "big")
    return signing_input + "." + _b64(signature)


class KeycloakClientRepresentations:
    """Reads and replaces one OIDC client's representation, as `supportx-addresses`."""

    def __init__(  # noqa: PLR0913 - connection settings, keyword-only
        self,
        base_url: str,
        realm: str,
        *,
        key: ec.EllipticCurvePrivateKey,
        issuer: str,
        internal_ids: Mapping[str, uuid.UUID],
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.realm = realm
        # clientId -> Keycloak's internal ID: the account may read and write these two clients
        # by ID only (FGAP v2 refuses it a search, and it gets no query role, #655).
        self._ids = {client_id: str(internal) for client_id, internal in internal_ids.items()}
        self._key = key
        self._issuer = issuer
        self._http = httpx.AsyncClient(
            base_url=base_url,
            timeout=_TIMEOUT_SECONDS,
            follow_redirects=False,  # lane C: the assertion never goes to a redirected host
            verify=True,
            transport=transport,
        )
        self._token: str | None = None

    @classmethod
    def from_settings(
        cls, settings: Settings, key_file: str | None
    ) -> "KeycloakClientRepresentations | None":
        """The client for this installation, or None without a realm URL, issuer or key."""
        found = admin_base(settings)
        key = read_private_key(key_file)
        if found is None or key is None or not settings.oidc_issuer:
            return None
        base, realm = found
        return cls(
            base,
            realm,
            key=key,
            issuer=settings.oidc_issuer.rstrip("/"),
            internal_ids={
                settings.oidc_console_client_id: settings.oidc_console_client_uuid,
                settings.oidc_portal_client_id: settings.oidc_portal_client_uuid,
            },
        )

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
                    "client_assertion_type": ASSERTION_TYPE,
                    "client_assertion": client_assertion(self._key, audience=self._issuer),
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
        """The full representation of the client with this `clientId`, by its fixed ID only."""
        internal = self._ids.get(client_id)
        if internal is None:
            raise AddressAdminUnavailable("keycloak_client_missing")  # noqa: EM101 - a code, not a message
        found = (await self._request("GET", f"/clients/{internal}")).json()
        # The configured ID must hold the client it names: never another client's settings.
        if (
            not isinstance(found, dict)
            or found.get("id") != internal
            or found.get("clientId") != client_id
        ):
            raise AddressAdminUnavailable("keycloak_client_missing")  # noqa: EM101 - a code, not a message
        return dict(found)

    async def write(self, representation: dict[str, Any]) -> None:  # Any: Keycloak's JSON
        """Replace the client (PUT the full representation, as Keycloak requires), by its ID."""
        internal = self._ids.get(str(representation.get("clientId")))
        if internal is None or representation.get("id") != internal:
            raise AddressAdminUnavailable("keycloak_client_missing")  # noqa: EM101 - a code, not a message
        await self._request("PUT", f"/clients/{internal}", json=representation)


__all__ = [
    "ADDRESSES_CLIENT_ID",
    "AddressAdminUnavailable",
    "KeycloakClientRepresentations",
    "client_assertion",
    "public_jwk",
    "read_private_key",
]
