"""Reports over HTTP (WP-035). Test names cite parity file 09 criteria.

Real PostgreSQL and Valkey, the incident world of tests/db/test_incidents_api.py (orgs Alpha and
Beta, technicians with the D-052 `group` scope). Reports run through lane A's incident source
(`work_items/service/reporting.py`, D-100 D9): the list's own query and filter fields.
"""

import json
import uuid
from collections.abc import AsyncIterator, Mapping
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.database import Database, create_engine
from app.core.tenancy import TenantContext
from app.modules.analytics.domain.builtin import BUILTIN_REPORTS
from app.modules.work_items.service.reporting import WorkItemSource
from app.shared.reporting import provider_for
from conftest import assign_system_role
from tests.db import test_incidents_api
from tests.db.test_custom_fields_api import add_field, choices
from tests.db.test_incidents_api import BASE, CONSOLE, World
from tests.db.test_users_api import seed_users
from tooling.db_testing import ThrowawayDatabase

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

RUN = "/reports/run"


@pytest_asyncio.fixture
async def reports(world: World) -> AsyncIterator[World]:
    """The incident world, reporting through lane A's real incident source (D-100 D9)."""
    provider = provider_for("incident")
    assert isinstance(provider, WorkItemSource)  # never a test stand-in
    yield world


async def run(world: World, org: Any, user: uuid.UUID, **definition: Any) -> httpx.Response:  # noqa: ANN401 - JSON
    zone = definition.pop("_zone", "UTC")
    return await world.call(
        "POST",
        RUN,
        org,
        user,
        json={"definition": {"entity": "incident", **definition}},
        headers={**CONSOLE, "X-Time-Zone": zone},
    )


async def ran(world: World, org: Any, user: uuid.UUID, **definition: Any) -> dict[str, Any]:  # noqa: ANN401 - JSON
    response = await run(world, org, user, **definition)
    assert response.status_code == 200, response.text
    return dict(response.json())


async def listed(world: World, org: Any, user: uuid.UUID, tree: Any) -> set[str]:  # noqa: ANN401 - JSON
    query = "?" + str(httpx.QueryParams({"filter": json.dumps(tree)})) if tree else ""
    response = await world.call("GET", f"{BASE}{query}&limit=100" if query else BASE, org, user)
    assert response.status_code == 200, response.text
    return {row["id"] for row in response.json()["items"]}


def by_key(result: Mapping[str, Any]) -> dict[Any, list[Any]]:
    return {
        tuple(r["keys"]) if len(r["keys"]) > 1 else r["keys"][0]: r["values"]
        for r in result["rows"]
    }


async def seed(world: World) -> None:
    """Org A: incidents in groups GA and GB, at sites S1 and S2, and unassigned; one in org B."""
    a = world.a
    await world.create(a, a.admin, group_id=str(a.ga))  # S1 requester
    await world.create(a, a.admin, group_id=str(a.ga), requester_id=str(a.requester2))
    await world.create(a, a.admin, group_id=str(a.gb), requester_id=str(a.requester2))
    await world.create(
        a, a.admin, group_id=str(a.gb), technician_id=str(a.tech_b), requester_id=str(a.requester2)
    )
    await world.create(a, a.admin)  # S1 site queue: tech_a sees it (D-052)
    await world.create(a, a.admin, requester_id=str(a.requester2))  # S2 queue: tech_a does not
    await world.create(world.b, world.b.admin)  # another tenant: never counted


# --- REQ-RPT-002 / D-052: a report counts exactly what the viewer could list ---------------------


async def test_req_rpt_002_report_list_and_drill_down_agree_for_every_scope(reports: World) -> None:
    world = reports
    a = world.a
    await seed(world)
    for user in (a.admin, a.lead, a.tech_a, a.tech_b, a.tech_c):
        result = await ran(world, a, user, group_by=[{"field": "group_id"}])
        visible = await listed(world, a, user, None)
        assert result["totals"] == [len(visible)], user
        for row in result["rows"]:
            assert len(await listed(world, a, user, row["drill"])) == row["values"][0], row
        assert sum(r["values"][0] for r in result["rows"]) == len(visible)


async def test_req_rpt_002_ac2_one_report_different_totals_per_scope(reports: World) -> None:
    world = reports
    a = world.a
    await seed(world)
    lead = await ran(world, a, a.lead)  # incidents.view at `all`
    tech_a = await ran(world, a, a.tech_a)  # group GA + own + S1 queue
    assert lead["totals"] == [6]  # all of org A, nothing of org B
    assert tech_a["totals"] == [3]  # two in GA, the S1 queue


async def test_req_rpt_001_ac3_other_tenants_rows_never_count(reports: World) -> None:
    world = reports
    await seed(world)
    result = await ran(world, world.b, world.b.admin)
    assert result["totals"] == [1]


async def test_reporting_role_reads_only_its_tenant_cannot_write_and_is_cancelled(
    reports: World, migrated_db: ThrowawayDatabase
) -> None:
    world = reports
    await seed(world)
    database = Database(
        create_engine(migrated_db.app_url, application_name="t", use_null_pool=True)
    )
    try:
        context = TenantContext(tenant_id=world.b.tenant)
        async with database.reporting_session(context, timeout_seconds=5) as rs:
            assert (await rs.scalar(text("SELECT current_user"))) == "supportx_report"
            assert (await rs.scalar(text("SELECT count(*) FROM work_items"))) == 1
        with pytest.raises(DBAPIError, match="read-only"):
            async with database.reporting_session(context, timeout_seconds=5) as rs:
                await rs.execute(text("UPDATE work_items SET subject = 'x'"))
        with pytest.raises(DBAPIError, match="permission denied"):
            async with database.reporting_session(context, timeout_seconds=5) as rs:
                await rs.execute(text("SELECT count(*) FROM users"))  # not granted
        with pytest.raises(DBAPIError) as caught:
            async with database.reporting_session(context, timeout_seconds=0.2) as rs:
                await rs.execute(text("SELECT pg_sleep(2)"))
        assert getattr(caught.value.orig, "sqlstate", None) == "57014"  # statement timeout
    finally:
        await database.dispose()


# --- REQ-RPT-004, REQ-RPT-013, REQ-RPT-015: measures, custom fields, built-in reports -----------


async def test_req_rpt_004_measures_and_req_rpt_015_ac3_ageing(reports: World) -> None:
    world = reports
    a = world.a
    await seed(world)
    await world.sql(
        "UPDATE work_items SET created_at = now() - interval '4 days' WHERE tenant_id = $1"
        " AND group_id = $2",
        a.tenant,
        a.gb,
    )
    ageing = await ran(
        world,
        a,
        a.admin,
        filter={"field": "status_category", "op": "in", "value": ["open", "paused"]},
        group_by=[{"field": "created_at", "bucket": "age"}],
    )
    assert by_key(ageing) == {"under_1_day": [4], "3_to_7_days": [2]}
    for row in ageing["rows"]:
        assert len(await listed(world, a, a.admin, row["drill"])) == row["values"][0]
    measures = await ran(
        world, a, a.admin, measures=["count", "open_count", "unassigned_open_count"]
    )
    assert measures["totals"] == [6, 6, 2]
    assert [m["code"] for m in measures["measures"]] == [
        "count",
        "open_count",
        "unassigned_open_count",
    ]


async def test_req_rpt_013_ac1_new_pick_list_groups_a_report_at_once(reports: World) -> None:
    world = reports
    a = world.a
    await add_field(
        world, a, field_type="choice", labels={"en": "Floor"}, choices=choices("Ground", "First")
    )
    await world.create(a, a.admin, custom={"floor": "first"})
    await world.create(a, a.admin, custom={"floor": "first"})
    await world.create(a, a.admin, custom={"floor": "ground"})
    await world.create(a, a.admin)
    result = await ran(world, a, a.admin, group_by=[{"field": "custom.floor"}])
    assert by_key(result) == {"first": [2], "ground": [1], None: [1]}
    assert result["groups"][0]["kind"] == "admin_code"


async def test_req_dsh_044_ac1_days_in_the_viewers_zone(reports: World) -> None:
    world = reports
    a = world.a
    item = await world.create(a, a.admin)
    await world.sql(
        "UPDATE work_items SET created_at = '2026-10-20T23:30:00+00' WHERE id = $1",
        uuid.UUID(item["id"]),
    )
    body = {
        "filter": {
            "field": "created_at",
            "op": "between",
            "value": ["2026-10-19T00:00:00Z", "2026-10-23T00:00:00Z"],
        },
        "group_by": [{"field": "created_at", "bucket": "day"}],
    }
    utc = await ran(world, a, a.admin, **body)
    karachi = await ran(world, a, a.admin, _zone="Asia/Karachi", **body)

    # Every day of the range is a row (REQ-RPT-028 AC1); the one record is on the zone's day.
    def counted(result: dict[str, Any]) -> list[dict[str, Any]]:
        return [r for r in result["rows"] if r["values"][0]]

    assert [r["keys"][0][:10] for r in counted(utc)] == ["2026-10-20"]
    assert [r["keys"][0][:10] for r in counted(karachi)] == ["2026-10-21"]
    assert [r["keys"][0][:10] for r in utc["rows"]] == [
        "2026-10-19",
        "2026-10-20",
        "2026-10-21",
        "2026-10-22",
    ]
    assert karachi["time_zone"] == "Asia/Karachi"
    assert len(await listed(world, a, a.admin, counted(karachi)[0]["drill"])) == 1


async def test_req_rpt_015_ac1_builtin_reports_listed_and_run_without_setup(reports: World) -> None:
    world = reports
    a = world.a
    await seed(world)
    library = await world.call("GET", "/reports/library", a, a.tech_a)
    assert library.status_code == 200, library.text
    builtin = library.json()["builtin"]
    assert len(builtin) >= 20
    for report in builtin:
        response = await world.call(
            "POST", RUN, a, a.tech_a, json={"definition": report["definition"]}, headers=CONSOLE
        )
        assert response.status_code == 200, (report["code"], response.text)


async def test_every_module_s_builtin_reports_reach_the_admin_and_run(reports: World) -> None:
    # UI pass 3 P6 (D-147): the library has each reportable module's reports, not only incidents.
    world = reports
    a = world.a
    await seed(world)
    library = await world.call("GET", "/reports/library", a, a.admin)
    assert library.status_code == 200, library.text
    listed = {r["code"]: r for r in library.json()["builtin"]}
    assert set(listed) == {r.code for r in BUILTIN_REPORTS}
    for report in listed.values():
        response = await world.call(
            "POST", RUN, a, a.admin, json={"definition": report["definition"]}, headers=CONSOLE
        )
        assert response.status_code == 200, (report["code"], response.text)


async def test_qa10_p4_22_a_kpi_count_equals_its_drill_down_list(reports: World) -> None:
    world = reports
    a = world.a
    await seed(world)
    # One of them resolved (test data in this throwaway database): the KPI must leave it out.
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        await conn.execute(
            "UPDATE work_items SET status_category = 'resolved'"
            " WHERE id = (SELECT id FROM work_items WHERE tenant_id = $1 ORDER BY id LIMIT 1)",
            a.tenant,
        )
    finally:
        await conn.close()
    result = await ran(world, a, a.admin, measures=["open_count"], chart="kpi")
    counted = result["totals"][0]
    drilled = await listed(world, a, a.admin, result["drill_all"])
    every = await listed(world, a, a.admin, None)
    assert counted == len(drilled)
    assert len(every) > counted  # resolved or closed ones exist and stay out of the drill


# --- REQ-RPT-019, REQ-RPT-045, REQ-RPT-048: saved reports, folders, permissions ------------------


async def test_req_rpt_019_copy_private_then_share_through_a_folder(reports: World) -> None:
    world = reports
    a = world.a
    library = (await world.call("GET", "/reports/library", a, a.tech_a)).json()
    original = next(r for r in library["builtin"] if r["code"] == "incidents_open_by_priority")
    definition = dict(original["definition"])
    definition["filter"] = {
        "and": [definition["filter"], {"field": "site_id", "op": "eq", "value": str(a.s1)}]
    }
    saved = await world.call(
        "POST",
        "/reports",
        a,
        a.tech_a,
        json={"name": "Open at S1", "definition": definition, "copied_from": original["code"]},
        headers={**CONSOLE, "Idempotency-Key": "copy-1"},
    )
    assert saved.status_code == 201, saved.text
    report = saved.json()
    assert report["folder_id"] is None
    assert report["can_edit"] is True
    # Private: nobody else sees it (REQ-RPT-047 AC1 default).
    assert (await world.call("GET", f"/reports/{report['id']}", a, a.tech_b)).status_code == 404
    # The built-in one is untouched: still the same definition in the library.
    again = (await world.call("GET", "/reports/library", a, a.tech_a)).json()
    assert next(r for r in again["builtin"] if r["code"] == original["code"]) == original
    # A technician may not create folders (REQ-RPT-048); an admin may.
    denied = await world.call(
        "POST", "/reports/folders", a, a.tech_a, json={"name": "Team"}, headers=CONSOLE
    )
    assert denied.status_code == 403
    folder = await world.call(
        "POST", "/reports/folders", a, a.admin, json={"name": "Team"}, headers=CONSOLE
    )
    assert folder.status_code == 201, folder.text
    moved = await world.call(
        "PATCH",
        f"/reports/{report['id']}",
        a,
        a.tech_a,
        json={"folder_id": folder.json()["id"]},
        headers={**CONSOLE, "If-Match": f'"{report["version"]}"'},
    )
    assert moved.status_code == 200, moved.text
    shared = await world.call("GET", f"/reports/{report['id']}", a, a.tech_b)
    assert shared.status_code == 200
    assert shared.json()["can_edit"] is False
    refused = await world.call(
        "PATCH",
        f"/reports/{report['id']}",
        a,
        a.tech_b,
        json={"name": "Mine now"},
        headers={**CONSOLE, "If-Match": f'"{moved.json()["version"]}"'},
    )
    assert refused.status_code == 403
    stale = await world.call(
        "PATCH",
        f"/reports/{report['id']}",
        a,
        a.tech_a,
        json={"name": "Stale"},
        headers={**CONSOLE, "If-Match": f'"{report["version"]}"'},
    )
    assert stale.status_code == 409
    # Deleting the folder needs a destination for its reports (REQ-RPT-045 AC3).
    fid = folder.json()["id"]
    no_choice = await world.call(
        "DELETE", f"/reports/folders/{fid}", a, a.admin, headers={**CONSOLE, "If-Match": '"1"'}
    )
    assert no_choice.status_code == 422
    gone = await world.call(
        "DELETE",
        f"/reports/folders/{fid}?move_to=owners",
        a,
        a.admin,
        headers={**CONSOLE, "If-Match": '"1"'},
    )
    assert gone.status_code == 204, gone.text
    assert (await world.call("GET", f"/reports/{report['id']}", a, a.tech_b)).status_code == 404
    events = await world.sql(
        "SELECT event_type FROM outbox_events"
        " WHERE tenant_id = $1 AND event_type LIKE 'analytics.%'",
        a.tenant,
    )
    assert {e["event_type"] for e in events} >= {
        "analytics.report.saved",
        "analytics.report_folder.saved",
        "analytics.report_folder.deleted",
    }


async def test_saving_an_invalid_definition_is_refused(reports: World) -> None:
    """REQ-RPT-001 AC2: a field outside the semantic layer is refused with a problem code, and
    no table or column name reaches the user."""
    world = reports
    a = world.a
    bad = await world.call(
        "POST",
        "/reports",
        a,
        a.tech_a,
        json={"name": "x", "definition": {"entity": "incident", "group_by": [{"field": "secret"}]}},
        headers=CONSOLE,
    )
    assert bad.status_code == 422
    assert bad.json()["errors"][0]["code"] == "unknown_dimension"
    text = bad.text.lower()
    for raw in ("work_items", "select ", "column", "relation", "psycopg", "asyncpg", "sqlalchemy"):
        assert raw not in text, raw


async def test_req_rpt_048_requesters_cannot_run_reports_and_favourites_work(
    reports: World,
) -> None:
    world = reports
    a = world.a
    assert (await run(world, a, a.requester)).status_code == 403
    star = await world.call("PUT", "/reports/favourites/builtin:incidents_all", a, a.tech_a)
    assert star.status_code == 204, star.text
    unknown = await world.call("PUT", "/reports/favourites/builtin:nope", a, a.tech_a)
    assert unknown.status_code == 404
    library = (await world.call("GET", "/reports/library", a, a.tech_a)).json()
    assert library["favourites"] == ["builtin:incidents_all"]
    assert (
        await world.call("DELETE", "/reports/favourites/builtin:incidents_all", a, a.tech_a)
    ).status_code == 204
    assert (await world.call("GET", "/reports/library", a, a.tech_a)).json()["favourites"] == []


async def test_rename_folder_edit_definition_and_delete_a_report(reports: World) -> None:
    world = reports
    a = world.a
    folder = await world.call(
        "POST", "/reports/folders", a, a.admin, json={"name": "Ops"}, headers=CONSOLE
    )
    assert folder.status_code == 201, folder.text
    fid = folder.json()["id"]
    duplicate = await world.call(
        "POST", "/reports/folders", a, a.admin, json={"name": "ops"}, headers=CONSOLE
    )
    assert duplicate.status_code == 422
    renamed = await world.call(
        "PATCH",
        f"/reports/folders/{fid}",
        a,
        a.admin,
        json={"name": "Operations"},
        headers={**CONSOLE, "If-Match": '"1"'},
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "Operations"
    saved = await world.call(
        "POST",
        "/reports",
        a,
        a.tech_a,
        json={"name": "Mine", "folder_id": fid, "definition": {"entity": "incident"}},
        headers=CONSOLE,
    )
    assert saved.status_code == 201, saved.text
    report = saved.json()
    edited = await world.call(
        "PATCH",
        f"/reports/{report['id']}",
        a,
        a.tech_a,
        json={"definition": {"entity": "incident", "group_by": [{"field": "priority"}]}},
        headers={**CONSOLE, "If-Match": f'"{report["version"]}"'},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["definition"]["group_by"] == [{"field": "priority", "bucket": None}]
    star = await world.call("PUT", f"/reports/favourites/{report['id']}", a, a.tech_a)
    assert star.status_code == 204
    # Deleting a folder into another folder keeps its reports shared there.
    other = await world.call(
        "POST", "/reports/folders", a, a.admin, json={"name": "Archive"}, headers=CONSOLE
    )
    moved = await world.call(
        "DELETE",
        f"/reports/folders/{fid}?move_to={other.json()['id']}",
        a,
        a.admin,
        headers={**CONSOLE, "If-Match": f'"{renamed.json()["version"]}"'},
    )
    assert moved.status_code == 204, moved.text
    current = await world.call("GET", f"/reports/{report['id']}", a, a.tech_b)
    assert current.json()["folder_id"] == other.json()["id"]
    gone = await world.call(
        "DELETE",
        f"/reports/{report['id']}",
        a,
        a.tech_a,
        headers={**CONSOLE, "If-Match": f'"{current.json()["version"]}"'},
    )
    assert gone.status_code == 204, gone.text
    assert (await world.call("GET", f"/reports/{report['id']}", a, a.tech_a)).status_code == 404
    library = (await world.call("GET", "/reports/library", a, a.tech_a)).json()
    assert report["id"] not in library["favourites"]  # the star went with the report
    history = await world.sql(
        "SELECT kind FROM field_changes WHERE record_type = 'report' AND record_id = $1"
        " ORDER BY occurred_at",
        uuid.UUID(report["id"]),
    )
    assert [h["kind"] for h in history][:1] == ["created"]
    assert "deleted" in {h["kind"] for h in history}


async def test_reports_apply_the_viewer_s_own_scope_report_viewer_reads_all(reports: World) -> None:
    """Lane B (WP-042): a report never reads with its own rights.

    A person whose only right is reports.view is refused an incident report outright (no view
    right on its records); the report viewer role reads every incident.
    """
    world = reports
    a = world.a
    await seed(world)
    reader, viewer = await seed_users(
        world.db,
        a.tenant,
        [
            {"user_type": "technician", "display_name": "Only reports"},
            {"user_type": "technician", "display_name": "Report viewer"},
        ],
    )
    made = await world.call(
        "POST",
        "/roles",
        a,
        a.admin,
        json={
            "name": "Reports only",
            "permissions": [{"permission": "reports.view", "scope": "all"}],
        },
    )
    assert made.status_code == 201, made.text
    await world.call("PUT", f"/users/{reader}/roles/{made.json()['id']}", a, a.admin)
    await assign_system_role(world.db.admin_url, a.tenant, viewer, "report_viewer")
    refused = await run(world, a, reader)
    assert (refused.status_code, refused.json()["code"]) == (403, "report_not_allowed")
    assert (await ran(world, a, viewer))["totals"] == [6]  # every incident of org A, read-only
    edit = await world.call("GET", "/incidents", a, viewer)
    assert edit.status_code == 200


async def test_req_rpt_012_ac2_a_module_outside_the_plan_is_named_locked_by_the_server(
    reports: World,
) -> None:
    """D-044: the server says which report sources the plan alone refused; the screen shows them
    locked with the upgrade hint (or hidden). Essentials has incidents, not problems."""
    from conftest import create_tenant  # noqa: PLC0415 - this test only
    from tests.db.test_incidents_api import Org  # noqa: PLC0415

    world = reports
    essentials = await create_tenant(world.db.migrator_url, "Essentials", edition="essentials")
    (admin,) = await seed_users(world.db, essentials, [{"user_type": "technician"}])
    await assign_system_role(world.db.admin_url, essentials, admin, "tenant_admin")
    org = Org(essentials, admin, admin, admin, admin, admin, admin, admin)
    library = await world.call("GET", "/reports/library", org, admin)
    assert library.status_code == 200, library.text
    locked = {item["entity"]: item["feature"] for item in library.json()["locked_entities"]}
    assert "problem" in locked
    assert locked["problem"]  # the feature that would include it
    # A record type's worklogs share its licence feature, so the module locks whole (#822).
    assert locked.get("problem_worklog") == locked["problem"]
    assert "incident_worklog" not in locked
    assert "incident" not in locked
    assert all(r["definition"]["entity"] not in locked for r in library.json()["builtin"])
