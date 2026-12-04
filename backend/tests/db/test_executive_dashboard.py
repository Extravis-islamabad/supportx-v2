"""The executive dashboard (REQ-DSH-004) and pending approvals made real (REQ-DSH-007).

The incident world of test_reports_api.py. A report viewer (the built-in role) gets the executive
dashboard: figures only, every widget runs for them, satisfaction included (they read survey
results by default since REQ-DSH-004; aggregates only, D-199).
"""

import pytest

from app.modules.analytics.domain.widgets import BUILTIN_BY_CODE, BUILTIN_DASHBOARDS
from tests.db import test_reports_api
from tests.db.test_incidents_api import CONSOLE, World

pytestmark = pytest.mark.db
world = test_reports_api.world
reports = test_reports_api.reports


async def test_req_dsh_004_a_report_viewer_runs_every_executive_widget(reports: World) -> None:
    world = reports
    a = world.a
    await test_reports_api.seed(world)
    roles = (await world.call("GET", "/roles", a, a.admin)).json()
    viewer = next(r["id"] for r in roles if r.get("key") == "report_viewer")
    # Through the API, as an admin would: the person's access is refreshed with it.
    given = await world.call("PUT", f"/users/{a.tech_c}/roles/{viewer}", a, a.admin)
    assert given.status_code == 204, given.text
    listed = await world.call("GET", "/dashboards", a, a.tech_c)
    assert listed.status_code == 200, listed.text
    builtin = {d["builtin"]: d for d in listed.json()["items"] if d["builtin"]}
    assert "executive" in builtin
    for widget in builtin["executive"]["body"]["widgets"]:
        assert widget["records"] is None, widget["id"]  # AC2: no record-level data
        definition = widget["report"]
        if definition is None:
            ref = widget["report_ref"].removeprefix("builtin:")
            definition = BUILTIN_BY_CODE[ref].definition.model_dump(
                mode="json", by_alias=True, exclude_none=True
            )
        run = await world.call(
            "POST", "/reports/run", a, a.tech_c, json={"definition": definition}, headers=CONSOLE
        )
        assert run.status_code == 200, (widget["id"], run.text)
    assert {w.id for w in BUILTIN_DASHBOARDS["executive"].widgets} == {
        w["id"] for w in builtin["executive"]["body"]["widgets"]
    }


async def test_req_dsh_007_pending_approvals_counts_requests_awaiting_approval(
    reports: World,
) -> None:
    world = reports
    a = world.a
    widgets = (await world.call("GET", "/dashboards/widgets", a, a.admin)).json()["entries"]
    pending = next(e for e in widgets if e["code"] == "pending_approvals")
    assert pending["coming_with"] is None  # real now, never "coming later"
    run = await world.call(
        "POST",
        "/reports/run",
        a,
        a.admin,
        json={"definition": pending["widget"]["report"]},
        headers=CONSOLE,
    )
    assert run.status_code == 200, run.text
    assert run.json()["entity"] == "service_request"
