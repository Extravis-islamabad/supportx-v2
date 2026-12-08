"""Problems as a report source with their own figures (WP-044c D15)."""

import pytest

from tests.db.per_test_world import MODULE_LOOP, module_world, shared_world  # has sync tests
from tests.db.test_incidents_api import CONSOLE, World

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixture, re-used


def test_d15_the_problem_source_offers_its_own_figures() -> None:
    """Problems' type, root cause category (never its text), known error and acceptance."""
    from app.modules.work_items.domain.types import PROBLEM  # noqa: PLC0415 - this test only
    from app.modules.work_items.service.reporting import (  # noqa: PLC0415 - this test only
        PROBLEM_DIMENSIONS,
        WorkItemSource,
    )

    source = WorkItemSource(PROBLEM)
    assert source.entity == "problem"
    assert set(PROBLEM_DIMENSIONS) == {
        "problem_type",
        "root_cause_category",
        "known_error_at",
        "accepted_at",
        "root_cause_found_at",  # REQ-PRB-073 AC1, from the record's history
    }
    assert "root_cause" not in PROBLEM_DIMENSIONS  # D-140 Q7: the text is never a figure


async def test_d15_incident_reports_never_offer_the_problems_fields(world: World) -> None:
    a = world.a
    response = await world.call(
        "POST",
        "/reports/run",
        a,
        a.admin,
        json={"definition": {"entity": "incident", "group_by": [{"field": "problem_type"}]}},
        headers=CONSOLE,
    )
    assert response.status_code == 422, response.text


async def test_req_prb_073_ac1_time_to_root_cause_is_creation_to_the_first_root_cause_found(
    world: World,
) -> None:
    """A problem confirmed once, then sent back and confirmed again, counts its FIRST move."""
    import uuid  # noqa: PLC0415 - this test only

    from tests.db.test_problems_api import act, new_problem, write_root_cause  # noqa: PLC0415

    a = world.a
    record = (await new_problem(world, a, a.tech_a, group_id=str(a.ga))).json()
    for action in ("investigate",):
        assert (await act(world, a, a.tech_a, record, action)).status_code == 200
    await write_root_cause(world, a, a.tech_a, record)
    record = (await world.call("GET", f"/problems/{record['id']}", a, a.tech_a)).json()
    confirmed = await act(world, a, a.tech_a, record, "confirm_root_cause")
    assert confirmed.status_code == 200, confirmed.text
    record = confirmed.json()
    for action in ("await_fix", "investigate"):  # the fix failed: back to investigating
        moved = await act(world, a, a.tech_a, record, action)
        assert moved.status_code == 200, moved.text
        record = moved.json()
    again = await act(world, a, a.tech_a, record, "confirm_root_cause")
    assert again.status_code == 200, again.text

    expected = await world.sql(
        "SELECT EXTRACT(EPOCH FROM min(f.occurred_at) - w.created_at) AS seconds"
        " FROM field_changes f JOIN work_items w"
        " ON w.tenant_id = f.tenant_id AND w.id = f.record_id"
        " WHERE f.tenant_id = $1 AND f.record_id = $2 AND f.field = 'status'"
        " AND f.new_value = to_jsonb('root_cause_found'::text) GROUP BY w.created_at",
        a.tenant,
        uuid.UUID(record["id"]),
    )
    response = await world.call(
        "POST",
        "/reports/run",
        a,
        a.admin,
        json={
            "definition": {
                "entity": "problem",
                "filter": {"field": "display_id", "op": "eq", "value": record["display_id"]},
                "measures": ["mean_time_to_root_cause", "count"],
            }
        },
        headers=CONSOLE,
    )
    assert response.status_code == 200, response.text
    seconds = response.json()["totals"][0]
    assert seconds is not None
    assert abs(float(seconds) - float(expected[0]["seconds"])) < 1.0  # the first move, not the last


async def test_req_rpt_020_the_problem_builtins_are_listed_so_they_compile(world: World) -> None:
    """The library leaves out a built-in that does not compile; every one of these must be there
    (test_every_module_s_builtin_reports_reach_the_admin_and_run then runs each listed one)."""
    a = world.a
    library = await world.call("GET", "/reports/library", a, a.admin)
    assert library.status_code == 200, library.text
    codes = {r["code"] for r in library.json()["builtin"]}
    assert {
        "problems_time_to_root_cause_by_category",
        "problems_steps_by_priority",
        "problems_known_errors_by_category",
        "problems_found_per_month",
    } <= codes
    locked = {item["entity"] for item in library.json()["locked_entities"]}
    assert "problem" not in locked  # problems are in this tenant's plan
