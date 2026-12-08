"""Why a person may or may not open a record (ADM-024 (B), REQ-ADM-024 AC1-AC3).

AC3 is the matrix: for every person and record, the explanation's verdict is the API's own (a GET
as that person for view, a save as that person for edit). The coordinator's conditions: no
record value in the answer, a field the asker may not see is counted and never named (a sealed
field), another tenant's person is 404, a deactivated person is explained as such.
"""

import uuid
from typing import Any

import asyncpg

from tests.db.test_access_api import Org, World, problem, world  # noqa: F401 - the fixture, reused


async def _sql(world: World, query: str, *args: Any) -> Any:  # noqa: F811, ANN401 - asyncpg result
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        return await conn.fetch(query, *args)
    finally:
        await conn.close()


async def _group(world: World, org: Org, name: str, members: list[uuid.UUID]) -> uuid.UUID:  # noqa: F811 - the fixture's name
    group = uuid.uuid4()
    desk = await _sql(world, "SELECT id FROM desks WHERE tenant_id = $1 LIMIT 1", org.tenant)
    desk_id = (
        desk[0]["id"]
        if desk
        else (
            await _sql(
                world,
                # The tenant's default IT desk, as a first record would make it (structure.py).
                "INSERT INTO desks (id, tenant_id, code, labels, is_default) VALUES"
                " (gen_random_uuid(), $1, 'it', '{}'::jsonb, true) RETURNING id",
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
    for member in members:
        await _sql(
            world,
            "INSERT INTO group_members (tenant_id, group_id, user_id) VALUES ($1, $2, $3)",
            org.tenant,
            group,
            member,
        )
    return group


async def _incident(world: World, org: Org, subject: str, group: uuid.UUID | None) -> str:  # noqa: F811 - the fixture's name
    body: dict[str, Any] = {"subject": subject, "requester_id": str(org.requester)}
    if group is not None:
        body["group_id"] = str(group)
    made = await world.call("POST", "/incidents", org, org.admin, json=body)
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


async def _explain(
    world: World,  # noqa: F811 - the fixture's name
    org: Org,
    record: str,
    person: uuid.UUID,
    *,
    action: str = "view",
    asker: uuid.UUID | None = None,
) -> Any:  # noqa: ANN401 - the JSON answer
    found = await world.call(
        "GET",
        f"/incidents/{record}/access/{person}?action={action}",
        org,
        asker or org.admin,
    )
    assert found.status_code == 200, found.text
    return found.json()


async def _saves(world: World, org: Org, record: str, person: uuid.UUID) -> bool:  # noqa: F811 - the fixture's name
    """Whether a save as `person` goes through (the edit the explanation must predict)."""
    current = await world.call("GET", f"/incidents/{record}", org, org.admin)
    version = current.json()["version"]
    saved = await world.call(
        "PATCH",
        f"/incidents/{record}",
        org,
        person,
        json={"subject": f"Checked by {person}"},
        headers={"If-Match": f'"{version}"'},
    )
    assert saved.status_code in {200, 403, 404}, saved.text
    return saved.status_code == 200


async def _setting_up(world: World) -> tuple[str, str, str]:  # noqa: F811 - the fixture's name
    """Three incidents: in the tech's group, in another group, and with no group."""
    a = world.a
    ours = await _group(world, a, "Service desk", [a.tech])
    theirs = await _group(world, a, "Network", [])
    return (
        await _incident(world, a, "In my group", ours),
        await _incident(world, a, "In another group", theirs),
        await _incident(world, a, "Nobody's yet", None),
    )


async def test_ac3_the_verdict_is_the_apis_own_for_every_person_and_record(world: World) -> None:  # noqa: F811 - the fixture's name
    a = world.a
    records = await _setting_up(world)
    for record in records:
        for person in (a.admin, a.tech, a.manager, a.requester):
            seen = await world.call("GET", f"/incidents/{record}", a, person)
            view = await _explain(world, a, record, person)
            assert view["allowed"] == (seen.status_code == 200), (record, person, view)
            # Each grant's own verdict never lets in what the whole refuses (no grant is
            # wider than the scope filter that ORs them), and some grant does when allowed.
            if view["allowed"] and not view["is_tenant_admin"]:
                assert any(g["admits"] for g in view["grants"]), view
            # Every grant names where it comes from (lane B's #834 note: the origin match).
            assert all(g["origins"] for g in view["grants"]), view
            edit = await _explain(world, a, record, person, action="edit")
            assert edit["allowed"] == await _saves(world, a, record, person), (record, person)


async def test_ac1_a_group_grant_names_its_role(world: World) -> None:  # noqa: F811 - the fixture's name
    a = world.a
    mine, _, _ = await _setting_up(world)
    view = await _explain(world, a, mine, a.tech)
    assert view["allowed"] is True
    assert view["reason"] is None
    admitting = [g for g in view["grants"] if g["admits"]]
    assert admitting
    names = {o["role_key"] for g in admitting for o in g["origins"]}
    assert "technician" in names


async def test_ac2_a_refusal_names_what_is_missing(world: World) -> None:  # noqa: F811 - the fixture's name
    a = world.a
    _, theirs, _ = await _setting_up(world)
    # The technician holds incidents.view, but no grant of it reaches the other group's record.
    refused = await _explain(world, a, theirs, a.tech)
    assert (refused["allowed"], refused["reason"], refused["refused_at"]) == (
        False,
        "out_of_scope",
        "view",
    )
    assert refused["grants"]
    assert not any(g["admits"] for g in refused["grants"])
    # The requester holds no staff view at all: the missing permission is the answer.
    none = await _explain(world, a, theirs, a.requester)
    assert (none["allowed"], none["reason"], none["permission"]) == (
        False,
        "no_permission",
        "incidents.view",
    )
    assert none["grants"] == []


async def test_the_asker_must_see_the_record_and_the_person_must_be_theirs(world: World) -> None:  # noqa: F811 - the fixture's name
    a, b = world.a, world.b
    mine, _, _ = await _setting_up(world)
    # The access manager holds roles.manage but may not view incidents: 404, never a hint.
    hidden = await world.call("GET", f"/incidents/{mine}/access/{a.tech}", a, a.manager)
    assert problem(hidden) == (404, "work_item_not_found")
    # Another tenant's person, or nobody: 404 user_not_found.
    for stranger in (b.tech, uuid.uuid4()):
        found = await world.call("GET", f"/incidents/{mine}/access/{stranger}", a, a.admin)
        assert problem(found) == (404, "user_not_found")
    # Without roles.manage: refused at the door.
    refused = await world.call("GET", f"/incidents/{mine}/access/{a.admin}", a, a.tech)
    assert problem(refused) == (403, "permission_denied")


async def test_a_deactivated_person_is_explained_as_such(world: World) -> None:  # noqa: F811 - the fixture's name
    a = world.a
    mine, _, _ = await _setting_up(world)
    await _sql(
        world,
        "UPDATE users SET status = 'disabled' WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        a.tech,
    )
    gone = await _explain(world, a, mine, a.tech)
    assert (gone["allowed"], gone["blocked"], gone["reason"]) == (
        False,
        "inactive",
        "no_permission",
    )
    assert gone["grants"] == []


async def test_fields_by_name_only_when_the_asker_sees_them_never_a_value(world: World) -> None:  # noqa: F811 - the fixture's name
    """Condition 1: a field withheld from the person is named only if the asker may see it; a
    sealed field (withheld from every filter, ADR-050) is counted, never named; no value ever."""
    a = world.a
    mine, _, _ = await _setting_up(world)
    await _sql(
        world,
        "INSERT INTO custom_fields (id, tenant_id, entity, key, field_type, labels, sensitive,"
        " seal_state) VALUES (gen_random_uuid(), $1, 'incident', 'payroll_ref', 'text',"
        " jsonb_build_object('en', 'Payroll reference'), true, 'sealed')",
        a.tenant,
    )
    technician = await world.role_id(a, "technician")
    for field, mode in (("impact_details", "masked"), ("custom.payroll_ref", "hidden")):
        await _sql(
            world,
            "INSERT INTO role_field_access (id, tenant_id, role_id, record_type, field, mode)"
            " VALUES (gen_random_uuid(), $1, $2, 'incident', $3, $4)",
            a.tenant,
            technician,
            field,
            mode,
        )
    answer = await _explain(world, a, mine, a.tech)
    assert answer["fields"] == [{"field": "impact_details", "mode": "masked"}]
    assert answer["unnamed_fields"] == 1
    text = str(answer)
    assert "payroll_ref" not in text
    assert "In my group" not in text  # the record's subject: no record value in the answer


async def test_each_look_is_audited_with_the_person_never_the_answer(world: World) -> None:  # noqa: F811 - the fixture's name
    a = world.a
    mine, _, _ = await _setting_up(world)
    await _explain(world, a, mine, a.tech)
    rows = await _sql(
        world,
        "SELECT actor_id, object_id, details FROM audit_entries"
        " WHERE tenant_id = $1 AND action = 'work_item.access_explained' AND outcome = 'done'",
        a.tenant,
    )
    assert [(r["actor_id"], r["object_id"]) for r in rows] == [(a.admin, mine)]
    details = str(rows[0]["details"] or "")
    assert str(a.tech) in details
    assert "grants" not in details


async def test_the_same_grant_from_two_roles_names_both(world: World) -> None:  # noqa: F811 - the fixture's name
    """Lane A's #834 note: one grant two roles give is one verdict, with both roles as origins."""
    a = world.a
    mine, _, _ = await _setting_up(world)
    role = await world.create_role(
        a, a.admin, "Desk readers", [{"permission": "incidents.view", "scope": "group"}]
    )
    assert role.status_code == 201, role.text
    given = await world.call("PUT", f"/users/{a.tech}/roles/{role.json()['id']}", a, a.admin)
    assert given.status_code == 204, given.text
    view = await _explain(world, a, mine, a.tech)
    # One verdict per (scope, condition), however many roles give it: never a duplicate.
    shapes = [(g["scope"], str(g["condition"])) for g in view["grants"]]
    assert len(shapes) == len(set(shapes)), view["grants"]
    at_group = [g for g in view["grants"] if g["scope"] == "group" and g["condition"] is None]
    assert len(at_group) == 1, view["grants"]
    names = {o["role_name"] or o["role_key"] for o in at_group[0]["origins"]}
    assert "Desk readers" in names, at_group
    # If the technician's own role grants it at the same scope too, it is named on the same one.
    technician_scopes = {
        g["scope"]
        for g in view["grants"]
        if any(o["role_key"] == "technician" for o in g["origins"])
    }
    if "group" in technician_scopes:
        assert "technician" in {o["role_key"] for o in at_group[0]["origins"]}
