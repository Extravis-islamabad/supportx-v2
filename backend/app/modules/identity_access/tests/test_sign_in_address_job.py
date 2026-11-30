"""The sign-in address job's rules (#579 part 2, D-190), with no database and no Keycloak.

- D-190 (b): only `redirectUris` and `webOrigins` may change; a key that moved between the check
  and the write (a tampered `publicClient`) refuses the write;
- lane C: values are validated before a write; a client whose shipped settings changed is never
  written; only entries the job registered are removed, and none when a tenant
  couldn't be read;
- the Keycloak client never follows a redirect, and no log line carries the secret.
"""

import base64
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import structlog
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from structlog.testing import capture_logs

from app.core.config import CONSOLE_CLIENT_UUID, PORTAL_CLIENT_UUID
from app.modules.identity_access.domain import client_addresses as rules
from app.modules.identity_access.domain.client_addresses import Addresses, ClientBase
from app.modules.identity_access.infra.keycloak_addresses import (
    AddressAdminUnavailable,
    KeycloakClientRepresentations,
    client_assertion,
    public_jwk,
    read_private_key,
)
from app.modules.identity_access.service import client_addresses as job

CONSOLE = ClientBase("supportx-console", "https://support.example.com")
DEV = ClientBase("supportx-console", "http://localhost:5173")
CALLBACK = "https://acme.example.com/api/v1/auth/callback"
ORIGIN = "https://acme.example.com"


def _rep(**extra: Any) -> dict[str, Any]:  # noqa: ANN401 - Keycloak's JSON
    return {
        "id": "c-1",
        "clientId": "supportx-console",
        **rules.SHIPPED_CLIENT_KEYS,
        "protocolMappers": [{"name": n} for n in sorted(rules.SHIPPED_MAPPERS)],
        "redirectUris": ["https://support.example.com/*"],
        "webOrigins": ["https://support.example.com"],
        "attributes": {"pkce.code.challenge.method": "S256"},
        **extra,
    }


class FakeKeycloak:
    """Hands out a representation; `then` changes it after the first read (a tamper)."""

    def __init__(
        self, rep: dict[str, Any], then: dict[str, Any] | None = None, *, keeps: bool = True
    ) -> None:
        self.rep = rep
        self.then = then
        self.keeps = keeps  # False: answers the PUT but keeps the old lists (a write not taken)
        self.reads = 0
        self.written: list[dict[str, Any]] = []

    async def read(self, client_id: str) -> dict[str, Any]:
        del client_id
        self.reads += 1
        if self.reads > 1 and self.then is not None:
            return {**self.rep, **self.then}
        return dict(self.rep)

    async def write(self, representation: dict[str, Any]) -> None:
        self.written.append(representation)
        if self.keeps:
            self.rep = dict(representation)


# --- domain -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("entry", "ok"),
    [
        (CALLBACK, True),
        (ORIGIN, True),
        ("https://*.example.com", False),  # wildcard
        ("https://acme.example.com/api/v1/auth/callback?x=1", False),  # query
        ("https://acme.example.com/#f", False),  # fragment
        ("https://10.0.0.1", False),  # IP literal
        ("https://u:p@acme.example.com", False),  # credentials
        ("https://acme.example.com/other", False),  # another path
        ("https://support.example.com", False),  # the shared host is never managed
    ],
)
def test_only_supportx_shaped_values_may_be_written(entry: str, ok: bool) -> None:
    assert rules.valid_entry(CONSOLE, entry, allow_http=False) is ok


def test_http_only_on_the_dev_installation() -> None:
    entry = "http://acme.localhost:5173"
    assert rules.valid_entry(DEV, entry, allow_http=True)
    assert not rules.valid_entry(DEV, entry, allow_http=False)


def test_only_the_two_address_lists_may_differ() -> None:
    before = _rep()
    after = rules.with_addresses(before, Addresses(frozenset({CALLBACK}), frozenset({ORIGIN})))
    assert rules.other_keys_changed(before, after) == []
    assert rules.other_keys_changed(before, {**after, "publicClient": True}) == ["publicClient"]
    assert rules.other_keys_changed(before, {**after, "protocolMappers": [{}]}) == [
        "protocolMappers"
    ]


def test_drift_is_judged_against_the_shipped_settings_never_the_client() -> None:
    """Lane C: the baseline is what the realm Job ships; key names only, never values."""
    assert rules.drifted_keys(_rep()) == []
    assert rules.drifted_keys(_rep(redirectUris=[CALLBACK])) == []  # addresses aren't settings
    assert rules.drifted_keys(_rep(publicClient=True)) == ["publicClient"]
    assert rules.drifted_keys(_rep(attributes={})) == ["attributes.pkce.code.challenge.method"]
    extra = [*_rep()["protocolMappers"], {"name": "forged-claim"}]
    assert rules.drifted_keys(_rep(protocolMappers=extra)) == ["protocolMappers"]
    assert rules.drifted_keys(_rep(clientAuthenticatorType="client-jwt")) == [
        "clientAuthenticatorType"
    ]


# --- the plan and the write ---------------------------------------------------------------------


def test_a_plan_adds_what_is_wanted_and_removes_only_its_own_entries() -> None:
    rep = _rep(
        redirectUris=[
            "https://support.example.com/*",
            "https://old.example.com/api/v1/auth/callback",
        ],
        webOrigins=["https://support.example.com", "https://ops.example.com"],
    )
    plan = job.plan_client(
        CONSOLE,
        rep,
        ["acme.example.com"],
        {"https://old.example.com/api/v1/auth/callback"},  # registered by the job earlier
        complete=True,
        allow_http=False,
    )
    assert plan.added == {CALLBACK, ORIGIN}
    assert plan.removed == {"https://old.example.com/api/v1/auth/callback"}
    # The operator's own same-shape origin was never registered, so it stays.
    assert "https://ops.example.com" in plan.target.web_origins


def test_nothing_is_removed_when_a_tenant_could_not_be_read() -> None:
    old = "https://old.example.com/api/v1/auth/callback"
    plan = job.plan_client(
        CONSOLE, _rep(redirectUris=[old]), [], {old}, complete=False, allow_http=False
    )
    assert plan.removed == frozenset()


async def test_a_key_changed_between_check_and_write_refuses_the_write() -> None:
    """D-190 (b), lane C: a key changed between the check and the write is never PUT back.

    A shipped setting (a tampered `publicClient`) is caught as drift; any other key (here the
    client's `rootUrl`, which the realm Job doesn't own) by the diff guard. Either way: no write.
    """
    for then, outcome, keys in (
        ({"publicClient": True}, rules.RUN_DRIFT, ["publicClient"]),
        ({"rootUrl": "https://evil.example.net"}, rules.RUN_REFUSED, ["rootUrl"]),
    ):
        fake = FakeKeycloak(_rep(), then=then)
        plan = job.plan_client(
            CONSOLE, await fake.read("supportx-console"), ["acme.example.com"], set(),
            complete=True, allow_http=False,
        )  # fmt: skip
        with pytest.raises(job._Refused) as refused:  # noqa: SLF001 - the job's own refusal
            await job.write_client(fake, plan)
        assert refused.value.outcome == outcome
        assert refused.value.details["keys"] == keys
        assert fake.written == []


async def test_drift_from_the_shipped_settings_refuses_the_write() -> None:
    fake = FakeKeycloak(_rep(), then={"standardFlowEnabled": False})
    first = await fake.read("supportx-console")
    plan = job.plan_client(
        CONSOLE, first, ["acme.example.com"], set(), complete=True, allow_http=False
    )
    with pytest.raises(job._Refused) as refused:  # noqa: SLF001
        await job.write_client(fake, plan)
    assert refused.value.outcome == rules.RUN_DRIFT
    assert fake.written == []


async def test_a_clean_write_changes_only_the_two_lists() -> None:
    fake = FakeKeycloak(_rep())
    first = await fake.read("supportx-console")
    plan = job.plan_client(
        CONSOLE, first, ["acme.example.com"], set(), complete=True, allow_http=False
    )
    await job.write_client(fake, plan)
    [written] = fake.written
    assert rules.other_keys_changed(first, written) == []
    assert CALLBACK in written["redirectUris"]
    assert ORIGIN in written["webOrigins"]


async def test_a_write_that_did_not_take_fails_the_run() -> None:
    """#655 run 4: Keycloak can answer a PUT and leave a value; the job reads back."""
    fake = FakeKeycloak(_rep(), keeps=False)
    first = await fake.read("supportx-console")
    plan = job.plan_client(
        CONSOLE, first, ["acme.example.com"], set(), complete=True, allow_http=False
    )
    with pytest.raises(job._WriteNotTaken) as not_taken:  # noqa: SLF001 - the job's own error
        await job.write_client(fake, plan)
    assert rules.failure_reason(not_taken.value.code) == rules.REASON_KEYCLOAK_INVALID_ANSWER
    [written] = fake.written
    # Its PUT never carries a null: only the two lists change, in full.
    assert rules.other_keys_changed(first, written) == []
    assert all(written[k] is not None for k in ("redirectUris", "webOrigins"))


def test_an_invalid_value_refuses_the_whole_client() -> None:
    with pytest.raises(job._Refused) as refused:  # noqa: SLF001
        job.plan_client(DEV, _rep(), ["acme.localhost"], set(), complete=True, allow_http=False)
    assert refused.value.details["reason"] == "invalid_value"


# --- the Keycloak client ------------------------------------------------------------------------

KEY = ec.generate_private_key(ec.SECP256R1())
NEW_KEY = ec.generate_private_key(ec.SECP256R1())
ISSUER = "https://support.example.com/auth/realms/supportx"


def _claims(assertion: str) -> tuple[dict[str, Any], dict[str, Any], bytes]:
    def part(text: str) -> bytes:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))

    header, claims, signature = assertion.split(".")
    return json.loads(part(header)), json.loads(part(claims)), part(signature)


def test_the_assertion_is_es256_short_unique_and_for_the_issuer() -> None:
    """Lane C: ES256, iss = sub = the client ID, aud = the realm issuer, exp <= 60 s, a jti."""
    one = client_assertion(KEY, audience=ISSUER, now=1_000_000)
    two = client_assertion(KEY, audience=ISSUER, now=1_000_000)
    header, claims, signature = _claims(one)
    assert header == {"alg": "ES256", "typ": "JWT", "kid": public_jwk(KEY.public_key())["kid"]}
    assert claims["iss"] == claims["sub"] == "supportx-addresses"
    assert claims["aud"] == ISSUER
    assert claims["exp"] - claims["iat"] <= 60
    assert _claims(two)[1]["jti"] != claims["jti"]
    # The raw r || s signature verifies against the public key alone.
    r = int.from_bytes(signature[:32], "big")
    s = int.from_bytes(signature[32:], "big")
    signing_input = one.rsplit(".", 1)[0].encode()
    KEY.public_key().verify(encode_dss_signature(r, s), signing_input, ec.ECDSA(hashes.SHA256()))


def test_during_a_rotation_the_job_signs_with_the_new_kid() -> None:
    """Two keys in the JWKS: the job's assertion names the key it holds now."""
    jwks = {"keys": [public_jwk(KEY.public_key()), public_jwk(NEW_KEY.public_key())]}
    kids = [k["kid"] for k in jwks["keys"]]
    assert len(set(kids)) == 2
    header, *_rest = _claims(client_assertion(NEW_KEY, audience=ISSUER))
    assert header["kid"] == kids[1]


def test_the_key_comes_from_its_file_only(tmp_path: Path) -> None:
    path = tmp_path / "private-key.pem"
    path.write_bytes(
        KEY.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    found = read_private_key(str(path))
    assert found is not None
    assert public_jwk(found.public_key()) == public_jwk(KEY.public_key())
    assert read_private_key(None) is None
    assert read_private_key(str(tmp_path / "missing")) is None


async def test_a_redirect_is_never_followed_and_nothing_logs_the_key() -> None:
    sent_to: list[str] = []
    assertions: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent_to.append(str(request.url.host))
        if request.url.path.endswith("/token"):
            assertions.append(request.content.decode())
            return httpx.Response(200, json={"access_token": "t", "expires_in": 60})
        return httpx.Response(302, headers={"Location": "https://evil.example.net/steal"})

    admin = KeycloakClientRepresentations(
        "https://keycloak.internal",
        "supportx",
        key=KEY,
        issuer=ISSUER,
        internal_ids=IDS,
        transport=httpx.MockTransport(answer),
    )
    structlog.reset_defaults()
    with capture_logs() as logs, pytest.raises(AddressAdminUnavailable) as down:
        await admin.read("supportx-console")
    await admin.close()
    assert down.value.code == "keycloak_status_302"
    assert set(sent_to) == {"keycloak.internal"}  # never the redirect's host
    assert "client_assertion_type=urn" in assertions[0]
    assert "client_secret" not in assertions[0]
    private = KEY.private_numbers().private_value
    assert str(private) not in repr(logs)


IDS = {"supportx-console": CONSOLE_CLIENT_UUID, "supportx-portal": PORTAL_CLIENT_UUID}


async def test_the_job_reads_and_writes_by_fixed_id_and_never_searches() -> None:
    """#655 re-run: FGAP v2 refuses the account a client search, so it never makes one."""
    calls: list[str] = []
    console = {"id": str(CONSOLE_CLIENT_UUID), "clientId": "supportx-console"}

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 60})
        calls.append(f"{request.method} {request.url.path}?{request.url.query.decode()}")
        if request.url.path.endswith(f"/clients/{CONSOLE_CLIENT_UUID}"):
            return httpx.Response(200 if request.method == "GET" else 204, json=console)
        return httpx.Response(200, json={"id": str(PORTAL_CLIENT_UUID), "clientId": "other"})

    admin = KeycloakClientRepresentations(
        "https://keycloak.internal", "supportx", key=KEY, issuer=ISSUER,
        internal_ids=IDS, transport=httpx.MockTransport(answer),
    )  # fmt: skip
    try:
        assert await admin.read("supportx-console") == console
        await admin.write(console)
        # The portal's ID answering with another client: refused, never trusted.
        with pytest.raises(AddressAdminUnavailable) as wrong:
            await admin.read("supportx-portal")
        assert wrong.value.code == "keycloak_client_missing"
        with pytest.raises(AddressAdminUnavailable):  # a client it has no ID for
            await admin.read("account")
        with pytest.raises(AddressAdminUnavailable):  # a write to another ID
            await admin.write({**console, "id": str(PORTAL_CLIENT_UUID)})
    finally:
        await admin.close()
    assert calls == [
        f"GET /admin/realms/supportx/clients/{CONSOLE_CLIENT_UUID}?",
        f"PUT /admin/realms/supportx/clients/{CONSOLE_CLIENT_UUID}?",
        f"GET /admin/realms/supportx/clients/{PORTAL_CLIENT_UUID}?",
    ]
    assert not [c for c in calls if c.split("?")[0].endswith("/clients")]  # no search, ever


# --- the closed list of reasons (lane B, #655) -------------------------------------------------


@pytest.mark.parametrize(
    ("code", "database", "reason"),
    [
        ("keycloak_unreachable", False, "keycloak_unreachable"),
        ("keycloak_refused_sign_in", False, "keycloak_refused"),
        ("keycloak_status_401", False, "keycloak_refused"),
        ("keycloak_status_403", False, "keycloak_refused"),
        ("keycloak_status_500", False, "keycloak_invalid_answer"),
        ("keycloak_client_missing", False, "keycloak_invalid_answer"),
        (None, True, "db_error"),
        (None, False, "internal_error"),  # an unexpected exception: the generic code
        ("RuntimeError: secret detail", False, "internal_error"),
    ],
)
def test_every_failure_maps_onto_the_closed_list(
    code: str | None,
    database: bool,
    reason: str,
) -> None:
    found = rules.failure_reason(code, database=database)
    assert found == reason
    assert found in rules.RUN_REASONS


def test_the_reasons_the_chain_accepts_are_the_domains_list() -> None:
    """0213's append definer allows exactly RUN_REASONS (migrations are data, not imports)."""
    from pathlib import Path  # noqa: PLC0415 - only this test

    migration = Path(__file__).resolve().parents[4] / "migrations" / "versions"
    text = (migration / "0213_sign_in_address_job.py").read_text(encoding="utf-8")
    start = text.index("RUN_REASONS = (")
    listed = text[start : text.index(")\n", start)]
    assert {r for r in rules.RUN_REASONS if f"'{r}'" in listed} == set(rules.RUN_REASONS)
