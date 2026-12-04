"""Save a report as a dashboard widget (REQ-RPT-040 AC1): POST /dashboards/{ref}/widgets.

Lane A's review points:
- a shared dashboard holding a widget the editor cannot open (another person's private report)
  still takes the new widget: only the new report is checked;
- someone who may not edit the dashboard is refused, and so is a built-in dashboard;
- two appends at once both land, one below the other (the row lock), and the version moves;
- the widget shows the same numbers as the report it came from.

The incident world of test_reports_api.py.
"""

import asyncio
import uuid
from typing import Any

import pytest

from tests.db import test_reports_api
from tests.db.test_dashboards_api import BASE, _create
from tests.db.test_incidents_api import CONSOLE, Org, World

pytestmark = pytest.mark.db
world = test_reports_api.world
reports = test_reports_api.reports

DEFINITION = {"entity": "incident", "measures": ["count"], "group_by": [{"field": "priority"}]}


async def _saved_report(world: World, org: Org, user: uuid.UUID, name: str) -> str:
    saved = await world.call(
        "POST",
        "/reports",
        org,
        user,
        json={"name": name, "definition": DEFINITION},
        headers=CONSOLE,
    )
    assert saved.status_code == 201, saved.text
    return str(saved.json()["id"])


async def _append(
    world: World, org: Org, user: uuid.UUID, ref: str, report_ref: str, size: str = "m"
) -> Any:  # noqa: ANN401 - httpx response
    return await world.call(
        "POST",
        f"{BASE}/{ref}/widgets",
        org,
        user,
        json={"report_ref": report_ref, "title": "Incidents by priority", "size": size},
        headers={**CONSOLE, "Idempotency-Key": str(uuid.uuid4())},
    )


async def test_req_rpt_040_ac1_a_saved_report_lands_on_the_dashboard_with_the_same_numbers(
    reports: World,
) -> None:
    world = reports
    a = world.a
    report = await _saved_report(world, a, a.admin, "By priority")
    board = await _create(world, a, a.admin)
    added = await _append(world, a, a.admin, board["ref"], report, size="l")
    assert added.status_code == 201, added.text
    out = added.json()
    assert out["dashboard"]["version"] == board["version"] + 1
    widget = out["widget"]
    assert widget["report_ref"] == report
    assert widget["place"] == {"x": 0, "y": 2, "w": 12, "h": 6}  # below the 2-high KPI

    # Same numbers: the widget keeps the report's reference, never a copy of its definition, and
    # the console runs a referenced widget with the report's own definition (Widget.tsx), the
    # run the report page makes. The stored dashboard says so, and the definition runs for the
    # viewer.
    stored = (await world.call("GET", f"{BASE}/{board['ref']}", a, a.admin)).json()
    (kept,) = [w for w in stored["body"]["widgets"] if w["id"] == widget["id"]]
    assert kept["report_ref"] == report
    assert kept.get("report") is None
    definition = (await world.call("GET", f"/reports/{report}", a, a.admin)).json()["definition"]
    ran = await world.call(
        "POST", "/reports/run", a, a.admin, json={"definition": definition}, headers=CONSOLE
    )
    assert ran.status_code == 200, ran.text


async def test_req_rpt_040_a_widget_the_editor_cannot_open_never_blocks_adding(
    reports: World,
) -> None:
    world = reports
    a = world.a
    private = await _saved_report(world, a, a.tech_a, "Tech A's own")
    mine = await _saved_report(world, a, a.admin, "Admin's")
    board = await _create(world, a, a.admin, shared=True)
    # The admin's dashboard gets tech A's private report put on it directly (as if added while
    # it was visible): a whole-body save by the admin would now refuse it.
    first = await _append(world, a, a.tech_a, board["ref"], private)
    # Tech A sees the shared dashboard but may not edit it: seeing is not enough to add.
    assert first.status_code == 403, first.text
    assert first.json()["code"] == "dashboard_not_editable"
    await world.sql(
        "UPDATE dashboards SET body = jsonb_set(body, '{widgets}', body->'widgets' ||"
        " jsonb_build_array(jsonb_build_object('id', 'theirs', 'title', 'Theirs',"
        " 'report_ref', $2::text, 'place', jsonb_build_object('x', 0, 'y', 10, 'w', 4, 'h', 4))))"
        " WHERE id = $1",
        uuid.UUID(board["ref"]),
        private,
    )
    added = await _append(world, a, a.admin, board["ref"], mine)
    assert added.status_code == 201, added.text
    assert added.json()["widget"]["place"]["y"] == 14  # below the one it cannot open


async def test_req_rpt_040_refused_for_a_builtin_or_an_unknown_report(reports: World) -> None:
    world = reports
    a = world.a
    report = await _saved_report(world, a, a.admin, "Any")
    builtin = await _append(world, a, a.admin, "builtin:service_desk", report)
    assert builtin.status_code == 403
    assert builtin.json()["code"] == "dashboard_not_editable"
    board = await _create(world, a, a.admin)
    unknown = await _append(world, a, a.admin, board["ref"], str(uuid.uuid4()))
    assert unknown.status_code == 422
    assert {e["code"] for e in unknown.json()["errors"]} == {"report_not_found"}
    other_tenant = await _append(world, world.b, world.b.admin, board["ref"], report)
    assert other_tenant.status_code in {403, 404}


async def test_req_rpt_040_two_appends_at_once_both_land_without_overlap(reports: World) -> None:
    world = reports
    a = world.a
    report = await _saved_report(world, a, a.admin, "Twice")
    board = await _create(world, a, a.admin)
    one, two = await asyncio.gather(
        _append(world, a, a.admin, board["ref"], report),
        _append(world, a, a.admin, board["ref"], report),
    )
    assert (one.status_code, two.status_code) == (201, 201), (one.text, two.text)
    final = (await world.call("GET", f"{BASE}/{board['ref']}", a, a.admin)).json()
    assert final["version"] == board["version"] + 2
    places = sorted(
        (w["place"]["y"], w["place"]["h"]) for w in final["body"]["widgets"] if w.get("report_ref")
    )
    assert places == [(2, 4), (6, 4)]  # one below the other
