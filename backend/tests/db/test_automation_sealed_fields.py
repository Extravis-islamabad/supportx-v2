"""Automation never names a sealed field (lane B's confirmed finding, 2026-12-06; option A).

Real PostgreSQL and Valkey, the incidents test world. A definition keeps its conditions and
actions in clear, so:

- at save, a business rule, trigger, routing rule or transition setting naming a sealed (or
  sensitive) custom field is refused, `automation_field_sealed` {field}; an update too;
- a field a live definition names is never switched to sensitive (409
  `custom_field_in_automation` {total, names}); once the definition goes, it is;
- on read, the value on a sealed field (a definition saved before this change) and on a field
  the reader's roles withhold is null, for that reader only; the stored row is untouched;
- a definition saved before this change can still be switched off or renamed, but any change to
  its conditions or actions must leave the sealed field out;
- a workflow draft naming one is refused, never stored; a draft or published version naming a
  field blocks sealing it, like any definition;
- `sealed_fields.report` lists the tenant's definitions naming a sealed field, never a value.

A "legacy" definition is made the way it was made before this change: saved while the field
was plain, then the field sealed by SQL (as `_sealed_field` does), skipping the switch's guard.
The values hold a space and "!", so "absent from the text" never passes by chance.
"""

import uuid
from typing import Any

import httpx
import pytest

from app.core.tenancy import TenantContext
from app.modules.automation.service import sealed_fields
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_automation_api import add_routing, add_rule, set_
from tests.db.test_automation_triggers_api import add_trigger, note, save_transition
from tests.db.test_field_access_reads import _custom_field
from tests.db.test_incidents_api import Org, World, problem, role
from tests.db.test_sensitive_switch import _state, _switch
from tests.db.test_view_filters_api import _forget, _sealed_field, _with_keys
from tests.db.test_workflows_api import NOTE_THEN_END, _match, _new, _node

pytestmark = [pytest.mark.db, pytest.mark.valkey, MODULE_LOOP]
__all__ = ["module_world", "shared_world"]  # the fixtures, used by name

SECRET = "AB 12345!"
SEALED = "automation_field_sealed"
KINDS = ("rules", "triggers", "routing", "transitions")


def _sealed(response: httpx.Response) -> list[tuple[str, dict[str, Any]]]:
    """The `automation_field_sealed` errors of a refusal: (field path, params)."""
    assert response.status_code == 422, response.text
    return [
        (e["field"], dict(e["params"])) for e in response.json()["errors"] if e["code"] == SEALED
    ]


async def _post(w: World, org: Org, path: str, body: dict[str, Any]) -> httpx.Response:
    return await w.call("POST", f"/automation/{path}", org, org.admin, json=body)


async def _put_transition(
    w: World,
    org: Org,
    version: int,
    **body: Any,  # noqa: ANN401 - JSON
) -> httpx.Response:
    return await w.call(
        "PUT",
        "/automation/transitions/resolve",
        org,
        org.admin,
        params={"record_type": "incident"},
        json=body,
        headers={"If-Match": f'"{version}"'},
    )


async def _seal(w: World, org: Org, key: str) -> None:
    """The field sealed behind the switch's back: what a definition saved earlier now names."""
    await w.sql(
        "UPDATE custom_fields SET sensitive = true, seal_state = 'sealed'"
        " WHERE tenant_id = $1 AND entity = 'incident' AND key = $2",
        org.tenant,
        key,
    )
    await _forget(w)


async def _definitions(w: World, org: Org, field: str) -> dict[str, dict[str, Any]]:
    """One of each kind naming `field` with SECRET (conditions, and actions where it has them)."""
    condition = {"field": field, "op": "eq", "value": SECRET}
    rule = await add_rule(
        w,
        org,
        name="Badge rule",
        conditions={"and": [condition, {"field": "priority", "op": "eq", "value": "p1"}]},
        actions=[set_(field, SECRET), set_("tags", ["badge"])],
    )
    trigger = await add_trigger(
        w,
        org,
        name="Badge trigger",
        events=["created"],
        conditions=condition,
        actions=[set_(field, SECRET)],
    )
    routing = await add_routing(
        w, org, name="Badge route", group_id=str(org.ga), conditions=condition
    )
    await save_transition(
        w, org, "resolve", conditions=condition, after_actions=[set_(field, SECRET)]
    )
    return {"rule": rule, "trigger": trigger, "routing": routing}


async def _stored(w: World, org: Org) -> dict[str, str]:
    """Each kind's stored conditions and actions, as text (straight from the tables)."""
    queries = {
        "rules": "SELECT coalesce(conditions::text, '') || actions::text AS t FROM business_rules"
        " WHERE tenant_id = $1 AND deleted_at IS NULL",
        "triggers": "SELECT coalesce(conditions::text, '') || actions::text AS t"
        " FROM automation_triggers WHERE tenant_id = $1 AND deleted_at IS NULL",
        "routing": "SELECT coalesce(conditions::text, '') AS t FROM routing_rules"
        " WHERE tenant_id = $1 AND deleted_at IS NULL",
        "transitions": "SELECT coalesce(conditions::text, '') || after_actions::text AS t"
        " FROM transition_settings WHERE tenant_id = $1",
    }
    return {
        kind: "".join(r["t"] for r in await w.sql(statement, org.tenant))
        for kind, statement in queries.items()
    }


async def _listed(w: World, org: Org, user: uuid.UUID, kind: str) -> httpx.Response:
    listed = await w.call(
        "GET", f"/automation/{kind}", org, user, params={"record_type": "incident"}
    )
    assert listed.status_code == 200, (kind, listed.text)
    return listed


def _nodes(tree: Any, field: str) -> list[dict[str, Any]]:  # noqa: ANN401 - JSON
    """Every condition or action naming `field`, anywhere in a definition."""
    found: list[dict[str, Any]] = []
    if isinstance(tree, dict):
        if tree.get("field") == field:
            found.append(tree)
        for value in tree.values():
            found += _nodes(value, field)
    elif isinstance(tree, list):
        for item in tree:
            found += _nodes(item, field)
    return found


# Conditions plus actions naming the field in each kind `_definitions` makes.
NAMED = {"rules": 2, "triggers": 2, "routing": 1, "transitions": 2}


async def _assert_masked(w: World, org: Org, user: uuid.UUID, field: str) -> None:
    for kind in KINDS:
        listed = await _listed(w, org, user, kind)
        nodes = _nodes(listed.json(), field)
        assert len(nodes) == NAMED[kind], (kind, listed.text)
        assert all(n["value"] is None for n in nodes), (kind, nodes)
        # The reader still sees what is tested: the field, and the operator of a condition.
        assert {n.get("op") for n in nodes if "op" in n} == {"eq"}, (kind, nodes)
        assert SECRET not in listed.text, kind
    # Values on other fields are untouched.
    (rule,) = (await _listed(w, org, user, "rules")).json()
    assert {"field": "priority", "op": "eq", "value": "p1"} in rule["conditions"]["and"]
    assert ["badge"] in [a["value"] for a in rule["actions"]]


async def _assert_shown(w: World, org: Org, user: uuid.UUID, field: str) -> None:
    for kind in KINDS:
        nodes = _nodes((await _listed(w, org, user, kind)).json(), field)
        assert len(nodes) == NAMED[kind], kind
        assert all(n["value"] == SECRET for n in nodes), (kind, nodes)


async def _reader(w: World, org: Org) -> uuid.UUID:
    """Tech A, given a role that may read automation (and keeping the technician role)."""
    reader = await role(w, org, "Rule reader", [("automation.view", "all")])
    assigned = await w.call("PUT", f"/users/{org.tech_a}/roles/{reader}", org, org.admin)
    assert assigned.status_code == 204, assigned.text
    return org.tech_a


# --- at save -------------------------------------------------------------------------------------


async def test_each_kind_of_definition_naming_a_sealed_field_is_refused_at_save(
    world: World,
) -> None:
    a = world.a
    field = await _sealed_field(world, a, "Passport number")
    condition = {"field": field, "op": "eq", "value": SECRET}
    rule = {"record_type": "incident", "name": "Passport", "events": ["create"]}
    trigger = {"record_type": "incident", "name": "Passport", "events": ["created"]}
    expected = {"field": field}
    # In conditions ...
    refused = await _post(
        world, a, "rules", {**rule, "conditions": condition, "actions": [set_("tags", ["x"])]}
    )
    assert _sealed(refused) == [("body.conditions", expected)]
    refused = await _post(
        world, a, "triggers", {**trigger, "conditions": condition, "actions": [note("Seen.")]}
    )
    assert _sealed(refused) == [("body.conditions", expected)]
    refused = await _post(
        world,
        a,
        "routing",
        {
            "record_type": "incident",
            "name": "Passport",
            "group_id": str(a.ga),
            "conditions": condition,
        },
    )
    assert _sealed(refused) == [("body.conditions", expected)]
    refused = await _put_transition(world, a, 0, conditions=condition)
    assert _sealed(refused) == [("body.conditions", expected)]
    # ... and in a `set` action.
    refused = await _post(world, a, "rules", {**rule, "actions": [set_(field, SECRET)]})
    assert _sealed(refused) == [("body.actions", expected)]
    refused = await _post(world, a, "triggers", {**trigger, "actions": [set_(field, SECRET)]})
    assert _sealed(refused) == [("body.actions", expected)]
    refused = await _put_transition(world, a, 0, after_actions=[set_(field, SECRET)])
    assert _sealed(refused) == [("body.after_actions", expected)]
    # Nothing was saved, so nothing keeps the value.
    assert all(SECRET not in text for text in (await _stored(world, a)).values())


async def test_a_plain_field_saves_and_an_update_adding_a_sealed_one_is_refused(
    world: World,
) -> None:
    a = world.a
    plain = f"custom.{await _custom_field(world, a, 'Room code')}"
    made = await _definitions(world, a, plain)  # all four save with a plain field
    sealed = await _sealed_field(world, a, "Badge number")
    condition = {"field": sealed, "op": "eq", "value": SECRET}
    expected = {"field": sealed}
    for kind, path in (("rule", "rules"), ("trigger", "triggers"), ("routing", "routing")):
        changed = await world.call(
            "PATCH",
            f"/automation/{path}/{made[kind]['id']}",
            a,
            a.admin,
            json={"conditions": condition},
            headers={"If-Match": f'"{made[kind]["version"]}"'},
        )
        assert _sealed(changed) == [("body.conditions", expected)], kind
    set_sealed = await world.call(
        "PATCH",
        f"/automation/triggers/{made['trigger']['id']}",
        a,
        a.admin,
        json={"actions": [set_(sealed, SECRET)]},
        headers={"If-Match": f'"{made["trigger"]["version"]}"'},
    )
    assert ("body.actions", expected) in _sealed(set_sealed)
    transition = await _put_transition(world, a, 1, conditions=condition)
    assert _sealed(transition) == [("body.conditions", expected)]
    # Every refusal left the definitions naming the plain field only.
    assert all(sealed not in text for text in (await _stored(world, a)).values())


# --- sealing a field automation names ------------------------------------------------------------


async def test_a_field_a_rule_names_is_never_sealed_until_the_rule_goes(world: World) -> None:
    _with_keys(world)
    a = world.a
    key = await _custom_field(world, a, "Locker code")
    rule = await add_rule(
        world,
        a,
        name="Locker rule",
        conditions={"field": f"custom.{key}", "op": "eq", "value": SECRET},
        actions=[set_("tags", ["locker"])],
    )
    refused = await _switch(world, a, key, sensitive=True)
    assert problem(refused) == (409, "custom_field_in_automation")
    params = refused.json()["params"]
    assert params["total"] == 1
    assert isinstance(params["total"], int)
    assert "Locker rule" in params["names"]
    assert await _state(world, a, key) == ("plain", False)
    removed = await world.call(
        "DELETE",
        f"/automation/rules/{rule['id']}",
        a,
        a.admin,
        headers={"If-Match": f'"{rule["version"]}"'},
    )
    assert removed.status_code == 204, removed.text
    switched = await _switch(world, a, key, sensitive=True)
    assert switched.status_code == 200, switched.text
    assert (await _state(world, a, key))[1] is True


async def test_routing_and_a_transition_block_sealing_too_and_an_unused_field_seals(
    world: World,
) -> None:
    _with_keys(world)
    a, b = world.a, world.b
    key = await _custom_field(world, a, "Desk code")
    condition = {"field": f"custom.{key}", "op": "eq", "value": SECRET}
    routing = await add_routing(
        world, a, name="Desk route", group_id=str(a.ga), conditions=condition
    )
    await save_transition(world, a, "resolve", conditions=condition)
    refused = await _switch(world, a, key, sensitive=True)
    assert problem(refused) == (409, "custom_field_in_automation")
    params = refused.json()["params"]
    assert params["total"] == 2
    assert {"Desk route", "resolve"} <= set(params["names"].split(", "))
    gone = await world.call(
        "DELETE",
        f"/automation/routing/{routing['id']}",
        a,
        a.admin,
        headers={"If-Match": f'"{routing["version"]}"'},
    )
    assert gone.status_code == 204, gone.text
    still = await _switch(world, a, key, sensitive=True)
    assert problem(still) == (409, "custom_field_in_automation")
    assert still.json()["params"]["total"] == 1
    reset = await world.call(
        "DELETE",
        "/automation/transitions/resolve",
        a,
        a.admin,
        params={"record_type": "incident"},
        headers={"If-Match": '"1"'},
    )
    assert reset.status_code == 204, reset.text
    assert (await _switch(world, a, key, sensitive=True)).status_code == 200
    # A field no definition of this tenant names seals, whatever another tenant's rules name.
    unused = await _custom_field(world, a, "Spare code")
    other = await _custom_field(world, b, "Spare code")
    assert other == unused  # the same key in both tenants: only RLS keeps B's rule out
    await add_rule(
        world,
        b,
        name="Beta spare",
        conditions={"field": f"custom.{other}", "op": "eq", "value": SECRET},
        actions=[set_("tags", ["spare"])],
    )
    switched = await _switch(world, a, unused, sensitive=True)
    assert switched.status_code == 200, switched.text
    assert (await _state(world, a, unused))[1] is True


# --- masked on read ------------------------------------------------------------------------------


async def test_a_legacy_definition_naming_a_sealed_field_reads_with_its_value_masked(
    world: World,
) -> None:
    a = world.a
    key = await _custom_field(world, a, "Badge code")
    field = f"custom.{key}"
    await _definitions(world, a, field)
    reader = await _reader(world, a)
    await _assert_shown(world, a, reader, field)  # plain: shown to whoever may read rules
    await _seal(world, a, key)
    stored = await _stored(world, a)
    for user in (a.admin, reader):  # every reader, the tenant admin too
        await _assert_masked(world, a, user, field)
    # Only the response is masked: the stored definitions are as they were.
    assert await _stored(world, a) == stored
    assert all(SECRET in text for text in stored.values())


async def test_an_area_admin_reads_their_types_definitions_with_sealed_values_masked(
    world: World,
) -> None:
    """WP-048a S3 x option A (the coordinator, #769's merge): the area right's read check and
    the sealed masking both apply. An incidents area admin (incidents.manage_automation, no
    automation.* right) may list incident definitions, but a sealed field's value stays masked;
    a list the area right doesn't open is refused whole, never shown in clear."""
    a = world.a
    key = await _custom_field(world, a, "Locker code")
    field = f"custom.{key}"
    await _definitions(world, a, field)
    area = await role(
        world,
        a,
        f"Incident area {uuid.uuid4().hex[:6]}",
        [("incidents.manage_automation", "all"), ("incidents.view", "all")],
    )
    given = await world.call("PUT", f"/users/{a.tech_b}/roles/{area}", a, a.admin)
    assert given.status_code == 204, given.text
    await _seal(world, a, key)
    read = 0
    for kind in KINDS:
        listed = await world.call(
            "GET", f"/automation/{kind}", a, a.tech_b, params={"record_type": "incident"}
        )
        assert SECRET not in listed.text, (kind, listed.status_code)
        if listed.status_code != 200:
            assert listed.status_code in (403, 404), (kind, listed.text)
            continue
        read += 1
        nodes = _nodes(listed.json(), field)
        assert len(nodes) == NAMED[kind], (kind, listed.text)
        assert all(n["value"] is None for n in nodes), (kind, nodes)
    assert read >= 2  # rules and triggers at least: the area right does open its own type


ORDERED = {"rules": 2, "routing": 1, "triggers": 2}  # the kinds with an order endpoint


@pytest.mark.parametrize("who", ["automation_admin", "area_admin"])
async def test_a_reorder_answers_with_sealed_values_masked_for_every_caller(
    world: World, who: str
) -> None:
    """Lane B's #769 review, the coordinator's scope: PUT /rules-order, /routing-order and
    /triggers-order answer with every definition of the type, so they mask as the lists do, for
    a full automation admin as for an incidents area admin. Before this they sent every legacy
    sealed value back in clear (on main since #770)."""
    a = world.a
    key = await _custom_field(world, a, f"Gate code {who}")
    field = f"custom.{key}"
    await _definitions(world, a, field)
    if who == "area_admin":
        area = await role(
            world,
            a,
            f"Incident area {uuid.uuid4().hex[:6]}",
            [("incidents.manage_automation", "all"), ("incidents.view", "all")],
        )
        given = await world.call("PUT", f"/users/{a.tech_b}/roles/{area}", a, a.admin)
        assert given.status_code == 204, given.text
        user = a.tech_b
    else:
        user = a.admin
    await _seal(world, a, key)
    answered = 0
    for kind, named in ORDERED.items():
        ids = [d["id"] for d in (await _listed(world, a, a.admin, kind)).json()]
        ordered = await world.call(
            "PUT",
            f"/automation/{kind}-order",
            a,
            user,
            json={"record_type": "incident", "ids": list(reversed(ids))},
        )
        assert SECRET not in ordered.text, (who, kind)
        if who == "area_admin" and ordered.status_code in (403, 404):
            continue  # refused whole is fine: nothing shown
        assert ordered.status_code == 200, (who, kind, ordered.text)
        nodes = _nodes(ordered.json(), field)
        assert len(nodes) >= min(named, NAMED[kind]), (who, kind, ordered.text)
        assert all(n["value"] is None for n in nodes), (who, kind, nodes)
        answered += 1
    # Refusals alone would pass the loop with nothing checked: the area admin must be answered
    # (and masked) by the type's reorders it manages, not only refused.
    assert answered >= (2 if who == "area_admin" else len(ORDERED)), (who, answered)


async def test_a_field_the_readers_roles_withhold_is_masked_for_them_only(world: World) -> None:
    a = world.a
    key = await _custom_field(world, a, "Salary grade")
    field = f"custom.{key}"
    await _definitions(world, a, field)
    reader = await _reader(world, a)
    await _assert_shown(world, a, reader, field)
    stored = await _stored(world, a)
    # ADR-047 "clearest wins": hidden only when every role the reader holds hides it.
    roles = await world.sql(
        "SELECT role_id FROM user_roles WHERE tenant_id = $1 AND user_id = $2", a.tenant, reader
    )
    assert len(roles) >= 2  # technician and the reader role
    for row in roles:
        await world.sql(
            "INSERT INTO role_field_access (id, tenant_id, role_id, record_type, field, mode)"
            " VALUES (gen_random_uuid(), $1, $2, 'incident', $3, 'hidden')",
            a.tenant,
            row["role_id"],
            field,
        )
    await _forget(world)
    await world.app.state.policy.invalidate(a.tenant)
    await _assert_masked(world, a, reader, field)
    await _assert_shown(world, a, a.admin, field)  # the admin's roles hide nothing
    assert await _stored(world, a) == stored


# --- the report ----------------------------------------------------------------------------------


async def test_the_report_lists_each_tenants_legacy_definitions_and_never_a_value(
    world: World,
) -> None:
    made: dict[uuid.UUID, tuple[str, dict[str, dict[str, Any]]]] = {}
    for org in (world.a, world.b):
        key = await _custom_field(world, org, "Card number")
        field = f"custom.{key}"
        ids = await _definitions(world, org, field)
        await add_rule(world, org, name="Plain rule", actions=[set_("tags", ["plain"])])
        await _seal(world, org, key)
        made[org.tenant] = (field, ids)
    a_field, b_field = made[world.a.tenant][0], made[world.b.tenant][0]
    assert a_field == b_field  # the same name in both: only RLS keeps the other tenant's out
    for org in (world.a, world.b):
        field, ids = made[org.tenant]
        async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
            found = await sealed_fields.report(
                session, org.tenant, {"incident": frozenset({field})}
            )
        assert sorted((r.kind, r.definition) for r in found) == sorted(
            [
                ("business_rule", ids["rule"]["id"]),
                ("trigger", ids["trigger"]["id"]),
                ("routing_rule", ids["routing"]["id"]),
                ("transition", "resolve"),
            ]
        )
        assert all(r.tenant_id == org.tenant for r in found)
        assert all((r.record_type, r.fields) == ("incident", (field,)) for r in found)
        assert SECRET not in repr(found)
    # The CLI (the coordinator, 12-06): as the migrator, one tenant at a time with
    # `app.tenant_id` set, so RLS keeps each tenant's rows to itself, never a bypass.
    from tooling import sealed_automation_report  # noqa: PLC0415

    everything = await sealed_automation_report.run(world.db.migrator_url)
    for org in (world.a, world.b):
        _, ids = made[org.tenant]
        mine = sorted((r.kind, r.definition) for r in everything if r.tenant_id == org.tenant)
        assert mine == sorted(
            [
                ("business_rule", ids["rule"]["id"]),
                ("trigger", ids["trigger"]["id"]),
                ("routing_rule", ids["routing"]["id"]),
                ("transition", "resolve"),
            ]
        )
    assert SECRET not in repr(everything)


# --- legacy definitions stay editable -----------------------------------------------------------


async def _patched(
    w: World,
    org: Org,
    path: str,
    current: dict[str, Any],
    **body: Any,  # noqa: ANN401 - JSON
) -> httpx.Response:
    return await w.call(
        "PATCH",
        f"/automation/{path}/{current['id']}",
        org,
        org.admin,
        json=body,
        headers={"If-Match": f'"{current["version"]}"'},
    )


async def test_a_legacy_rule_or_trigger_can_be_switched_off_and_renamed_but_keeps_no_sealed_change(
    world: World,
) -> None:
    a = world.a
    key = await _custom_field(world, a, "Pager code")
    field = f"custom.{key}"
    condition = {"field": field, "op": "eq", "value": SECRET}
    rule = await add_rule(
        world, a, name="Pager rule", conditions=condition, actions=[set_("tags", ["pager"])]
    )
    trigger = await add_trigger(
        world,
        a,
        name="Pager trigger",
        events=["created"],
        conditions=condition,
        actions=[note("Paged.")],
    )
    await _seal(world, a, key)
    still = {"and": [condition, {"field": "priority", "op": "eq", "value": "p1"}]}
    dropped = {"field": "priority", "op": "eq", "value": "p1"}
    for path, current in (("rules", rule), ("triggers", trigger)):
        off = await _patched(world, a, path, current, state="disabled")
        assert off.status_code == 200, (path, off.text)
        assert off.json()["state"] == "disabled"
        renamed = await _patched(world, a, path, off.json(), name="Pager, renamed")
        assert renamed.status_code == 200, (path, renamed.text)
        assert renamed.json()["name"] == "Pager, renamed"
        # The save's response never echoes the sealed value either (lane B, #770): the field
        # and operator are shown, the value is null.
        for response in (off, renamed):
            assert SECRET not in response.text, path
            shown = response.json()["conditions"]
            assert (shown["field"], shown["op"], shown["value"]) == (field, "eq", None), path
        # Changing the conditions while they still name the sealed field is refused ...
        kept = await _patched(world, a, path, renamed.json(), conditions=still)
        assert _sealed(kept) == [("body.conditions", {"field": field})], path
        # ... and dropping it is the way out.
        fixed = await _patched(world, a, path, renamed.json(), conditions=dropped)
        assert fixed.status_code == 200, (path, fixed.text)
        assert fixed.json()["conditions"] == dropped
    assert all(field not in text for text in (await _stored(world, a)).values())


# --- workflows ----------------------------------------------------------------------------------

WORKFLOWS = "/automation/workflows"


def _set_flow(field: str) -> dict[str, Any]:
    """Start, a field update setting `field` (a `values` key), end."""
    return {
        "format": 1,
        "nodes": [
            _node("s", "start"),
            _node("set", "field_update", values={field: SECRET}),
            _node("e", "end"),
        ],
        "links": [
            {"from": "s", "port": "next", "to": "set"},
            {"from": "set", "port": "next", "to": "e"},
        ],
        "variables": [],
    }


def _branch_flow(field: str) -> dict[str, Any]:
    """Start, a switch whose one case tests `field` (nested in a condition branch), end."""
    case = {
        "and": [
            {"field": "priority", "op": "eq", "value": "p1"},
            {"field": field, "op": "eq", "value": SECRET},
        ]
    }
    return {
        "format": 1,
        "nodes": [
            _node("s", "start"),
            _node("pick", "switch", cases=[{"port": "match", "condition": case}]),
            _node("e", "end"),
        ],
        "links": [
            {"from": "s", "port": "next", "to": "pick"},
            {"from": "pick", "port": "match", "to": "e"},
            {"from": "pick", "port": "default", "to": "e"},
        ],
        "variables": [],
    }


async def _workflow(w: World, org: Org, name: str) -> dict[str, Any]:
    made = await w.call(
        "POST",
        WORKFLOWS,
        org,
        org.admin,
        json={"record_type": "incident", "name": name},
        headers=_new(),
    )
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _draft(
    w: World, org: Org, flow: dict[str, Any], version: int, definition: dict[str, Any]
) -> httpx.Response:
    return await w.call(
        "PUT",
        f"{WORKFLOWS}/{flow['id']}/draft",
        org,
        org.admin,
        json={"definition": definition},
        headers=_match(version),
    )


async def _stored_draft(w: World, org: Org, flow: dict[str, Any]) -> str:
    (row,) = await w.sql(
        "SELECT draft::text AS d FROM workflows WHERE tenant_id = $1 AND id = $2",
        org.tenant,
        uuid.UUID(flow["id"]),
    )
    return str(row["d"])


async def test_a_workflow_draft_naming_a_sealed_field_is_refused_and_never_stored(
    world: World,
) -> None:
    a = world.a
    field = await _sealed_field(world, a, "Passport code")
    flow = await _workflow(world, a, "Passport flow")
    saved = await _draft(world, a, flow, 1, NOTE_THEN_END)
    assert saved.status_code == 200, saved.text
    before = await _stored_draft(world, a, flow)
    for definition, node in ((_set_flow(field), "set"), (_branch_flow(field), "pick")):
        refused = await _draft(world, a, flow, 2, definition)
        assert _sealed(refused) == [(f"body.node:{node}", {"field": field})], node
        assert await _stored_draft(world, a, flow) == before
    assert SECRET not in before


async def test_a_workflow_draft_or_published_version_blocks_sealing(world: World) -> None:
    _with_keys(world)
    a = world.a
    # A draft naming the field (a `values` key).
    drafted = await _custom_field(world, a, "Grade code")
    flow = await _workflow(world, a, "Grade flow")
    assert (await _draft(world, a, flow, 1, _set_flow(f"custom.{drafted}"))).status_code == 200
    refused = await _switch(world, a, drafted, sensitive=True)
    assert problem(refused) == (409, "custom_field_in_automation")
    assert (refused.json()["params"]["total"], refused.json()["params"]["names"]) == (
        1,
        "Grade flow",
    )
    # Only the published version naming it: the draft no longer does.
    published = await _custom_field(world, a, "Level code")
    other = await _workflow(world, a, "Published flow")
    saved = await _draft(world, a, other, 1, _set_flow(f"custom.{published}"))
    assert saved.status_code == 200, saved.text
    assert saved.json()["problems"] == [], saved.text
    out = await world.call(
        "POST", f"{WORKFLOWS}/{other['id']}/publish", a, a.admin, headers=_match(2)
    )
    assert out.status_code == 200, out.text
    replaced = await _draft(world, a, other, out.json()["version"], NOTE_THEN_END)
    assert replaced.status_code == 200, replaced.text
    assert f"custom.{published}" not in await _stored_draft(world, a, other)
    blocked = await _switch(world, a, published, sensitive=True)
    assert problem(blocked) == (409, "custom_field_in_automation")
    assert (blocked.json()["params"]["total"], blocked.json()["params"]["names"]) == (
        1,
        "Published flow",
    )
    assert await _state(world, a, published) == ("plain", False)


async def test_two_rules_of_one_name_count_twice_and_are_named_once(world: World) -> None:
    _with_keys(world)
    a = world.a
    key = await _custom_field(world, a, "Twin code")
    for _ in range(2):
        await add_rule(
            world,
            a,
            name="Twin rule",
            conditions={"field": f"custom.{key}", "op": "eq", "value": SECRET},
            actions=[set_("tags", ["twin"])],
        )
    refused = await _switch(world, a, key, sensitive=True)
    assert problem(refused) == (409, "custom_field_in_automation")
    assert refused.json()["params"] == {"total": 2, "names": "Twin rule"}


async def test_the_report_lists_a_legacy_workflow_and_publishing_it_is_refused(
    world: World,
) -> None:
    a = world.a
    key = await _custom_field(world, a, "Seat code")
    field = f"custom.{key}"
    flow = await _workflow(world, a, "Seat flow")
    saved = await _draft(world, a, flow, 1, _branch_flow(field))
    assert saved.status_code == 200, saved.text
    await _seal(world, a, key)
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        found = await sealed_fields.report(session, a.tenant, {"incident": frozenset({field})})
    assert [(r.kind, r.definition, r.record_type, r.fields) for r in found] == [
        ("workflow", flow["id"], "incident", (field,))
    ]
    assert SECRET not in repr(found)
    # Publishing counts the sealed field as a problem: nothing new is published naming it.
    refused = await world.call(
        "POST", f"{WORKFLOWS}/{flow['id']}/publish", a, a.admin, headers=_match(2)
    )
    assert problem(refused) == (422, "workflow_has_problems")
