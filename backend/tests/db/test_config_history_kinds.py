"""Configuration history and restore for each other kind (REQ-RUL-026 slice 1). Real PostgreSQL.

Business rules are covered in test_config_history.py; here each other kind's own path:
- a trigger, a routing rule and an SLA policy: a change shows old and new, and the earlier
  version comes back through the normal change, audited as `<kind>.restored`;
- a notification rule keeps one history per event across a reset (the shipped default is a
  version too, and restoring it is a reset); a version naming a person who no longer exists is
  refused with a 422 naming the field, never saved with a dead ID (lane B).
"""

import uuid
from typing import Any

import pytest

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_automation_api import add_routing, set_
from tests.db.test_automation_triggers_api import add_trigger
from tests.db.test_incidents_api import CONSOLE, Org, World, problem
from tests.db.test_notifications_api import _rule
from tests.db.test_sla_policies_api import _match, _policy, _row

pytestmark = [pytest.mark.db, pytest.mark.valkey, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, used by name

RULES = "/notifications/rules"
POLICY = "/sla/policies"  # one policy (its list is under its record type)


def _contains(word: str) -> dict[str, Any]:
    return {"field": "subject", "op": "contains", "value": word}


def _if(version: int) -> dict[str, str]:
    return {"If-Match": f'"{version}"', **CONSOLE}


async def _audited(world: World, org: Org, action: str, object_id: str) -> int:
    rows = await world.sql(
        "SELECT count(*) AS n FROM audit_entries WHERE tenant_id = $1 AND action = $2"
        " AND object_id = $3 AND outcome = 'done'",
        org.tenant,
        action,
        object_id,
    )
    return int(rows[0]["n"])


async def _round_trip(world: World, org: Org, base: str, made: dict[str, Any]) -> dict[str, Any]:
    """Change the condition, see the difference, restore version 1; the restored answer."""
    changed = await world.call(
        "PATCH",
        f"{base}/{made['id']}",
        org,
        org.admin,
        json={"conditions": _contains("printer")},
        headers=_if(made["version"]),
    )
    assert changed.status_code == 200, changed.text
    got = (await world.call("GET", f"{base}/{made['id']}/history", org, org.admin)).json()
    assert [v["kind"] for v in got["versions"]] == ["updated", "created"]
    shown = await world.call(
        "GET", f"{base}/{made['id']}/history/{made['version']}", org, org.admin
    )
    (difference,) = shown.json()["differences"]
    assert (difference["field"], difference["version_value"]["value"]) == ("conditions", "laptop")
    back = await world.call(
        "POST",
        f"{base}/{made['id']}/history/{made['version']}/restore",
        org,
        org.admin,
        headers=_if(changed.json()["version"]),
    )
    assert back.status_code == 200, back.text
    return dict(back.json())


async def test_req_rul_026_a_trigger_s_history_and_restore(world: World) -> None:
    a = world.a
    made = await add_trigger(
        world,
        a,
        name=f"T {uuid.uuid4().hex[:6]}",
        events=["created"],
        conditions=_contains("laptop"),
        actions=[set_("priority", "p2")],
    )
    back = await _round_trip(world, a, "/automation/triggers", made)
    assert back["conditions"]["value"] == "laptop"
    assert await _audited(world, a, "automation.trigger_restored", made["id"]) == 1


async def test_req_rul_026_a_routing_rule_s_history_and_restore(world: World) -> None:
    a = world.a
    made = await add_routing(
        world,
        a,
        name=f"R {uuid.uuid4().hex[:6]}",
        group_id=str(a.ga),
        conditions=_contains("laptop"),
    )
    back = await _round_trip(world, a, "/automation/routing", made)
    assert back["conditions"]["value"] == "laptop"
    assert await _audited(world, a, "automation.routing_restored", made["id"]) == 1


async def test_req_rul_026_an_sla_policy_s_history_and_restore(world: World) -> None:
    a = world.a
    made = await _policy(world, a, name=f"P {uuid.uuid4().hex[:6]}")
    changed = await world.call(
        "PATCH",
        f"{POLICY}/{made['id']}",
        a,
        a.admin,
        json={"targets": [_row("first_response", 30, unit="minutes"), _row("resolution", 8)]},
        headers=_match(made["version"]),
    )
    assert changed.status_code == 200, changed.text
    got = (await world.call("GET", f"{POLICY}/{made['id']}/history", a, a.admin)).json()
    assert (got["versions"][0]["kind"], got["versions"][0]["changed"]) == ("updated", ["targets"])
    back = await world.call(
        "POST",
        f"{POLICY}/{made['id']}/history/{made['version']}/restore",
        a,
        a.admin,
        headers=_match(changed.json()["version"]),
    )
    assert back.status_code == 200, back.text
    amounts = sorted(t["amount"] for t in back.json()["targets"] if t["amount"] is not None)
    assert amounts == sorted(t["amount"] for t in made["targets"] if t["amount"] is not None)
    assert await _audited(world, a, "sla.policy_restored", made["id"]) == 1
    # A technician reads policies but never their history.
    assert (
        await world.call("GET", f"{POLICY}/{made['id']}/history", a, a.tech_a)
    ).status_code == 403


async def test_req_rul_026_a_notification_rule_keeps_one_history_across_a_reset(
    world: World,
) -> None:
    a = world.a
    code = "incident.assigned"
    rules = (await world.call("GET", RULES, a, a.admin)).json()
    default = next(r for r in rules if r["event_code"] == code)
    saved = await world.call(
        "PUT",
        f"{RULES}/{code}",
        a,
        a.admin,
        json={**_rule(default), "recipients": ["assignee", "followers"]},
        headers=_if(default["version"]),
    )
    assert saved.status_code == 200, saved.text
    reset = await world.call(
        "DELETE", f"{RULES}/{code}", a, a.admin, headers=_if(saved.json()["version"])
    )
    assert reset.status_code == 200, reset.text
    got = (await world.call("GET", f"{RULES}/{code}/history", a, a.admin)).json()
    kinds = [(v["kind"], v["version"]) for v in got["versions"]]
    first = saved.json()["version"]
    assert kinds[:2] == [("updated", first + 1), ("updated", first)]  # the reset, the save
    # The saved version comes back over the default ("0" while the default applies).
    back = await world.call(
        "POST", f"{RULES}/{code}/history/{first}/restore", a, a.admin, headers=_if(0)
    )
    assert back.status_code == 200, back.text
    assert back.json()["recipients"] == ["assignee", "followers"]
    assert back.json()["version"] == first + 2  # carries on after the reset
    newest = (await world.call("GET", f"{RULES}/{code}/history", a, a.admin)).json()["versions"][0]
    assert (newest["kind"], newest["restored_from"]) == ("restored", first)
    # A version naming someone who no longer exists is refused, never saved with a dead ID.
    gone = await world.call(
        "PUT",
        f"{RULES}/{code}",
        a,
        a.admin,
        json={**_rule(back.json()), "user_ids": [str(uuid.uuid4())]},
        headers=_if(back.json()["version"]),
    )
    assert gone.status_code == 200, gone.text
    again = await world.call(
        "PUT",
        f"{RULES}/{code}",
        a,
        a.admin,
        json={**_rule(gone.json()), "user_ids": []},
        headers=_if(gone.json()["version"]),
    )
    assert again.status_code == 200, again.text
    refused = await world.call(
        "POST",
        f"{RULES}/{code}/history/{gone.json()['version']}/restore",
        a,
        a.admin,
        headers=_if(again.json()["version"]),
    )
    assert problem(refused)[0] == 422
    assert [e["field"] for e in refused.json()["errors"]] == ["body.user_ids"]
    rules = (await world.call("GET", RULES, a, a.admin)).json()
    kept = next(r for r in rules if r["event_code"] == code)
    assert (kept["version"], kept["user_ids"]) == (again.json()["version"], [])  # nothing saved
