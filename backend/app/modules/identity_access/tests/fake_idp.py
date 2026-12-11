"""A fake Keycloak realm for tests: discovery, JWKS, token and logout endpoints over
httpx.MockTransport, issuing real RS256-signed ID tokens (so signature checks are exercised)."""

import base64
import json
import secrets
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

ISSUER = "http://idp.test/realms/supportx"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _int_b64(value: int) -> str:
    return _b64(value.to_bytes((value.bit_length() + 7) // 8, "big"))


@dataclass
class FakeUser:
    """A user the fake IdP can log in."""

    subject: str
    email: str
    name: str
    locale: str = "en"
    roles: tuple[str, ...] = ("technician",)
    organizations: dict[str, uuid.UUID] = field(default_factory=dict)  # alias -> tenant id
    # A sign-in through an identity provider (WP-057 S1b): Keycloak's `sx_idp` claim.
    identity_provider: str | None = None
    # How the sign-in authenticated (the realm's AMR mapper, WP-057 S6a): ("hwk",) for a
    # security key, ("otp",) for a code; empty for a password alone (Keycloak then sends none).
    amr: tuple[str, ...] = ()
    # The ID token's `acr` (Keycloak's level), when the test sets one.
    acr: str | None = None


@dataclass
class FakeIdp:
    """Keycloak stand-in. `pending` maps issued codes to (user, nonce, client)."""

    key: rsa.RSAPrivateKey = field(default_factory=lambda: rsa.generate_private_key(65537, 2048))
    kid: str = "kid-1"
    available: bool = True
    refresh_ok: bool = True
    access_lifetime: int = 300
    pending: dict[str, tuple[FakeUser, str, str]] = field(default_factory=dict)
    last_redirect_uri: str | None = None
    refresh_tokens: dict[str, tuple[FakeUser, str]] = field(default_factory=dict)
    # Refresh tokens already used once: refused again, as the realm's revokeRefreshToken with
    # refreshTokenMaxReuse 0 does (audit row 26). `refreshed_with` lists every one presented.
    spent_refresh_tokens: set[str] = field(default_factory=set)
    refreshed_with: list[str] = field(default_factory=list)
    ended_sessions: list[str] = field(default_factory=list)
    token_overrides: dict[str, Any] = field(default_factory=dict)
    now: Callable[[], float] = time.time  # point at a FrozenClock to keep token times in step
    # The password grant (dev-only quick sign-in, D-151): email -> (user, password, TOTP value or
    # None), and each grant's form as received.
    passwords: dict[str, tuple[FakeUser, str, str | None]] = field(default_factory=dict)
    password_grants: list[dict[str, str]] = field(default_factory=list)
    # The clients allowed the password grant (D-200): only the dev quick-sign-in client, as in the
    # dev realm file; Keycloak answers any other `unauthorized_client`.
    password_grant_clients: set[str] = field(default_factory=lambda: {"supportx-quick-sign-in"})
    # The client of each logout that ended a session, in order (D-200: the issuing client's).
    ended_by: list[str] = field(default_factory=list)

    # --- token minting -------------------------------------------------------------------------

    def sign(self, claims: dict[str, Any], *, alg: str = "RS256", kid: str | None = None) -> str:
        header = _b64(json.dumps({"alg": alg, "kid": kid or self.kid, "typ": "JWT"}).encode())
        payload = _b64(json.dumps(claims).encode())
        signature = self.key.sign(
            f"{header}.{payload}".encode(), padding.PKCS1v15(), hashes.SHA256()
        )
        return f"{header}.{payload}.{_b64(signature)}"

    def claims_for(self, user: FakeUser, client_id: str, nonce: str | None) -> dict[str, Any]:
        now = int(self.now())
        claims: dict[str, Any] = {
            "iss": ISSUER,
            "aud": client_id,
            "azp": client_id,
            "sub": user.subject,
            "exp": now + self.access_lifetime,
            "iat": now,
            "email": user.email,
            "name": user.name,
            "locale": user.locale,
            "sid": "kc-session-" + user.subject,
            # Keycloak always sends when the person last authenticated (WP-057 S2a).
            "auth_time": now,
            "supportx_roles": list(user.roles),
            "supportx_organizations": {
                alias: {"tenant_id": [str(tenant)], "id": str(uuid.uuid4())}
                for alias, tenant in user.organizations.items()
            },
        }
        if nonce is not None:
            claims["nonce"] = nonce
        if user.identity_provider is not None:
            claims["sx_idp"] = user.identity_provider
        if user.amr:
            claims["amr"] = list(user.amr)
        if user.acr is not None:
            claims["acr"] = user.acr
        return {**claims, **self.token_overrides}

    def issue_code(self, authorize_url: str, user: FakeUser) -> tuple[str, str]:
        """What Keycloak would do after the user logs in: returns (code, state)."""
        query = parse_qs(urlsplit(authorize_url).query)
        code = secrets.token_urlsafe(16)
        # `organization:<alias>` (a tenant's address, WP-017): Keycloak names only that
        # organization, and none at all when the user is not a member (it does not refuse).
        asked = [s for s in query["scope"][0].split() if s.startswith("organization:")]
        if asked and asked[0] != "organization:*":
            alias = asked[0].removeprefix("organization:")
            kept = {a: t for a, t in user.organizations.items() if a == alias}
            user = replace(user, organizations=kept)
        self.pending[code] = (user, query["nonce"][0], query["client_id"][0])
        self.last_redirect_uri = query["redirect_uri"][0]
        return code, query["state"][0]

    def _tokens(
        self, user: FakeUser, client_id: str, nonce: str | None, *, auth_time: bool = True
    ) -> dict[str, Any]:
        refresh = secrets.token_urlsafe(16)
        self.refresh_tokens[refresh] = (user, client_id)
        claims = self.claims_for(user, client_id, nonce)
        if not auth_time:
            claims.pop("auth_time", None)
        return {
            "access_token": "at-" + secrets.token_urlsafe(8),
            "refresh_token": refresh,
            "id_token": self.sign(claims),
            "expires_in": self.access_lifetime,
        }

    def _password_grant(self, form: dict[str, str]) -> httpx.Response:
        from app.modules.identity_access.domain.quick_sign_in import totp  # noqa: PLC0415 - test only

        if form.get("client_id") not in self.password_grant_clients:
            return httpx.Response(
                400,
                json={
                    "error": "unauthorized_client",
                    "error_description": "Client not allowed for direct access grants",
                },
            )
        found = self.passwords.get(form.get("username", ""))
        refused = {"error": "invalid_grant", "error_description": "Invalid user credentials"}
        if found is None or form.get("password") != found[1]:
            return httpx.Response(401, json=refused)
        user, _password, value = found
        if value is not None:
            step = int(self.now()) // 30
            if form.get("totp") not in {totp(value, step), totp(value, step + 1)}:
                return httpx.Response(401, json=refused)
        # As Keycloak 26 does (F2, 2026-12-08): a password grant's ID token has no auth_time.
        return httpx.Response(
            200, json=self._tokens(user, form["client_id"], None, auth_time=False)
        )

    # --- HTTP ----------------------------------------------------------------------------------

    def handler(self, request: httpx.Request) -> httpx.Response:  # noqa: C901, PLR0911 - one branch per endpoint
        if not self.available:
            msg = "keycloak down"
            raise httpx.ConnectError(msg, request=request)
        path = request.url.path
        if path.endswith("/.well-known/openid-configuration"):
            base = f"{ISSUER}/protocol/openid-connect"
            return httpx.Response(
                200,
                json={
                    "issuer": ISSUER,
                    "authorization_endpoint": f"{base}/auth",
                    "token_endpoint": f"{base}/token",
                    "end_session_endpoint": f"{base}/logout",
                    "jwks_uri": f"{base}/certs",
                },
            )
        if path.endswith("/certs"):
            numbers = self.key.public_key().public_numbers()
            jwk = {
                "kty": "RSA",
                "kid": self.kid,
                "alg": "RS256",
                "n": _int_b64(numbers.n),
                "e": _int_b64(numbers.e),
            }
            return httpx.Response(200, json={"keys": [jwk]})
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        if path.endswith("/token"):
            if form["grant_type"] == "authorization_code":
                entry = self.pending.pop(form["code"], None)
                if entry is None:
                    return httpx.Response(400, json={"error": "invalid_grant"})
                user, nonce, client_id = entry
                return httpx.Response(200, json=self._tokens(user, client_id, nonce))
            if form["grant_type"] == "password":
                self.password_grants.append(form)
                return self._password_grant(form)
            presented = form["refresh_token"]
            self.refreshed_with.append(presented)
            entry2 = self.refresh_tokens.get(presented)
            if entry2 is None or not self.refresh_ok or presented in self.spent_refresh_tokens:
                return httpx.Response(400, json={"error": "invalid_grant"})
            if entry2[1] != form.get("client_id"):
                # Keycloak: "Token client and authorized client don't match" (D-200).
                return httpx.Response(400, json={"error": "invalid_grant"})
            self.spent_refresh_tokens.add(presented)
            return httpx.Response(200, json=self._tokens(entry2[0], entry2[1], None))
        if path.endswith("/logout"):
            issued = self.refresh_tokens.get(form.get("refresh_token", ""))
            if issued is not None and issued[1] != form.get("client_id"):
                return httpx.Response(400, json={"error": "invalid_grant"})  # another client's
            self.ended_sessions.append(form.get("refresh_token", ""))
            self.ended_by.append(form.get("client_id", ""))
            return httpx.Response(204)
        return httpx.Response(404)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler))

    def public_pem(self) -> bytes:
        return self.key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )


class MemoryKeyValue:
    """In-memory `KeyValue` (no TTL simulation: expiry is tested via session timestamps)."""

    def __init__(self) -> None:
        self.data: dict[str, bytes] = {}
        self.hashes: dict[str, dict[str, bytes]] = {}

    async def get(self, key: str) -> bytes | None:
        return self.data.get(key)

    async def getdel(self, key: str) -> bytes | None:
        return self.data.pop(key, None)

    async def set(
        self, key: str, value: bytes, *, px: int, nx: bool = False, xx: bool = False
    ) -> bool | None:
        assert px > 0
        if nx and key in self.data:
            return None
        if xx and key not in self.data:
            return None
        self.data[key] = value
        return True

    async def delete(self, key: str) -> int:
        return 1 if self.data.pop(key, None) is not None else 0

    async def count(self, key: str, *, px: int) -> int:
        assert px > 0
        value = int(self.data.get(key, b"0")) + 1
        self.data[key] = str(value).encode()
        return value

    async def hset(self, key: str, field: str, value: bytes, *, px: int) -> None:
        assert px > 0
        self.hashes.setdefault(key, {})[field] = value

    async def hgetall(self, key: str) -> dict[str, bytes]:
        return dict(self.hashes.get(key, {}))

    async def hdel(self, key: str, field: str) -> int:
        return 1 if self.hashes.get(key, {}).pop(field, None) is not None else 0

    async def delete_if(self, key: str, value: bytes) -> bool:
        if self.data.get(key) != value:
            return False
        del self.data[key]
        return True
