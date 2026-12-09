"""REQ-ASG-015: explain and test an assignment. Real PostgreSQL.

- AC2 (test): sample values give the group and technician a save would choose, through the
  same live steps, and change nothing (no run row, no round-robin turn moved, no event). Parity:
  a test and then a real create pick the same person, for round robin and load balancing.
- AC1 (explain): the auto-assign history entry keeps every group member with the reason they
  were or were not picked (person IDs and counts only), shown to automation admins only; anyone
  else sees the method alone (the coordinator).

The incident world: GA = {tech A, tech C}, GB = {tech B, tech C}.
"""

import uuid
from typing import Any

import pytest

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_automation_api import switch_on
from tests.db.test_incidents_api import CONSOLE, Org, World, problem

pytestmark = [pytest.mark.db, pytest.mark.valkey, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixture, re-used

TEST = "/incidents/assignment/test"


async def _test(world: World, org: Org, user: uuid.UUID, **values: Any) -> Any:  # noqa: ANN401 - httpx response
    return await world.call("POST", TEST, org, user, json={"values": values}, headers=CONSOLE)


async def _writes(world: World, org: Org) -> tuple[int, Any, int]:
    """Assignment run rows, the round-robin turns, and outbox events, for this tenant."""
    rows = await world.sql(
        "SELECT (SELECT count(*) FROM automation_runs WHERE tenant_id = $1 AND kind = 'assignment')"
        " AS runs, (SELECT coalesce(json_agg(json_build_object('u', user_id, 'at',"
        " last_assigned_at) ORDER BY user_id), '[]') FROM assignment_turns WHERE tenant_id = $1)"
        " AS turns, (SELECT count(*) FROM outbox_events WHERE tenant_id = $1) AS events",
        org.tenant,
    )
    return rows[0]["runs"], rows[0]["turns"], rows[0]["events"]


async def test_req_asg_015_ac2_round_robin_test_matches_the_real_save_and_writes_nothing(
    world: World,
) -> None:
    a = world.a
    await switch_on(world, a, a.ga)
    for _ in range(3):  # the turn moves on each save; the test follows it every time
        before = await _writes(world, a)
        tested = await _test(world, a, a.admin, group_id=str(a.ga), subject="Printer down")
        assert tested.status_code == 200, tested.text
        assert await _writes(world, a) == before  # AC2: nothing written
        body = tested.json()
        assert body["group_id"] == str(a.ga)
        assert body["method"] == "round_robin"
        picked = body["technician_id"]
        assert picked in {str(a.tech_a), str(a.tech_c)}
        outcomes = {c["user_id"]: c["outcome"] for c in body["candidates"]}
        assert outcomes[picked] == "picked"
        assert set(outcomes.values()) <= {"picked", "not_this_turn"}
        assert body["people"][picked]["display_name"]
        made = await world.create(a, a.admin, group_id=str(a.ga))
        assert made["technician_id"] == picked  # parity: the save chose the same person


async def test_req_asg_015_ac2_load_balancing_and_an_away_member(world: World) -> None:
    a = world.a
    await switch_on(world, a, a.gb, method="load_balancing")
    away = await world.call(
        "PUT", f"/automation/availability/{a.tech_b}", a, a.tech_b, json={"state": "away"}
    )
    assert away.status_code == 200, away.text
    try:
        tested = (await _test(world, a, a.admin, group_id=str(a.gb))).json()
        outcomes = {c["user_id"]: c["outcome"] for c in tested["candidates"]}
        assert outcomes[str(a.tech_b)] == "away"
        assert outcomes[str(a.tech_c)] == "picked"
        made = await world.create(a, a.admin, group_id=str(a.gb))
        assert made["technician_id"] == str(a.tech_c)
    finally:
        await world.call(
            "PUT",
            f"/automation/availability/{a.tech_b}",
            a,
            a.tech_b,
            json={"state": "available"},
        )


async def test_req_asg_015_ac1_history_explains_to_admins_only(world: World) -> None:
    a = world.a
    await switch_on(world, a, a.ga)
    made = await world.create(a, a.admin, group_id=str(a.ga))
    # The admin: every GA member with a reason, named.
    admin_view = (await world.call("GET", f"/incidents/{made['id']}/history", a, a.admin)).json()
    entry = next(
        e for e in admin_view["items"] if (e.get("automation") or {}).get("kind") == "auto_assign"
    )
    considered = {c["user_id"]: c["outcome"] for c in entry["automation"]["candidates"]}
    assert set(considered) == {str(a.tech_a), str(a.tech_c)}  # AC1: every member
    assert considered[made["technician_id"]] == "picked"
    assert all(
        set(c) == {"user_id", "outcome", "load", "open_count"}
        for c in entry["automation"]["candidates"]
    )
    assert all(uid in admin_view["people"] for uid in considered)
    # A technician who may see the record, but is no automation admin: the method only.
    tech_view = (await world.call("GET", f"/incidents/{made['id']}/history", a, a.tech_a)).json()
    tech_entry = next(
        e for e in tech_view["items"] if (e.get("automation") or {}).get("kind") == "auto_assign"
    )
    assert tech_entry["automation"]["method"] == "round_robin"
    assert "candidates" not in tech_entry["automation"]
    assert "load_cap" not in tech_entry["automation"]
    # The run log keeps it too (also when nobody is picked), IDs and counts only.
    stored = await world.sql(
        "SELECT detail FROM automation_runs WHERE tenant_id = $1 AND record_id = $2"
        " AND kind = 'assignment'",
        a.tenant,
        uuid.UUID(made["id"]),
    )
    assert "candidates" in str(stored[0]["detail"])
    assert "display_name" not in str(stored[0]["detail"])
    # Rule 5c (the coordinator): the save's events carry IDs, fields and versions, never who was
    # considered or their loads.
    events = await world.sql(
        "SELECT envelope::text AS body FROM outbox_events WHERE tenant_id = $1"
        " AND aggregate_id = $2",
        a.tenant,
        made["id"],
    )
    assert events
    assert not any("candidates" in e["body"] or '"loads"' in e["body"] for e in events)
    # The run log reads like the history: candidates for automation admins only.
    for path in (f"/incidents/{made['id']}/automation", f"/automation/runs?record_id={made['id']}"):
        admin_runs = (await world.call("GET", path, a, a.admin)).json()
        assert any("candidates" in r["detail"] for r in admin_runs if r["kind"] == "assignment")
        seen = await world.call("GET", path, a, a.tech_a)
        if seen.status_code == 200:  # a reader without the run log's right gets 403, fine too
            assert not any("candidates" in r["detail"] for r in seen.json())


async def test_req_asg_015_the_test_is_for_automation_admins_and_checks_its_input(
    world: World,
) -> None:
    a = world.a
    refused = await _test(world, a, a.tech_a, group_id=str(a.ga))
    assert problem(refused)[0] == 403
    unknown = await _test(world, a, a.admin, nonsense="x")
    assert problem(unknown)[0] == 422


async def test_d204_loads_compared_are_for_automation_admins_only(world: World) -> None:
    """REQ-ASG-004 AC3's loads are per-technician work figures (D-204): admins only; the method
    stays visible to every reader of the record (the coordinator, 2026-12-09)."""
    a = world.a
    await switch_on(world, a, a.gb, method="load_balancing")
    made = await world.create(a, a.admin, group_id=str(a.gb))

    def assigned(view: dict[str, Any]) -> dict[str, Any]:
        return dict(
            next(
                e["automation"]
                for e in view["items"]
                if (e.get("automation") or {}).get("kind") == "auto_assign"
            )
        )

    path = f"/incidents/{made['id']}/history"
    admin = assigned((await world.call("GET", path, a, a.admin)).json())
    assert set(admin["loads"]) == {str(a.tech_b), str(a.tech_c)}
    viewer = assigned((await world.call("GET", path, a, a.tech_c)).json())
    assert viewer["method"] == "load_balancing"
    assert "loads" not in viewer
    for path in (f"/incidents/{made['id']}/automation", f"/automation/runs?record_id={made['id']}"):
        seen = await world.call("GET", path, a, a.tech_c)
        if seen.status_code == 200:
            assert not any("loads" in r["detail"] for r in seen.json())
