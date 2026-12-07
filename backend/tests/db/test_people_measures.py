"""Measures about one named person are protected (REQ-DSH-040), over HTTP and in schedules.

The incident world of test_reports_api.py (the real incident source). Tech A works group GA
only; the lead is in no group; the admin holds every permission. A per-person report is a person
field meeting a protected figure (domain/people.py): SLA results, times, reopens.
"""

import uuid
from typing import Any

import pytest

from app.core.config import Settings
from tests.db import test_report_exports, test_report_schedules, test_reports_api
from tests.db.test_incidents_api import CONSOLE, Org, World, role
from tests.db.test_report_schedules import _body, _run_due
from tooling.db_testing import ThrowawayDatabase

pytestmark = pytest.mark.db
world = test_reports_api.world
reports = test_reports_api.reports
mailing = test_report_schedules.mailing  # the schedules' fixture, reused
exporting = test_report_exports.exporting  # storage for exports, reused

BY_TECHNICIAN = {"group_by": [{"field": "technician_id"}]}
BREACHES = {**BY_TECHNICIAN, "measures": ["count", "resolution_breached_count"]}


async def _code(world: World, org: Org, user: uuid.UUID, **definition: Any) -> tuple[int, str]:  # noqa: ANN401 - JSON
    response = await test_reports_api.run(world, org, user, **definition)
    return response.status_code, str(response.json().get("code", ""))


async def _grant(world: World, org: Org, user: uuid.UUID, grants: list[tuple[str, str]]) -> None:
    """The user gets a role with `grants`, beside the roles they hold."""
    made = await role(world, org, f"Extra {uuid.uuid4().hex[:6]}", grants)
    granted = await world.call("PUT", f"/users/{user}/roles/{made}", org, org.admin)
    assert granted.status_code == 204, granted.text


async def test_a_technician_sees_their_own_figures_but_not_a_colleague_s(reports: World) -> None:
    """AC1, and lane B's filter rules: only an AND-ed `eq` on themselves."""
    world = reports
    a = world.a
    await test_reports_api.seed(world)
    assert await _code(world, a, a.tech_a, **BREACHES) == (403, "people_measures_not_permitted")
    mine = {"field": "technician_id", "op": "eq", "value": str(a.tech_a)}
    own = await test_reports_api.run(world, a, a.tech_a, **BREACHES, filter=mine)
    assert own.status_code == 200, own.text
    both = {"field": "technician_id", "op": "in", "value": [str(a.tech_a), str(a.tech_b)]}
    assert await _code(world, a, a.tech_a, **BREACHES, filter=both) == (
        403,
        "people_measures_not_permitted",
    )
    # A plain count filtered on a protected field gives the measure back (lane B).
    breached = {"field": "resolution_breached", "op": "eq", "value": True}
    assert await _code(
        world, a, a.tech_a, **BY_TECHNICIAN, measures=["count"], filter=breached
    ) == (
        403,
        "people_measures_not_permitted",
    )
    # Workload stays open until Haider rules (the coordinator, 2026-12-04).
    workload = await test_reports_api.run(
        world, a, a.tech_a, **BY_TECHNICIAN, measures=["open_count"]
    )
    assert workload.status_code == 200, workload.text


async def test_group_scope_counts_only_their_groups_records_and_none_without_groups(
    reports: World,
) -> None:
    """AC3 and lane B's condition 6: "group" narrows to the records of their own groups."""
    world = reports
    a = world.a
    await test_reports_api.seed(world)
    await _grant(world, a, a.tech_a, [("reports.view_people_measures", "group")])
    result = await test_reports_api.ran(world, a, a.tech_a, **BREACHES)
    in_ga = await test_reports_api.listed(
        world, a, a.tech_a, {"field": "group_id", "op": "eq", "value": str(a.ga)}
    )
    assert result["totals"][0] == len(in_ga)  # GA's records only, nothing of its own queue
    await _grant(
        world, a, a.lead, [("reports.view_people_measures", "group")]
    )  # the lead is in no group
    nothing = await test_reports_api.ran(world, a, a.lead, **BREACHES)
    assert nothing["totals"][0] == 0
    assert nothing["rows"] == []
    everyone = await test_reports_api.ran(world, a, a.admin, **BREACHES)
    assert everyone["totals"][0] == len(await test_reports_api.listed(world, a, a.admin, None))


async def test_the_library_and_the_catalogue_leave_out_what_the_viewer_may_not_see(
    reports: World,
) -> None:
    """AC2: per-person built-ins and widgets are not offered to a technician; a manager has them."""
    world = reports
    a = world.a

    async def offered(user: uuid.UUID) -> tuple[set[str], set[str]]:
        library = (await world.call("GET", "/reports/library", a, user)).json()
        widgets = (await world.call("GET", "/dashboards/widgets", a, user)).json()
        return {r["code"] for r in library["builtin"]}, {e["code"] for e in widgets["entries"]}

    builtins, widgets = await offered(a.tech_a)
    assert "incidents_sla_approaching_breach" not in builtins
    assert "sla_breaches_by_technician" not in widgets  # #711's widget (lane C's ask)
    assert "incidents_reassignments_by_technician" in builtins  # workload, open
    builtins, widgets = await offered(a.admin)
    assert "incidents_sla_approaching_breach" in builtins
    assert "sla_breaches_by_technician" in widgets


async def test_a_schedule_skips_recipients_without_the_right_and_pauses_for_its_owner(
    mailing: tuple[World, Settings], migrated_db: ThrowawayDatabase
) -> None:
    """Lane B's condition 4: never mailed to someone who may not see it; owner loses it: pause."""
    world, settings = mailing
    a = world.a
    await test_reports_api.seed(world)
    per_person = _body(
        a,
        report_ref="builtin:incidents_sla_approaching_breach",
        recipient_users=[str(a.admin), str(a.tech_a)],
        recipient_groups=[],
    )
    made = await world.call(
        "POST", "/reports/schedules", a, a.admin, json=per_person, headers=CONSOLE
    )
    assert made.status_code == 201, made.text
    await _run_due(world, migrated_db, a, settings)
    item = (await world.call("GET", "/reports/schedules", a, a.admin)).json()["items"][0]
    assert (item["last_sent"], item["last_failed"]) == (1, 0)  # the admin only
    skipped = await world.sql(
        "SELECT 1 FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'analytics.report_schedule.recipients_skipped'",
        a.tenant,
    )
    assert skipped  # the owner is told who was left out

    # An owner who may schedule but not see per-person figures: the run pauses, nothing mailed.
    await _grant(world, a, a.tech_b, [("reports.schedule", "all")])
    theirs = await world.call(
        "POST", "/reports/schedules", a, a.tech_b, json=per_person, headers=CONSOLE
    )
    assert theirs.status_code == 201, theirs.text
    before = await world.sql(
        "SELECT count(*) AS n FROM mail_messages WHERE tenant_id = $1 AND kind = 'report'", a.tenant
    )
    await _run_due(world, migrated_db, a, settings)
    found = (await world.call("GET", "/reports/schedules", a, a.tech_b)).json()["items"]
    mine = next(i for i in found if i["id"] == theirs.json()["id"])
    assert (mine["status"], mine["paused_reason"]) == ("paused", "people_measures_not_permitted")
    after = await world.sql(
        "SELECT count(*) AS n FROM mail_messages WHERE tenant_id = $1 AND kind = 'report'", a.tenant
    )
    assert after[0]["n"] == before[0]["n"] + 1  # the admin's schedule again, never tech B's


async def _export(world: World, org: Org, user: uuid.UUID, definition: dict[str, Any]) -> Any:  # noqa: ANN401 - httpx response
    return await world.call(
        "POST",
        "/reports/exports",
        org,
        user,
        json={"title": "Breaches", "format": "csv", "content": "records", "definition": definition},
        headers=CONSOLE,
    )


async def test_a_records_export_of_figures_about_people_is_refused_too(
    exporting: tuple[World, Any],
) -> None:
    """Lane B's list, lane C's ask: the export path is checked as the run is."""
    world, _storage = exporting
    a = world.a
    refused = await _export(world, a, a.tech_a, {"entity": "incident", **BREACHES})
    assert (refused.status_code, refused.json()["code"]) == (403, "people_measures_not_permitted")
    mine = {"field": "technician_id", "op": "eq", "value": str(a.tech_a)}
    own = await _export(world, a, a.tech_a, {"entity": "incident", **BREACHES, "filter": mine})
    assert own.status_code == 202, own.text


async def test_a_group_scoped_records_export_lists_only_their_groups_records(
    exporting: tuple[World, Any], migrated_db: ThrowawayDatabase
) -> None:
    """Lane B's review of #777: the rows behind a report narrowed to the viewer's own groups
    (DSH-040 at "group") are the rows a records export lists, never their whole scope. Before
    the fix the file read the un-narrowed source: tech A's S1 queue incident was listed too."""
    world, storage = exporting
    a = world.a
    await test_reports_api.seed(world)
    await _grant(world, a, a.tech_a, [("reports.view_people_measures", "group")])
    in_ga = await test_reports_api.listed(
        world, a, a.tech_a, {"field": "group_id", "op": "eq", "value": str(a.ga)}
    )
    in_scope = await test_reports_api.listed(world, a, a.tech_a, None)
    assert len(in_scope) > len(in_ga)  # the seed gives tech A more than GA's records
    requested = await _export(world, a, a.tech_a, {"entity": "incident", **BREACHES})
    assert requested.status_code == 202, requested.text
    await test_report_exports._build(  # noqa: SLF001 - the exports tests' worker step
        migrated_db, storage, a, requested.json()["id"]
    )
    mine = next(
        e
        for e in (await world.call("GET", "/reports/exports", a, a.tech_a)).json()
        if e["id"] == requested.json()["id"]
    )
    assert mine["status"] == "ready", mine
    assert mine["row_count"] == len(in_ga)
