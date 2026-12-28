"""D-255: the bank's demo sign-in personas, as the seed makes them in Keycloak (no database).

Haider 12-27, with lane C's conditions:
- a technician and a requester are added, invented people, firstname.lastname e-mails, the
  built-in roles only, made once however often the seed runs;
- add-only: a user with one of their e-mails that the seed did not make is left alone;
- the admin is no longer a persona: the seed's own authenticator is removed from it, while one a
  person enrolled is never touched, and SupportX forgets the enrolment the seed's stood for.
No password or authenticator secret appears in any report line.
"""

import asyncio

import httpx
import pytest

from app.modules.identity_access.domain import quick_sign_in as quick
from tests.db.test_showcase_seed import FakeKeycloak
from tooling import showcase_seed as seed

PASSWORD = "Northwind-Pass-2026!"
TECH, REQ = seed.BANK_TECHNICIAN, seed.BANK_REQUESTER


def _run(keycloak: FakeKeycloak) -> seed.KeycloakResult:
    async def go() -> seed.KeycloakResult:
        target = seed.KeycloakTarget("http://kc", "admin", "pw", PASSWORD)
        transport = httpx.MockTransport(keycloak.handle)
        async with httpx.AsyncClient(base_url="http://kc", transport=transport) as client:
            return await seed.ensure_keycloak(client, target, seed.BANK)

    return asyncio.run(go())


def _user(keycloak: FakeKeycloak, email: str) -> str:
    [found] = [u["id"] for u in keycloak.users.values() if u["email"] == email]
    return str(found)


def test_the_technician_and_requester_are_personas_and_the_admin_is_not() -> None:
    codes = {p.code: p for p in quick.personas_for(quick.BANK_SLUG)}
    assert "bank_admin" not in codes
    assert codes["bank_technician"].email == TECH.email
    assert codes["bank_requester"].email == REQ.email
    assert codes["bank_requester"].app == "portal"
    assert TECH.roles == ("technician",)  # the built-in roles only
    assert REQ.roles == ()
    for person in (TECH, REQ):
        local = person.email.split("@")[0]
        assert local == f"{person.first_name}.{person.last_name}".lower()


def test_two_runs_make_them_once_with_the_built_in_roles() -> None:
    keycloak = FakeKeycloak()
    first = _run(keycloak)
    second = _run(keycloak)
    for person in (TECH, REQ):
        assert sum(u["email"] == person.email for u in keycloak.users.values()) == 1
    assert keycloak.roles[_user(keycloak, TECH.email)] == {"technician"}
    assert keycloak.roles[_user(keycloak, REQ.email)] == set()
    assert f"user {TECH.email}" in first.made
    assert not [m for m in second.made if TECH.email in m or REQ.email in m]
    # Still the seed's own on the second run, enrolled or not (here no TOTP key): never left
    # alone, so every later step finds them (#1128's CI: the seed's attribute marks them).
    assert first.left_alone == second.left_alone == []
    assert {TECH.email, REQ.email} <= second.subjects.keys()
    for person in (TECH, REQ):
        user = keycloak.users[_user(keycloak, person.email)]
        assert user["attributes"][seed.SEED_ATTRIBUTE] == ["true"]
    lines = " ".join(first.made + first.enrolment + second.made + second.enrolment)
    assert PASSWORD not in lines


def test_a_user_the_seed_did_not_make_is_left_alone() -> None:
    """Lane C's add-only condition: their e-mail on a user without the seed's authenticator."""
    keycloak = FakeKeycloak()
    theirs = "someone-elses"
    keycloak.users[theirs] = {"id": theirs, "email": REQ.email, "firstName": "Someone"}
    keycloak.roles[theirs] = {"tenant_admin"}
    result = _run(keycloak)
    assert sum(u["email"] == REQ.email for u in keycloak.users.values()) == 1
    assert keycloak.roles[theirs] == {"tenant_admin"}  # no role added or taken
    assert theirs not in keycloak.passwords  # no password set
    assert result.left_alone == [REQ.email]
    assert REQ.email not in result.subjects  # never linked, placed, grouped or titled later
    assert f"{REQ.email}: exists and is not the seed's, left alone (D-255)" in result.enrolment
    # Lane A's #1128 note: the later steps run on the profile without them.
    rest = seed.without(seed.BANK, result.left_alone)
    assert REQ.email not in {p.email for p in rest.sign_ins}
    assert REQ.email not in rest.sign_in_places
    assert REQ.email not in rest.sign_in_titles
    assert TECH.email in rest.sign_in_titles  # only the one left alone goes


def test_the_admins_seed_authenticator_goes_and_a_persons_own_stays() -> None:
    keycloak = FakeKeycloak()
    _run(keycloak)
    admin = _user(keycloak, seed.BANK_ADMIN.email)
    keycloak.otp[admin] = [
        {"id": "seed", "type": "otp", "userLabel": f"{seed.TOTP_LABEL} 1a2b3c4d5e6f7a8b"},
        {"id": "phone", "type": "otp", "userLabel": "Haider's phone"},
        # A person's own device named like the seed's: never the seed's (lane C's #1128 note).
        {"id": "lookalike", "type": "otp", "userLabel": f"{seed.TOTP_LABEL} phone"},
    ]
    removed = _run(keycloak)
    assert [c["id"] for c in keycloak.otp[admin]] == ["phone", "lookalike"]
    assert removed.unenrolled == [seed.BANK_ADMIN.email]
    assert f"{seed.BANK_ADMIN.email}: the seed's authenticator removed (D-255)" in removed.enrolment
    assert _run(keycloak).unenrolled == []  # once: the person's own is never touched


def test_the_seed_keeps_its_attribute_on_a_realm_as_shipped() -> None:
    """#1128 on a real Keycloak 26.8.1: the realm file sets no unmanaged policy, and Keycloak then
    dropped the attribute, so the second run took the seed's own personas for someone else's
    (for good: they were never enrolled). The seed now sets the policy itself first."""
    keycloak = FakeKeycloak()
    assert "unmanagedAttributePolicy" not in keycloak.profile  # as shipped
    first = _run(keycloak)
    second = _run(keycloak)
    assert keycloak.profile["unmanagedAttributePolicy"] == "ADMIN_EDIT"  # never ENABLED
    assert first.left_alone == second.left_alone == []
    for person in (TECH, REQ):
        user = keycloak.users[_user(keycloak, person.email)]
        assert user["attributes"][seed.SEED_ATTRIBUTE] == ["true"]


def test_the_seed_stops_when_keycloak_drops_its_attribute() -> None:
    """Never a persona the next run would leave alone: a lost attribute is an error at once."""

    class Ignoring(FakeKeycloak):
        def handle(self, request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/users/profile") and request.method == "PUT":
                return httpx.Response(204)  # answered, ignored (memory: silent no-op writes)
            return super().handle(request)

    with pytest.raises(seed.SeedError, match="dropped the seed's attribute"):
        _run(Ignoring())
