"""REQ-SLA-006: the update cadence target (migration 0241). Real PostgreSQL.

The default policy gets "a public update at least every 2 hours on P1", with one escalation
level at the window's due moment. What the spec asks:

- AC1: no public update for the window marks an update breach, and the window's level runs.
- AC2: a public reply (or a public note) from staff restarts the clock; a private note does not.
- AC3: update breaches are counted apart from resolution breaches.

And the coordinator's conditions for 0241:

1. It pauses and resumes with the record's SLA clock, on the policy's calendar.
2. No window runs on a resolved, closed or cancelled record; reopening opens a fresh one.
3. The first window opens when the SLA applies, at creation (D-222, Haider's item 78).
4. Live: the record's update stamps change in the same save as the reply, with its event.
"""

import uuid
from datetime import timedelta
from typing import Any

import pytest

from tests.db import test_incidents_api
from tests.db.test_conversation_api import say
from tests.db.test_incidents_api import CONSOLE, World
from tests.db.test_sla_clock import POLICIES, _p1, _targets
from tests.db.test_sla_timers import _fire_all, _runs

pytestmark = [pytest.mark.db, pytest.mark.valkey]
world = test_incidents_api.world  # the incident world fixture, reused

UPDATE_LEVEL = {
    "kind": "update",
    "offset_seconds": 0,
    "recipients": [{"kind": "assignee"}],
}


async def _with_cadence(world: World, *, levels: bool = False) -> None:
    """The default policy: its targets as they are, plus P1 updates every 2 hours."""
    a = world.a
    (default,) = (await world.call("GET", POLICIES, a, a.admin)).json()
    targets = [
        {k: t[k] for k in ("kind", "priority", "amount", "unit", "source") if k in t}
        for t in default["targets"]
    ]
    # On the P1 resolution target's own calendar: left to the policy's default ("Operating
    # hours"), a record made after hours had its first window due the next morning, after its
    # around-the-clock resolution target, and firing every timer up to the window breached that
    # too (lane B's #893 queue run, 19:23Z). The same calendar: 2 hours before 4, at any hour.
    source = next(
        t.get("source", "site")
        for t in default["targets"]
        if t["kind"] == "resolution" and t.get("priority") == "p1"
    )
    body: dict[str, Any] = {
        "targets": [
            *targets,
            {"kind": "update", "priority": "p1", "amount": 2, "unit": "hours", "source": source},
        ]
    }
    if levels:
        body["levels"] = [UPDATE_LEVEL]
    saved = await world.call(
        "PATCH",
        f"/sla/policies/{default['id']}",
        a,
        a.admin,
        json=body,
        headers={**CONSOLE, "If-Match": f'"{default["version"]}"'},
    )
    assert saved.status_code == 200, saved.text


async def test_d222_the_first_window_opens_when_the_sla_applies(world: World) -> None:
    """D-222 (item 78): the update clock starts at the record's creation, when its SLA applies."""
    await _with_cadence(world)
    item = await _p1(world, world.a)
    rows = await _targets(world, item)
    window = rows["update:1"]
    assert window["state"] == "running"
    assert window["target_seconds"] == 2 * 3600
    assert item["update_due_at"] is not None
    assert item["update_sla_state"] == "running"
    # A P3 has no cadence: the policy sets it for P1 only.
    p3 = await _p1(world, world.a, priority="p3")
    assert "update:1" not in await _targets(world, p3)
    assert p3["update_due_at"] is None


async def test_ac1_ac3_a_missed_window_is_an_update_breach_and_its_level_runs(
    world: World,
) -> None:
    a = world.a
    await _with_cadence(world, levels=True)
    item = await _p1(world, a)
    due = (await _targets(world, item))["update:1"]["due_at"]
    fired = await _fire_all(world, a, item, due + timedelta(seconds=30))
    assert "breached:update:" in fired
    assert "escalated:update:1" in fired
    runs = await _runs(world, item)
    assert runs["update:1"]["state"] == "ran"
    fresh = await world.fresh(a, item)
    assert (fresh["update_sla_state"], fresh["update_breached"]) == ("breached", True)
    # AC3: an update breach is not a resolution breach.
    assert fresh["resolution_breached"] is False
    # A late public update meets the missed window; the record still counts the breach.
    late = await say(world, a, a.tech_a, fresh, kind="reply", body="<p>Still on it</p>")
    assert late.status_code == 201, late.text
    rows = await _targets(world, item)
    assert (rows["update:1"]["state"], rows["update:1"]["breached_at"]) == ("met", due)
    assert rows["update:2"]["state"] == "running"
    again = await world.fresh(a, item)
    assert (again["update_sla_state"], again["update_breached"]) == ("running", True)
    # Reports count update breaches apart from resolution ones.
    ran = await world.call(
        "POST",
        "/reports/run",
        a,
        a.admin,
        json={
            "definition": {
                "entity": "incident",
                "group_by": [{"field": "update_breached"}],
                "measures": ["count"],
                "filter": {"field": "id", "op": "eq", "value": item["id"]},
            }
        },
        headers=CONSOLE,
    )
    assert ran.status_code == 200, ran.text


async def test_ac2_a_public_reply_or_note_restarts_it_and_a_private_note_does_not(
    world: World,
) -> None:
    a = world.a
    await _with_cadence(world, levels=True)
    item = await _p1(world, a)
    first_due = (await _targets(world, item))["update:1"]["due_at"]
    private = await say(world, a, a.tech_a, item, body="<p>Checking logs</p>")
    assert private.status_code == 201, private.text
    rows = await _targets(world, item)
    assert "update:2" not in rows
    assert rows["update:1"]["state"] == "running"
    assert (await world.fresh(a, item))["last_public_update_at"] is None

    reply = await say(world, a, a.tech_a, item, kind="reply", body="<p>We are on it</p>")
    assert reply.status_code == 201, reply.text
    rows = await _targets(world, item)
    assert rows["update:1"]["state"] == "met"
    assert rows["update:2"]["state"] == "running"
    assert rows["update:2"]["due_at"] >= first_due
    # The met window's waiting level is cancelled; the new window has its own.
    runs = await world.sql(
        "SELECT t.round, r.state FROM sla_escalation_runs r JOIN sla_targets t"
        " ON t.id = r.target_id WHERE t.record_id = $1 AND t.kind = 'update' ORDER BY t.round",
        uuid.UUID(item["id"]),
    )
    assert [(r["round"], r["state"]) for r in runs] == [(1, "cancelled"), (2, "waiting")]

    note = await say(
        world, a, a.tech_a, item, body="<p>Fix is rolling out</p>", visibility="public"
    )
    assert note.status_code == 201, note.text
    rows = await _targets(world, item)
    assert rows["update:2"]["state"] == "met"
    assert rows["update:3"]["state"] == "running"
    # Condition 4: the record's stamps moved in the same save, with its change event.
    fresh = await world.fresh(a, item)
    assert fresh["last_public_update_at"] is not None
    assert fresh["update_due_at"] is not None
    events = await world.sql(
        "SELECT envelope FROM outbox_events WHERE aggregate_id = $1"
        " AND event_type = 'work_items.work_item.updated' ORDER BY id DESC LIMIT 1",
        item["id"],
    )
    assert "last_public_update_at" in str(events[0]["envelope"])


async def test_conditions_1_2_it_pauses_with_the_record_and_ends_with_it(world: World) -> None:
    a = world.a
    await _with_cadence(world)
    item = await _p1(world, a)
    waiting = await world.act(a, a.tech_a, item, "wait_requester", "more_information", "Logs")
    assert waiting.status_code == 200, waiting.text
    rows = await _targets(world, item)
    assert rows["update:1"]["state"] == "paused"
    assert waiting.json()["update_due_at"] is None  # paused: no due moment
    # A public update while on hold opens the next window paused too.
    reply = await say(world, a, a.tech_a, waiting.json(), kind="reply", body="<p>Waiting</p>")
    assert reply.status_code == 201, reply.text
    rows = await _targets(world, item)
    assert rows["update:2"]["state"] == "paused"
    resumed = await world.act(a, a.tech_a, await world.fresh(a, item), "resume")
    assert resumed.status_code == 200, resumed.text
    assert (await _targets(world, item))["update:2"]["state"] == "running"

    # Condition 2: resolving stops the window (never "met" by the resolution) ...
    resolved = await world.act(a, a.tech_a, resumed.json(), "resolve")
    assert resolved.status_code == 200, resolved.text
    rows = await _targets(world, item)
    assert (rows["update:2"]["state"], rows["update:2"]["met_at"]) == ("stopped", None)
    # ... a reply on a resolved record opens nothing ...
    after = await say(world, a, a.tech_a, resolved.json(), kind="reply", body="<p>Done</p>")
    assert after.status_code == 201, after.text
    assert "update:3" not in await _targets(world, item)
    # ... and reopening starts a fresh window.
    reopened = await world.act(
        a, a.tech_a, await world.fresh(a, item), "reopen", "not_fixed", "Again"
    )
    assert reopened.status_code == 200, reopened.text
    rows = await _targets(world, item)
    assert rows["update:3"]["state"] == "running"
    assert rows["update:3"]["used_seconds"] == 0
