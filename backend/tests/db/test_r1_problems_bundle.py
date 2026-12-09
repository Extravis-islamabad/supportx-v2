"""Problems for Release 1 (lane A): counters, the ready-made dashboard, before and after the fix,
and the impact view from the CMDB. Real PostgreSQL.

- REQ-PRB-074: the personal counters (the same five every type has) and the "problems"
  dashboard, there in a new tenant with no set-up, its widgets running.
- REQ-PRB-073 AC2: the caused incidents reported in each of the four weeks either side of the
  resolution, only those the reader may see; nothing until the problem is resolved.
- REQ-PRB-007: the problem's CIs walked through cmdb's impact service (its own path: the
  problem's "/impact" is its incident figures), with the open incidents and changes on the CIs
  in view, by display ID, never a closed one, the problem itself, or one the reader may not see.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_changes_api import CHG, a_change
from tests.db.test_cmdb_relationships import _link, _made
from tests.db.test_dashboards_api import _create, _patch
from tests.db.test_incidents_api import CONSOLE, World, problem, role
from tests.db.test_problems_api import PRB, new_problem
from tests.db.test_work_item_cis_api import _link as _link_cis

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixture, re-used

RUN = "/reports/run"


async def test_req_prb_074_the_counters_and_the_ready_made_problem_dashboard(world: World) -> None:
    a = world.a
    counted = await world.call("GET", f"{PRB}/counters", a, a.admin)
    assert counted.status_code == 200, counted.text
    assert [c["counter"] for c in counted.json()] == [
        "my_overdue",
        "my_due_today",
        "waiting_on_me",
        "updated_by_others",
        "unassigned_in_my_groups",
    ]
    # AC2: listed with no set-up, and every report widget runs.
    listed = await world.call("GET", "/dashboards", a, a.admin)
    assert "builtin:problems" in {d["ref"] for d in listed.json()["items"]}
    board = await world.call("GET", "/dashboards/builtin:problems", a, a.admin)
    assert board.status_code == 200, board.text
    for widget in board.json()["body"]["widgets"]:
        if widget.get("report") is not None:
            ran = await world.call(
                "POST", RUN, a, a.admin, json={"definition": widget["report"]}, headers=CONSOLE
            )
            assert ran.status_code == 200, (widget["id"], ran.text)
    # Someone who may not see problems gets no Problems dashboard.
    incidents_only = await role(
        world, a, "Incident reports only", [("reports.view", "all"), ("incidents.view", "all")]
    )
    await world.call("PUT", f"/users/{a.requester2}/roles/{incidents_only}", a, a.admin)
    theirs = await world.call("GET", "/dashboards", a, a.requester2)
    assert "builtin:problems" not in {d["ref"] for d in theirs.json()["items"]}


async def test_copying_the_problems_dashboard_keeps_every_widget(world: World) -> None:
    """Lane C (#850): its chart under an unlisted catalogue entry survives a copy and an edit."""
    a = world.a
    body = (await world.call("GET", "/dashboards/builtin:problems", a, a.admin)).json()["body"]
    assert len(body["widgets"]) == 12
    assert "problem_time_to_root_cause_chart" in {w["id"] for w in body["widgets"]}
    copy = await _create(
        world, a, a.admin, name="Our problems", copied_from="builtin:problems", body=body
    )
    assert len(copy["body"]["widgets"]) == 12
    edited = await _patch(world, a, a.admin, copy, name="Our problems (edited)", body=copy["body"])
    assert edited.status_code == 200, edited.text
    assert len(edited.json()["body"]["widgets"]) == 12
    # "Add widget" offers that chart once, under its report's own entry.
    listed = (await world.call("GET", "/dashboards/widgets", a, a.admin)).json()["entries"]
    codes = [e["code"] for e in listed]
    assert "problem_time_to_root_cause_chart" not in codes
    assert codes.count("report_problems_time_to_root_cause_by_category") == 1


async def test_req_prb_073_ac2_incidents_per_week_either_side_of_the_fix(world: World) -> None:
    a = world.a
    prb = (await new_problem(world, a, a.admin, group_id=str(a.ga))).json()
    made = [await world.create(a, a.admin, group_id=str(a.ga)) for _ in range(4)]
    for incident in made:
        linked = await world.call(
            "POST", f"{PRB}/{prb['id']}/incidents", a, a.admin, json={"incident_id": incident["id"]}
        )
        assert linked.json() == {"linked": True}, linked.text

    unresolved = (await world.call("GET", f"{PRB}/{prb['id']}/impact", a, a.admin)).json()
    assert unresolved["around_fix"] == []  # nothing until it is resolved

    fixed = datetime(2026, 11, 2, 10, 0, tzinfo=UTC)
    # 10 days before (week -2), 3 days after (week 1), 22 days after (week 4), 40 days before
    # (outside the window).
    when = [
        fixed - timedelta(days=10),
        fixed + timedelta(days=3),
        fixed + timedelta(days=22),
        fixed - timedelta(days=40),
    ]
    for incident, created in zip(made, when, strict=True):
        await world.sql(
            "UPDATE work_items SET created_at = $1 WHERE tenant_id = $2 AND id = $3",
            created,
            a.tenant,
            uuid.UUID(incident["id"]),
        )
    await world.sql(
        "UPDATE work_items SET resolved_at = $1 WHERE tenant_id = $2 AND id = $3",
        fixed,
        a.tenant,
        uuid.UUID(prb["id"]),
    )
    body = (await world.call("GET", f"{PRB}/{prb['id']}/impact", a, a.admin)).json()
    weeks = {w["offset"]: w["count"] for w in body["around_fix"]}
    assert list(weeks) == [-4, -3, -2, -1, 1, 2, 3, 4]
    assert weeks == {-4: 0, -3: 0, -2: 1, -1: 0, 1: 1, 2: 0, 3: 0, 4: 1}
    starts = [datetime.fromisoformat(w["week_start"]) for w in body["around_fix"]]
    assert starts[3] == fixed - timedelta(weeks=1)
    assert starts[4] == fixed

    # Only what the reader may see: a GA-only reader counts GA's incidents; move one to GB.
    await world.sql(
        "UPDATE work_items SET group_id = $1 WHERE tenant_id = $2 AND id = $3",
        a.gb,
        a.tenant,
        uuid.UUID(made[1]["id"]),
    )
    narrow = await role(
        world, a, "GA incidents (fix)", [("problems.view", "all"), ("incidents.view", "group")]
    )
    await world.call("PUT", f"/users/{a.requester2}/roles/{narrow}", a, a.admin)
    await world.call("PUT", f"/organization/groups/{a.ga}/members/{a.requester2}", a, a.admin)
    part = (await world.call("GET", f"{PRB}/{prb['id']}/impact", a, a.requester2)).json()
    assert {w["offset"]: w["count"] for w in part["around_fix"]}[1] == 0


async def _ci_impact(world: World, record: dict[str, Any], user: uuid.UUID | None = None) -> Any:  # noqa: ANN401 - httpx response
    a = world.a
    return await world.call(
        "GET", f"{PRB}/{record['id']}/ci-impact", a, user or a.admin, params={"depth": 2}
    )


async def test_req_prb_007_the_problems_impact_with_the_open_records_on_its_items(
    world: World,
) -> None:
    a, b = world.a, world.b
    tag = uuid.uuid4().hex[:6]
    server = await _made(world, a, f"Mail server {tag}", "server")
    mail = await _made(world, a, f"Email {tag}", "business_service")
    made = await _link(world, a, mail, "depends_on", [server])
    assert made.status_code == 201, made.text
    prb = (await new_problem(world, a, a.admin)).json()
    linked = await _link_cis(world, a, a.admin, f"{PRB}/{prb['id']}", [server["id"]])
    assert linked.status_code == 201, linked.text

    open_incident = await world.create(a, a.admin, group_id=str(a.ga))
    closed_incident = await world.create(a, a.admin, group_id=str(a.ga))
    change = await a_change(world, a)
    for path in (
        f"/incidents/{open_incident['id']}",
        f"/incidents/{closed_incident['id']}",
        f"{CHG}/{change['id']}",
    ):
        done = await _link_cis(world, a, a.admin, path, [server["id"]])
        assert done.status_code == 201, done.text
    await world.sql(
        "UPDATE work_items SET status_category = 'closed' WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(closed_incident["id"]),
    )

    found = await _ci_impact(world, prb)
    assert found.status_code == 200, found.text
    body = found.json()
    assert [s["key"] for s in body["starts"]] == [server["id"]]
    assert {s["id"] for s in body["services"]} == {mail["id"]}  # AC1
    records = {(r["display_id"], r["type"], r["ci_key"]) for r in body["records"]}  # AC2
    assert records == {
        (open_incident["display_id"], "incident", server["id"]),
        (change["display_id"], "change", server["id"]),
    }
    assert body["records_more"] is False

    # A reader who may see problems but not incidents: the change only, the incident not even
    # counted.
    problems_only = await role(
        world,
        a,
        "Problems and changes",
        [("problems.view", "all"), ("changes.view", "all"), ("cmdb.view", "all")],
    )
    await world.call("PUT", f"/users/{a.requester2}/roles/{problems_only}", a, a.admin)
    theirs = await _ci_impact(world, prb, a.requester2)
    assert theirs.status_code == 200, theirs.text
    assert [r["type"] for r in theirs.json()["records"]] == ["change"]

    # The problem's own figures keep their path; another tenant sees nothing.
    figures = await world.call("GET", f"{PRB}/{prb['id']}/impact", a, a.admin)
    assert "incidents" in figures.json()
    other = await world.call("GET", f"{PRB}/{prb['id']}/ci-impact", b, b.admin)
    assert problem(other)[0] == 404


async def test_a_changes_impact_lists_open_records_too_and_never_itself(world: World) -> None:
    a = world.a
    tag = uuid.uuid4().hex[:6]
    db = await _made(world, a, f"Orders db {tag}", "database")
    change = await a_change(world, a)
    other = await a_change(world, a)
    for path in (f"{CHG}/{change['id']}", f"{CHG}/{other['id']}"):
        done = await _link_cis(world, a, a.admin, path, [db["id"]])
        assert done.status_code == 201, done.text
    body = (
        await world.call("GET", f"{CHG}/{change['id']}/impact", a, a.admin, params={"depth": 1})
    ).json()
    assert [r["display_id"] for r in body["records"]] == [other["display_id"]]
