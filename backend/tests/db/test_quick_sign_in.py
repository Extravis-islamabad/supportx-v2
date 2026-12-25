"""Dev-only quick sign-in over HTTP (D-151): guards, the second step, refusals, audit, logout.

Keycloak is FakeIdp (its password grant checks the password and, for an enrolled persona, the TOTP
code); PostgreSQL is real. The ASGI transport's client is 127.0.0.1, so "local" is the Host header.
"""

import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncpg
import pytest
import pytest_asyncio
import structlog
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response

from app.core.config import Settings
from app.core.errors import PermissionDenied
from app.modules.identity_access.bff.cookies import cookie_name
from app.modules.identity_access.domain.quick_sign_in import time_step, totp, totp_value
from app.modules.identity_access.infra.crypto import SessionCipher
from app.modules.identity_access.infra.keycloak_admin import KeycloakUser
from app.modules.identity_access.infra.oidc import OidcClient
from app.modules.identity_access.infra.store import SessionStore
from app.modules.identity_access.service.auth import AuthService
from app.modules.identity_access.tests.fake_idp import ISSUER, FakeIdp, FakeUser, MemoryKeyValue
from app.shared.clock import FrozenClock
from conftest import create_tenant, make_settings
from tests.db.test_api_tenancy import build_app
from tooling.db_testing import ThrowawayDatabase

pytestmark = pytest.mark.db

LOCAL = "http://localhost:5173"
PASSWORD = "Showcase-Dev-2026!"
TOTP_KEY = "test-totp-key-" + "x" * 32
SIGN_IN = "/api/v1/auth/dev/sign-in"
PERSONAS = "/api/v1/auth/dev/personas"
QUICK_CLIENT = "supportx-quick-sign-in"  # its own dev-only client (D-200)
QUICK_SECRET = "quick-sign-in-secret"


@dataclass
class Quick:
    app: FastAPI
    idp: FakeIdp
    clock: FrozenClock
    showcase: uuid.UUID
    other: uuid.UUID
    db: ThrowawayDatabase

    def client(self, base: str = LOCAL) -> AsyncClient:
        return AsyncClient(transport=ASGITransport(app=self.app), base_url=base)

    def enrol(
        self,
        email: str,
        *,
        tenant: uuid.UUID | None = None,
        roles: tuple[str, ...] = ("technician",),
    ) -> FakeUser:
        user = FakeUser(
            subject="sub-" + email,
            email=email,
            name=email.split("@", maxsplit=1)[0].title(),
            roles=roles,
            organizations={"showcase": tenant or self.showcase},
        )
        value = totp_value(TOTP_KEY.encode(), email)
        self.idp.passwords[email] = (user, PASSWORD, value)
        return user


def _settings(db: ThrowawayDatabase, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "profile": "dev",
        "database_url": db.app_url,
        "oidc_issuer": ISSUER,
        "oidc_console_client_secret": "console-secret",
        "oidc_portal_client_secret": "portal-secret",
        "valkey_url": "valkey://127.0.0.1:1/0",
        "session_secret": "x" * 40,
        "console_url": LOCAL,
        "portal_url": LOCAL + "/portal",
        "session_cookie_secure": False,
        "dev_quick_sign_in": True,
        "showcase_password": PASSWORD,
        "showcase_totp_key": TOTP_KEY,
        "dev_quick_sign_in_client_secret": QUICK_SECRET,
    }
    return make_settings(**{**values, **overrides})


async def _start(settings: Settings) -> tuple[FastAPI, FakeIdp, FrozenClock]:
    app = build_app(settings)
    clock = FrozenClock(datetime.now(UTC).replace(microsecond=0))
    idp = FakeIdp(now=lambda: clock.now().timestamp())
    return app, idp, clock


@pytest_asyncio.fixture
async def quick(migrated_db: ThrowawayDatabase) -> AsyncIterator[Quick]:
    other = await create_tenant(migrated_db.migrator_url, "Other Company")
    conn = await asyncpg.connect(migrated_db.migrator_url)
    try:  # one showcase tenant per database (the slug is unique)
        found = await conn.fetchval("SELECT id FROM tenants WHERE slug = 'showcase'")
    finally:
        await conn.close()
    showcase = found or await create_tenant(migrated_db.migrator_url, "Showcase Company")
    if found is None:
        conn = await asyncpg.connect(migrated_db.migrator_url)
        try:
            await conn.execute("UPDATE tenants SET slug = 'showcase' WHERE id = $1", showcase)
        finally:
            await conn.close()
    # D-245: the showcase is a QA tenant (by ID) and its own switch is on.
    settings = _settings(migrated_db, qa_tenant_ids=[showcase])
    await _switch(migrated_db, showcase, on=True)
    app, idp, clock = await _start(settings)
    async with app.router.lifespan_context(app):
        service = AuthService(
            settings=settings,
            store=SessionStore(MemoryKeyValue(), SessionCipher("x" * 40)),
            oidc=OidcClient(ISSUER, idp.client()),
            database=app.state.db,
            clock=clock,
            cookie_name=cookie_name(settings),
        )
        app.state.auth = service
        app.state.session_resolver = service.resolve
        yield Quick(app, idp, clock, showcase, other, migrated_db)


async def _switch(db: ThrowawayDatabase, tenant: uuid.UUID, *, on: bool) -> None:
    """The tenant's quick sign-in switch (D-245), as its audited route would leave it."""
    conn = await asyncpg.connect(db.migrator_url)
    try:
        async with conn.transaction():  # the table forces RLS: in the tenant's own context
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            await conn.execute(
                "INSERT INTO quick_sign_in_settings (tenant_id, enabled) VALUES ($1, $2)"
                " ON CONFLICT (tenant_id) DO UPDATE SET enabled = $2",
                tenant,
                on,
            )
    finally:
        await conn.close()


async def _sign_in(quick: Quick, client: AsyncClient, code: str) -> Response:
    del quick
    return await client.post(SIGN_IN, json={"persona": code}, headers={"Origin": LOCAL})


async def _audit(db: ThrowawayDatabase, tenant: uuid.UUID) -> list[asyncpg.Record]:
    conn = await asyncpg.connect(db.admin_url)
    try:
        return await conn.fetch(
            "SELECT action, details FROM audit_entries WHERE tenant_id = $1"
            " AND action = 'session.quick_sign_in'",
            tenant,
        )
    finally:
        await conn.close()


async def test_a_persona_signs_in_through_keycloak_with_its_second_step(quick: Quick) -> None:
    quick.enrol("admin@showcase.test", roles=("tenant_admin", "technician"))
    async with quick.client() as client:
        listed = await client.get(PERSONAS)
        assert listed.status_code == 200
        assert {p["code"] for p in listed.json()} >= {
            "admin",
            "technician",
            "lead",
            "approver",
            "requester",
            "new_starter",
        }
        done = await _sign_in(quick, client, "admin")
        assert done.status_code == 200, done.text
        assert done.json()["redirect_to"].startswith(LOCAL)
        me = await client.get("/api/v1/auth/me")
        assert me.status_code == 200, me.text
        assert me.json()["tenant"]["id"] == str(quick.showcase)
        assert me.json()["demo_session"] is True  # D-245: the console and portal say so
        # The second step: the code of this 30 s window, from the persona's dev-only secret.
        [grant] = quick.idp.password_grants
        value = totp_value(TOTP_KEY.encode(), "admin@showcase.test")
        assert grant["totp"] == totp(value, time_step(quick.clock.now()))
        # Its own dev-only client (D-200), never the console's: the console has no password grant.
        assert grant["client_id"] == QUICK_CLIENT
        assert grant["client_secret"] == QUICK_SECRET
        # Logout works as for any session.
        csrf = me.json()["csrf_token"]
        out = await client.post(
            "/api/v1/auth/logout", headers={"X-CSRF-Token": csrf, "Origin": LOCAL}
        )
        assert out.status_code in {200, 204}, out.text
        assert (await client.get("/api/v1/auth/me")).status_code == 401
    # Keycloak's session is ended through the client that issued its tokens (D-200).
    assert quick.idp.ended_by == [QUICK_CLIENT]
    entries = await _audit(quick.db, quick.showcase)
    assert any('"persona": "admin"' in e["details"] for e in entries)


async def test_a_quick_sign_in_session_refreshes_through_its_own_client(quick: Quick) -> None:
    """D-200: the refresh grant goes to the client that issued the tokens, and is accepted."""
    quick.enrol("tech@showcase.test")
    async with quick.client() as client:
        assert (await _sign_in(quick, client, "technician")).status_code == 200
        quick.clock.advance(timedelta(seconds=quick.idp.access_lifetime + 5))
        me = await client.get("/api/v1/auth/me")
        assert me.status_code == 200, me.text
        assert len(quick.idp.refreshed_with) == 1  # refreshed, by the quick-sign-in client
        assert len(quick.idp.spent_refresh_tokens) == 1
        out = await client.post(
            "/api/v1/auth/logout",
            headers={"X-CSRF-Token": me.json()["csrf_token"], "Origin": LOCAL},
        )
        assert out.status_code in {200, 204}, out.text
    assert quick.idp.ended_by == [QUICK_CLIENT]


async def test_with_the_dev_setting_off_a_quick_sign_in_session_is_never_refreshed(
    quick: Quick,
) -> None:
    """D-200: its tokens are accepted only while the dev setting is on; off, the session ends."""
    quick.enrol("tech@showcase.test")
    async with quick.client() as client:
        assert (await _sign_in(quick, client, "technician")).status_code == 200
        on: AuthService = quick.app.state.auth
        off = AuthService(
            settings=on.settings.model_copy(update={"dev_quick_sign_in": False}),
            store=on.store,
            oidc=on.oidc,
            database=on.database,
            clock=quick.clock,
            cookie_name=on.cookie_name,
        )
        quick.app.state.auth = off
        quick.app.state.session_resolver = off.resolve
        quick.clock.advance(timedelta(seconds=quick.idp.access_lifetime + 5))
        assert (await client.get("/api/v1/auth/me")).status_code == 401
    assert quick.idp.refreshed_with == []  # never sent to the console's client, nor the quick one


async def test_the_console_client_is_never_asked_for_a_password_grant(quick: Quick) -> None:
    """D-200: even a Keycloak whose console allowed it never sees the console's password grant."""
    quick.idp.password_grant_clients = {"supportx-console", "supportx-portal", QUICK_CLIENT}
    quick.enrol("lead@showcase.test")
    quick.enrol("requester@showcase.test", roles=("requester",))
    async with quick.client() as client:
        assert (await _sign_in(quick, client, "lead")).status_code == 200
        assert (await _sign_in(quick, client, "requester")).status_code == 200  # a portal persona
    assert {g["client_id"] for g in quick.idp.password_grants} == {QUICK_CLIENT}


async def test_without_its_client_secret_it_says_not_set_up(
    migrated_db: ThrowawayDatabase, quick: Quick
) -> None:
    settings = _settings(
        migrated_db, dev_quick_sign_in_client_secret=None, qa_tenant_ids=[quick.showcase]
    )
    app, idp, clock = await _start(settings)
    async with app.router.lifespan_context(app):
        app.state.auth = AuthService(
            settings=settings,
            store=SessionStore(MemoryKeyValue(), SessionCipher("x" * 40)),
            oidc=OidcClient(ISSUER, idp.client()),
            database=app.state.db,
            clock=clock,
            cookie_name=cookie_name(settings),
        )
        async with AsyncClient(transport=ASGITransport(app=app), base_url=LOCAL) as client:
            refused = await client.post(
                SIGN_IN, json={"persona": "admin"}, headers={"Origin": LOCAL}
            )
    assert refused.status_code == 503
    assert refused.json()["code"] == "quick_sign_in_not_configured"
    assert idp.password_grants == []


async def test_a_code_is_never_sent_twice_and_the_third_waits(quick: Quick) -> None:
    quick.enrol("tech@showcase.test")
    async with quick.client() as client:
        assert (await _sign_in(quick, client, "technician")).status_code == 200
        assert (await _sign_in(quick, client, "technician")).status_code == 200
        codes = [g["totp"] for g in quick.idp.password_grants]
        assert len(set(codes)) == 2  # the next step's code the second time
        third = await _sign_in(quick, client, "technician")
        assert third.status_code == 409
        assert third.json()["code"] == "quick_sign_in_wait"
        assert len(quick.idp.password_grants) == 2  # never a guess toward the brute-force lock


async def test_keycloak_refusing_is_a_named_reason_never_a_500(quick: Quick) -> None:
    user = quick.enrol("lead@showcase.test")
    quick.idp.passwords["lead@showcase.test"] = (user, "not-the-seed-password", None)
    async with quick.client() as client:
        refused = await _sign_in(quick, client, "lead")
    assert refused.status_code == 403
    assert refused.json()["code"] == "quick_sign_in_refused"
    assert refused.json()["params"] == {"reason": "credentials_refused"}
    assert PASSWORD not in refused.text
    assert TOTP_KEY not in refused.text


async def test_a_policy_refusal_after_keycloak_said_yes_is_logged_and_its_session_ended(
    quick: Quick, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The shared stack's lone `mfa_not_used` (2026-12-03) left no reason anywhere: a quick
    sign-in has no sign-in attempt to log against. Now the code, the token's methods and the roles
    are logged, and the Keycloak session Keycloak opened is ended, not left behind."""

    async def refuse(*_args: object, **_kwargs: object) -> None:
        raise PermissionDenied(code="mfa_not_used")

    monkeypatch.setattr(AuthService, "_new_session", refuse)
    quick.enrol("lead@showcase.test")
    with structlog.testing.capture_logs() as logs:
        async with quick.client() as client:
            refused = await _sign_in(quick, client, "lead")
    assert refused.status_code == 403
    assert refused.json()["code"] == "mfa_not_used"
    [line] = [entry for entry in logs if entry["event"] == "quick_sign_in_refused"]
    assert (line["persona"], line["reason"]) == ("lead", "mfa_not_used")
    assert line["roles"] == ["technician"]
    assert "amr" in line
    assert PASSWORD not in json.dumps(logs, default=str)
    assert TOTP_KEY not in json.dumps(logs, default=str)
    assert quick.idp.ended_sessions  # Keycloak's session too
    assert quick.idp.ended_by == [QUICK_CLIENT]


async def test_only_the_showcase_tenant(quick: Quick) -> None:
    quick.enrol("approver@showcase.test", tenant=quick.other, roles=("requester",))
    async with quick.client() as client:
        refused = await _sign_in(quick, client, "approver")
    assert refused.status_code == 403
    assert refused.json()["params"] == {"reason": "not_showcase"}
    assert quick.idp.ended_sessions  # the Keycloak session it got is ended


async def test_the_new_starter_gets_keycloaks_set_up_link_and_no_session(quick: Quick) -> None:
    """QA10: Keycloak's own action link to the two-step set-up, mailed; nobody is signed in."""
    from tests.db.test_identity_api import FakeAdmin  # noqa: PLC0415 - the shared in-memory admin

    admin = FakeAdmin()
    account = KeycloakUser(
        id="kc-new", email="newstarter@showcase.test", enabled=True, has_password=True
    )
    admin.accounts[account.id] = account
    quick.app.state.identity_admin = admin
    async with quick.client() as client:
        done = await _sign_in(quick, client, "new_starter")
        assert done.status_code == 200, done.text
        assert done.json() == {
            "redirect_to": None,
            "setup_link_sent_to": "newstarter@showcase.test",
        }
        assert (await client.get("/api/v1/auth/me")).status_code == 401  # no session made
    assert admin.emails == [("kc-new", ["CONFIGURE_TOTP"], 15 * 60)]
    assert quick.idp.password_grants == []
    audited = await _audit(quick.db, quick.showcase)
    details = [json.loads(r["details"]) for r in audited]
    assert {"persona": "new_starter", "setup_link": True} in details


async def test_a_new_starter_not_seeded_in_keycloak_is_not_found(quick: Quick) -> None:
    from tests.db.test_identity_api import FakeAdmin  # noqa: PLC0415 - the shared in-memory admin

    admin = FakeAdmin()  # no account for newstarter@showcase.test
    quick.app.state.identity_admin = admin
    async with quick.client() as client:
        missing = await _sign_in(quick, client, "new_starter")
    assert missing.status_code == 404
    assert admin.emails == []


async def test_the_new_starter_needs_the_identity_admin(quick: Quick) -> None:
    quick.app.state.identity_admin = None
    async with quick.client() as client:
        refused = await _sign_in(quick, client, "new_starter")
    assert refused.status_code == 503


@pytest.mark.parametrize(
    ("base", "headers"),
    [
        ("http://console.test", {"Origin": "http://console.test"}),  # not a localhost Host
        (LOCAL, {"Origin": LOCAL, "X-Forwarded-For": "203.0.113.9"}),  # forwarded from outside
        (LOCAL, {}),  # no Origin: another site's form could post here
        (LOCAL, {"Origin": "http://evil.example"}),
        # A tunnel or proxy saying where it really came from (lane C's review).
        (LOCAL, {"Origin": LOCAL, "X-Real-IP": "203.0.113.9"}),
        (LOCAL, {"Origin": LOCAL, "CF-Connecting-IP": "203.0.113.9"}),
        (LOCAL, {"Origin": LOCAL, "True-Client-IP": "203.0.113.9"}),
        (LOCAL, {"Origin": LOCAL, "X-Original-Forwarded-For": "203.0.113.9"}),
        (LOCAL, {"Origin": LOCAL, "X-Forwarded-Host": "abc.tunnel.example"}),
    ],
)
async def test_anything_not_local_finds_nothing(
    quick: Quick, base: str, headers: dict[str, str]
) -> None:
    quick.enrol("admin@showcase.test")
    async with quick.client(base) as client:
        answered = await client.post(SIGN_IN, json={"persona": "admin"}, headers=headers)
    assert answered.status_code == 404
    assert quick.idp.password_grants == []


async def test_switched_off_it_does_not_exist(migrated_db: ThrowawayDatabase) -> None:
    app = build_app(_settings(migrated_db, dev_quick_sign_in=False))
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url=LOCAL) as client,
    ):
        assert (await client.get(PERSONAS)).status_code == 404
        assert (
            await client.post(SIGN_IN, json={"persona": "admin"}, headers={"Origin": LOCAL})
        ).status_code == 404
    paths = app.openapi()["paths"]
    assert not [p for p in paths if "/auth/dev" in p]


async def test_no_audit_entry_means_no_session(
    quick: Quick, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every quick sign-in is audited: if the entry can't be written, the session is ended."""
    from app.modules.identity_access.bff import quick as route  # noqa: PLC0415 - this test only

    async def broken(*args: object, **kwargs: object) -> None:
        del args, kwargs
        msg = "audit down"
        raise RuntimeError(msg)

    monkeypatch.setattr(route, "record_alone", broken)
    quick.enrol("requester@showcase.test", roles=("requester",))
    async with quick.client() as client:
        refused = await _sign_in(quick, client, "requester")
        assert refused.status_code == 503
        assert (await client.get("/api/v1/auth/me")).status_code == 401
    assert quick.idp.ended_sessions  # Keycloak's session too


async def test_a_quick_sign_in_counts_as_a_recent_sign_in_for_ten_minutes(quick: Quick) -> None:
    """F2 (lane A's QA, 2026-12-08): the password grant's token has no auth_time (as Keycloak's
    has none), yet the persona just proved who they are: recent auth passes, then lapses."""
    quick.enrol("admin@showcase.test", roles=("tenant_admin", "technician"))
    async with quick.client() as client:
        assert (await _sign_in(quick, client, "admin")).status_code == 200
        me = (await client.get("/api/v1/auth/me")).json()

        async def guarded() -> Response:
            rules = await client.get("/api/v1/identity/network-rules")
            assert rules.status_code == 200, rules.text
            return await client.put(
                "/api/v1/identity/network-rules",
                json={"console_ip_allow": [], "portal_ip_allow": [], "api_ip_allow": []},
                headers={
                    "X-CSRF-Token": me["csrf_token"],
                    "Origin": LOCAL,
                    "If-Match": f'"{rules.json()["version"]}"',
                },
            )

        fresh = await guarded()
        assert fresh.status_code == 200, fresh.text
        quick.clock.advance(timedelta(minutes=11))
        stale = await guarded()
        assert (stale.status_code, stale.json()["code"]) == (403, "reauth_required")


async def test_the_mfa_rules_judge_the_token_as_keycloak_sent_it(
    quick: Quick, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lane C's #832 review: the substitute sign-in time is the session's only. The MFA rules
    (a factor set up during this sign-in, a factor added beside another) still see no auth_time,
    exactly as before F2, so a factor made a minute earlier is never taken for this sign-in's."""
    seen: list[int | None] = []
    original = AuthService._new_session  # noqa: SLF001 - wrapped, not replaced

    async def watched(self: AuthService, identity: Any, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        seen.append(identity.auth_time)
        return await original(self, identity, *args, **kwargs)

    monkeypatch.setattr(AuthService, "_new_session", watched)
    quick.enrol("admin@showcase.test", roles=("tenant_admin", "technician"))
    async with quick.client() as client:
        assert (await _sign_in(quick, client, "admin")).status_code == 200
    assert seen == [None]


SHOWCASE_PORTAL = "http://showcase.localhost:5174"


async def test_the_showcase_host_signs_in_its_personas_and_lands_there(quick: Quick) -> None:
    """F5 (lane A's QA): PRT-032's preview opens the portal on the tenant host, so quick sign-in
    answers there too and the browser lands on that host, where its cookie is."""
    quick.enrol("admin@showcase.test", roles=("tenant_admin", "technician"))
    async with quick.client(SHOWCASE_PORTAL) as client:
        assert (await client.get(PERSONAS)).status_code == 200
        done = await client.post(
            SIGN_IN, json={"persona": "admin"}, headers={"Origin": SHOWCASE_PORTAL}
        )
        assert done.status_code == 200, done.text
        # The admin is a console persona: the console's port, on the showcase host.
        assert done.json()["redirect_to"].startswith("http://showcase.localhost:5173/")
        assert (await client.get("/api/v1/auth/me")).status_code == 200


@pytest.mark.parametrize(
    ("base", "headers"),
    [
        # Another tenant's host has no personas: nothing answers.
        ("http://demo.localhost:5173", {"Origin": "http://demo.localhost:5173"}),
        # The showcase host still needs the page on that same address (sign-in CSRF).
        (SHOWCASE_PORTAL, {"Origin": "http://localhost:5174"}),
        (SHOWCASE_PORTAL, {"Origin": SHOWCASE_PORTAL, "X-Forwarded-Host": "demo.localhost"}),
    ],
)
async def test_other_tenant_hosts_and_cross_host_posts_find_nothing(
    quick: Quick, base: str, headers: dict[str, str]
) -> None:
    quick.enrol("admin@showcase.test")
    async with quick.client(base) as client:
        answered = await client.post(SIGN_IN, json={"persona": "admin"}, headers=headers)
    assert answered.status_code == 404
    assert quick.idp.password_grants == []


async def test_a_tenant_switched_off_offers_no_persona_and_signs_none_in(quick: Quick) -> None:
    """D-245 (the coordinator's condition a): switched off, the page has no button at all."""
    quick.enrol("admin@showcase.test", roles=("tenant_admin", "technician"))
    await _switch(quick.db, quick.showcase, on=False)
    try:
        async with quick.client() as client:
            assert (await client.get(PERSONAS)).status_code == 404
            assert (await _sign_in(quick, client, "admin")).status_code == 404
        assert quick.idp.password_grants == []  # Keycloak never asked
    finally:
        await _switch(quick.db, quick.showcase, on=True)


async def test_a_tenant_off_the_qa_list_offers_nothing_whatever_its_switch(
    migrated_db: ThrowawayDatabase, quick: Quick
) -> None:
    """D-245: the list is by ID; a switch left on for a tenant taken off the list does nothing."""
    app = build_app(_settings(migrated_db, qa_tenant_ids=[quick.other]))
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url=LOCAL) as client,
    ):
        assert (await client.get(PERSONAS)).status_code == 404


async def test_switching_off_ends_open_quick_sessions_at_their_next_request(quick: Quick) -> None:
    """Lane C's #1085 review: a rehearsal's open persona session ends when the tenant is off."""
    quick.enrol("admin@showcase.test", roles=("tenant_admin", "technician"))
    try:
        async with quick.client() as client:
            assert (await _sign_in(quick, client, "admin")).status_code == 200
            assert (await client.get("/api/v1/auth/me")).status_code == 200
            await _switch(quick.db, quick.showcase, on=False)
            gone = await client.get("/api/v1/auth/me")
            assert gone.status_code == 401, gone.text
    finally:
        await _switch(quick.db, quick.showcase, on=True)


async def test_the_switch_off_ends_and_counts_only_quick_sign_in_sessions(quick: Quick) -> None:
    quick.enrol("admin@showcase.test", roles=("tenant_admin", "technician"))
    auth: AuthService = quick.app.state.auth
    async with quick.client() as client:
        assert (await _sign_in(quick, client, "admin")).status_code == 200
        me = await client.get("/api/v1/auth/me")
        user_id = uuid.UUID(me.json()["user"]["id"])
        other = uuid.uuid4()  # someone with no session: counts nothing
        assert await auth.end_quick_sign_in_sessions(quick.showcase, [user_id, other]) == 1
        assert (await client.get("/api/v1/auth/me")).status_code == 401
        assert await auth.end_quick_sign_in_sessions(quick.showcase, [user_id]) == 0
