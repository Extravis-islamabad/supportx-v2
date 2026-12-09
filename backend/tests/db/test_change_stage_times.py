"""REQ-CHG-016: a change's planned and actual times per stage. Real PostgreSQL.

- AC1: the implementation's actual start is stamped when the work starts ("implementation in
  progress"), not when the approved change lands in "scheduled"; its completing status stamps
  the actual end. Each stage still records when it was entered and left.
- AC2: correcting an actual time needs a reason and If-Match; history keeps it with the reason,
  and the audit log records it.
"""

from datetime import UTC, datetime
from typing import Any

import pytest

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_changes_api import CHG, _approve_pending, a_change, move
from tests.db.test_incidents_api import CONSOLE, Org, World, problem

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixture, re-used


async def _scheduled(world: World, org: Org) -> dict[str, Any]:
    """A change through submission, planning and the CAB: in "implementation scheduled"."""
    item = await a_change(world, org)
    item = (await move(world, org, item, "submission_awaiting_acceptance")).json()
    item = await _approve_pending(world, org, item)
    wrote = await world.call(
        "PUT",
        f"{CHG}/{item['id']}/plan/backout",
        org,
        org.admin,
        json={"content": "<p>Restore the saved configuration</p>"},
        headers={"If-Match": '"0"', **CONSOLE},
    )
    assert wrote.status_code == 200, wrote.text
    item = (await world.call("GET", f"{CHG}/{item['id']}", org, org.admin)).json()
    item = (await move(world, org, item, "planning_awaiting_approval")).json()
    item = await _approve_pending(world, org, item)
    item = await _approve_pending(world, org, item)
    assert (item["stage"], item["status"]) == ("implementation", "implementation_scheduled")
    return dict(item)


async def _row(world: World, org: Org, item: dict[str, Any], stage: str) -> dict[str, Any]:
    shown = (await world.call("GET", f"{CHG}/{item['id']}/schedule", org, org.admin)).json()
    return dict(next(s for s in shown if s["stage"] == stage))


def _at(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


async def test_req_chg_016_ac1_the_work_starts_in_progress_not_when_scheduled(
    world: World,
) -> None:
    a = world.a
    item = await _scheduled(world, a)
    booked = await _row(world, a, item, "implementation")
    assert (booked["actual_start"], booked["actual_end"]) == (None, None)  # booked, not started
    # The stage itself was entered: the rail's entry says when.
    entered = (await world.call("GET", f"{CHG}/{item['id']}/stages", a, a.admin)).json()
    current = next(s for s in entered["rail"] if s["stage"] == "implementation")
    assert current["entries"][-1]["entered_at"] is not None

    before = datetime.now(UTC)
    started = await move(world, a, item, "implementation_in_progress")
    assert started.status_code == 200, started.text
    row = await _row(world, a, item, "implementation")
    start = _at(row["actual_start"])
    assert start is not None
    assert start >= before
    assert row["actual_end"] is None

    # The outcome, then the completing status ends it; the start stays the first one.
    outcome = await world.call(
        "PATCH",
        f"{CHG}/{item['id']}/schedule/implementation",
        a,
        a.admin,
        json={"outcome": "successful"},
        headers={"If-Match": f'"{row["version"]}"', **CONSOLE},
    )
    assert outcome.status_code == 200, outcome.text
    fresh = (await world.call("GET", f"{CHG}/{item['id']}", a, a.admin)).json()
    done = await move(world, a, fresh, "implementation_implemented")
    assert done.status_code == 200, done.text
    row = await _row(world, a, item, "implementation")
    assert _at(row["actual_start"]) == start
    end = _at(row["actual_end"])
    assert end is not None
    assert end >= start


async def test_req_chg_016_ac2_a_correction_needs_a_reason_and_is_kept(world: World) -> None:
    a = world.a
    item = await _scheduled(world, a)
    await move(world, a, item, "implementation_in_progress")
    row = await _row(world, a, item, "implementation")
    corrected = "2026-11-30T22:30:00+00:00"
    path = f"{CHG}/{item['id']}/schedule/implementation"

    no_reason = await world.call(
        "PATCH",
        path,
        a,
        a.admin,
        json={"actual_start": corrected},
        headers={"If-Match": f'"{row["version"]}"', **CONSOLE},
    )
    assert problem(no_reason)[0] == 422
    stale = await world.call(
        "PATCH",
        path,
        a,
        a.admin,
        json={"actual_start": corrected, "reason": "The window log"},
        headers={"If-Match": f'"{row["version"] + 5}"', **CONSOLE},
    )
    assert stale.status_code == 409, stale.text
    fixed = await world.call(
        "PATCH",
        path,
        a,
        a.admin,
        json={"actual_start": corrected, "reason": "The window log says 22:30"},
        headers={"If-Match": f'"{row["version"]}"', **CONSOLE},
    )
    assert fixed.status_code == 200, fixed.text
    assert _at(fixed.json()["actual_start"]) == _at(corrected)
    # History keeps the correction with its reason ...
    history = (await world.call("GET", f"{CHG}/{item['id']}/history", a, a.admin)).json()
    lines = [
        (entry.get("reason"), change["field"])
        for entry in history["items"]
        for change in entry["changes"]
    ]
    assert ("The window log says 22:30", "schedule.implementation.actual_start") in lines
    # ... and the audit log records who corrected what.
    audited = await world.sql(
        "SELECT details FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'change.actual_time_corrected' AND object_id = $2",
        a.tenant,
        item["id"],
    )
    assert len(audited) == 1
    assert "actual_start" in str(audited[0]["details"])
