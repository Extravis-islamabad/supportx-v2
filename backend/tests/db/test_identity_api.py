"""Sign-in settings and single sign-on over HTTP (WP-039 session 1; ADR-036; D-094).

Real PostgreSQL (throwaway database, RLS on); the session is faked by headers as in the other API
tests, Keycloak's admin API by `FakeAdmin` (the real one is proved in
tests/integration/test_keycloak_admin.py), and the provider's discovery document by a patched
fetch. Each test names the requirement or rule it proves.
"""

import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.core.database import Database, create_engine
from app.core.tenancy import SESSION_RESOLVER_STATE, TenantContext
from app.main import create_app
from app.modules.identity_access.domain.identity import Identity, Membership
from app.modules.identity_access.infra.crypto import SessionCipher
from app.modules.identity_access.infra.fetch import FetchError
from app.modules.identity_access.infra.keycloak_admin import (
    Credential,
    IdentityAdminRefused,
    IdentityAdminUnavailable,
    KeycloakUser,
    LoginEvent,
    Organization,
)
from app.modules.identity_access.infra.store import SessionStore
from app.modules.identity_access.service import password_policy, password_reset
from app.modules.identity_access.service import sso as sso_service
from app.modules.identity_access.service.identity_settings import (
    DEFAULTS,
    MOBILE_FIELDS,
    STATE_FIELDS,
)
from app.modules.identity_access.service.users import provision_user
from app.modules.identity_access.tests.fake_idp import MemoryKeyValue
from app.shared.egress import Allowance
from conftest import make_settings
from tests.db.test_access_api import Org, fake_session, make_org
from tooling.db_testing import ThrowawayDatabase

pytestmark = pytest.mark.db

ISSUER = "https://login.example.test/acme/v2.0"


@dataclass
class FakeAdmin:
    """Keycloak's admin API in memory: organizations, providers, links, mappers, domains."""

    orgs: dict[str, Organization] = field(default_factory=dict)  # by tenant ID
    providers: dict[str, dict[str, Any]] = field(default_factory=dict)
    links: dict[str, set[str]] = field(default_factory=dict)
    mapper_sets: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    # S5c: the providers whose group attributes were cleared.
    cleared_groups: list[str] = field(default_factory=list)
    # S5c: the order of mapper changes, group clears and deletes (lane C's #632 review).
    steps: list[tuple[str, str, bool]] = field(default_factory=list)
    attributes: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    # S5c-1b: each sign-in's read-and-clear of a provider's group attributes (user, names).
    took: list[tuple[str, tuple[str, ...]]] = field(default_factory=list)
    fail_take: bool = False  # S5c-1b: the admin API failing at the read-and-clear
    events: list[LoginEvent] = field(default_factory=list)
    logged_out: list[str] = field(default_factory=list)
    drops_secret: bool = False  # a Keycloak that loses the secret on an update (read-back test)

    accounts: dict[str, KeycloakUser] = field(default_factory=dict)  # by id
    enabled: dict[str, bool] = field(default_factory=dict)  # by id: the last set_enabled
    usernames: dict[str, str] = field(default_factory=dict)  # generated login -> address
    temporary_passwords: set[str] = field(default_factory=set)  # account IDs
    members: dict[str, set[str]] = field(default_factory=dict)  # org id -> user ids
    account_attributes: dict[str, dict[str, str]] = field(default_factory=dict)
    passwords_set: list[str] = field(default_factory=list)  # account IDs (never the password)
    verified: dict[str, bool] = field(default_factory=dict)  # e-mail -> emailVerified at create
    emails: list[tuple[str, list[str], int]] = field(default_factory=list)
    required: dict[str, list[str]] = field(default_factory=dict)
    without_default_roles: set[str] = field(default_factory=set)  # account IDs (support accounts)
    names: dict[str, tuple[str, str]] = field(default_factory=dict)  # account ID -> first, last
    # Keycloak user id -> its credentials (WP-039 session 3: MFA).
    credentials_of: dict[str, list[Credential]] = field(default_factory=dict)

    async def close(self) -> None:
        return None

    async def find_user(self, email: str) -> KeycloakUser | None:
        return next((a for a in self.accounts.values() if a.email == email.lower()), None)

    async def create_user(
        self,
        *,
        email: str | None,
        first_name: str,
        last_name: str,
        locale: str,
        email_verified: bool = True,
        username: str | None = None,
    ) -> str:
        address = (email or "").lower()
        if username is not None:
            self.usernames[username] = address  # a generated login (vendor support, D-177)
        if address:
            self.verified[address] = email_verified
        # Fresh IDs like Keycloak's: an account made again after a delete is a new one.
        account = KeycloakUser(
            id=f"kc-{uuid.uuid4().hex[:8]}", email=address, enabled=True, has_password=False
        )
        self.accounts[account.id] = account
        self.account_attributes[account.id] = {"locale": locale}
        self.names[account.id] = (first_name, last_name)
        return account.id

    async def delete_user(self, user_id: str) -> None:
        self.accounts.pop(user_id, None)

    async def set_enabled(self, user_id: str, *, enabled: bool) -> None:
        self.enabled[user_id] = enabled

    async def add_member(self, organization_id: str, user_id: str) -> None:
        self.members.setdefault(organization_id, set()).add(user_id)

    async def remove_member(self, organization_id: str, user_id: str) -> None:
        self.members.setdefault(organization_id, set()).discard(user_id)

    async def set_attributes(self, user_id: str, values: dict[str, str]) -> None:
        self.account_attributes.setdefault(user_id, {}).update(values)

    async def send_actions_email(
        self, user_id: str, actions: list[str], lifespan_seconds: int
    ) -> None:
        self.emails.append((user_id, actions, lifespan_seconds))

    async def drop_default_roles(self, user_id: str) -> None:
        self.without_default_roles.add(user_id)

    async def require_actions(self, user_id: str, actions: list[str]) -> None:
        self.required[user_id] = actions

    async def clear_actions(self, user_id: str, actions: list[str]) -> None:
        self.required[user_id] = [a for a in self.required.get(user_id, []) if a not in actions]

    async def set_password(self, user_id: str, password: str, *, temporary: bool = False) -> None:
        """Keycloak's policy, as far as a test needs it: 12 characters at least."""
        if len(password) < 12:
            raise IdentityAdminRefused(400, "invalidPasswordMinLengthMessage")
        self.passwords_set.append(user_id)
        if temporary:
            self.temporary_passwords.add(user_id)
        account = self.accounts.get(user_id)
        if account is not None:
            self.accounts[user_id] = replace(account, has_password=True)

    async def credentials(self, user_id: str) -> list[Credential]:
        return list(self.credentials_of.get(user_id, []))

    async def delete_credential(self, user_id: str, credential_id: str) -> None:
        self.credentials_of[user_id] = [
            c for c in self.credentials_of.get(user_id, []) if c.id != credential_id
        ]

    async def member_tenants(self, user_id: str) -> list[str]:
        return [
            tenant
            for tenant, org in self.orgs.items()
            if user_id in self.members.get(org.id, set())
        ]

    def add_org(self, tenant: uuid.UUID, slug: str, domains: tuple[str, ...] = ()) -> None:
        raw = {"id": f"org-{slug}", "alias": slug, "domains": [{"name": d} for d in domains]}
        self.orgs[str(tenant)] = Organization(f"org-{slug}", slug, slug, domains, raw)
        self.links[f"org-{slug}"] = set()

    async def organization(self, slug: str, tenant_id: str) -> Organization | None:
        found = self.orgs.get(tenant_id)
        return found if found is not None and found.alias == slug else None

    async def set_organization_domains(
        self, organization: Organization, domains: list[dict[str, Any]]
    ) -> None:
        names = [d["name"] for d in domains]
        for tenant, other in self.orgs.items():
            if other.id != organization.id and set(other.domains) & set(names):
                raise IdentityAdminRefused(409, "domain in use")
            if other.id == organization.id:
                raw = {**other.raw, "domains": domains}
                self.orgs[tenant] = replace(other, domains=tuple(names), raw=raw)

    async def provider(self, alias: str) -> dict[str, Any] | None:
        found = self.providers.get(alias)
        if found is None:
            return None
        masked = dict(found["config"])
        if "clientSecret" in masked:
            masked["clientSecret"] = "**********"
        return {**found, "config": masked}

    async def create_provider(self, representation: dict[str, Any]) -> None:
        if representation["alias"] in self.providers:
            raise IdentityAdminRefused(409, "exists")
        self.providers[representation["alias"]] = representation

    async def update_provider(self, alias: str, representation: dict[str, Any]) -> None:
        # As Keycloak 26.8.1 does (#655 run 5): the masked secret keeps the stored one; a
        # representation with no secret at all drops it. `drops_secret` simulates a Keycloak
        # that loses it anyway, for the read-back.
        secret = self.providers[alias]["config"].get("clientSecret")
        config = dict(representation["config"])
        if config.get("clientSecret") == "**********":
            config["clientSecret"] = secret
        if self.drops_secret:
            config.pop("clientSecret", None)
        self.providers[alias] = {**representation, "config": config}

    async def delete_provider(self, alias: str) -> None:
        self.steps.append(("delete", alias, False))
        self.providers.pop(alias, None)
        for links in self.links.values():
            links.discard(alias)

    async def link_provider(self, organization_id: str, alias: str) -> None:
        self.links[organization_id].add(alias)

    async def linked_providers(self, organization_id: str) -> list[str]:
        return sorted(self.links[organization_id])

    async def replace_mappers(self, alias: str, mappers: list[dict[str, Any]]) -> None:
        self.mapper_sets[alias] = mappers
        importing = any(
            str(m.get("config", {}).get("user.attribute", "")).startswith("sx_groups")
            for m in mappers
        )
        self.steps.append(("mappers", alias, importing))

    async def clear_group_attributes(self, alias: str) -> int:
        self.steps.append(("clear", alias, False))
        self.cleared_groups.append(alias)
        return 0

    async def parse_saml_metadata(self, metadata: str) -> dict[str, str]:
        if "<EntityDescriptor" not in metadata:
            raise IdentityAdminRefused(400, "unreadable")
        found: dict[str, str] = json.loads(metadata.split("<!--", 1)[1].split("-->", 1)[0])
        return found

    async def logout_user(self, user_id: str) -> None:
        self.logged_out.append(user_id)

    async def user_attributes(self, user_id: str) -> dict[str, list[str]]:
        return self.attributes.get(user_id, {})

    async def take_attributes(self, user_id: str, names: tuple[str, ...]) -> dict[str, list[str]]:
        if self.fail_take:
            raise IdentityAdminUnavailable
        mine = self.attributes.get(user_id, {})
        held = {n: mine.pop(n) for n in names if n in mine}
        self.took.append((user_id, names))
        return held

    async def login_events(
        self, types: list[str], since_ms: int, user_id: str | None = None
    ) -> list[LoginEvent]:
        del user_id
        return [e for e in self.events if e.type in types and e.time_ms >= since_ms]


DISCOVERY = {
    "issuer": ISSUER,
    "authorization_endpoint": f"{ISSUER}/authorize",
    "token_endpoint": f"{ISSUER}/token",
    "jwks_uri": f"{ISSUER}/keys",
}


@dataclass
class World:
    client: AsyncClient
    db: ThrowawayDatabase
    a: Org
    b: Org
    app: FastAPI
    admin: FakeAdmin
    accepted_secrets: set[str]

    async def call(
        self,
        method: str,
        path: str,
        org: Org,
        user: uuid.UUID | None = None,
        **kw: Any,  # noqa: ANN401 - httpx request options
    ) -> httpx.Response:
        headers = {
            "X-Test-Tenant": str(org.tenant),
            "X-Test-User": str(user or org.admin),
            **kw.pop("headers", {}),
        }
        return await self.client.request(method, f"/api/v1{path}", headers=headers, **kw)

    async def add_oidc(self, org: Org, **body: Any) -> httpx.Response:  # noqa: ANN401
        values = {
            "preset": "entra",
            "display_name": "Acme Entra ID",
            "domains": ["acme.test"],
            "issuer": ISSUER,
            "client_id": "supportx",
            "client_secret": "right-secret",
            **body,
        }
        return await self.call(
            "POST",
            "/identity/sso",
            org,
            json=values,
            headers={"Idempotency-Key": str(uuid.uuid4())},
        )


@pytest_asyncio.fixture
async def world(
    migrated_db: ThrowawayDatabase, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[World]:
    accepted = {"right-secret"}

    async def fetch(url: str, *, allowance: Allowance, tenant_id: object = None) -> str:
        del allowance, tenant_id
        if url == f"{ISSUER}/.well-known/openid-configuration":
            return json.dumps(DISCOVERY)
        missing = "unreachable"
        raise FetchError(missing)

    async def client_check(
        token_url: str,
        client_id: str,
        secret: str,
        *,
        allowance: Allowance,
        tenant_id: object = None,
    ) -> bool:
        del token_url, client_id, allowance, tenant_id
        return secret in accepted

    monkeypatch.setattr(sso_service, "fetch_document", fetch)
    monkeypatch.setattr(sso_service, "client_accepted", client_check)
    # Outgoing mail set up (it feeds Keycloak's e-mails too): invitations go by e-mail. The
    # copied-link tests (test_invite_links.py) turn it off (REQ-SEC-021).
    app: FastAPI = create_app(
        make_settings(
            database_url=migrated_db.app_url,
            mail_smtp_host="mail.test",
            mail_from_address="support@acme.test",
        )
    )
    async with app.router.lifespan_context(app):
        setattr(app.state, SESSION_RESOLVER_STATE, fake_session)
        admin = FakeAdmin()
        app.state.identity_admin = admin
        a = await make_org(migrated_db, "Alpha")
        b = await make_org(migrated_db, "Beta")
        for org in (a, b):
            slug = await _slug(migrated_db, org.tenant)
            admin.add_org(org.tenant, slug, (f"{slug}.test",))
        transport = ASGITransport(app=app, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            yield World(client, migrated_db, a, b, app, admin, accepted)


async def _slug(db: ThrowawayDatabase, tenant: uuid.UUID) -> str:
    conn = await asyncpg.connect(db.admin_url)
    try:
        return str(await conn.fetchval("SELECT slug FROM tenants WHERE id = $1", tenant))
    finally:
        await conn.close()


async def _admin_rows(db: ThrowawayDatabase, sql: str, *args: Any) -> list[asyncpg.Record]:  # noqa: ANN401
    conn = await asyncpg.connect(db.admin_url)
    try:
        return await conn.fetch(sql, *args)
    finally:
        await conn.close()


# --- tenant isolation (CLAUDE.md rule a) ------------------------------------------------------


async def test_new_tables_are_tenant_isolated(world: World) -> None:
    for org in (world.a, world.b):
        saved = await world.call(
            "PUT",
            "/identity/settings",
            org,
            json={**_settings_body(), "create_people_on_sign_in": False},
            headers={"If-Match": '"0"'},
        )
        assert saved.status_code == 200, saved.text
        slug = world.admin.orgs[str(org.tenant)].alias
        added = await world.add_oidc(org, domains=[f"sso.{slug}.test"])
        assert added.status_code == 201, added.text
    intruders = {
        "identity_settings": ("INSERT INTO identity_settings (tenant_id) VALUES ($1)", ()),
        "sso_providers": (
            (
                "INSERT INTO sso_providers (id, tenant_id, alias, protocol, preset, display_name)"
                " VALUES ($2, $1, 'sx-x', 'oidc', 'oidc', 'X')"
            ),
            (uuid.uuid4(),),
        ),
    }
    conn = await asyncpg.connect(world.db.app_direct_url)
    try:
        for table, (insert, extra) in intruders.items():
            async with conn.transaction():
                await conn.execute(f"SET LOCAL app.tenant_id = '{world.a.tenant}'")
                rows = await conn.fetch(f"SELECT tenant_id FROM {table}")  # noqa: S608 - fixed names
                assert {r["tenant_id"] for r in rows} == {world.a.tenant}, table
            # Tenant A cannot write a row for tenant B (the policy's WITH CHECK).
            async with conn.transaction():
                await conn.execute(f"SET LOCAL app.tenant_id = '{world.a.tenant}'")
                with pytest.raises(asyncpg.InsufficientPrivilegeError):
                    await conn.execute(insert, world.b.tenant, *extra)
    finally:
        await conn.close()


# --- settings (REQ-SEC-013, REQ-SEC-017, REQ-SEC-029) ---------------------------------------------


def _settings_body(**changes: Any) -> dict[str, Any]:  # noqa: ANN401
    body = {name: getattr(DEFAULTS, name) for name in DEFAULTS.__dataclass_fields__}
    # The mobile app's fields have their own endpoint (S6b): the general save refuses them.
    for name in (*STATE_FIELDS, *MOBILE_FIELDS):
        body.pop(name)
    return body | changes


async def test_settings_start_at_the_appendix_a_defaults_and_save_with_if_match(
    world: World,
) -> None:
    found = await world.call("GET", "/identity/settings", world.a)
    assert found.status_code == 200
    assert found.json() == {
        **_settings_body(),
        **{name: getattr(DEFAULTS, name) for name in MOBILE_FIELDS},  # read here, saved apart
        "version": 0,
        "password_policy_editable": True,
        "password_policy_state": "default",
        "password_policy_error": None,
    }
    assert found.json()["console_idle_seconds"] == 3600  # 60 minutes (Appendix A)
    saved = await world.call(
        "PUT",
        "/identity/settings",
        world.a,
        json=_settings_body(portal_idle_seconds=900),
        headers={"If-Match": '"0"'},
    )
    assert saved.status_code == 200, saved.text
    assert (saved.json()["portal_idle_seconds"], saved.json()["version"]) == (900, 1)
    assert saved.headers["ETag"] == '"1"'
    stale = await world.call(
        "PUT",
        "/identity/settings",
        world.a,
        json=_settings_body(portal_idle_seconds=600),
        headers={"If-Match": '"0"'},
    )
    assert stale.status_code == 409
    # Audited with before and after (D-089 D7), and an event through the outbox (rule b).
    entries = await _admin_rows(
        world.db,
        "SELECT details FROM audit_entries WHERE tenant_id = $1 AND action = $2",
        world.a.tenant,
        "identity.settings_changed",
    )
    details = json.loads(entries[0]["details"])
    assert details["changed_fields"] == ["portal_idle_seconds"]
    assert (details["portal_idle_seconds.before"], details["portal_idle_seconds.after"]) == (
        1800,
        900,
    )
    events = await _admin_rows(
        world.db,
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1 AND event_type = $2",
        world.a.tenant,
        "identity_access.identity_settings.changed",
    )
    assert len(events) == 1


async def test_out_of_range_timeouts_are_refused_at_the_field_with_the_limit(world: World) -> None:
    refused = await world.call(
        "PUT",
        "/identity/settings",
        world.a,
        json=_settings_body(console_idle_seconds=60, portal_absolute_seconds=40 * 86400),
        headers={"If-Match": '"0"'},
    )
    assert refused.status_code == 422
    errors = {e["field"]: e for e in refused.json()["errors"]}
    assert errors["console_idle_seconds"]["code"] == "session_idle_out_of_range"
    assert errors["console_idle_seconds"]["params"] == {"min": 5, "max": 1440}
    assert errors["portal_absolute_seconds"]["params"] == {"max": 720}  # 30 days, in hours


async def test_only_identity_managers_see_or_change_sign_in_settings(world: World) -> None:
    for method, path in (("GET", "/identity/settings"), ("GET", "/identity/sso")):
        assert (await world.call(method, path, world.a, world.a.tech)).status_code == 403
    put = await world.call(
        "PUT",
        "/identity/settings",
        world.a,
        world.a.tech,
        json=_settings_body(),
        headers={"If-Match": '"0"'},
    )
    assert put.status_code == 403


async def test_people_creation_off_refuses_unknown_people_but_lets_known_ones_in(
    world: World,
) -> None:
    """REQ-SEC-013 AC3: with automatic creation off, only people the tenant knows sign in."""
    saved = await world.call(
        "PUT",
        "/identity/settings",
        world.a,
        json=_settings_body(create_people_on_sign_in=False),
        headers={"If-Match": '"0"'},
    )
    assert saved.status_code == 200
    from app.core.database import Database, create_engine  # noqa: PLC0415 - this test only
    from app.core.errors import PermissionDenied  # noqa: PLC0415
    from app.modules.identity_access.domain.identity import Identity  # noqa: PLC0415

    database = Database(create_engine(world.db.app_url, application_name="test"))
    stranger = Identity(
        subject="sub-stranger",
        email="stranger@acme.test",
        display_name="Stranger",
        locale="en",
        roles=(),
        memberships=(),
        keycloak_session_id=None,
    )
    with pytest.raises(PermissionDenied) as refused:
        await provision_user(
            database, world.a.tenant, stranger, datetime.now(UTC), client="console", reason="login"
        )
    assert refused.value.instance_code == "sign_in_unknown_person"
    # Beta still creates people (its own setting), with Beta's portal limits.
    created = await provision_user(
        database, world.b.tenant, stranger, datetime.now(UTC), client="portal", reason="login"
    )
    assert (created.session_idle_seconds, created.session_absolute_seconds) == (1800, 43200)


async def test_department_and_site_from_sso_are_applied_on_first_sign_in(world: World) -> None:
    """REQ-SEC-007 AC3 (D-089 D6): matched by name or code, never created."""
    department = await world.call(
        "POST", "/organization/departments", world.a, json={"name": "Finance", "code": "fin"}
    )
    assert department.status_code == 201, department.text
    site = await world.call("POST", "/organization/sites", world.a, json={"name": "Karachi"})
    assert site.status_code == 201, site.text
    from app.core.database import Database, create_engine  # noqa: PLC0415 - this test only
    from app.modules.identity_access.domain.identity import Identity  # noqa: PLC0415

    async def directory(subject: str) -> dict[str, str | None]:
        return {"department": "FIN", "site": "karachi"} if subject == "sub-new" else {}

    database = Database(create_engine(world.db.app_url, application_name="test"))
    person = Identity("sub-new", "new@acme.test", "New Person", "en", (), (), None)
    created = await provision_user(
        database,
        world.a.tenant,
        person,
        datetime.now(UTC),
        client="console",
        reason="login",
        directory=directory,
    )
    rows = await _admin_rows(
        world.db, "SELECT department_id, site_id FROM users WHERE id = $1", created.user_id
    )
    assert str(rows[0]["department_id"]) == department.json()["id"]
    assert str(rows[0]["site_id"]) == site.json()["id"]


# --- single sign-on (REQ-SEC-007, REQ-SEC-008) ------------------------------------------------


async def test_an_oidc_set_up_is_saved_hidden_linked_and_without_its_secret(world: World) -> None:
    added = await world.add_oidc(world.a, mapping=None)
    assert added.status_code == 201, added.text
    body = added.json()
    assert (body["state"], body["protocol"], body["domains"]) == ("draft", "oidc", ["acme.test"])
    assert "right-secret" not in added.text
    alias = next(iter(world.admin.providers))
    provider = world.admin.providers[alias]
    slug = world.admin.orgs[str(world.a.tenant)].alias
    assert alias.startswith(f"sx-{slug}-")
    assert (provider["enabled"], provider["hideOnLogin"]) == (True, True)  # only the test uses it
    assert provider["config"]["clientSecret"] == "right-secret"  # Keycloak keeps it
    assert provider["config"]["authorizationUrl"] == DISCOVERY["authorization_endpoint"]
    org = world.admin.orgs[str(world.a.tenant)]
    routed = {d["name"]: d for d in org.raw["domains"]}["acme.test"]
    # Routed to the set-up, nobody sent there yet (draft).
    assert (routed["identityProviderAlias"], routed["autoRedirect"]) == (alias, False)
    assert alias in world.admin.links[org.id]
    assert set(org.domains) == {f"{slug}.test", "acme.test"}
    rows = await _admin_rows(world.db, "SELECT settings::text AS s FROM sso_providers")
    assert "right-secret" not in rows[0]["s"]
    assert body["redirect_uri"].endswith(f"/broker/{alias}/endpoint")


async def test_a_wrong_secret_or_issuer_is_refused_with_a_plain_reason(world: World) -> None:
    """REQ-SEC-007 AC1 / 008: the reason at the field; nothing left behind in Keycloak."""
    wrong = await world.add_oidc(world.a, client_secret="wrong-secret")
    assert wrong.status_code == 422
    assert wrong.json()["errors"][0] == {
        "field": "client_secret",
        "code": "sso_client_rejected",
        "message_key": "errors.field.sso_client_rejected",
        "params": {},
    }
    unknown = await world.add_oidc(world.a, issuer="https://nowhere.example.test")
    assert unknown.json()["errors"][0]["code"] == "sso_discovery_unreachable"
    assert world.admin.providers == {}


async def test_public_and_other_tenants_domains_cannot_be_claimed(world: World) -> None:
    public = await world.add_oidc(world.a, domains=["gmail.com"])
    assert public.json()["errors"][0]["code"] == "sso_domain_public"
    beta = world.admin.orgs[str(world.b.tenant)].alias
    taken = await world.add_oidc(world.a, domains=[f"{beta}.test"])  # Beta's own domain
    assert taken.status_code == 422
    assert taken.json()["errors"][0]["code"] == "sso_domain_taken"
    assert world.admin.providers == {}  # undone


async def test_switch_on_needs_a_passed_test_and_a_connection_change_needs_a_new_one(
    world: World,
) -> None:
    added = (await world.add_oidc(world.a)).json()
    path = f"/identity/sso/{added['id']}"
    refused = await world.call(
        "POST", f"{path}/switch-on", world.a, headers={"If-Match": f'"{added["version"]}"'}
    )
    assert (refused.status_code, refused.json()["code"]) == (409, "sso_not_tested")
    await _mark_tested(world, world.a, uuid.UUID(added["id"]))
    current = (await world.call("GET", path, world.a)).json()
    assert current["state"] == "tested"
    on = await world.call(
        "POST", f"{path}/switch-on", world.a, headers={"If-Match": f'"{current["version"]}"'}
    )
    assert on.status_code == 200, on.text
    alias = next(iter(world.admin.providers))
    assert world.admin.providers[alias]["hideOnLogin"] is False
    # An "on" set-up is switched off before its connection changes (no locked-out tenant).
    body = {
        "preset": "entra",
        "display_name": "Acme Entra ID",
        "domains": ["acme.test"],
        "issuer": ISSUER,
        "client_id": "another-client",
    }
    busy = await world.call(
        "PUT", path, world.a, json=body, headers={"If-Match": f'"{on.json()["version"]}"'}
    )
    assert (busy.status_code, busy.json()["code"]) == (409, "sso_switch_off_first")
    off = await world.call(
        "POST", f"{path}/switch-off", world.a, headers={"If-Match": f'"{on.json()["version"]}"'}
    )
    assert world.admin.providers[alias]["enabled"] is False
    changed = await world.call(
        "PUT", path, world.a, json=body, headers={"If-Match": f'"{off.json()["version"]}"'}
    )
    assert changed.status_code == 200, changed.text
    assert (changed.json()["state"], changed.json()["tested_at"]) == ("draft", None)
    assert world.admin.providers[alias]["config"]["clientSecret"] == "right-secret"  # kept


# An edit of an OIDC set-up that leaves the secret as it is (the field isn't sent).
_OIDC_EDIT = {
    "preset": "entra",
    "domains": ["acme.test"],
    "issuer": ISSUER,
    "client_id": "supportx",
}


async def test_editing_only_the_name_keeps_the_secret_as_keycloak_26_8_does(world: World) -> None:
    """#655 run 5: Keycloak 26.8.1 drops a provider's secret on an update that leaves it out.

    The fake now does the same, so sending no secret (the old code) fails here; the service
    keeps the stored one server-side by sending Keycloak's masked form back.
    """
    added = await world.add_oidc(world.a, mapping=None)
    assert added.status_code == 201, added.text
    alias = next(iter(world.admin.providers))
    path = f"/identity/sso/{added.json()['id']}"
    body = {**_OIDC_EDIT, "display_name": "Renamed sign-in"}  # no client_secret: not re-entered
    renamed = await world.call(
        "PUT", path, world.a, json=body, headers={"If-Match": f'"{added.json()["version"]}"'}
    )
    assert renamed.status_code == 200, renamed.text
    provider = world.admin.providers[alias]
    assert provider["displayName"] == "Renamed sign-in"  # the negative control: the edit took
    assert provider["config"]["clientSecret"] == "right-secret"  # and the secret is still there
    assert "right-secret" not in renamed.text  # never sent back to the browser
    assert "**********" not in renamed.text


async def test_a_secret_keycloak_loses_on_update_is_refused_and_nothing_is_saved(
    world: World,
) -> None:
    added = await world.add_oidc(world.a, mapping=None)
    assert added.status_code == 201, added.text
    path = f"/identity/sso/{added.json()['id']}"
    before = await _admin_rows(world.db, "SELECT settings::text AS s, version FROM sso_providers")
    world.admin.drops_secret = True
    body = {**_OIDC_EDIT, "display_name": "Renamed sign-in"}
    refused = await world.call(
        "PUT", path, world.a, json=body, headers={"If-Match": f'"{added.json()["version"]}"'}
    )
    assert (refused.status_code, refused.json()["code"]) == (409, "sso_secret_not_kept")
    assert "right-secret" not in refused.text
    after = await _admin_rows(world.db, "SELECT settings::text AS s, version FROM sso_providers")
    assert after == before  # SupportX's set-up unchanged: the admin enters the secret again


async def _mark_tested(world: World, org: Org, provider: uuid.UUID) -> None:
    from app.core.database import Database, create_engine  # noqa: PLC0415 - helper

    database = Database(create_engine(world.db.app_url, application_name="test"))
    async with database.tenant_session(TenantContext(org.tenant, org.admin)) as session:
        await sso_service.mark_tested(session, provider, org.admin)


async def test_removing_gives_back_only_the_domains_it_claimed(world: World) -> None:
    own = f"{world.admin.orgs[str(world.a.tenant)].alias}.test"
    added = (await world.add_oidc(world.a, domains=["acme.test", own])).json()
    removed = await world.call(
        "DELETE",
        f"/identity/sso/{added['id']}",
        world.a,
        headers={"If-Match": f'"{added["version"]}"'},
    )
    assert removed.status_code == 204
    assert world.admin.providers == {}
    # The tenant's own domain was the organization's before; acme.test only the set-up's.
    assert world.admin.orgs[str(world.a.tenant)].domains == (own,)
    assert (await world.call("GET", "/identity/sso", world.a)).json()["items"] == []
    audit = await _admin_rows(
        world.db,
        "SELECT action FROM audit_entries WHERE tenant_id = $1 AND action LIKE 'sso.%'"
        " ORDER BY occurred_at",
        world.a.tenant,
    )
    assert [r["action"] for r in audit] == ["sso.added", "sso.removed"]


async def test_saml_metadata_is_read_by_keycloak_and_its_certificate_checked(world: World) -> None:
    expired = _certificate(days=-1)
    valid = _certificate(days=365)
    for certificate, expected in ((expired, 422), (valid, 201)):
        metadata = (
            "<EntityDescriptor><!--"
            + json.dumps(
                {
                    "singleSignOnServiceUrl": "https://idp.acme.test/saml",
                    "signingCertificate": certificate,
                    "idpEntityId": "https://idp.acme.test",
                }
            )
            + "--></EntityDescriptor>"
        )
        added = await world.call(
            "POST",
            "/identity/sso",
            world.a,
            json={
                "preset": "saml",
                "display_name": "Acme SAML",
                "domains": ["acme.test"],
                "metadata": metadata,
            },
            headers={"Idempotency-Key": str(uuid.uuid4())},
        )
        assert added.status_code == expected, added.text
    assert added.json()["last_check"]["certificate_not_after"] is not None
    assert added.json()["service_provider_metadata_url"].endswith("/endpoint/descriptor")
    provider = next(iter(world.admin.providers.values()))
    assert provider["config"]["validateSignature"] == "true"


def _certificate(*, days: int) -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "idp.acme.test")])
    now = datetime.now(UTC)
    start = now - timedelta(days=400) if days < 0 else now - timedelta(days=1)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(start)
        .not_valid_after(now + timedelta(days=days))
        .sign(key, hashes.SHA256())
    )
    pem = certificate.public_bytes(serialization.Encoding.PEM).decode()
    return "".join(pem.splitlines()[1:-1])


async def test_another_tenant_never_sees_or_changes_a_set_up(world: World) -> None:
    added = (await world.add_oidc(world.a)).json()
    path = f"/identity/sso/{added['id']}"
    assert (await world.call("GET", path, world.b)).status_code == 404
    assert (await world.call("GET", "/identity/sso", world.b)).json()["items"] == []
    gone = await world.call("DELETE", path, world.b, headers={"If-Match": '"1"'})
    assert gone.status_code == 404
    assert len(world.admin.providers) == 1


async def test_two_set_ups_never_share_a_domain(world: World) -> None:
    assert (await world.add_oidc(world.a)).status_code == 201
    again = await world.add_oidc(world.a, display_name="Second")
    assert again.status_code == 422
    assert again.json()["errors"][0]["code"] == "sso_domain_in_use"
    assert again.json()["errors"][0]["params"] == {"domain": "acme.test"}


async def test_people_are_sent_to_the_provider_only_while_it_is_on_and_when_chosen(
    world: World,
) -> None:
    added = (await world.add_oidc(world.a, email_redirect=True)).json()

    def routed() -> dict[str, Any]:
        org = world.admin.orgs[str(world.a.tenant)]
        found: dict[str, Any] = {d["name"]: d for d in org.raw["domains"]}["acme.test"]
        return found

    assert routed()["autoRedirect"] is False  # draft: nobody sent there yet
    await _mark_tested(world, world.a, uuid.UUID(added["id"]))
    current = (await world.call("GET", f"/identity/sso/{added['id']}", world.a)).json()
    on = await world.call(
        "POST",
        f"/identity/sso/{added['id']}/switch-on",
        world.a,
        headers={"If-Match": f'"{current["version"]}"'},
    )
    assert on.status_code == 200
    assert routed()["autoRedirect"] is True
    off = await world.call(
        "POST",
        f"/identity/sso/{added['id']}/switch-off",
        world.a,
        headers={"If-Match": f'"{on.json()["version"]}"'},
    )
    assert off.status_code == 200
    assert routed()["autoRedirect"] is False


async def test_multi_tenant_installations_route_only_proved_domains(world: World) -> None:
    """D-098: in a realm tenants share, an unproved domain is never routed (refused, clearly)."""
    world.app.state.settings = world.app.state.settings.model_copy(update={"multi_tenant": True})
    refused = await world.add_oidc(world.a)
    assert refused.status_code == 422
    assert refused.json()["errors"][0] == {
        "field": "domains",
        "code": "sso_domain_unverified",
        "message_key": "errors.field.sso_domain_unverified",
        "params": {"domain": "acme.test"},
    }
    assert world.admin.providers == {}
    # Once the organization's domain is proved (WP-014d marks it verified), it can be routed.
    org = world.admin.orgs[str(world.a.tenant)]
    proved = [*org.raw["domains"], {"name": "acme.test", "verified": True}]
    world.admin.orgs[str(world.a.tenant)] = replace(
        org, domains=(*org.domains, "acme.test"), raw={**org.raw, "domains": proved}
    )
    assert (await world.add_oidc(world.a)).status_code == 201


# --- invitations, password reset, a required new password (WP-039 session 2; D-099) ------------
#
# Keycloak sends the e-mails (D-099); these tests prove what SupportX asks of it (the fake admin
# records it) and the life cycle SupportX keeps. The real e-mails were checked against Keycloak
# 26.8.1 (branded, single use, expiry; PROGRESS).

SEVEN_DAYS = 7 * 86400


async def _person(world: World, email: str = "ina@acme.test", locale: str = "ar") -> str:
    made = await world.call(
        "POST",
        "/users",
        world.a,
        json={"first_name": "Ina", "last_name": "Vitee", "email": email, "locale": locale},
    )
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


async def _invite(world: World, user_id: str) -> dict[str, object]:
    sent = await world.call(
        "POST",
        "/identity/invitations",
        world.a,
        json={"user_id": user_id},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert sent.status_code == 201, sent.text
    return dict(sent.json())


async def test_an_invitation_asks_keycloak_for_its_branded_email_in_the_persons_language(
    world: World,
) -> None:
    """REQ-SEC-018: tenant's sender and brand, the person's language; REQ-SEC-019: no inviter."""
    user_id = await _person(world)
    invitation = await _invite(world, user_id)
    assert (invitation["status"], invitation["delivery"], invitation["sends"]) == (
        "pending",
        "email",
        1,
    )
    (account,) = world.admin.accounts.values()
    assert account.email == "ina@acme.test"
    assert not account.has_password  # they choose it on Keycloak's page (D-099)
    org = world.admin.orgs[str(world.a.tenant)]
    assert account.id in world.admin.members[org.id]
    attributes = world.admin.account_attributes[account.id]
    assert attributes["sx_mail_kind"] == "invitation"
    assert attributes["locale"] == "ar"
    assert attributes["sx_brand_name"] == "Alpha"  # the tenant, never the inviting admin
    assert not [v for v in attributes.values() if "@" in v]  # no address of anyone (SEC-019)
    assert world.admin.emails == [(account.id, ["UPDATE_PASSWORD"], SEVEN_DAYS)]
    again = await world.call(
        "POST",
        "/identity/invitations",
        world.a,
        json={"user_id": user_id},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert (again.status_code, again.json()["code"]) == (409, "invitation_pending")


async def test_someone_with_a_password_already_gets_the_membership_and_no_email(
    world: World,
) -> None:
    world.admin.accounts["kc-x"] = KeycloakUser(
        id="kc-x", email="ina@acme.test", enabled=True, has_password=True
    )
    invitation = await _invite(world, await _person(world))
    assert invitation["delivery"] == "existing_account"
    assert world.admin.emails == []
    assert "kc-x" in world.admin.members[world.admin.orgs[str(world.a.tenant)].id]


async def test_revoking_stops_the_link_at_once_and_resending_renews_it(world: World) -> None:
    """REQ-SEC-020 AC2 (revoked: the unused account is deleted, so its link fails)."""
    invitation = await _invite(world, await _person(world))
    resent = await world.call(
        "POST",
        f"/identity/invitations/{invitation['id']}/resend",
        world.a,
        headers={"If-Match": f'"{invitation["version"]}"'},
    )
    assert resent.status_code == 200, resent.text
    assert resent.json()["sends"] == 2
    assert len(world.admin.emails) == 2
    revoked = await world.call(
        "POST",
        f"/identity/invitations/{invitation['id']}/revoke",
        world.a,
        headers={"If-Match": f'"{resent.json()["version"]}"'},
    )
    assert revoked.json()["status"] == "revoked"
    assert world.admin.accounts == {}
    twice = await world.call(
        "POST",
        f"/identity/invitations/{invitation['id']}/revoke",
        world.a,
        headers={"If-Match": f'"{revoked.json()["version"]}"'},
    )
    assert (twice.status_code, twice.json()["code"]) == (409, "invitation_not_pending")


async def test_bug_01_sending_again_stops_the_earlier_link(world: World) -> None:
    """QA WP-039 BUG-01: after "Send again" the first e-mail's link must not set a password.

    Keycloak cannot withdraw one link, so an account the invitation made and nobody used is made
    afresh: the earlier link names an account that no longer exists.
    """
    invitation = await _invite(world, await _person(world))
    first_account = world.admin.emails[-1][0]
    resent = await world.call(
        "POST",
        f"/identity/invitations/{invitation['id']}/resend",
        world.a,
        headers={"If-Match": f'"{invitation["version"]}"'},
    )
    assert resent.status_code == 200, resent.text
    second_account = world.admin.emails[-1][0]
    assert second_account != first_account
    assert first_account not in world.admin.accounts  # the first link's account is gone
    assert second_account in world.admin.accounts


async def test_earlier_links_work_says_whether_an_earlier_link_still_works(world: World) -> None:
    """Product owner 2026-10-28: Keycloak cannot withdraw one link (proved on 26.8.1), so for an
    account that existed before the invitation the screen states the earlier links still work."""
    made = await _invite(world, await _person(world))
    assert made["earlier_links_work"] is False  # one link so far
    again = await world.call(
        "POST",
        f"/identity/invitations/{made['id']}/resend",
        world.a,
        headers={"If-Match": f'"{made["version"]}"'},
    )
    assert again.json()["earlier_links_work"] is False  # made afresh: the earlier link is dead

    existing = KeycloakUser(
        id="kc-existing", email="nadia@acme.test", enabled=True, has_password=False
    )
    world.admin.accounts[existing.id] = existing  # e.g. made by hand before the invitation
    invited = await _invite(world, await _person(world, "nadia@acme.test", "en"))
    resent = await world.call(
        "POST",
        f"/identity/invitations/{invited['id']}/resend",
        world.a,
        headers={"If-Match": f'"{invited["version"]}"'},
    )
    assert resent.status_code == 200, resent.text
    assert resent.json()["earlier_links_work"] is True
    assert existing.id in world.admin.accounts  # not ours to delete


async def test_expired_and_accepted_invitations(world: World) -> None:
    """REQ-SEC-020 AC1 (expired shows as such) and AC3 (the first sign-in accepts it)."""
    first = await _invite(world, await _person(world))
    second_user = await _person(world, "otto@acme.test", "en")
    await _invite(world, second_user)
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        await conn.execute(
            "UPDATE invitations SET expires_at = now() - interval '1 minute' WHERE id = $1",
            uuid.UUID(str(first["id"])),
        )
    finally:
        await conn.close()
    database = Database(create_engine(world.db.app_url, application_name="test"))
    otto = Identity(
        "sub-otto",
        "otto@acme.test",
        "Otto",
        "en",
        (),
        (Membership(world.a.tenant, "alpha"),),
        None,
    )
    await provision_user(
        database, world.a.tenant, otto, datetime.now(UTC), client="console", reason="login"
    )
    listed = (await world.call("GET", "/identity/invitations", world.a)).json()["items"]
    statuses = {item["email"]: item["status"] for item in listed}
    assert statuses == {"ina@acme.test": "expired", "otto@acme.test": "accepted"}
    assert (
        await world.call("GET", "/identity/invitations", world.a, world.a.tech)
    ).status_code == 403


async def test_a_reset_email_within_the_limits_only_and_the_same_answer_always(
    world: World,
) -> None:
    """REQ-SEC-006 (tenant's brand, 60 minutes) and REQ-SEC-035 AC1 (5 per address per hour)."""
    org = world.admin.orgs[str(world.a.tenant)]
    world.admin.accounts["kc-pat"] = KeycloakUser(
        id="kc-pat", email="pat@acme.test", enabled=True, has_password=True
    )
    world.admin.members[org.id] = {"kc-pat"}
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        await conn.execute(
            "UPDATE users SET external_subject = 'kc-pat', email = 'pat@acme.test' WHERE id = $1",
            world.a.tech,
        )
    finally:
        await conn.close()
    database = Database(create_engine(world.db.app_url, application_name="test"))
    store = SessionStore(MemoryKeyValue(), SessionCipher("x" * 40))
    settings = world.app.state.settings
    for _ in range(100):
        await password_reset.request_reset(
            database,
            settings,
            store,
            world.admin,
            password_reset.ResetRequest(" Pat@Acme.test ", "10.0.0.1", None),
        )
    assert world.admin.emails == [("kc-pat", ["UPDATE_PASSWORD"], 3600)] * 5
    assert world.admin.account_attributes["kc-pat"]["sx_mail_kind"] == "reset"
    # Unknown addresses and single-sign-on-only people get nothing (and the same answer).
    world.admin.emails.clear()
    world.admin.accounts["kc-sso"] = KeycloakUser(
        id="kc-sso", email="sso@acme.test", enabled=True, has_password=False
    )
    for email in ("nobody@acme.test", "sso@acme.test"):
        await password_reset.request_reset(
            database, settings, store, world.admin, password_reset.ResetRequest(email, None, None)
        )
    assert world.admin.emails == []


async def test_an_admin_requires_a_new_password_and_the_sessions_end(world: World) -> None:
    """REQ-SEC-006: a reset at the next sign-in; REQ-SEC-031: sessions end at once."""
    newcomer = await _person(world)  # added by an admin, never signed in
    never = await world.call("POST", f"/identity/people/{newcomer}/require-new-password", world.a)
    assert (never.status_code, never.json()["code"]) == (409, "password_reset_not_signed_in")
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        await conn.execute(
            "UPDATE users SET external_subject = 'kc-tech' WHERE id = $1", world.a.tech
        )
    finally:
        await conn.close()
    done = await world.call(
        "POST", f"/identity/people/{world.a.tech}/require-new-password", world.a
    )
    assert done.status_code == 204, done.text
    assert world.admin.required == {"kc-tech": ["UPDATE_PASSWORD"]}
    assert world.admin.logged_out == ["kc-tech"]


# --- the installation's password policy (WP-039 session 2; REQ-SEC-005; D-089 D1 c, D2) -------
#
# The realm's own checks (length, history, the breached list) were proved against Keycloak
# 26.8.1 with the policy string to_keycloak builds (PROGRESS); here: what SupportX saves, asks
# the worker for, and records.


@dataclass
class FakeRealm:
    policies: list[str] = field(default_factory=list)
    fail: Exception | None = None
    closed: int = 0

    async def set_password_policy(self, policy: str) -> None:
        if self.fail is not None:
            raise self.fail
        self.policies.append(policy)

    async def close(self) -> None:
        self.closed += 1


async def _apply(world: World, realm: FakeRealm | None) -> str:
    database = Database(create_engine(world.db.app_url, application_name="test"))
    try:
        async with database.tenant_session(TenantContext(world.a.tenant)) as session:
            return await password_policy.apply(session, realm)
    finally:
        await database.dispose()


async def _policy_state(world: World) -> tuple[str, str | None]:
    found = (await world.call("GET", "/identity/settings", world.a)).json()
    return found["password_policy_state"], found["password_policy_error"]


async def test_a_saved_password_policy_is_applied_by_the_worker_and_audited(world: World) -> None:
    saved = await world.call(
        "PUT",
        "/identity/settings",
        world.a,
        json={"password_min_length": 14, "password_expiry_days": 90},
        headers={"If-Match": '"0"'},
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert (body["password_min_length"], body["password_policy_state"]) == (14, "applying")
    # Fields left out keep their values: one card never resets another's.
    assert (body["portal_idle_seconds"], body["invitation_valid_days"]) == (1800, 7)
    events = await _admin_rows(
        world.db,
        "SELECT event_type FROM outbox_events WHERE tenant_id = $1 ORDER BY id",
        world.a.tenant,
    )
    assert "identity_access.password_policy.changed" in [e["event_type"] for e in events]
    entries = await _admin_rows(
        world.db,
        "SELECT details FROM audit_entries WHERE tenant_id = $1 AND action = $2",
        world.a.tenant,
        "identity.settings_changed",
    )
    details = json.loads(entries[0]["details"])
    assert (details["password_min_length.before"], details["password_min_length.after"]) == (12, 14)

    realm = FakeRealm()
    assert await _apply(world, realm) == "applied"
    assert realm.policies == [
        (
            "length(14) and maxLength(128) and upperCase(1) and lowerCase(1) and digits(1)"
            " and specialChars(1) and notUsername and notEmail and passwordHistory(5)"
            " and forceExpiredPasswordChange(90) and passwordBlacklist(supportx-breached.txt)"
        )
    ]
    assert await _policy_state(world) == ("applied", None)
    assert await _apply(world, realm) == "skipped"  # a repeated event writes nothing
    assert len(realm.policies) == 1
    # Saving something else leaves the policy as applied, with no new work for the worker.
    other = await world.call(
        "PUT",
        "/identity/settings",
        world.a,
        json={"portal_idle_seconds": 900},
        headers={"If-Match": '"1"'},
    )
    assert other.json()["password_policy_state"] == "applied"


async def test_a_policy_the_worker_could_not_apply_says_why_and_can_be_applied_again(
    world: World,
) -> None:
    first = await world.call("POST", "/identity/settings/password-policy/apply", world.a)
    assert (first.status_code, first.json()["code"]) == (409, "password_policy_not_saved")
    await world.call(
        "PUT",
        "/identity/settings",
        world.a,
        json={"password_history": 10},
        headers={"If-Match": '"0"'},
    )
    assert await _apply(world, None) == "failed"
    assert await _policy_state(world) == ("failed", "password_policy_not_configured")
    again = await world.call("POST", "/identity/settings/password-policy/apply", world.a)
    assert again.status_code == 200, again.text
    assert again.json()["password_policy_state"] == "applying"
    refused = FakeRealm(fail=IdentityAdminRefused(400, "Invalid config for passwordBlacklist"))
    assert await _apply(world, refused) == "failed"
    assert await _policy_state(world) == ("failed", "password_policy_refused")
    await world.call("POST", "/identity/settings/password-policy/apply", world.a)
    assert await _apply(world, FakeRealm()) == "applied"
    actions = await _admin_rows(
        world.db,
        "SELECT outcome FROM audit_entries WHERE tenant_id = $1 AND action = $2",
        world.a.tenant,
        "identity.password_policy_reapplied",
    )
    # Both requests, and the refused one before the first save (refusals are audited too).
    assert sorted(a["outcome"] for a in actions) == ["done", "done", "failed"]


async def test_password_policy_values_out_of_range_are_refused_at_their_fields(
    world: World,
) -> None:
    refused = await world.call(
        "PUT",
        "/identity/settings",
        world.a,
        json={"password_min_length": 6, "password_history": 30},
        headers={"If-Match": '"0"'},
    )
    assert refused.status_code == 422
    errors = {e["field"]: e for e in refused.json()["errors"]}
    assert errors["password_min_length"]["params"] == {"min": 8, "max": 64}
    assert errors["password_history"]["code"] == "password_policy_out_of_range"


async def test_multi_tenant_installations_keep_the_platforms_password_policy(
    world: World,
) -> None:
    """D-089 D1 c: one realm, one policy; on a shared realm no tenant may change it."""
    world.app.state.settings = world.app.state.settings.model_copy(update={"multi_tenant": True})
    found = (await world.call("GET", "/identity/settings", world.a)).json()
    assert found["password_policy_editable"] is False
    refused = await world.call(
        "PUT",
        "/identity/settings",
        world.a,
        json={"password_min_length": 8},
        headers={"If-Match": '"0"'},
    )
    assert (refused.status_code, refused.json()["code"]) == (409, "password_policy_platform")
    # The tenant's other settings stay theirs.
    sessions = await world.call(
        "PUT",
        "/identity/settings",
        world.a,
        json={"portal_idle_seconds": 900},
        headers={"If-Match": '"0"'},
    )
    assert sessions.status_code == 200, sessions.text


async def test_two_cards_saved_at_once_conflict_and_never_overwrite_each_other(
    world: World,
) -> None:
    """D-103 (4), product owner's condition: a partial save still needs the version it read."""
    # Two admins open the page at version 0. The first saves the sessions card.
    first = await world.call(
        "PUT",
        "/identity/settings",
        world.a,
        json={"portal_idle_seconds": 900},
        headers={"If-Match": '"0"'},
    )
    assert first.status_code == 200, first.text
    # The second saves the password card from what they read: refused, nothing overwritten.
    second = await world.call(
        "PUT",
        "/identity/settings",
        world.a,
        json={"password_min_length": 16},
        headers={"If-Match": '"0"'},
    )
    assert (second.status_code, second.json()["code"]) == (409, "version_conflict")
    # Without the version read, a save is refused outright, never applied blindly.
    blind = await world.call("PUT", "/identity/settings", world.a, json={"password_min_length": 16})
    assert blind.status_code == 428
    found = (await world.call("GET", "/identity/settings", world.a)).json()
    assert (found["portal_idle_seconds"], found["password_min_length"]) == (900, 12)
    assert found["version"] == 1
    # After reloading (version 1), the second admin's change goes through and keeps the first's.
    again = await world.call(
        "PUT",
        "/identity/settings",
        world.a,
        json={"password_min_length": 16},
        headers={"If-Match": '"1"'},
    )
    assert again.status_code == 200, again.text
    assert (again.json()["portal_idle_seconds"], again.json()["password_min_length"]) == (900, 16)


# --- MFA (WP-039 session 3; REQ-SEC-022, 024, 025, 028) ---------------------------------------
#
# Keycloak's own enrolment and sign-in pages were proved against 26.8.1 (enrolment from a link,
# a wrong and an old code refused, recovery codes once each; PROGRESS). Here: who must enrol and
# when, what SupportX asks of Keycloak, and the admin reset.


async def _sql(world: World, sql: str, *args: Any) -> None:  # noqa: ANN401
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        await conn.execute(sql, *args)
    finally:
        await conn.close()


async def _mfa_roles(world: World, org: Org) -> dict[str, dict[str, Any]]:
    found = await world.call("GET", "/identity/mfa", org)
    assert found.status_code == 200, found.text
    return {r["key"] or r["name"]: r for r in found.json()["roles"]}


async def test_mfa_defaults_follow_appendix_a_and_count_enrolment(world: World) -> None:
    roles = await _mfa_roles(world, world.a)
    modes = {key: role["mode"] for key, role in roles.items()}
    assert modes["tenant_admin"] == modes["security_admin"] == "required"
    assert modes["technician"] == modes["auditor"] == "required"
    assert modes["requester"] == "optional"
    assert all(role["is_default"] for role in roles.values())
    assert roles["requester"]["holders"] == 2  # requester and the manager
    await _sql(world, "UPDATE users SET mfa_enrolled_at = now() WHERE id = $1", world.a.requester)
    assert (await _mfa_roles(world, world.a))["requester"]["enrolled"] == 1  # AC3


async def test_requiring_mfa_for_a_role_starts_its_holders_grace_and_is_audited(
    world: World,
) -> None:
    role = (await _mfa_roles(world, world.a))["requester"]
    changed = await world.call(
        "PUT",
        f"/identity/mfa/roles/{role['role_id']}",
        world.a,
        json={"mode": "required"},
        headers={"If-Match": '"0"'},
    )
    assert changed.status_code == 200, changed.text
    assert (changed.json()["mode"], changed.json()["version"]) == ("required", 1)
    started = await _admin_rows(
        world.db,
        "SELECT id FROM users WHERE tenant_id = $1 AND mfa_required_since IS NOT NULL",
        world.a.tenant,
    )
    assert {r["id"] for r in started} >= {world.a.requester, world.a.manager}
    stale = await world.call(
        "PUT",
        f"/identity/mfa/roles/{role['role_id']}",
        world.a,
        json={"mode": "off"},
        headers={"If-Match": '"0"'},
    )
    assert stale.status_code == 409
    entries = await _admin_rows(
        world.db,
        "SELECT details FROM audit_entries WHERE tenant_id = $1 AND action = $2",
        world.a.tenant,
        "identity.mfa_policy_changed",
    )
    assert json.loads(entries[0]["details"]) == {
        "mode.before": "optional",
        "mode.after": "required",
    }
    refused = await world.call(
        "PUT",
        f"/identity/mfa/roles/{role['role_id']}",
        world.a,
        json={"mode": "sometimes"},
        headers={"If-Match": '"1"'},
    )
    assert refused.json()["errors"][0]["code"] == "mfa_mode_invalid"


async def test_past_the_grace_period_keycloak_makes_the_person_enrol(world: World) -> None:
    """AC2: after the grace period, enrolling is all a person without an authenticator may do."""
    from app.modules.identity_access.service import mfa as mfa_service  # noqa: PLC0415

    await _sql(
        world,
        "UPDATE users SET external_subject = 'kc-tech', mfa_required_since = now() - interval"
        " '8 days' WHERE id = $1",
        world.a.tech,
    )
    database = Database(create_engine(world.db.app_url, application_name="test"))
    try:
        overdue = await mfa_service.on_sign_in(database, world.admin, world.a.tenant, world.a.tech)
        assert overdue.status.must_enrol(datetime.now(UTC))
        assert overdue.enforced
        assert set(world.admin.required["kc-tech"]) == {
            "CONFIGURE_TOTP",
            "CONFIGURE_RECOVERY_AUTHN_CODES",
        }
        # Once Keycloak holds the authenticator, the person is enrolled and nothing more is asked.
        world.admin.required.clear()
        world.admin.credentials_of["kc-tech"] = [Credential("c1", "otp")]
        done = await mfa_service.on_sign_in(database, world.admin, world.a.tenant, world.a.tech)
        assert done.status.enrolled
        assert done.status.due_at is None
        assert world.admin.required == {}
        # Within the grace period: a reminder, no enforcement.
        await _sql(
            world,
            "UPDATE users SET external_subject = 'kc-new', mfa_required_since = now()"
            " WHERE id = $1",
            world.a.admin,
        )
        fresh = await mfa_service.on_sign_in(database, world.admin, world.a.tenant, world.a.admin)
        assert fresh.status.due_at is not None
        assert not fresh.enforced
        assert "kc-new" not in world.admin.required
    finally:
        await database.dispose()


async def test_an_admin_resets_someone_elses_mfa_never_their_own(world: World) -> None:
    """REQ-SEC-025 AC2, AC3: credentials removed, enrol again, audited, the person told."""
    world.app.state.settings = world.app.state.settings.model_copy(
        update={"mail_smtp_host": "mail.test", "mail_from_address": "support@acme.test"}
    )
    own = await world.call("POST", f"/identity/people/{world.a.admin}/reset-mfa", world.a)
    assert (own.status_code, own.json()["code"]) == (403, "mfa_reset_own")
    await _sql(
        world,
        "UPDATE users SET external_subject = 'kc-tech', email = 'tech@acme.test',"
        " mfa_enrolled_at = now() WHERE id = $1",
        world.a.tech,
    )
    world.admin.credentials_of["kc-tech"] = [
        Credential("p", "password"),
        Credential("o", "otp"),
        Credential("r", "recovery-authn-codes"),
    ]
    done = await world.call("POST", f"/identity/people/{world.a.tech}/reset-mfa", world.a)
    assert done.status_code == 204, done.text
    assert [c.type for c in world.admin.credentials_of["kc-tech"]] == ["password"]
    assert "CONFIGURE_TOTP" in world.admin.required["kc-tech"]  # technicians must have MFA
    person = await _admin_rows(
        world.db, "SELECT mfa_enrolled_at FROM users WHERE id = $1", world.a.tech
    )
    assert person[0]["mfa_enrolled_at"] is None
    audit = await _admin_rows(
        world.db,
        "SELECT object_id FROM audit_entries WHERE tenant_id = $1 AND action = 'user.mfa_reset'"
        " AND outcome = 'done'",
        world.a.tenant,
    )
    assert [a["object_id"] for a in audit] == [str(world.a.tech)]
    mail = await _admin_rows(
        world.db,
        "SELECT kind, recipients, subject FROM mail_messages WHERE tenant_id = $1",
        world.a.tenant,
    )
    assert [(m["kind"], m["recipients"]) for m in mail] == [("mfa_reset", ["tech@acme.test"])]


async def test_my_account_shows_how_i_sign_in_and_recent_sign_ins(world: World) -> None:
    """REQ-SEC-028 AC1: any signed-in person opens it, no emailed code."""
    await _sql(
        world, "UPDATE users SET external_subject = 'kc-req' WHERE id = $1", world.a.requester
    )
    world.admin.credentials_of["kc-req"] = [Credential("p", "password"), Credential("o", "otp")]
    # Within the last week, counted from now: fixed timestamps aged out of the window (2026-11-02).
    now_ms = int(datetime.now(UTC).timestamp() * 1000)
    world.admin.events = [
        LoginEvent("LOGIN", now_ms - 3_600_000, None, None, "kc-req"),
        LoginEvent("LOGIN_ERROR", now_ms - 7_200_000, "invalid_user_credentials", None, "kc-req"),
    ]
    found = await world.call("GET", "/account/security", world.a, world.a.requester)
    assert found.status_code == 200, found.text
    body = found.json()
    assert (body["has_password"], body["mfa_enrolled"], body["recovery_codes"]) == (
        True,
        True,
        False,
    )
    assert body["mfa_mode"] == "optional"
    assert [s["outcome"] for s in body["recent_sign_ins"]] == ["success", "failed"]


async def test_mfa_policies_are_tenant_isolated(world: World) -> None:
    for org in (world.a, world.b):
        role = (await _mfa_roles(world, org))["requester"]
        saved = await world.call(
            "PUT",
            f"/identity/mfa/roles/{role['role_id']}",
            org,
            json={"mode": "required"},
            headers={"If-Match": '"0"'},
        )
        assert saved.status_code == 200, saved.text
    conn = await asyncpg.connect(world.db.app_direct_url)
    try:
        async with conn.transaction():
            await conn.execute(f"SET LOCAL app.tenant_id = '{world.a.tenant}'")
            rows = await conn.fetch("SELECT tenant_id FROM mfa_policies")
            assert {r["tenant_id"] for r in rows} == {world.a.tenant}
        async with conn.transaction():
            await conn.execute(f"SET LOCAL app.tenant_id = '{world.a.tenant}'")
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await conn.execute(
                    "INSERT INTO mfa_policies (id, tenant_id, role_id, mode)"
                    " SELECT $1, $2, id, 'off' FROM roles LIMIT 1",
                    uuid.uuid4(),
                    world.b.tenant,
                )
    finally:
        await conn.close()


# --- S5c: group importers go before their attributes are cleared (lane C's #632 review) -------


SSO_BODY = {
    "preset": "entra",
    "display_name": "Acme Entra ID",
    "domains": ["acme.test"],
    "issuer": ISSUER,
    "client_id": "supportx",
}


async def _save_sso(
    world: World,
    provider: str,
    version: int,
    **groups: Any,  # noqa: ANN401 - JSON
) -> httpx.Response:
    """PUT the set-up, with `groups` when given (S5c-1b: the admin's switch)."""
    body = {**SSO_BODY, **({"groups": groups} if groups else {})}
    return await world.call(
        "PUT", f"/identity/sso/{provider}", world.a, json=body,
        headers={"If-Match": f'"{version}"'},
    )  # fmt: skip


async def test_turning_groups_off_or_removing_drops_the_importers_before_clearing(
    world: World,
) -> None:
    """A sign-in between a clear and a mapper change would write the groups back."""
    added = (await world.add_oidc(world.a)).json()
    path = f"/identity/sso/{added['id']}"
    on = await _save_sso(world, added["id"], added["version"], follow=True, claim="groups")
    assert on.status_code == 200, on.text
    alias = next(iter(world.admin.providers))
    assert world.admin.steps[-1] == ("mappers", alias, True)  # following: importers on
    assert world.admin.cleared_groups == []  # turning on clears nothing
    world.admin.steps.clear()
    off = await _save_sso(world, added["id"], on.json()["version"], follow=False, claim="groups")
    assert off.status_code == 200, off.text
    assert world.admin.steps == [("mappers", alias, False), ("clear", alias, False)]
    world.admin.steps.clear()
    # Saving again while off: no second clear (only the true-to-false transition clears).
    again = await _save_sso(world, added["id"], off.json()["version"])
    assert again.status_code == 200, again.text
    assert ("clear", alias, False) not in world.admin.steps
    world.admin.steps.clear()
    gone = await world.call(
        "DELETE", path, world.a, headers={"If-Match": f'"{again.json()["version"]}"'}
    )
    assert gone.status_code == 204, gone.text
    assert world.admin.steps == [
        ("mappers", alias, False),
        ("clear", alias, False),
        ("delete", alias, False),
    ]


async def test_a_claim_change_while_following_rewrites_the_importers_and_clears_nothing(
    world: World,
) -> None:
    """Lane B's S5c-1b note 2: the attributes are per alias; the next sign-in rewrites them."""
    added = (await world.add_oidc(world.a)).json()
    on = await _save_sso(world, added["id"], added["version"], follow=True, claim="groups")
    assert on.status_code == 200, on.text
    alias = next(iter(world.admin.providers))
    changed = await _save_sso(world, added["id"], on.json()["version"], follow=True, claim="roles")
    assert changed.status_code == 200, changed.text
    claims = {m["config"].get("claim") for m in world.admin.mapper_sets[alias]}
    assert "roles" in claims
    assert "groups" not in claims
    assert world.admin.cleared_groups == []
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        raw = await conn.fetchval(
            "SELECT details FROM audit_entries WHERE tenant_id = $1 AND action = 'sso.updated'"
            " ORDER BY occurred_at DESC LIMIT 1",
            world.a.tenant,
        )
    finally:
        await conn.close()
    details = json.loads(raw) if isinstance(raw, str) else raw
    assert (details["groups_claim.before"], details["groups_claim.after"]) == ("groups", "roles")
    assert details["groups_follow.after"] is True


async def test_following_is_oidc_only_and_never_a_reserved_or_our_own_claim(
    world: World,
) -> None:
    added = (await world.add_oidc(world.a)).json()
    for claim, code in (
        ("email", "idp_groups_claim_reserved"),
        ("sub", "idp_groups_claim_reserved"),
        ("sx_groups_x", "idp_groups_claim_invalid"),
        ("groups with space", "idp_groups_claim_invalid"),
    ):
        refused = await _save_sso(world, added["id"], added["version"], follow=True, claim=claim)
        assert refused.status_code == 422, (claim, refused.text)
        assert code in {e["code"] for e in refused.json()["errors"]}, refused.text


# --- item 71: roles held through a group count for MFA as for the policy ------------------------


async def _admin_group_for(
    world: World, org: Org, person: uuid.UUID, *, with_role: bool = True
) -> uuid.UUID:
    """A support group carrying tenant_admin (unless not `with_role`), with `person` as its one
    member (by SQL)."""
    group = uuid.uuid4()
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        desk = await conn.fetchval("SELECT id FROM desks WHERE tenant_id = $1 LIMIT 1", org.tenant)
        if desk is None:
            desk = await conn.fetchval(
                "INSERT INTO desks (id, tenant_id, code, labels) VALUES"
                " (gen_random_uuid(), $1, 'it', '{}'::jsonb) RETURNING id",
                org.tenant,
            )
        await conn.execute(
            "INSERT INTO support_groups (id, tenant_id, name, desk_id) VALUES ($1, $2, $3, $4)",
            group,
            org.tenant,
            f"Admins {group.hex[:6]}",
            desk,
        )
        await conn.execute(
            "INSERT INTO group_members (tenant_id, group_id, user_id) VALUES ($1, $2, $3)",
            org.tenant,
            group,
            person,
        )
        if with_role:
            await _give_admin_role(conn, org, group)
    finally:
        await conn.close()
    return group


async def _give_admin_role(conn: asyncpg.Connection, org: Org, group: uuid.UUID) -> None:
    await conn.execute(
        "INSERT INTO group_roles (tenant_id, group_id, role_id) SELECT $1, $2, id FROM roles"
        " WHERE tenant_id = $1 AND key = 'tenant_admin'",
        org.tenant,
        group,
    )


def _membership(org: Org, group: uuid.UUID, person: uuid.UUID, change: str) -> Any:  # noqa: ANN401 - an envelope
    from app.shared.events import Actor, EventEnvelope  # noqa: PLC0415 - these tests only

    return EventEnvelope(
        event_id=uuid.uuid4(),
        event_type="organization.membership.changed",
        schema_version=1,
        tenant_id=org.tenant,
        actor=Actor.system("test"),
        occurred_at=datetime.now(UTC),
        aggregate_type="membership",
        aggregate_id=str(group),
        payload={"kind": "group", "unit_id": str(group), "user_id": str(person), "change": change},
    )


async def test_item_71_a_tenant_admin_only_through_a_group_is_held_to_the_admin_mfa(
    world: World,
) -> None:
    """A requester (MFA optional) who is tenant admin only through a group: required, counted on
    the MFA card, given a grace period, then made to enrol; leaving the group clears it."""
    from app.modules.identity_access.service import mfa as mfa_service  # noqa: PLC0415

    a = world.a
    before = (await _mfa_roles(world, a))["tenant_admin"]["holders"]
    group = await _admin_group_for(world, a, a.requester)
    assert (await _mfa_roles(world, a))["tenant_admin"]["holders"] == before + 1
    database = Database(create_engine(world.db.app_url, application_name="test"))
    try:
        async with database.tenant_session(TenantContext(a.tenant)) as session:
            assert (await mfa_service.status_of(session, a.requester)).mode == "required"
            # Joining the group is what the consumer hears of: the grace period starts.
            await mfa_service.on_roles_changed(_membership(a, group, a.requester, "added"), session)
        started = await _admin_rows(
            world.db, "SELECT mfa_required_since FROM users WHERE id = $1", a.requester
        )
        assert started[0]["mfa_required_since"] is not None
        # Past the grace period, the sign-in makes them enrol, as for a direct admin.
        await _sql(
            world,
            "UPDATE users SET external_subject = 'kc-group-admin', mfa_required_since = now()"
            " - interval '8 days' WHERE id = $1",
            a.requester,
        )
        overdue = await mfa_service.on_sign_in(database, world.admin, a.tenant, a.requester)
        assert overdue.enforced
        assert "CONFIGURE_TOTP" in world.admin.required["kc-group-admin"]
        # Leaving the group: back to the requester's own optional mode, the grace period gone.
        await _sql(
            world,
            "DELETE FROM group_members WHERE tenant_id = $1 AND group_id = $2 AND user_id = $3",
            a.tenant,
            group,
            a.requester,
        )
        async with database.tenant_session(TenantContext(a.tenant)) as session:
            await mfa_service.on_roles_changed(
                _membership(a, group, a.requester, "removed"), session
            )
            assert (await mfa_service.status_of(session, a.requester)).mode == "optional"
        cleared = await _admin_rows(
            world.db, "SELECT mfa_required_since FROM users WHERE id = $1", a.requester
        )
        assert cleared[0]["mfa_required_since"] is None
    finally:
        await database.dispose()


async def test_item_71_the_policy_and_mfa_read_the_same_roles(world: World) -> None:
    """One rule for "which roles does this person hold" (the coordinator's helper): the compiled
    subject's roles equal MFA's, for every person here, a group-only admin included."""
    from app.core.tenancy import ANY_SOURCE  # noqa: PLC0415 - this test only
    from app.modules.identity_access import subject_for  # noqa: PLC0415
    from app.modules.identity_access.service.policy import held_role_ids  # noqa: PLC0415

    a = world.a
    await _admin_group_for(world, a, a.tech)
    database = Database(create_engine(world.db.app_url, application_name="test"))
    try:
        async with database.tenant_session(TenantContext(a.tenant)) as session:
            for person in (a.admin, a.manager, a.tech, a.requester):
                held = await held_role_ids(session, person)
                compiled = await subject_for(session, a.tenant, person, source=ANY_SOURCE)
                assert held == compiled.role_ids, person
            tech = await subject_for(session, a.tenant, a.tech, source=ANY_SOURCE)
            assert tech.is_tenant_admin  # through the group, as MFA now sees it too
    finally:
        await database.dispose()


async def test_item_71_a_group_only_admin_is_never_deactivated_as_the_last_admin(
    world: World,
) -> None:
    """The sweep: `holds_tenant_admin` counts admins through groups, so the last-admin guard
    runs for them (it once ran only for direct holders)."""
    from app.modules.identity_access.service import realtime  # noqa: PLC0415
    from app.modules.identity_access.service.break_glass_notifications import (  # noqa: PLC0415
        tenant_admins,
    )
    from app.modules.identity_access.service.roles import holds_tenant_admin  # noqa: PLC0415
    from app.shared.events import Actor, EventEnvelope  # noqa: PLC0415

    a = world.a
    await _admin_group_for(world, a, a.tech)
    database = Database(create_engine(world.db.app_url, application_name="test"))
    try:
        async with database.tenant_session(TenantContext(a.tenant)) as session:
            assert await holds_tenant_admin(session, a.tech)
            assert not await holds_tenant_admin(session, a.requester)
            # Told of sign-in security events (break-glass use) like any admin.
            assert a.tech in await tenant_admins(session)
            # A change to the admin role ends their live subscriptions too.
            role_id = await session.scalar(text("SELECT id FROM roles WHERE key = 'tenant_admin'"))
            changed = EventEnvelope(
                event_id=uuid.uuid4(),
                event_type="identity_access.role.changed",
                schema_version=1,
                tenant_id=a.tenant,
                actor=Actor.system("test"),
                occurred_at=datetime.now(UTC),
                aggregate_type="role",
                aggregate_id=str(role_id),
                payload={"role_id": str(role_id), "change": "updated"},
            )
            effects = await realtime._role_changed(changed, session)  # noqa: SLF001
            assert a.tech in effects.revoke_users
    finally:
        await database.dispose()


def _group_event(org: Org, group: uuid.UUID, event_type: str, payload: dict[str, Any]) -> Any:  # noqa: ANN401 - an envelope
    from app.shared.events import Actor, EventEnvelope  # noqa: PLC0415 - these tests only

    return EventEnvelope(
        event_id=uuid.uuid4(),
        event_type=event_type,
        schema_version=1,
        tenant_id=org.tenant,
        actor=Actor.system("test"),
        occurred_at=datetime.now(UTC),
        aggregate_type="group",
        aggregate_id=str(group),
        payload={"group_id": str(group), **payload},
    )


async def test_item_71_a_group_given_the_admin_role_holds_its_members_to_the_admin_mfa(
    world: World,
) -> None:
    """Lane C's two other consumer branches: "give this group the admin role" (the most common
    admin action) starts its members' grace period; turning the group off clears it."""
    from app.modules.identity_access.service import mfa as mfa_service  # noqa: PLC0415

    a = world.a
    group = await _admin_group_for(world, a, a.requester, with_role=False)

    async def since() -> Any:  # noqa: ANN401 - a timestamp or None
        rows = await _admin_rows(
            world.db, "SELECT mfa_required_since FROM users WHERE id = $1", a.requester
        )
        return rows[0]["mfa_required_since"]

    assert await since() is None  # a requester: optional
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        await _give_admin_role(conn, a, group)
    finally:
        await conn.close()
    database = Database(create_engine(world.db.app_url, application_name="test"))
    try:
        async with database.tenant_session(TenantContext(a.tenant)) as session:
            await mfa_service.on_roles_changed(
                _group_event(
                    a,
                    group,
                    "identity_access.group_role.changed",
                    {"role_id": str(uuid.uuid4()), "change": "added"},
                ),
                session,
            )
        assert await since() is not None  # its member is now held to the admin policy
        await _sql(world, "UPDATE support_groups SET disabled_at = now() WHERE id = $1", group)
        async with database.tenant_session(TenantContext(a.tenant)) as session:
            await mfa_service.on_roles_changed(
                _group_event(
                    a, group, "organization.support_group.changed", {"changed_fields": ["active"]}
                ),
                session,
            )
        assert await since() is None  # a disabled group gives no role
    finally:
        await database.dispose()
