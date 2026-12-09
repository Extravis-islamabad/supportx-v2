"""Test which SLA would apply (WP-048a; REQ-SLA-032).

The coordinator's condition: one code path. The test asks the same matcher a save uses, and
this file proves it: for each shape (a condition policy, the default), a real incident's policy,
the test by that record and the test by sample values all agree. AC2: the earlier policies
checked are listed with why they did not match. AC3: nothing is saved or sent.
"""

import uuid
from typing import Any

import pytest

from tests.db.test_incidents_api import CONSOLE, Org, World, problem, world

__all__ = ["world"]

pytestmark = [pytest.mark.db]

POLICIES = "/sla/record-types/incident/policies"
TEST = f"{POLICIES}/test"


async def _policy(world: World, org: Org, conditions: dict[str, Any]) -> dict[str, Any]:
    made = await world.call(
        "POST",
        POLICIES,
        org,
        org.admin,
        json={
            "name": f"Test {uuid.uuid4().hex[:6]}",
            "conditions": conditions,
            "targets": [
                {"kind": "first_response", "priority": None, "amount": 30, "unit": "minutes"},
                {"kind": "resolution", "priority": None, "amount": 4, "unit": "hours"},
            ],
        },
        headers={"Idempotency-Key": str(uuid.uuid4()), **CONSOLE},
    )
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _test(world: World, org: Org, user: uuid.UUID, body: dict[str, Any]) -> Any:  # noqa: ANN401 - JSON
    return await world.call("POST", TEST, org, user, json=body, headers=CONSOLE)


async def test_the_test_chooses_exactly_what_a_real_save_chooses(world: World) -> None:
    a = world.a
    vip = await _policy(world, a, {"field": "priority", "op": "eq", "value": "p1"})
    for priority, expected in (("p1", vip["id"]), ("p3", None)):
        item = await world.create(a, a.admin, priority=priority, priority_reason="QA-1209 SLA test")
        by_record = await _test(world, a, a.admin, {"record": item["display_id"]})
        by_values = await _test(world, a, a.admin, {"values": {"priority": priority}})
        assert by_record.status_code == 200, by_record.text
        assert by_values.status_code == 200, by_values.text
        saved = item["sla_policy_id"]
        assert by_record.json()["policy_id"] == by_values.json()["policy_id"] == saved
        if expected is not None:
            assert saved == expected
            assert by_values.json()["chosen_by"] == "conditions"
        else:
            # AC2: the condition policy was checked first and said why it did not match.
            checked = by_values.json()["checked"]
            assert {"policy_id": vip["id"], "outcome": "conditions_not_met"}.items() <= next(
                c for c in checked if c["policy_id"] == vip["id"]
            ).items()
            assert checked[-1]["outcome"] == "fallback"
            assert by_values.json()["chosen_by"] == "default"


async def test_ac1_due_dates_and_levels_from_the_start_in_the_calendars_zone(world: World) -> None:
    a = world.a
    await _policy(world, a, {"field": "priority", "op": "eq", "value": "p1"})
    start = "2026-12-10T13:00:00Z"
    shown = await _test(world, a, a.admin, {"values": {"priority": "p1"}, "start": start})
    assert shown.status_code == 200, shown.text
    body = shown.json()
    assert body["start"].startswith("2026-12-10T13:00")
    kinds = {t["kind"]: t for t in body["targets"]}
    assert {"first_response", "resolution"} <= set(kinds)
    for target in kinds.values():
        assert target["zone"]
        assert target["due_at"] is not None
        assert target["due_at"] >= body["start"]


async def test_ac3_a_test_saves_nothing_and_sends_nothing(world: World) -> None:
    a = world.a
    item = await world.create(a, a.admin, priority="p2", priority_reason="QA-1209 no writes")

    async def counts() -> tuple[int, int, int]:
        rows = await world.sql(
            "SELECT (SELECT count(*) FROM sla_targets WHERE tenant_id = $1) AS t,"
            " (SELECT count(*) FROM sla_applications WHERE tenant_id = $1) AS s,"
            " (SELECT count(*) FROM outbox_events WHERE tenant_id = $1) AS o",
            a.tenant,
        )
        return rows[0]["t"], rows[0]["s"], rows[0]["o"]

    before = await counts()
    for body in ({"record": item["id"]}, {"values": {"priority": "p1"}}):
        tested = await _test(world, a, a.admin, body)
        assert tested.status_code == 200, tested.text
    assert await counts() == before


async def test_a_record_one_may_not_see_answers_like_one_that_does_not_exist(world: World) -> None:
    a, b = world.a, world.b
    item = await world.create(a, a.admin, priority="p2", priority_reason="QA-1209 hidden")
    other = await _test(world, b, b.admin, {"record": item["display_id"]})
    missing = await _test(world, a, a.admin, {"record": "INC-999999"})
    assert problem(other) == problem(missing) == (404, "sla_test_record_not_found")
    unknown = await _test(world, a, a.admin, {"values": {"secret_field": "x"}})
    assert problem(unknown) == (422, "validation_failed")
    both = await _test(world, a, a.admin, {"record": "INC-1", "values": {"priority": "p1"}})
    assert both.status_code == 422
    refused = await _test(world, a, a.tech_a, {"values": {"priority": "p1"}})
    assert refused.status_code == 403
