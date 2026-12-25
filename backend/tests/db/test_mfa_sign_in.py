"""MFA counted from the sign-in's verified token, never from what the person holds (WP-057 S6a).

The #653 pair runs on Keycloak 26.8.1 pinned what the ID token's `amr` says: a password and a
security key give `["hwk"]`, a password and a code `["otp"]`, a password alone nothing. A person
holding only a password-free passkey (`webauthn-passwordless`) signing in with a password gets
no second step at all, as Keycloak's conditional step does not count that credential. So:

- MFA is a second factor in this sign-in's `amr` (`otp` or `hwk`), never "holds a key";
- the passkey-only holder has no MFA: on a tenant requiring it they follow the grace and enrol
  rules, and My account and the admin screens never say they have it;
- someone holding a second factor whose token shows none (a changed flow) is refused where MFA is
  required, and Keycloak's session ends too; a factor set up during this very sign-in (the enrol
  action after the password, which leaves no `amr`) is not held against it;
- a tenant switch judges the session's own sign-in the same way (a switch has no new token).
"""

import uuid
from dataclasses import replace
from typing import Any

import asyncpg
import pytest
from structlog.testing import capture_logs

from app.modules.identity_access.infra.keycloak_admin import Credential
from tests.db.test_auth_bff import Bff, bff
from tooling.db_testing import ThrowawayDatabase

__all__ = ["bff"]  # the fixture, re-used

pytestmark = pytest.mark.db


async def _sql(db: ThrowawayDatabase, statement: str, *args: object) -> list[asyncpg.Record]:
    conn = await asyncpg.connect(db.admin_url)
    try:
        return await conn.fetch(statement, *args)
    finally:
        await conn.close()


def _email(tag: str) -> str:
    return f"{tag}-{uuid.uuid4().hex[:8]}@demo.test"


def _admin(bff: Bff) -> Any:  # noqa: ANN401 - the shared FakeAdmin, imported lazily as others do
    from tests.db.test_identity_api import FakeAdmin  # noqa: PLC0415 - shared fake

    admin = FakeAdmin()
    bff.app.state.auth.identity_admin = admin
    bff.app.state.identity_admin = admin  # My account's reads
    return admin


def _ms(bff: Bff, seconds: float) -> int:
    """A Keycloak `createdDate` (ms) `seconds` from the fake IdP's now (its `auth_time`)."""
    return int((bff.idp.now() + seconds) * 1000)


async def _enrolled(db: ThrowawayDatabase, tenant: uuid.UUID, email: str) -> bool:
    rows = await _sql(
        db,
        "SELECT mfa_enrolled_at IS NOT NULL AS enrolled FROM users "
        "WHERE tenant_id = $1 AND email = $2",
        tenant,
        email,
    )
    return bool(rows[0]["enrolled"])


async def test_a_passkey_only_holder_has_no_mfa_and_follows_the_grace_rules(bff: Bff) -> None:
    """The passwordless-only holder: a password sign-in, no second step, `amr` empty."""
    a, _b = bff.tenants
    admin = _admin(bff)
    person = bff.user("a", email=_email("passkey"))  # a technician: MFA required (Appendix A)
    admin.credentials_of[person.subject] = [
        Credential("pw", "password", _ms(bff, -86400)),
        Credential("pk", "webauthn-passwordless", _ms(bff, -3600)),
    ]
    signed_in = await bff.login(person)
    assert signed_in.status_code == 302  # within the grace period, not refused
    assert not await _enrolled(bff.db, a, person.email)  # never counted as MFA
    assert (await bff.me()).json()["mfa_due_at"] is not None  # told to set a second factor up
    account = await bff.client.get("/api/v1/account/security")
    assert account.status_code == 200
    assert account.json()["mfa_enrolled"] is False  # My account never claims MFA


async def test_a_security_key_used_at_sign_in_is_mfa(bff: Bff) -> None:
    a, _b = bff.tenants
    admin = _admin(bff)
    person = bff.user("a", email=_email("key"), amr=("hwk",))
    admin.credentials_of[person.subject] = [Credential("key", "webauthn", _ms(bff, -3600))]
    assert (await bff.login(person)).status_code == 302
    assert await _enrolled(bff.db, a, person.email)  # a security key satisfies the policy
    assert (await bff.me()).json()["mfa_due_at"] is None
    assert (await bff.me()).json()["demo_session"] is False  # D-245: a real sign-in, no Demo tag


async def test_holding_a_factor_without_using_it_is_refused_where_mfa_is_required(
    bff: Bff,
) -> None:
    a, _b = bff.tenants
    admin = _admin(bff)
    person = bff.user("a", email=_email("skipped"))  # no `amr`: no second step happened
    admin.credentials_of[person.subject] = [Credential("otp", "otp", _ms(bff, -3600))]
    person = replace(person, amr=("pwd",), acr="1")
    with capture_logs() as logs:
        refused = await bff.login(person)
    assert (refused.status_code, refused.json()["code"]) == (403, "mfa_not_used")
    # The recovery-code watch (#798, #872): what the token said, and nothing about the person.
    said = [e for e in logs if e["event"] == "mfa_not_used_refusal"]
    assert len(said) == 1
    assert {k: said[0][k] for k in ("amr", "acr", "tenant")} == {
        "amr": ["pwd"],
        "acr": "1",
        "tenant": str(a),
    }
    shown = repr(said[0])
    assert person.subject not in shown
    assert person.email not in shown
    assert person.name not in shown
    assert bff.cookie() is None
    assert len(bff.idp.ended_sessions) == 1  # Keycloak's own session ends too
    rows = await _sql(
        bff.db,
        "SELECT outcome, reason FROM sign_in_events WHERE tenant_id = $1 ORDER BY occurred_at",
        a,
    )
    assert [tuple(r) for r in rows] == [("failed", "mfa_not_used")]
    # The same person with the code used: in.
    assert (await bff.login(replace(person, amr=("otp",)))).status_code == 302


async def test_a_factor_set_up_during_this_sign_in_is_not_held_against_it(bff: Bff) -> None:
    """Keycloak's enrol action runs after the password and leaves no `amr` entry."""
    a, _b = bff.tenants
    admin = _admin(bff)
    person = bff.user("a", email=_email("fresh"))
    admin.credentials_of[person.subject] = [
        Credential("otp", "otp", _ms(bff, 5))  # made after `auth_time`
    ]
    assert (await bff.login(person)).status_code == 302
    assert await _enrolled(bff.db, a, person.email)


async def test_where_mfa_is_optional_an_unused_factor_is_not_refused(bff: Bff) -> None:
    _admin_fake = _admin(bff)
    person = bff.user("a", email=_email("req"), roles=("requester",))  # optional (Appendix A)
    _admin_fake.credentials_of[person.subject] = [Credential("otp", "otp", _ms(bff, -3600))]
    assert (await bff.login(person, app="portal")).status_code == 302


async def test_a_tenant_switch_judges_the_sessions_own_sign_in(bff: Bff) -> None:
    a, b = bff.tenants
    person = bff.user("a", "b", email=_email("switch"))  # no factor yet, within the grace
    assert (await bff.login(person)).status_code == 302
    assert (await bff.me()).json()["tenant"]["id"] == str(a)

    async def switch(to: uuid.UUID) -> tuple[int, str | None]:
        token = await bff.csrf()
        found = await bff.client.post(
            "/api/v1/auth/switch-tenant",
            json={"tenant_id": str(to)},
            headers={"X-CSRF-Token": token},
        )
        return found.status_code, found.json().get("code")

    assert (await switch(b))[0] == 200  # B now knows the person
    assert (await switch(a))[0] == 200
    # Meanwhile B learns the person holds a code generator; this session's sign-in used none.
    await _sql(
        bff.db,
        "UPDATE users SET mfa_enrolled_at = now() WHERE tenant_id = $1 AND email = $2",
        b,
        person.email,
    )
    assert await switch(b) == (403, "mfa_not_used")  # the label: sign in again with it
    logged = await _sql(
        bff.db,
        "SELECT outcome, reason FROM sign_in_events WHERE tenant_id = $1 AND reason IS NOT NULL",
        b,
    )
    assert [tuple(r) for r in logged] == [("failed", "mfa_not_used")]  # lane B's review 2
    # A session whose sign-in used the code goes through.
    await bff.client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": await bff.csrf()})
    assert (await bff.login(replace(person, amr=("otp",)))).status_code == 302
    assert (await bff.me()).json()["tenant"]["id"] == str(a)  # first by alias
    assert (await switch(b))[0] == 200


async def test_a_new_factor_during_the_sign_in_never_excuses_one_held_before(bff: Bff) -> None:
    """The exemption is for a first factor only: an old code generator was there to be used."""
    admin = _admin(bff)
    person = bff.user("a", email=_email("second-otp"))
    admin.credentials_of[person.subject] = [
        Credential("old", "otp", _ms(bff, -3600)),
        Credential("new", "otp", _ms(bff, 5)),  # enrolled during this sign-in
    ]
    refused = await bff.login(person)
    assert (refused.status_code, refused.json()["code"]) == (403, "mfa_not_used")


async def test_a_switch_into_a_tenant_past_its_mfa_grace_is_refused(bff: Bff) -> None:
    """Lane B's review 2: the tenant's policy holds at a switch, as at a sign-in there."""
    a, b = bff.tenants
    admin = _admin(bff)
    person = bff.user("a", "b", email=_email("grace"))
    assert (await bff.login(person)).status_code == 302

    async def switch(to: uuid.UUID) -> tuple[int, str | None]:
        found = await bff.client.post(
            "/api/v1/auth/switch-tenant",
            json={"tenant_id": str(to)},
            headers={"X-CSRF-Token": await bff.csrf()},
        )
        return found.status_code, found.json().get("code")

    assert (await switch(b))[0] == 200
    assert (await switch(a))[0] == 200
    await _sql(  # B's grace ended long ago
        bff.db,
        "UPDATE users SET mfa_required_since = now() - interval '60 days' "
        "WHERE tenant_id = $1 AND email = $2",
        b,
        person.email,
    )
    assert await switch(b) == (403, "mfa_enrolment_due")
    logged = await _sql(
        bff.db,
        "SELECT outcome, reason FROM sign_in_events WHERE tenant_id = $1 AND reason IS NOT NULL",
        b,
    )
    assert [tuple(r) for r in logged] == [("failed", "mfa_enrolment_due")]
    assert admin.required[person.subject] == ["CONFIGURE_TOTP", "CONFIGURE_RECOVERY_AUTHN_CODES"]


def _with_mail(bff: Bff) -> None:
    auth = bff.app.state.auth
    auth.settings = auth.settings.model_copy(
        update={"mail_smtp_host": "mail.test", "mail_from_address": "support@acme.test"}
    )


async def _added_audits(db: ThrowawayDatabase, tenant: uuid.UUID) -> int:
    rows = await _sql(
        db,
        "SELECT count(*) AS n FROM audit_entries WHERE tenant_id = $1 AND action = $2",
        tenant,
        "user.mfa_added_at_sign_in",
    )
    return int(rows[0]["n"])


async def test_a_factor_added_beside_a_held_credential_is_audited_and_told(bff: Bff) -> None:
    """Ruling (b): someone with only the password must not add a factor unseen."""
    a, _b = bff.tenants
    _with_mail(bff)
    admin = _admin(bff)
    person = bff.user("a", email=_email("beside"))
    admin.credentials_of[person.subject] = [
        Credential("pw", "password", _ms(bff, -86400)),
        Credential("pk", "webauthn-passwordless", _ms(bff, -3600)),  # held before
        Credential("otp", "otp", _ms(bff, 5)),  # set up at this sign-in
    ]
    assert (await bff.login(person)).status_code == 302
    assert await _added_audits(bff.db, a) == 1
    mail = await _sql(
        bff.db,
        "SELECT kind, recipients FROM mail_messages WHERE tenant_id = $1 AND kind = 'mfa_added'",
        a,
    )
    assert [(m["kind"], m["recipients"]) for m in mail] == [("mfa_added", [person.email])]


async def test_a_first_factor_with_only_a_password_is_not_a_notice(bff: Bff) -> None:
    a, _b = bff.tenants
    _with_mail(bff)
    admin = _admin(bff)
    person = bff.user("a", email=_email("first"))
    admin.credentials_of[person.subject] = [
        Credential("pw", "password", _ms(bff, -86400)),
        Credential("otp", "otp", _ms(bff, 5)),
    ]
    assert (await bff.login(person)).status_code == 302
    assert await _added_audits(bff.db, a) == 0


async def test_my_account_offers_no_password_free_passkey_registration(bff: Bff) -> None:
    """Ruling (c): no one can make a password-free passkey their only key from SupportX; the
    realm keeps Keycloak's own registration action off (tests/test_keycloak_passkeys.py)."""
    assert (await bff.login(bff.user("a", email=_email("acct")))).status_code == 302
    refused = await bff.client.get(
        "/api/v1/auth/account-action", params={"action": "passkey"}, follow_redirects=False
    )
    assert refused.status_code == 422


async def test_a_factor_keycloak_enrolled_just_before_stamping_auth_time_is_this_sign_ins(
    bff: Bff,
) -> None:
    """Reproduced on Keycloak 26.8.1 (2026-12-01): on a fresh sign-in that runs the enrol actions,
    `auth_time` is stamped when the flow ends, after the code generator was made (created
    03:57:55.462, auth_time 03:57:56). The new factor belongs to this sign-in: never refused."""
    a, _b = bff.tenants
    admin = _admin(bff)
    person = bff.user("a", email=_email("stamped"))
    admin.credentials_of[person.subject] = [
        Credential("pw", "password", _ms(bff, -86400)),
        Credential("otp", "otp", _ms(bff, -0.7)),  # just before auth_time, as Keycloak stamps it
        Credential("rc", "recovery-authn-codes", _ms(bff, -0.68)),
    ]
    assert (await bff.login(person)).status_code == 302
    assert await _enrolled(bff.db, a, person.email)


async def test_once_supportx_knows_the_factor_it_is_never_excused_by_the_window(
    bff: Bff,
) -> None:
    """The window is for a factor this sign-in made; one an earlier sign-in recorded is held."""
    a, _b = bff.tenants
    admin = _admin(bff)
    person = bff.user("a", email=_email("known"))
    admin.credentials_of[person.subject] = [Credential("otp", "otp", _ms(bff, -60))]
    assert (await bff.login(replace(person, amr=("otp",)))).status_code == 302  # recorded now
    await bff.client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": await bff.csrf()})
    refused = await bff.login(person)  # the same factor, a minute old, not used this time
    assert (refused.status_code, refused.json()["code"]) == (403, "mfa_not_used")
    assert await _enrolled(bff.db, a, person.email)
