"""Reports at volume (WP-035, D-100 D5): every built-in report and the widget queries at 1M rows.

Each built-in runs against its OWN entity (incidents, service requests, problems, changes,
releases, assets). Until 12-16 the test dropped the entity, so every built-in ran as an incident
report and the job failed from 11-10, when the other modules' built-ins arrived; the library path
the console uses was never affected. Service requests and assets are seeded at the same volume
(the DIBPL bid is ITAM: the asset reports must be timed on real rows, not an empty set);
problems, changes and releases are timed on the few the world has.

Opt-in: SUPPORTX_REPORT_SCALE_ROWS sets the number of incidents (the "Report scale" workflow:
1,000,000, nightly and on demand). Without it the test is skipped. The rows are generated inside
PostgreSQL from one incident made through the API (INSERT ... SELECT as the admin role: far
faster than sending a million rows over the wire), spread over a year, both groups, both sites,
every incident status and priority, then ANALYZE. Everything measured runs as a real user through
the HTTP API, the reporting role and lane A's incident source.

D-100 D5: at MVP every widget is operational, at most 2 seconds. Dashboards (WP-036) run built-in
reports and measure totals, so those are what is timed, as the admin (`all` scope) and as a
technician with the D-052 `group` scope, who must never see another group's numbers. Timings go
to SUPPORTX_REPORT_SCALE_REPORT (JSON) when set, and to the test output; the limit is
tooling.timing.limit (the target itself in the workflow, SUPPORTX_PERF_STRICT=1).
"""

import asyncio
import json
import os
import statistics
import time
import uuid
from pathlib import Path
from typing import Any

import pytest

from app.modules.analytics.domain.builtin import BUILTIN_REPORTS
from tests.db import test_assets_api, test_reports_api, test_service_requests_api
from tests.db.test_incidents_api import BASE, World
from tooling import timing

pytestmark = [pytest.mark.db, pytest.mark.scale]
world = test_reports_api.world
reports = test_reports_api.reports

ROWS = int(os.environ.get("SUPPORTX_REPORT_SCALE_ROWS", "0"))
TARGET_SECONDS = 2.0  # D-100 D5: an operational widget
RUNS = 3  # warm runs per query; the median is asserted, the first (cold) run is reported
# Widget-style totals with no grouping (KPI tiles).
KPI = {"measures": ["count", "open_count", "unassigned_open_count"]}

# One template row copied ROWS times with varied columns; n is 1..ROWS.
GENERATE = """
INSERT INTO work_items (
    id, tenant_id, type, display_id, display_number, subject, requester_id, channel, site_id,
    desk_id, group_id, technician_id, priority, priority_source, status, status_category,
    status_changed_at, created_at, updated_at, first_responded_at, resolved_at,
    reassignment_count
)
SELECT
    gen_random_uuid(), t.tenant_id, t.type, $10::text || n, t.display_number + n,
    'Volume record ' || n, t.requester_id, t.channel,
    CASE n % 3 WHEN 0 THEN $2::uuid WHEN 1 THEN $3::uuid END,
    t.desk_id,
    CASE n % 5 WHEN 0 THEN NULL WHEN 1 THEN $4::uuid WHEN 2 THEN $4::uuid ELSE $5::uuid END,
    -- Each technician only on their own group's records (own records are visible, D-052).
    CASE WHEN n % 7 = 0 AND n % 5 IN (1, 2) THEN $6::uuid
         WHEN n % 7 = 0 AND n % 5 IN (3, 4) THEN $7::uuid END,
    (ARRAY['p1', 'p2', 'p3', 'p4'])[1 + n % 4],
    'default', s.code, s.category,
    c.created, c.created, c.created,
    c.created + interval '30 minutes',
    CASE WHEN s.category IN ('resolved', 'closed') THEN c.created + interval '6 hours' END,
    n % 3
FROM generate_series(1, $8::int) AS n
CROSS JOIN (SELECT * FROM work_items WHERE id = $1) AS t
CROSS JOIN LATERAL (
    SELECT now() - make_interval(secs => (n::bigint * 31536000 / $8::int)) AS created
) AS c
JOIN LATERAL (
    SELECT code, category FROM work_item_statuses
    WHERE tenant_id = t.tenant_id AND type = t.type
    ORDER BY code OFFSET n % $9::int LIMIT 1
) AS s ON true
"""


async def _copies(world: World, template: uuid.UUID, prefix: str) -> None:
    """ROWS copies of one work item (an incident or a service request), varied as GENERATE says."""
    a = world.a
    statuses = await world.sql(
        "SELECT count(*) AS n FROM work_item_statuses s JOIN work_items w"
        " ON w.tenant_id = s.tenant_id AND w.type = s.type WHERE w.id = $1",
        template,
    )
    await world.sql(
        GENERATE,
        template,
        a.s1,
        a.s2,
        a.ga,
        a.gb,
        a.tech_a,
        a.tech_b,
        ROWS,
        statuses[0]["n"],
        prefix,
    )


# The columns an asset copy changes; every other column is copied from the template asset.
_ASSET_VARIED = {
    "id": "gen_random_uuid()",
    "name": "'Volume asset ' || n",
    "tag": "'SCALE-AST-' || n",
    "serial_number": "'SCALE-SN-' || n",
    "site_id": "CASE n % 3 WHEN 0 THEN $2::uuid WHEN 1 THEN $3::uuid END",
    "state_id": "st.id",
    "purchase_price": "(100 + n % 4900)::numeric",
    "currency": "'PKR'",
    "cost_centre": "'CC-' || (n % 12)",
    "acquired_on": "(now() - make_interval(days => (n % 1800)::int))::date",
    "warranty_expires_on": "(now() + make_interval(days => (n % 400)::int - 200))::date",
    "created_at": "now() - make_interval(secs => (n::bigint * 31536000 / $4::int))",
    "updated_at": "now()",
    "search_text": "NULL",
}


async def _assets(world: World) -> None:
    """ROWS assets from one made through the API: both sites, every asset state, a year of ages,
    prices and cost centres (the asset built-ins group and sum by these)."""
    a = world.a
    name = f"Scale laptop {uuid.uuid4().hex[:6]}"
    product = await test_assets_api._product(world, a, "laptop", name)  # noqa: SLF001 - its helper
    made = await test_assets_api._add(world, a, {"name": "Scale template", "product_id": product})  # noqa: SLF001
    assert made.status_code == 201, made.text
    columns = [
        r["column_name"]
        for r in await world.sql(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public'"
            " AND table_name = 'assets' AND is_generated = 'NEVER' ORDER BY ordinal_position"
        )
    ]
    values = ", ".join(_ASSET_VARIED.get(c, f"t.{c}") for c in columns)
    await world.sql(
        f"INSERT INTO assets ({', '.join(columns)})"  # noqa: S608 - column names from the catalog
        f" SELECT {values} FROM generate_series(1, $4::int) AS n"
        " CROSS JOIN (SELECT * FROM assets WHERE id = $1) AS t"
        " JOIN LATERAL (SELECT id FROM asset_states WHERE tenant_id = t.tenant_id"
        "  ORDER BY id OFFSET n % (SELECT count(*) FROM asset_states WHERE tenant_id = t.tenant_id)"
        "  LIMIT 1) AS st ON true",
        uuid.UUID(made.json()["id"]),
        a.s1,
        a.s2,
        ROWS,
    )


async def _load(world: World) -> None:
    a = world.a
    incident = await world.create(a, a.admin, group_id=str(a.ga))
    await _copies(world, uuid.UUID(incident["id"]), "SCALE-")
    item = await test_service_requests_api.an_item(world, a)
    request = await test_service_requests_api.raise_request(
        world,
        a,
        a.admin,
        subject="Scale request",
        catalog_item_id=item["id"],
        answers={"model": "air"},
        group_id=str(a.ga),
    )
    assert request.status_code == 201, request.text
    await _copies(world, uuid.UUID(request.json()["id"]), "SCALE-SR-")
    await _assets(world)
    await world.sql("ANALYZE work_items")
    await world.sql("ANALYZE assets")


async def _time(
    world: World, user: uuid.UUID, definition: dict[str, Any], code: str
) -> dict[str, Any]:
    a = world.a
    seconds: list[float] = []
    result: dict[str, Any] = {}
    for _ in range(RUNS + 1):
        started = time.perf_counter()
        response = await test_reports_api.run(world, a, user, **definition)
        seconds.append(time.perf_counter() - started)
        assert response.status_code == 200, (code, response.text)  # the report names itself
        result = response.json()
    return {
        "cold": round(seconds[0], 3),
        "median": round(statistics.median(seconds[1:]), 3),
        "max": round(max(seconds[1:]), 3),
        "result": result,
    }


@pytest.mark.timing
@pytest.mark.skipif(ROWS <= 0, reason="set SUPPORTX_REPORT_SCALE_ROWS to run the volume test")
async def test_d100_d5_every_builtin_report_and_widget_within_two_seconds(
    reports: World,
) -> None:
    world = reports
    a = world.a
    started = time.perf_counter()
    await _load(world)
    timings: dict[str, Any] = {
        "rows": ROWS,
        "target_seconds": TARGET_SECONDS,
        "limit_seconds": timing.limit(TARGET_SECONDS),
        "load_seconds": round(time.perf_counter() - started, 1),
    }
    print(f"loaded {ROWS} incidents in {timings['load_seconds']}s", flush=True)  # noqa: T201 - progress of a long run

    measured: dict[str, dict[str, Any]] = {}
    for viewer, user in (("admin", a.admin), ("technician_group_scope", a.tech_a)):
        # What this viewer's report library offers, with each definition's own entity, as the
        # console runs them (a person-level, money or survey report it may not see is left out).
        library = await world.call("GET", "/reports/library", a, user)
        assert library.status_code == 200, library.text
        queries: dict[str, dict[str, Any]] = {"kpi_totals": KPI}
        queries |= {r["code"]: r["definition"] for r in library.json()["builtin"]}
        if viewer == "admin":  # the admin is offered every built-in (none is left untimed)
            assert set(queries) - {"kpi_totals"} == {r.code for r in BUILTIN_REPORTS}
        for code, definition in queries.items():
            # Its own entity (the library hands it with the definition, as here).
            body = dict(definition)
            found = await _time(world, user, body, code)
            result = found.pop("result")
            measured[f"{viewer}:{code}"] = found
            print(f"{viewer}:{code} {found}", flush=True)  # noqa: T201 - progress of a long run
            by_group = [g.get("field") for g in body.get("group_by", [])] == ["group_id"]
            incidents = body.get("entity", "incident") == "incident"
            # The D-052 group scope is the incident list's; a technician sees every service
            # request (requests.view at `all`), and each report follows its own list's scope.
            if viewer == "technician_group_scope" and by_group and incidents:
                # D-052: GA, plus the S1 site queue (no group); never GB's numbers.
                assert {r["keys"][0] for r in result["rows"]} <= {str(a.ga), None}, code
            if code == "kpi_totals":
                timings[f"{viewer}_total"] = result["totals"][0]

    # The drill-down from a widget opens the incident list: its first page.
    drill_seconds: list[float] = []
    for _ in range(RUNS):
        started = time.perf_counter()
        response = await world.call("GET", f"{BASE}?limit=50", a, a.tech_a)
        drill_seconds.append(time.perf_counter() - started)
        assert response.status_code == 200, response.text
    measured["technician_group_scope:list_first_page"] = {
        "median": round(statistics.median(drill_seconds), 3),
        "max": round(max(drill_seconds), 3),
    }

    timed = measured
    slowest = max(timed.items(), key=lambda item: item[1]["median"])
    timings["slowest"] = {"query": slowest[0], **slowest[1]}
    timings["queries"] = measured
    assert timings["admin_total"] == ROWS + 1
    assert 0 < timings["technician_group_scope_total"] < timings["admin_total"]
    if target := os.environ.get("SUPPORTX_REPORT_SCALE_REPORT"):
        await asyncio.to_thread(
            Path(target).write_text, json.dumps(timings, indent=2, sort_keys=True)
        )
    timing.record("reports_at_volume", {"rows": ROWS, "slowest": timings["slowest"]})
    bound = timing.limit(TARGET_SECONDS)
    over = {q: m["median"] for q, m in timed.items() if m["median"] > bound}
    assert not over, f"over {bound}s at {ROWS} rows: {over}"
