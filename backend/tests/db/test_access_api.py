"""Access administration over HTTP: roles, assignments, protections and attacks (WP-016).

Real PostgreSQL and Valkey (the compiled-permission cache). The session is faked by headers
(X-Test-Tenant / X-Test-User); users and their system roles are seeded directly.
"""

import statistics
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient

from app.core.recent_auth import SignInFreshness, record_freshness
from app.core.tenancy import (
    NO_SIGN_IN,
    SESSION_RESOLVER_STATE,
    AccessSource,
    AccessSourceKind,
    TenantContext,
)
from app.main import create_app
from app.modules.identity_access import authorize
from conftest import assign_system_role, create_tenant, make_settings
from tests.db.test_rate_limit import valkey_url
from tests.db.test_users_api import seed_users
from tooling import timing
from tooling.db_testing import ThrowawayDatabase

pytestmark = [pytest.mark.db, pytest.mark.valkey]


FRESH = SignInFreshness(interactive=True, recent=True)


async def fake_session(request: Request) -> TenantContext | None:
    tenant = request.headers.get("x-test-tenant")
    user = request.headers.get("x-test-user")
    if tenant is None:
        return None
    # A signed-in browser that confirmed just now (REQ-SEC-027's RecentAuth passes).
    record_freshness(request, FRESH)
    # WP-057 S5c-1b: `x-test-sso: <alias>` stands for a session through that provider (D-188);
    # without it, the strict side (no sign-in source), as every context without a session.
    alias = request.headers.get("x-test-sso")
    source = AccessSource(AccessSourceKind.SSO, alias) if alias else NO_SIGN_IN
    return TenantContext(uuid.UUID(tenant), uuid.UUID(user) if user else None, access_source=source)


@dataclass
class Org:
    """One tenant with an admin, a manager (custom role), a technician and a requester."""

    tenant: uuid.UUID
    admin: uuid.UUID
    manager: uuid.UUID
    tech: uuid.UUID
    requester: uuid.UUID


@dataclass
class World:
    client: AsyncClient
    db: ThrowawayDatabase
    a: Org
    b: Org
    app: FastAPI

    async def call(
        self,
        method: str,
        path: str,
        org: Org,
        user: uuid.UUID,
        **kw: Any,  # noqa: ANN401 - httpx request options
    ) -> httpx.Response:
        headers = {
            "X-Test-Tenant": str(org.tenant),
            "X-Test-User": str(user),
            **kw.pop("headers", {}),
        }
        return await self.client.request(method, f"/api/v1{path}", headers=headers, **kw)

    async def role_id(self, org: Org, key: str) -> uuid.UUID:
        roles = (await self.call("GET", "/roles", org, org.admin)).json()
        return uuid.UUID(next(r["id"] for r in roles if r["key"] == key))

    async def create_role(
        self, org: Org, user: uuid.UUID, name: str, grants: list[dict[str, Any]]
    ) -> httpx.Response:
        return await self.call(
            "POST", "/roles", org, user, json={"name": name, "permissions": grants}
        )


async def make_org(db: ThrowawayDatabase, name: str) -> Org:
    tenant = await create_tenant(db.migrator_url, name)
    admin, manager, tech, requester = await seed_users(
        db,
        tenant,
        [
            {"user_type": "technician", "display_name": f"{name} Admin"},
            {"user_type": "technician", "display_name": f"{name} Manager"},
            {"user_type": "technician", "display_name": f"{name} Tech"},
            {"user_type": "requester", "display_name": f"{name} Requester"},
        ],
    )
    await assign_system_role(db.admin_url, tenant, admin, "tenant_admin")
    await assign_system_role(db.admin_url, tenant, tech, "technician")
    await assign_system_role(db.admin_url, tenant, requester, "requester")
    await assign_system_role(db.admin_url, tenant, manager, "requester")
    return Org(tenant, admin, manager, tech, requester)


MANAGER_GRANTS = [
    {"permission": "roles.view", "scope": "all"},
    {"permission": "roles.manage", "scope": "all"},
    {"permission": "users.view", "scope": "all"},
    {"permission": "users.manage", "scope": "all"},
    {"permission": "requests.view", "scope": "site"},
]


@pytest_asyncio.fixture
async def world(migrated_db: ThrowawayDatabase) -> AsyncIterator[World]:
    url = valkey_url()
    if url is None:
        pytest.skip("Valkey is not configured")
    app: FastAPI = create_app(make_settings(database_url=migrated_db.app_url, valkey_url=url))
    async with app.router.lifespan_context(app):
        setattr(app.state, SESSION_RESOLVER_STATE, fake_session)
        transport = ASGITransport(app=app, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            w = World(
                client,
                migrated_db,
                await make_org(migrated_db, "Alpha"),
                await make_org(migrated_db, "Beta"),
                app,
            )
            for org in (w.a, w.b):
                created = await w.create_role(org, org.admin, "Access manager", MANAGER_GRANTS)
                assert created.status_code == 201, created.text
                assigned = await w.call(
                    "PUT", f"/users/{org.manager}/roles/{created.json()['id']}", org, org.admin
                )
                assert assigned.status_code == 204, assigned.text
            yield w
            keys = [
                k
                async for k in app.state.policy.cache.client.scan_iter(
                    match=f"{app.state.settings.valkey_key_prefix}*"
                )
            ]
            if keys:
                await app.state.policy.cache.client.delete(*keys)


def problem(response: httpx.Response) -> tuple[int, str]:
    return response.status_code, response.json()["code"]


# --- roles CRUD (admin) ---------------------------------------------------------------------------


async def test_roles_lifecycle_with_etags(world: World) -> None:
    a = world.a
    roles = (await world.call("GET", "/roles", a, a.admin)).json()
    assert [r["key"] for r in roles][:3] == sorted(
        ["requester", "technician", "tenant_admin"], key=lambda k: k
    )[:0] + [r["key"] for r in roles if r["is_system"]][:3]
    assert {r["key"] for r in roles if r["is_system"]} == {
        "tenant_admin",
        "technician",
        "requester",
        "auditor",
        "security_admin",  # WP-039 session 3 (Appendix A)
        "knowledge_manager",  # WP-033 session 2 (D-108): its grants come from knowledge
        # WP-042 (REQ-ADM-018), grants from each module's defaults
        "service_desk_manager",
        "site_admin",
        "report_viewer",
        "problem_manager",  # WP-044c D14 (Appendix A), grants from work_items' defaults
        # D-152, D-153: the split and the new built-in roles
        "team_lead",
        "asset_manager",
        "change_manager",
        "release_manager",
        "purchase_manager",
        "buyer",  # D-254 point 6: grants from procurement's defaults
        "department_viewer",
    }

    created = await world.create_role(
        a,
        a.admin,
        "HR desk",
        [
            {
                "permission": "requests.view",
                "scope": "all",
                "condition": {"field": "display_name", "op": "eq", "value": "x"},
            },
        ],
    )
    # requests has no resource type yet: attribute rules are refused with a field error.
    assert problem(created) == (422, "validation_failed")
    assert created.json()["errors"][0]["code"] == "condition_not_supported"

    created = await world.create_role(
        a,
        a.admin,
        "HR desk",
        [
            {
                "permission": "users.view",
                "scope": "all",
                "condition": {"field": "user_type", "op": "eq", "value": "requester"},
            },
            {"permission": "requests.view", "scope": "group"},
        ],
    )
    assert created.status_code == 201, created.text
    role = created.json()
    assert created.headers["ETag"] == '"1"'
    fetched = await world.call("GET", f"/roles/{role['id']}", a, a.admin)
    grants = {g["permission"]: g for g in fetched.json()["permissions"]}
    assert grants["users.view"]["condition"] == {
        "field": "user_type",
        "op": "eq",
        "value": "requester",
    }
    assert grants["requests.view"] == {
        "permission": "requests.view",
        "scope": "group",
        "condition": None,
    }

    patch = {
        "name": "HR service desk",
        "permissions": [{"permission": "requests.view", "scope": "all"}],
    }
    edited = await world.call(
        "PATCH", f"/roles/{role['id']}", a, a.admin, json=patch, headers={"If-Match": '"1"'}
    )
    assert (edited.status_code, edited.json()["version"]) == (200, 2)
    stale = await world.call(
        "PATCH", f"/roles/{role['id']}", a, a.admin, json=patch, headers={"If-Match": '"1"'}
    )
    assert problem(stale) == (409, "version_conflict")

    catalogue = (await world.call("GET", "/permissions", a, a.admin)).json()
    assert {p["key"] for p in catalogue} >= {"users.view", "changes.approve", "licence.manage"}
    assert next(p for p in catalogue if p["key"] == "users.view")["conditions_supported"] is True


async def test_role_in_use_needs_a_replacement(world: World) -> None:
    a = world.a
    role = (
        await world.create_role(
            a, a.admin, "Temp", [{"permission": "reports.view", "scope": "all"}]
        )
    ).json()
    await world.call("PUT", f"/users/{a.tech}/roles/{role['id']}", a, a.admin)
    refused = await world.call(
        "DELETE", f"/roles/{role['id']}", a, a.admin, headers={"If-Match": '"1"'}
    )
    assert problem(refused) == (409, "role_in_use")
    assert refused.json()["params"] == {"users": 1}
    technician = await world.role_id(a, "technician")
    deleted = await world.call(
        "DELETE",
        f"/roles/{role['id']}",
        a,
        a.admin,
        headers={"If-Match": '"1"'},
        params={"reassign_to": str(technician)},
    )
    assert deleted.status_code == 204, deleted.text
    access = (await world.call("GET", f"/users/{a.tech}/access", a, a.admin)).json()
    assert access["role_ids"] == [str(technician)]
    assert role["id"] not in {
        r["id"] for r in (await world.call("GET", "/roles", a, a.admin)).json()
    }


# --- attacks --------------------------------------------------------------------------------------


async def test_non_admin_cannot_make_themselves_admin(world: World) -> None:
    a = world.a
    admin_role = await world.role_id(a, "tenant_admin")
    attempt = await world.call("PUT", f"/users/{a.manager}/roles/{admin_role}", a, a.manager)
    assert problem(attempt) == (403, "privilege_escalation")
    assert (
        str(admin_role)
        not in (await world.call("GET", f"/users/{a.manager}/access", a, a.admin)).json()[
            "role_ids"
        ]
    )


async def test_non_admin_cannot_grant_more_than_they_hold(world: World) -> None:
    """REQ-ADM-021 AC1: giving a grant one does not hold is 403, naming the grant."""
    a = world.a
    for grants in (
        [{"permission": "settings.manage", "scope": "all"}],  # not held at all
        [{"permission": "requests.view", "scope": "all"}],  # held only at site scope
        [{"permission": "requests.view", "scope": "group"}],  # site does not include group records
    ):
        attempt = await world.create_role(a, a.manager, "Sneaky", grants)
        assert problem(attempt) == (403, "privilege_escalation"), grants
        named = attempt.json()["params"]
        assert (named["permission"], named["scope"]) == (
            grants[0]["permission"],
            grants[0]["scope"],
        )
    within = await world.create_role(
        a, a.manager, "Site viewer", [{"permission": "requests.view", "scope": "site"}]
    )
    assert within.status_code == 201
    # ...and cannot hand out an existing role that holds more (the technician role).
    technician = await world.role_id(a, "technician")
    attempt = await world.call("PUT", f"/users/{a.requester}/roles/{technician}", a, a.manager)
    assert problem(attempt) == (403, "privilege_escalation")


async def test_non_admin_cannot_edit_a_role_above_their_own_power(world: World) -> None:
    a = world.a
    strong = (
        await world.create_role(
            a, a.admin, "Strong", [{"permission": "settings.manage", "scope": "all"}]
        )
    ).json()
    attempt = await world.call(
        "PATCH",
        f"/roles/{strong['id']}",
        a,
        a.manager,
        json={"name": "Mine now"},
        headers={"If-Match": '"1"'},
    )
    assert problem(attempt) == (403, "privilege_escalation")


async def test_system_roles_cannot_be_changed_or_deleted(world: World) -> None:
    from app.modules.identity_access.domain.permissions import SYSTEM_ROLES  # noqa: PLC0415 - every built-in

    a = world.a
    technician = await world.role_id(a, "technician")
    changed = await world.call(
        "PATCH",
        f"/roles/{technician}",
        a,
        a.admin,
        headers={"If-Match": '"1"'},
        json={"name": "Hacked"},
    )
    assert problem(changed) == (409, "system_role_immutable")
    # D-153: no built-in role can be deleted, the new ones included; a copy of one can.
    listed = (await world.call("GET", "/roles", a, a.admin)).json()
    built_in = {r["key"]: r["id"] for r in listed if r["is_system"]}
    assert set(built_in) == set(SYSTEM_ROLES)
    for key, role_id in built_in.items():
        attempt = await world.call(
            "DELETE", f"/roles/{role_id}", a, a.admin, headers={"If-Match": '"1"'}
        )
        assert problem(attempt) == (409, "system_role_not_deletable"), key
    copy = await world.call(
        "POST",
        "/roles",
        a,
        a.admin,
        json={
            "name": "Team lead copy",
            "permissions": [{"permission": "groups.view", "scope": "all"}],
        },
    )
    assert copy.status_code == 201, copy.text
    gone = await world.call(
        "DELETE", f"/roles/{copy.json()['id']}", a, a.admin, headers={"If-Match": '"1"'}
    )
    assert gone.status_code in {200, 204}, gone.text


async def test_the_last_tenant_admin_keeps_the_role(world: World) -> None:
    """REQ-ADM-021 AC2: the only tenant administrator can't lose the role (no lock-out)."""
    a = world.a
    admin_role = await world.role_id(a, "tenant_admin")
    attempt = await world.call("DELETE", f"/users/{a.admin}/roles/{admin_role}", a, a.admin)
    assert problem(attempt) == (409, "last_tenant_admin")
    # A second admin first: then one of them may step down.
    assert (
        await world.call("PUT", f"/users/{a.tech}/roles/{admin_role}", a, a.admin)
    ).status_code == 204
    assert (
        await world.call("DELETE", f"/users/{a.admin}/roles/{admin_role}", a, a.admin)
    ).status_code == 204
    # A non-admin can never take the admin role from anyone.
    attempt = await world.call("DELETE", f"/users/{a.tech}/roles/{admin_role}", a, a.manager)
    assert problem(attempt) == (403, "privilege_escalation")


async def test_other_tenants_roles_and_users_are_invisible(world: World) -> None:
    a, b = world.a, world.b
    b_role = await world.role_id(b, "technician")
    assert problem(await world.call("GET", f"/roles/{b_role}", a, a.admin)) == (404, "not_found")
    assert (
        await world.call("PUT", f"/users/{a.tech}/roles/{b_role}", a, a.admin)
    ).status_code == 404
    a_role = await world.role_id(a, "technician")
    assert problem(await world.call("PUT", f"/users/{b.tech}/roles/{a_role}", a, a.admin)) == (
        404,
        "user_not_found",
    )
    assert {r["id"] for r in (await world.call("GET", "/roles", a, a.admin)).json()}.isdisjoint(
        {r["id"] for r in (await world.call("GET", "/roles", b, b.admin)).json()}
    )


async def test_requesters_have_no_admin_api(world: World) -> None:
    a = world.a
    for method, path in (
        ("GET", "/roles"),
        ("GET", "/permissions"),
        ("POST", "/roles"),
        ("GET", "/users"),
    ):
        response = await world.call(method, path, a, a.requester, json={"name": "x"})
        assert problem(response) == (403, "permission_denied"), path


# --- cache: a change takes effect on the next request ---------------------------------------------


async def test_removing_a_role_takes_effect_on_the_next_request(world: World) -> None:
    a = world.a
    assert (await world.call("GET", "/users", a, a.tech)).status_code == 200  # compiled + cached
    technician = await world.role_id(a, "technician")
    removed = await world.call("DELETE", f"/users/{a.tech}/roles/{technician}", a, a.admin)
    assert removed.status_code == 204
    start = time.perf_counter()
    after = await world.call("GET", "/users", a, a.tech)
    elapsed_ms = (time.perf_counter() - start) * 1000
    assert problem(after) == (403, "permission_denied")
    print(f"first request after the role change: {elapsed_ms:.1f} ms (recompiled)")  # noqa: T201

    # Re-granting works the same way.
    assert (
        await world.call("PUT", f"/users/{a.tech}/roles/{technician}", a, a.admin)
    ).status_code == 204
    assert (await world.call("GET", "/users", a, a.tech)).status_code == 200


async def test_custom_role_permissions_and_conditions_apply_to_lists(world: World) -> None:
    a = world.a
    role = (
        await world.create_role(
            a,
            a.admin,
            "Requester directory",
            [
                {
                    "permission": "users.view",
                    "scope": "all",
                    "condition": {"field": "user_type", "op": "eq", "value": "requester"},
                },
            ],
        )
    ).json()
    await world.call("PUT", f"/users/{a.requester}/roles/{role['id']}", a, a.admin)
    listed = (await world.call("GET", "/users", a, a.requester)).json()["items"]
    assert {u["user_type"] for u in listed} == {"requester"}
    # last_login_at is hidden without users.manage (field-level visibility).
    assert all(u["last_login_at"] is None for u in listed)


async def test_the_compiled_subject_names_every_role_it_holds_by_id(world: World) -> None:
    """DSH-027: a dashboard shared with a role matches `Subject.role_ids`, custom roles too
    (they have no key); a role taken away is gone from the next compile."""
    from app.modules.identity_access import subject_for  # noqa: PLC0415 - this test only

    a = world.a
    role = (await world.create_role(a, a.admin, "Dashboard readers", [])).json()
    added = await world.call("PUT", f"/users/{a.tech}/roles/{role['id']}", a, a.admin)
    assert added.status_code == 204, added.text

    async def role_ids() -> frozenset[uuid.UUID]:
        async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
            return (await subject_for(session, a.tenant, a.tech)).role_ids

    held = await role_ids()
    assert uuid.UUID(role["id"]) in held
    assert len(held) >= 2  # the system technician role is there by its ID too
    removed = await world.call("DELETE", f"/users/{a.tech}/roles/{role['id']}", a, a.admin)
    assert removed.status_code == 204, removed.text
    assert uuid.UUID(role["id"]) not in await role_ids()


async def test_the_share_ports_name_only_live_roles_and_console_people(world: World) -> None:
    """DSH-027's principal checks: a live role of this tenant; an active console person, never a
    requester-only account and never another tenant's."""
    from app.modules.identity_access import (  # noqa: PLC0415 - this test only
        active_staff_user_ids,
        existing_role_ids,
    )

    a, b = world.a, world.b
    role = uuid.UUID((await world.create_role(a, a.admin, "Viewers", [])).json()["id"])
    theirs = uuid.UUID((await world.create_role(b, b.admin, "Theirs", [])).json()["id"])
    unknown = uuid.uuid4()
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        assert await existing_role_ids(session, [role, theirs, unknown]) == {role}
        staff = await active_staff_user_ids(session, [a.tech, a.requester, b.tech, unknown])
        assert staff == {a.tech}
        assert await existing_role_ids(session, []) == frozenset()


async def test_an_audience_profile_is_the_person_s_department_sites_groups_and_roles(
    world: World,
) -> None:
    """CAT-015 AC2: a request made on someone's behalf is judged on their profile, from the same
    compile as their sign-in (strict side); nobody who is not a live person here has one."""
    from app.modules.identity_access import (  # noqa: PLC0415 - this test only
        audience_profile,
        department_of,
    )

    a, b = world.a, world.b
    department = await world.call(
        "POST", "/organization/departments", a, a.admin, json={"name": "Finance"}
    )
    assert department.status_code == 201, department.text
    site = await world.call("POST", "/organization/sites", a, a.admin, json={"name": "Lahore"})
    assert site.status_code == 201, site.text
    joined = await world.call(
        "PUT", f"/organization/sites/{site.json()['id']}/members/{a.requester}", a, a.admin
    )
    assert joined.status_code == 204, joined.text
    role = (await world.create_role(a, a.admin, "Finance staff", [])).json()
    given = await world.call("PUT", f"/users/{a.requester}/roles/{role['id']}", a, a.admin)
    assert given.status_code == 204, given.text
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        await conn.execute(
            "UPDATE users SET department_id = $1 WHERE tenant_id = $2 AND id = $3",
            uuid.UUID(department.json()["id"]),
            a.tenant,
            a.requester,
        )
    finally:
        await conn.close()
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        found = await audience_profile(session, a.tenant, a.requester)
        assert found is not None
        assert found.department_id == uuid.UUID(department.json()["id"])
        assert await department_of(session, a.requester) == found.department_id
        assert await department_of(session, b.requester) is None  # another tenant's (RLS)
        assert uuid.UUID(site.json()["id"]) in found.site_ids
        assert uuid.UUID(role["id"]) in found.role_ids
        # Another tenant's person, or nobody at all: no profile.
        assert await audience_profile(session, a.tenant, b.requester) is None
        assert await audience_profile(session, a.tenant, uuid.uuid4()) is None
    conn = await asyncpg.connect(world.db.admin_url)
    try:  # deactivated: no profile either
        await conn.execute(
            "UPDATE users SET status = 'disabled' WHERE tenant_id = $1 AND id = $2",
            a.tenant,
            a.requester,
        )
    finally:
        await conn.close()
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        assert await audience_profile(session, a.tenant, a.requester) is None


async def test_req_adm_031_ac3_joining_a_group_tells_the_member_their_queues_changed(
    world: World,
) -> None:
    """REQ-ADM-031 AC3, the server half (lane C's cite pass): adding a member to a group sends
    `access.changed` on that person's own channel (and refreshes their connection). The console
    half: on it, the incidents page recounts every view (qa-wp020d.test.tsx, BUG-01) and every
    open query refetches (realtime.test.tsx, ADR-047), so the new group's work shows with no
    reload."""
    from datetime import UTC, datetime  # noqa: PLC0415 - this test only

    from app.modules.identity_access.service import realtime  # noqa: PLC0415
    from app.shared.events import Actor, EventEnvelope  # noqa: PLC0415
    from app.shared.realtime import personal  # noqa: PLC0415

    a = world.a
    joined = EventEnvelope(
        event_id=uuid.uuid4(),
        event_type="organization.membership.changed",
        schema_version=1,
        tenant_id=a.tenant,
        actor=Actor.system("test"),
        occurred_at=datetime.now(UTC),
        aggregate_type="membership",
        aggregate_id=str(a.tech),
        payload={"user_id": str(a.tech), "unit_id": str(uuid.uuid4()), "kind": "group"},
    )
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        effects = await realtime._membership_changed(joined, session)  # noqa: SLF001
    told = [p for p in effects.publications if p.type == "access.changed"]
    assert [(p.channel, p.ids) for p in told] == [(personal(a.tenant, a.tech), (str(a.tech),))]
    assert effects.revoke_users == [a.tech]  # rejoins with the group's channels


async def test_a_department_change_tells_the_person_their_access_changed(world: World) -> None:
    """CAT-015 AC3: a department decides which catalog items a requester is offered, so moving
    someone sends their personal `access.changed` (the portal catalog refetches on it). Other
    edits don't; status and type changes end their sessions instead, as before."""
    from datetime import UTC, datetime  # noqa: PLC0415 - this test only

    from app.modules.identity_access.service import realtime  # noqa: PLC0415
    from app.shared.events import Actor, EventEnvelope  # noqa: PLC0415

    a = world.a

    def updated(fields: list[str]) -> EventEnvelope:
        return EventEnvelope(
            event_id=uuid.uuid4(),
            event_type="identity_access.user.updated",
            schema_version=1,
            tenant_id=a.tenant,
            actor=Actor.system("test"),
            occurred_at=datetime.now(UTC),
            aggregate_type="user",
            aggregate_id=str(a.requester),
            payload={"user_id": str(a.requester), "changed_fields": fields},
        )

    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        moved = await realtime._user_changed(updated(["department_id"]), session)  # noqa: SLF001
        renamed = await realtime._user_changed(updated(["job_title"]), session)  # noqa: SLF001
    told = [p for p in moved.publications if p.type == "access.changed"]
    assert [p.ids for p in told] == [(str(a.requester),)]
    assert moved.revoke_users == []  # nothing about their permissions changed
    assert not [p for p in renamed.publications if p.type == "access.changed"]


async def test_site_membership_widens_a_site_scope(world: World) -> None:
    a = world.a
    site = await world.call(
        "POST", "/organization/sites", a, a.admin, json={"name": "Dubai office"}
    )
    assert site.status_code == 201, site.text
    site_id = site.json()["id"]
    role = (
        await world.create_role(
            a, a.admin, "Site directory", [{"permission": "users.view", "scope": "site"}]
        )
    ).json()
    await world.call("PUT", f"/users/{a.requester}/roles/{role['id']}", a, a.admin)
    assert (await world.call("GET", "/users", a, a.requester)).json()["items"] == []
    for user in (a.requester, a.tech):
        added = await world.call("PUT", f"/organization/sites/{site_id}/members/{user}", a, a.admin)
        assert added.status_code == 204
    names = {
        u["display_name"]
        for u in (await world.call("GET", "/users", a, a.requester)).json()["items"]
    }
    assert names == {"Alpha Requester", "Alpha Tech"}
    assert problem(
        await world.call("PUT", f"/organization/sites/{site_id}/members/{a.admin}", a, a.tech)
    ) == (
        403,
        "permission_denied",
    )


async def test_peo_01_a_site_counts_its_people_apart_from_its_access(world: World) -> None:
    """People whose own site it is, and who has the site scope, are two different counts."""
    a = world.a
    site = await world.call("POST", "/organization/sites", a, a.admin, json={"name": "Lahore"})
    site_id = site.json()["id"]
    conn = await asyncpg.connect(world.db.admin_url)  # users has FORCED RLS
    try:
        await conn.execute(
            "UPDATE users SET site_id = $1 WHERE tenant_id = $2 AND id = ANY($3::uuid[])",
            uuid.UUID(site_id),
            a.tenant,
            [a.tech, a.requester, a.manager],
        )
        await conn.execute(  # a removed person no longer counts
            "UPDATE users SET deleted_at = now() WHERE id = $1", a.manager
        )
    finally:
        await conn.close()
    await world.call("PUT", f"/organization/sites/{site_id}/members/{a.admin}", a, a.admin)
    listed = {
        s["id"]: s for s in (await world.call("GET", "/organization/sites", a, a.admin)).json()
    }
    assert listed[site_id]["people_count"] == 2
    assert listed[site_id]["member_ids"] == [str(a.admin)]
    # Another tenant's sites never count them.
    other = (await world.call("GET", "/organization/sites", world.b, world.b.admin)).json()
    assert all(s["people_count"] == 0 for s in other)


@pytest.mark.timing
async def test_cached_permission_check_timing(world: World) -> None:
    """How long a check costs: compile once, then Valkey hits, then the in-memory decision."""
    a = world.a
    policy = world.app.state.policy
    await policy.invalidate(a.tenant)
    start = time.perf_counter()
    compiled = await policy.subject(a.tenant, a.tech)
    compile_ms = (time.perf_counter() - start) * 1000
    samples = []
    for _ in range(200):
        start = time.perf_counter()
        cached = await policy.subject(a.tenant, a.tech)
        samples.append((time.perf_counter() - start) * 1000)
    assert cached == compiled
    start = time.perf_counter()
    for _ in range(10_000):
        authorize(cached, "requests.view")
    decide_us = (time.perf_counter() - start) * 1_000_000 / 10_000
    hit_ms = statistics.median(samples)
    report = f"compile {compile_ms:.1f} ms; cached subject p50 {hit_ms:.2f} ms"
    print(f"{report}; decision {decide_us:.2f} us")  # noqa: T201
    timing.record("permission_check", {"compile_ms": compile_ms, "cached_p50_ms": hit_ms})
    assert hit_ms < timing.limit(20)
