"""The notify node on a real incident (WP-048b S2; REQ-WF-022; lane A's design).

- The node writes one work_items event; the one notification engine sends it, never the step.
- Its audience is the node's: the record's people it names (the requester here) and named
  people, resolved at send time; the engine's own access check still applies, so a named person
  who cannot see the record gets nothing.
- The message is the node's own words, in the recipient's language.
"""

import uuid
from typing import Any

from tests.db.test_incidents_api import World, world
from tests.db.test_notifications_api import deliveries, run_engine
from tests.db.test_workflow_events import _node, _start, _status, _workflow

__all__ = ["world"]  # the fixture, re-used


def _notice(*named: uuid.UUID) -> dict[str, Any]:
    return {
        "format": 1,
        "nodes": [
            _node("s", "start"),
            _node(
                "tell",
                "notify",
                audience={"relatives": ["requester"], "user_ids": [str(p) for p in named]},
                subject={"en": "Your laptop is ready", "ar": "حاسوبك جاهز"},
                body={"en": "Collect it from the service desk."},
            ),
            _node("e", "end"),
        ],
        "links": [
            {"from": "s", "port": "next", "to": "tell"},
            {"from": "tell", "port": "next", "to": "e"},
        ],
        "variables": [],
    }


async def test_req_wf_022_the_engine_sends_the_node_s_words_to_its_audience(world: World) -> None:
    a = world.a
    item = await world.create(a, a.admin)
    outsider = a.requester2  # a requester who cannot see someone else's incident
    instance = await _start(world, await _workflow(world, _notice(a.tech_a, outsider)), item["id"])
    assert await _status(world, instance) == "finished"  # the step itself sends nothing

    await run_engine(world, a)
    rows = [
        r for r in await deliveries(world, a, item) if r["event_code"].endswith("workflow_notice")
    ]
    sent = {(r["user_id"], r["channel"]) for r in rows if r["state"] == "sent"}
    assert (a.requester, "in_app") in sent
    assert (a.tech_a, "in_app") in sent
    # The engine's access check at send time: logged, never sent (REQ-NTF-010).
    barred = {(r["state"], r["reason"]) for r in rows if r["user_id"] == outsider}
    assert barred == {("suppressed", "no_access")}
    texts = {r["text_body"] for r in rows if r["user_id"] == a.tech_a}
    assert any(t and "Collect it from the service desk." in t for t in texts)


async def test_vmqa_44_group_lead_and_department_head_reach_the_head_without_a_group(
    world: World,
) -> None:
    """VMQA-44: "Group lead and department head" on an incident with a department but no group
    reached nobody (the head was looked up only when there was a group). It reaches the incident's
    department head now; the department is the incident's own (the requester's at creation)."""
    a = world.a
    made = await world.call(
        "POST",
        "/organization/departments",
        a,
        a.admin,
        json={"name": "Finance VMQA-44", "head_id": str(a.lead)},
    )
    assert made.status_code == 201, made.text
    item = await world.create(a, a.admin)
    await world.sql(
        "UPDATE work_items SET group_id = NULL, department_id = $1"
        " WHERE tenant_id = $2 AND id = $3",
        uuid.UUID(made.json()["id"]),
        a.tenant,
        uuid.UUID(item["id"]),
    )
    await _head_is_told(world, item)


async def test_vmqa_44_a_group_without_a_lead_still_reaches_the_department_head(
    world: World,
) -> None:
    """VMQA-44 on the VM (INC-68): the incident had a group with no lead and a department with a
    head. The lead's absence must not drop the head: group_head is the head alone."""
    a = world.a
    made = await world.call(
        "POST",
        "/organization/departments",
        a,
        a.admin,
        json={"name": "Finance VMQA-44b", "head_id": str(a.lead)},
    )
    assert made.status_code == 201, made.text
    group = await world.call(
        "POST", "/organization/groups", a, a.admin, json={"name": "No lead VMQA-44"}
    )
    assert group.status_code == 201, group.text
    assert group.json().get("lead_id") is None
    item = await world.create(a, a.admin)
    await world.sql(
        "UPDATE work_items SET group_id = $1, department_id = $2 WHERE tenant_id = $3 AND id = $4",
        uuid.UUID(group.json()["id"]),
        uuid.UUID(made.json()["id"]),
        a.tenant,
        uuid.UUID(item["id"]),
    )
    await _head_is_told(world, item)


async def _head_is_told(world: World, item: dict[str, Any]) -> None:
    """A notify node naming "group_head" reaches a.lead, the department's head."""
    a = world.a
    flow = {
        "format": 1,
        "nodes": [
            _node("s", "start"),
            _node(
                "tell",
                "notify",
                audience={"relatives": ["group_head"], "user_ids": []},
                subject={"en": "Heads up"},
                body={"en": "A finance incident."},
            ),
            _node("e", "end"),
        ],
        "links": [
            {"from": "s", "port": "next", "to": "tell"},
            {"from": "tell", "port": "next", "to": "e"},
        ],
        "variables": [],
    }
    instance = await _start(world, await _workflow(world, flow), item["id"])
    assert await _status(world, instance) == "finished"
    await run_engine(world, a)
    rows = [
        r for r in await deliveries(world, a, item) if r["event_code"].endswith("workflow_notice")
    ]
    assert (a.lead, "in_app", "sent") in {(r["user_id"], r["channel"], r["state"]) for r in rows}


async def test_vmqa_44_the_run_log_names_who_was_skipped_and_roles_that_named_nobody(
    world: World,
) -> None:
    """VMQA-44 (b), D-247: the notify step's log line says who it never sent the record to (no
    access, by name in the view) and which roles resolved to nobody, so "Next" never reads as
    "everyone was told". The engine still decides at send time (no_access, the test above)."""
    a = world.a
    item = await world.create(a, a.admin)
    await world.sql(
        "UPDATE work_items SET group_id = NULL, department_id = NULL"
        " WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(item["id"]),
    )
    outsider = a.requester2  # cannot see someone else's incident
    flow = _notice(a.tech_a, outsider)
    flow["nodes"][1]["config"]["audience"]["relatives"] = ["requester", "group_head"]
    instance = await _start(world, await _workflow(world, flow), item["id"])
    assert await _status(world, instance) == "finished"

    steps = await world.call("GET", f"/automation/workflows/instances/{instance}/steps", a, a.admin)
    assert steps.status_code == 200, steps.text
    # The line the node leaves by (its "command" line comes first).
    (tell,) = [s for s in steps.json() if s["node"] == "tell" and s["result"] == "next"]
    detail = tell["detail"]
    assert detail["told"] == 2  # the requester and tech_a
    assert detail["skipped"] == [str(outsider)]
    assert detail["nobody_for"] == ["group_head"]  # no group, no department: nobody
    (name,) = detail["skipped_names"]
    assert name
    assert name != str(outsider)  # a name, never the ID
