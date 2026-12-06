import time
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from prometheus_client import REGISTRY

from app.modules.identity_access.infra.breaker import CircuitBreaker
from app.modules.identity_access.infra.crypto import SessionCipher
from app.modules.identity_access.infra.oidc import (
    ClientCredentials,
    IdentityProviderUnavailable,
    InvalidTokenError,
    OidcClient,
    PkcePair,
    TokenRejectedError,
    verify_rs256,
)
from app.modules.identity_access.infra.store import SessionStore
from app.modules.identity_access.tests.fake_idp import ISSUER, FakeIdp, FakeUser, MemoryKeyValue

CLIENT = ClientCredentials(
    "supportx-console", "secret", "http://localhost:5173/api/v1/auth/callback"
)


def test_cipher_round_trip_and_tamper_detection() -> None:
    cipher = SessionCipher("k" * 40)
    blob = cipher.encrypt({"refresh_token": "rt"}, bound_to="key-a")
    assert b"rt" not in blob
    assert cipher.decrypt(blob, bound_to="key-a") == {"refresh_token": "rt"}
    assert cipher.decrypt(blob, bound_to="key-b") is None  # moved to another key
    assert cipher.decrypt(blob[:-1] + bytes([blob[-1] ^ 1]), bound_to="key-a") is None
    assert SessionCipher("other-secret").decrypt(blob, bound_to="key-a") is None
    assert cipher.decrypt(b"short", bound_to="key-a") is None
    assert cipher.encrypt({}, bound_to="k") != cipher.encrypt({}, bound_to="k")  # fresh nonces


async def test_store_hashes_keys_and_login_state_is_single_use() -> None:
    kv = MemoryKeyValue()
    store = SessionStore(kv, SessionCipher("k" * 40))
    await store.put_session("cookie-value", {"x": 1}, timedelta(minutes=5))
    assert all("cookie-value" not in key for key in kv.data)
    assert await store.get_session("cookie-value") == {"x": 1}
    assert await store.get_session("other") is None
    await store.delete_session("cookie-value")
    assert await store.get_session("cookie-value") is None

    await store.put_login("state-1", {"nonce": "n"}, timedelta(minutes=10))
    assert await store.take_login("state-1") == {"nonce": "n"}
    assert await store.take_login("state-1") is None  # replayed callback

    first = await store.lock("s", timedelta(seconds=5))
    assert first is not None
    assert await store.lock("s", timedelta(seconds=5)) is None
    await store.unlock("s", "not-the-holder")  # never releases another holder's lock
    assert await store.lock("s", timedelta(seconds=5)) is None
    await store.unlock("s", first)
    assert await store.lock("s", timedelta(seconds=5)) is not None


async def test_a_keycloak_session_is_in_use_only_while_a_live_session_holds_it() -> None:
    """ADR-051 (lane C, #481): the delayed Keycloak end checks this before it runs."""
    store = SessionStore(MemoryKeyValue(), SessionCipher("k" * 40))
    began = datetime(2026, 11, 13, 9, 0, tzinfo=UTC)
    record = {"tenant_id": "t", "user_id": "u", "created_at": began.isoformat()}
    await store.put_session("a", record | {"keycloak_session_id": "kc-1"}, timedelta(minutes=5))
    await store.put_session("b", record | {"keycloak_session_id": "kc-2"}, timedelta(minutes=5))
    assert await store.keycloak_session_in_use("t:u", "kc-1") is True
    assert await store.keycloak_session_in_use("t:u", "kc-3") is False
    assert await store.keycloak_session_in_use("t:other", "kc-1") is False
    await store.delete_session("a")
    assert await store.keycloak_session_in_use("t:u", "kc-1") is False
    # Sessions ended by a deactivation are dead even while their records linger.
    await store.end_user_sessions("t:u", began, timedelta(minutes=5))
    assert await store.keycloak_session_in_use("t:u", "kc-2") is False


class _ReplyLostKeyValue(MemoryKeyValue):
    """The Valkey client's retry after a lost reply: the first SET NX ran, the retry sees it."""

    async def set(
        self, key: str, value: bytes, *, px: int, nx: bool = False, xx: bool = False
    ) -> bool | None:
        await super().set(key, value, px=px, nx=nx, xx=xx)
        return None if nx else True


async def test_a_retried_lock_whose_first_try_ran_is_still_ours() -> None:
    kv = _ReplyLostKeyValue()
    store = SessionStore(kv, SessionCipher("k" * 40))
    held = await store.lock("s", timedelta(seconds=5))
    assert held is not None  # not "someone else holds it": the stored token is this attempt's
    await store.unlock("s", held)
    assert kv.data == {}


def test_pkce_pair_is_s256() -> None:
    pair = PkcePair.generate()
    assert len(pair.verifier) >= 43
    assert pair.challenge != pair.verifier
    assert "=" not in pair.challenge
    assert PkcePair.generate().verifier != pair.verifier


def test_rs256_verification() -> None:
    idp = FakeIdp()
    jwks = idp.handler(httpx.Request("GET", f"{ISSUER}/protocol/openid-connect/certs")).json()
    token = idp.sign({"sub": "x"})
    assert verify_rs256(token, jwks) == {"sub": "x"}
    header, _payload, signature = token.split(".")
    forged_payload = idp.sign({"sub": "admin"}).split(".")[1]
    with pytest.raises(InvalidTokenError, match="signature"):
        verify_rs256(f"{header}.{forged_payload}.{signature}", jwks)
    with pytest.raises(InvalidTokenError, match="algorithm"):
        verify_rs256(idp.sign({"sub": "x"}, alg="none"), jwks)
    with pytest.raises(InvalidTokenError, match="signature"):
        verify_rs256(FakeIdp().sign({"sub": "x"}), jwks)  # other key, same kid
    with pytest.raises(InvalidTokenError, match="malformed"):
        verify_rs256("not.a.jwt!", jwks)


async def test_oidc_client_flow_against_fake_idp() -> None:
    idp = FakeIdp()
    oidc = OidcClient(ISSUER, idp.client())
    pkce = PkcePair.generate()
    url = await oidc.authorization_url(CLIENT, state="st", nonce="nn", pkce=pkce)
    assert "code_challenge_method=S256" in url
    assert "scope=openid+profile+email+organization%3A%2A" in url
    code, state = idp.issue_code(url, FakeUser("sub-1", "a@b.test", "A"))
    assert state == "st"
    tokens = await oidc.exchange_code(CLIENT, code=code, verifier=pkce.verifier)
    claims = await oidc.verify_id_token(tokens.id_token)
    assert claims["nonce"] == "nn"
    with pytest.raises(TokenRejectedError):
        await oidc.exchange_code(CLIENT, code=code, verifier=pkce.verifier)  # codes are single-use
    refreshed = await oidc.refresh(CLIENT, tokens.refresh_token)
    assert refreshed.refresh_token != tokens.refresh_token
    assert await oidc.end_session(CLIENT, refreshed.refresh_token) is True
    assert idp.ended_sessions == [refreshed.refresh_token]


async def test_key_rotation_refetches_jwks_once() -> None:
    idp = FakeIdp()
    oidc = OidcClient(ISSUER, idp.client())
    await oidc.jwks()  # cache the old key set
    idp.key, idp.kid = FakeIdp().key, "kid-2"
    assert (await oidc.verify_id_token(idp.sign({"sub": "x"})))["sub"] == "x"


async def test_unreachable_keycloak_is_a_clean_503() -> None:
    idp = FakeIdp(available=False)
    oidc = OidcClient(ISSUER, idp.client())
    with pytest.raises(IdentityProviderUnavailable) as raised:
        await oidc.authorization_url(CLIENT, state="s", nonce="n", pkce=PkcePair.generate())
    assert raised.value.instance_code == "identity_provider_unavailable"
    assert raised.value.status == 503


async def test_metadata_is_cached() -> None:
    calls: list[str] = []
    idp = FakeIdp()

    def counting(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return idp.handler(request)

    oidc = OidcClient(ISSUER, httpx.AsyncClient(transport=httpx.MockTransport(counting)))
    started = time.monotonic()
    await oidc.metadata()
    await oidc.metadata()
    assert len(calls) == 1
    assert time.monotonic() - started < 1


async def test_discovery_can_use_an_internal_url_while_tokens_keep_the_public_issuer() -> None:
    """In Kubernetes the API reaches Keycloak inside the cluster (WP-014)."""
    seen: list[str] = []
    idp = FakeIdp()

    def recording(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return idp.handler(request)

    oidc = OidcClient(
        ISSUER,
        httpx.AsyncClient(transport=httpx.MockTransport(recording)),
        internal_url="http://keycloak.internal:8080/realms/supportx/",
    )
    await oidc.metadata()
    assert seen == [
        "http://keycloak.internal:8080/realms/supportx/.well-known/openid-configuration"
    ]
    assert oidc.issuer == ISSUER.rstrip("/")


async def test_back_channel_calls_never_use_the_public_host() -> None:
    """Keycloak keeps logout on the public host, which pods cannot resolve (WP-014)."""
    public = "http://desk.example.com/auth/realms/supportx"
    internal = "http://keycloak:8080/auth/realms/supportx"
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.url.path.endswith("/.well-known/openid-configuration"):
            return httpx.Response(
                200,
                json={
                    "issuer": public,
                    "authorization_endpoint": f"{public}/protocol/openid-connect/auth",
                    "token_endpoint": f"{internal}/protocol/openid-connect/token",
                    "jwks_uri": f"{internal}/protocol/openid-connect/certs",
                    "end_session_endpoint": f"{public}/protocol/openid-connect/logout",
                },
            )
        return httpx.Response(204)

    oidc = OidcClient(public, httpx.AsyncClient(transport=httpx.MockTransport(handler)), internal)
    assert await oidc.end_session(CLIENT, "refresh") is True
    assert calls[-1] == f"{internal}/protocol/openid-connect/logout"
    # The browser still goes to the public login page.
    url = await oidc.authorization_url(CLIENT, state="s", nonce="n", pkce=PkcePair.generate())
    assert url.startswith(f"{public}/protocol/openid-connect/auth?")


# --- the back channel's circuit breaker (ADR-051) ------------------------------------------------


class _Ticker:
    """A monotonic clock that moves only when told to."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _is_open(oidc: OidcClient) -> bool:
    return not oidc.reachable


def _counting_idp(idp: FakeIdp, calls: list[str]) -> httpx.AsyncClient:
    def counting(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return idp.handler(request)

    return httpx.AsyncClient(transport=httpx.MockTransport(counting))


async def test_unreachable_keycloak_opens_the_breaker_for_fifteen_seconds() -> None:
    idp, calls, ticker = FakeIdp(), list[str](), _Ticker()
    oidc = OidcClient(ISSUER, _counting_idp(idp, calls), monotonic=ticker)
    await oidc.metadata()  # cached: the next calls go straight to the token endpoint
    idp.available = False

    with pytest.raises(IdentityProviderUnavailable):
        await oidc.refresh(CLIENT, "rt")
    tried = len(calls)
    assert _is_open(oidc)

    ticker.now += 14.9
    with pytest.raises(IdentityProviderUnavailable):
        await oidc.refresh(CLIENT, "rt")  # fails fast: the transport is not touched
    with pytest.raises(IdentityProviderUnavailable):
        await oidc.end_session(CLIENT, "rt")
    with pytest.raises(IdentityProviderUnavailable):
        await oidc.authorization_url(CLIENT, state="s", nonce="n", pkce=PkcePair.generate())
    assert len(calls) == tried

    ticker.now += 0.2  # past the cool-down: one call tries again (half-open), and fails
    with pytest.raises(IdentityProviderUnavailable):
        await oidc.refresh(CLIENT, "rt")
    assert len(calls) == tried + 1
    with pytest.raises(IdentityProviderUnavailable):
        await oidc.refresh(CLIENT, "rt")  # open again for another cool-down
    assert len(calls) == tried + 1

    ticker.now += 15.1
    idp.available = True  # back: the trial call gets an answer (a refusal) and closes it
    with pytest.raises(TokenRejectedError):
        await oidc.refresh(CLIENT, "unknown")
    assert not _is_open(oidc)
    assert len(calls) == tried + 2
    with pytest.raises(TokenRejectedError):
        await oidc.refresh(CLIENT, "unknown")
    assert len(calls) == tried + 3  # closed: every call goes through again


def _breaker_gauge() -> float | None:
    return REGISTRY.get_sample_value("supportx_bff_backchannel_breaker_open")


def test_the_breaker_gauge_follows_open_and_close() -> None:
    """WP-014b: 1 from the failure that opened it until Keycloak answers again, then 0."""
    ticker = _Ticker()
    breaker = CircuitBreaker(monotonic=ticker)
    breaker.failed()
    assert _breaker_gauge() == 1.0
    ticker.now += 15.1  # cool-down over, not yet proven back: still reported open
    assert not breaker.is_open
    assert _breaker_gauge() == 1.0
    assert breaker.allow()  # the trial call...
    breaker.failed()  # ...fails: open again
    assert _breaker_gauge() == 1.0
    breaker.succeeded()
    assert _breaker_gauge() == 0.0
    breaker.succeeded()  # closed stays closed
    assert _breaker_gauge() == 0.0


async def test_a_keycloak_refusal_never_opens_the_breaker() -> None:
    idp, calls = FakeIdp(refresh_ok=False), list[str]()
    oidc = OidcClient(ISSUER, _counting_idp(idp, calls), monotonic=_Ticker())
    for _ in range(3):
        with pytest.raises(TokenRejectedError):  # 400 invalid_grant
            await oidc.refresh(CLIENT, "spent")
    assert oidc.reachable
    assert calls.count("/realms/supportx/protocol/openid-connect/token") == 3


async def test_a_5xx_from_keycloak_or_its_proxy_opens_the_breaker() -> None:
    calls: list[str] = []
    idp = FakeIdp()

    def gateway_down(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.endswith("/token"):
            return httpx.Response(503)
        return idp.handler(request)

    oidc = OidcClient(
        ISSUER, httpx.AsyncClient(transport=httpx.MockTransport(gateway_down)), monotonic=_Ticker()
    )
    with pytest.raises(IdentityProviderUnavailable):
        await oidc.refresh(CLIENT, "rt")
    with pytest.raises(IdentityProviderUnavailable):
        await oidc.refresh(CLIENT, "rt")
    assert calls.count(calls[-1]) == 1  # the token endpoint was tried once
