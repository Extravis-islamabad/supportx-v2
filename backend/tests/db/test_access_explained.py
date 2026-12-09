"""Why a person holds what they hold (ADM-024 (A)): the explanation is the compile, explained."""

import uuid
from typing import Any

import asyncpg

from app.core.tenancy import ANY_SOURCE, NO_SIGN_IN, TenantContext
from app.modules.identity_access.service.access_explained import explain_grants
from tests.db.test_access_api import Org, World, problem, world  # noqa: F401 - the fixture, reused


async def _sql(world: World, query: str, *args: Any) -> Any:  # noqa: F811, ANN401 - asyncpg result
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        return await conn.fetch(query, *args)
    finally:
        await conn.close()


async def _group_with(world: World, org: Org, person: uuid.UUID, name: str) -> uuid.UUID:  # noqa: F811 - the fixture's name
    """A support group with `person` as its one member (by SQL)."""
    group = uuid.uuid4()
    desk = await _sql(world, "SELECT id FROM desks WHERE tenant_id = $1 LIMIT 1", org.tenant)
    desk_id = (
        desk[0]["id"]
        if desk
        else (
            await _sql(
                world,
                "INSERT INTO desks (id, tenant_id, code, labels) VALUES"
                " (gen_random_uuid(), $1, 'it', '{}'::jsonb) RETURNING id",
                org.tenant,
            )
        )[0]["id"]
    )
    await _sql(
        world,
        "INSERT INTO support_groups (id, tenant_id, name, desk_id) VALUES ($1, $2, $3, $4)",
        group,
        org.tenant,
        name,
        desk_id,
    )
    await _sql(
        world,
        "INSERT INTO group_members (tenant_id, group_id, user_id) VALUES ($1, $2, $3)",
        org.tenant,
        group,
        person,
    )
    return group


async def _tech_with_a_group_role(world: World) -> tuple[uuid.UUID, uuid.UUID]:  # noqa: F811 - the fixture's name
    """The technician also holds a custom role through a support group: (role, group)."""
    a = world.a
    role = await world.create_role(
        a, a.admin, "Asset readers", [{"permission": "assets.view", "scope": "all"}]
    )
    assert role.status_code == 201, role.text
    role_id = uuid.UUID(role.json()["id"])
    group = await _group_with(world, a, a.tech, "Field engineers")
    carried = await world.call("PUT", f"/roles/{role_id}/groups/{group}", a, a.admin)
    assert carried.status_code == 204, carried.text
    return role_id, group


async def test_the_explanation_holds_exactly_the_compiled_grants(world: World) -> None:  # noqa: F811 - the fixture's name
    """For every person here and both sources: the explained subject is the compiled one, and
    the explained grants are its grants, each with at least one origin."""
    await _tech_with_a_group_role(world)
    a, policy = world.a, world.app.state.policy
    for person in (a.admin, a.manager, a.tech, a.requester):
        for source in (ANY_SOURCE, NO_SIGN_IN):
            async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
                compiled = await policy.compile(session, a.tenant, person, source=source)
                explained = await explain_grants(session, policy, a.tenant, person, source=source)
            assert explained.subject == compiled
            assert explained.blocked is None
            assert sorted((g.permission, g.scope, str(g.condition)) for g in explained.grants) == (
                sorted(
                    (key, g.scope, str(g.condition))
                    for key, grants in compiled.grants.items()
                    for g in grants
                )
            )
            assert all(g.origins for g in explained.grants)


async def test_each_grant_names_the_role_and_group_it_comes_from(world: World) -> None:  # noqa: F811 - the fixture's name
    role_id, group = await _tech_with_a_group_role(world)
    a = world.a
    got = await world.call("GET", f"/users/{a.tech}/access/explained", a, a.admin)
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["blocked"] is None
    assert body["source"] == "any"
    by_permission = {g["permission"]: g for g in body["grants"]}
    assets = by_permission["assets.view"]
    assert assets["scope"] == "all"
    through = [o for o in assets["origins"] if o["kind"] == "group_role"]
    # A custom role's key is generated: the UI names it by its name.
    assert [{k: v for k, v in o.items() if k != "role_key"} for o in through] == [
        {
            "kind": "group_role",
            "role_id": str(role_id),
            "role_name": "Asset readers",
            "group_id": str(group),
            "group_name": "Field engineers",
            "idp_alias": None,
            "idp_name": None,
            "only_via_sign_in": False,
            "support_grant_id": None,
        }
    ]
    # Their own technician role, by key, for the label.
    own = [o for g in body["grants"] for o in g["origins"] if o["kind"] == "role"]
    assert {o["role_key"] for o in own} == {"technician"}
    # A dropped grant says why; a covered one names the scope covering it.
    for dropped in body["dropped"]:
        assert dropped["reason"] in {
            "unknown_permission",
            "scope_not_allowed",
            "not_licensed",
            "covered",
        }
        assert (dropped["covered_by_scope"] is not None) is (dropped["reason"] == "covered")


async def test_only_role_managers_may_ask_and_the_look_is_audited(world: World) -> None:  # noqa: F811 - the fixture's name
    a = world.a
    for asker in (a.tech, a.requester):
        refused = await world.call("GET", f"/users/{a.admin}/access/explained", a, asker)
        assert problem(refused) == (403, "permission_denied")
    # The access manager holds roles.manage through a custom role.
    looked = await world.call(
        "GET", f"/users/{a.tech}/access/explained?source=no_sign_in", a, a.manager
    )
    assert looked.status_code == 200, looked.text
    assert looked.json()["source"] == "no_sign_in"
    rows = await _sql(
        world,
        "SELECT actor_id, object_id, details FROM audit_entries"
        " WHERE tenant_id = $1 AND action = 'user.access_explained' AND outcome = 'done'",
        a.tenant,
    )
    # The refusals above are logged as refusals; the one look that answered, as done.
    assert [(r["actor_id"], r["object_id"]) for r in rows] == [(a.manager, str(a.tech))]
    # The person looked at, never the grants.
    assert "grants" not in str(rows[0]["details"] or "")


async def test_another_tenants_person_is_not_found(world: World) -> None:  # noqa: F811 - the fixture's name
    a, b = world.a, world.b
    other = await world.call("GET", f"/users/{b.tech}/access/explained", a, a.admin)
    assert problem(other) == (404, "user_not_found")
    unknown = await world.call("GET", f"/users/{uuid.uuid4()}/access/explained", a, a.admin)
    assert problem(unknown) == (404, "user_not_found")


async def test_a_blocked_person_holds_nothing_and_says_why(world: World) -> None:  # noqa: F811 - the fixture's name
    a = world.a
    await _sql(
        world,
        "UPDATE users SET sign_in_blocked_at = now(), sign_in_block_reason_text = 'left'"
        " WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        a.tech,
    )
    body = (await world.call("GET", f"/users/{a.tech}/access/explained", a, a.admin)).json()
    assert body["blocked"] == "sign_in_blocked"
    assert body["grants"] == []
    assert body["dropped"] == []
