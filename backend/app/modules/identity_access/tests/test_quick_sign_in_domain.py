"""Dev-only quick sign-in's pure rules (D-151)."""

from datetime import UTC, datetime, timedelta

import pytest

from app.modules.identity_access.domain.identity import ClaimsError, validate_claims
from app.modules.identity_access.domain.quick_sign_in import (
    BANK_SLUG,
    PERSONAS,
    QUICK_SIGN_IN_CLIENT,
    SHOWCASE_SLUG,
    TENANT_HOSTS,
    accepted_client_id,
    app_origin_on,
    candidate_steps,
    is_local,
    persona,
    personas_for,
    refusal,
    session_limits,
    sign_in_time,
    tenant_for_host,
    time_step,
    totp,
    totp_value,
)


def test_totp_matches_rfc_6238() -> None:
    # RFC 6238 Appendix B, SHA-1, secret "12345678901234567890", T=59 s: 94287082 (8 digits).
    assert totp("12345678901234567890", time_step(datetime.fromtimestamp(59, UTC))) == "287082"


def test_each_persona_has_its_own_secret_from_the_key() -> None:
    key = b"k" * 32
    values = {totp_value(key, p.email) for p in PERSONAS}
    assert len(values) == len(PERSONAS)
    assert totp_value(key, "Admin@Showcase.test") == totp_value(key, "admin@showcase.test")
    assert totp_value(b"other" * 8, "admin@showcase.test") != totp_value(key, "admin@showcase.test")


def test_one_persona_is_left_to_set_up_two_step_sign_in() -> None:
    assert [p.code for p in PERSONAS if not p.enrolled] == ["new_starter"]
    assert [p.code for p in personas_for(SHOWCASE_SLUG) if not p.enrolled] == ["new_starter"]
    assert {p.code for p in PERSONAS} >= {"admin", "technician", "lead", "approver", "requester"}
    assert persona("nobody") is None


def test_a_second_sign_in_in_the_same_window_takes_the_next_step() -> None:
    assert candidate_steps(100) == (100, 101)


@pytest.mark.parametrize(
    ("error", "description", "reason"),
    [
        ("invalid_grant", "Account is not fully set up", "mfa_setup_required"),
        ("invalid_grant", "Account temporarily disabled", "account_locked"),
        ("invalid_grant", "Invalid user credentials", "credentials_refused"),
        ("unauthorized_client", "Client not allowed for direct access grants", "grant_not_allowed"),
        ("invalid_request", None, "keycloak_refused"),
    ],
)
def test_keycloak_refusals_become_reason_codes(
    error: str, description: str | None, reason: str
) -> None:
    assert refusal(error, description) == reason


@pytest.mark.parametrize(
    ("client", "host", "forwarded", "local"),
    [
        ("127.0.0.1", "localhost:5173", [], True),
        ("::1", "[::1]:8000", [], True),
        ("127.0.0.1", "127.0.0.1:8000", ["127.0.0.1"], True),
        ("10.0.0.5", "localhost:5173", [], False),  # not loopback
        ("127.0.0.1", "showcase.supportx.example", [], False),  # a real host name
        ("127.0.0.1", "localhost.evil.example", [], False),
        ("127.0.0.1", "localhost:5173", ["203.0.113.9"], False),  # forwarded from outside
        ("127.0.0.1", "localhost:5173", ['for="198.51.100.2";proto=http'], False),
        (None, "localhost", [], False),
        # F5: the showcase tenant's own dev address, still from loopback only.
        ("127.0.0.1", "showcase.localhost:5174", [], True),
        ("10.0.0.5", "showcase.localhost:5174", [], False),
        ("127.0.0.1", "demo.localhost:5173", [], False),  # no personas on another tenant
        ("127.0.0.1", "showcase.localhost.evil.example", [], False),
    ],
)
def test_only_loopback_with_a_localhost_host(
    client: str | None, host: str, forwarded: list[str], local: bool
) -> None:
    assert is_local(client, host, forwarded) is local


def test_a_tunnel_naming_another_host_is_not_local() -> None:
    assert is_local("127.0.0.1", "localhost:5173", [], ["localhost:5173"]) is True
    assert is_local("127.0.0.1", "localhost:5173", [], ["abc.ngrok.example"]) is False
    assert is_local("127.0.0.1", "showcase.localhost:5174", [], ["demo.localhost"]) is False


# --- D-242: a second demo tenant, the bank, on bank.localhost ---------------------------------


def test_the_host_to_tenant_map_is_a_fixed_allow_list() -> None:
    """Condition 1: exactly these hosts; plain localhost is the showcase's, as before."""
    assert dict(TENANT_HOSTS) == {"showcase.localhost": "showcase", "bank.localhost": "bank"}
    for host in ("localhost:5173", "127.0.0.1:8000", "[::1]:5174", "showcase.localhost:5174"):
        assert tenant_for_host(host) == SHOWCASE_SLUG
    assert tenant_for_host("bank.localhost:5173") == BANK_SLUG
    assert tenant_for_host("BANK.localhost:5173") == BANK_SLUG
    for other in ("demo.localhost", "other.localhost", "bank.localhost.evil.example", "", None):
        assert tenant_for_host(other) is None


def test_a_forwarded_host_naming_another_tenant_picks_none() -> None:
    """Fail closed: a forwarded host must name the Host header's own tenant."""
    assert tenant_for_host("bank.localhost:5173", ["bank.localhost:5173"]) == BANK_SLUG
    assert tenant_for_host("bank.localhost:5173", ["localhost:5173"]) is None
    assert tenant_for_host("localhost:5173", ["bank.localhost"]) is None
    assert tenant_for_host("bank.localhost", ["abc.ngrok.example"]) is None


def test_each_tenant_lists_only_its_own_personas() -> None:
    """Condition 3's data: no persona in two lists, and no other tenant's e-mail in a list."""
    bank = personas_for(BANK_SLUG)
    showcase = personas_for(SHOWCASE_SLUG)
    assert [p.code for p in bank] == [
        "bank_technician",  # D-255: no admin; a technician and a requester
        "bank_requester",
        "bank_buyer",
        "bank_approver",
        "bank_storekeeper",
        "bank_asset_manager",
        "bank_contract_manager",
        "bank_finance",
    ]
    assert all(p.enrolled for p in bank)
    assert [p.code for p in bank if p.app == "portal"] == ["bank_requester"]
    assert all(p.email.endswith("@northwind-bank.test") for p in bank)
    assert all(p.email.endswith("@showcase.test") for p in showcase)
    assert len(bank) + len(showcase) == len(PERSONAS)
    assert personas_for("demo") == ()


def test_bank_localhost_goes_through_the_same_loopback_gate() -> None:
    """Condition 2: loopback and nothing forwarded from elsewhere, as every other host."""
    assert is_local("127.0.0.1", "bank.localhost:5173", []) is True
    assert is_local("10.0.0.5", "bank.localhost:5173", []) is False
    assert is_local("127.0.0.1", "bank.localhost:5173", ["203.0.113.9"]) is False
    assert is_local("127.0.0.1", "bank.localhost:5173", [], ["bank.example.com"]) is False


def test_on_the_bank_host_the_app_lands_there_on_its_own_port() -> None:
    assert app_origin_on("http://localhost:5173", "bank.localhost:5174") == (
        "http://bank.localhost:5173"
    )
    assert app_origin_on("https://localhost", "bank.localhost") == "https://bank.localhost"


def test_on_the_showcase_host_the_app_lands_there_on_its_own_port() -> None:
    """F5: the cookie is the tenant host's, so the landing is too; elsewhere unchanged."""
    console = "http://localhost:5173"
    assert app_origin_on(console, "showcase.localhost:5174") == "http://showcase.localhost:5173"
    assert app_origin_on("http://localhost:5174", "showcase.localhost:5173") == (
        "http://showcase.localhost:5174"
    )
    assert app_origin_on(console, "localhost:5173") == console
    assert app_origin_on(console, "demo.localhost:5173") == console


# --- which client's tokens a session may hold (D-200) ---------------------------------------------

CONSOLE = "supportx-console"
QUICK = "supportx-quick-sign-in"
ISSUER = "http://idp.test/realms/supportx"


def _accepted(issued_by: str | None, *, dev: bool) -> str | None:
    return accepted_client_id(
        issued_by, app_client_id=CONSOLE, quick_client_id=QUICK, dev_quick_sign_in=dev
    )


def test_the_app_clients_tokens_are_always_accepted() -> None:
    assert _accepted(None, dev=True) == CONSOLE
    assert _accepted(None, dev=False) == CONSOLE


def test_the_quick_sign_in_clients_tokens_only_with_the_dev_setting_on() -> None:
    assert _accepted(QUICK_SIGN_IN_CLIENT, dev=True) == QUICK
    assert _accepted(QUICK_SIGN_IN_CLIENT, dev=False) is None  # any other profile: refused
    assert _accepted("supportx-other", dev=True) is None  # an unknown marker: refused


def _claims(azp: str) -> dict[str, object]:
    now = int(datetime.now(UTC).timestamp())
    return {"iss": ISSUER, "aud": azp, "azp": azp, "sub": "s", "exp": now + 60, "iat": now}


def test_a_quick_sign_in_token_passes_only_against_the_accepted_client() -> None:
    """The ID token checks: `aud`/`azp` naming the quick client pass only as that client."""
    token = _claims(QUICK)
    now = datetime.now(UTC)
    accepted = _accepted(QUICK_SIGN_IN_CLIENT, dev=True)
    assert accepted is not None
    validate_claims(token, issuer=ISSUER, client_id=accepted, nonce=None, now=now)
    # Never as the console's: a console session can't be carried by the quick client's token.
    with pytest.raises(ClaimsError, match="audience"):
        validate_claims(token, issuer=ISSUER, client_id=CONSOLE, nonce=None, now=now)
    # Two audiences: the authorized party must be the accepted client.
    both = {**token, "aud": [CONSOLE, QUICK]}
    with pytest.raises(ClaimsError, match="authorized party"):
        validate_claims(both, issuer=ISSUER, client_id=CONSOLE, nonce=None, now=now)


def test_a_quick_sign_in_without_auth_time_takes_the_grants_moment() -> None:
    """F2: Keycloak's password grant sends no auth_time; the grant itself is the sign-in."""
    now = datetime(2026, 12, 8, 14, 30, tzinfo=UTC)
    assert sign_in_time(None, now) == int(now.timestamp())
    # A token that carries it keeps its own.
    assert sign_in_time(1_700_000_000, now) == 1_700_000_000


def test_a_demo_session_gets_two_hours_idle_and_eight_in_all() -> None:
    """D-255: whatever the installation's limits, a quick sign-in session's are the demo's."""
    idle, absolute = timedelta(minutes=30), timedelta(hours=12)
    assert session_limits(QUICK_SIGN_IN_CLIENT, idle, absolute) == (
        timedelta(hours=2),
        timedelta(hours=8),
    )
    assert session_limits(None, idle, absolute) == (idle, absolute)
    assert session_limits("console", idle, absolute) == (idle, absolute)
