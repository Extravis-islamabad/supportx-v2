"""The matrix report through the real run (RPT-033, reports S4a), D-199 included.

Rows by the first grouping, columns by the second, totals both ways and a grand total; a date
axis gets its empty periods. On an anonymous survey's results (D-199) a single withheld cell
hides every total (the coordinator's S4 condition, lane B blocks), nothing is filled, and a cell
the query did not return is blank, never 0.
"""

import uuid
from datetime import datetime
from typing import Any

import pytest

from tests.db import test_reports_api
from tests.db.test_incidents_api import CONSOLE, World

pytestmark = pytest.mark.db
world = test_reports_api.world
reports = test_reports_api.reports
ran = test_reports_api.ran


async def _incident(world: World, *, group: uuid.UUID, priority: str) -> uuid.UUID:
    a = world.a
    item = await world.create(a, a.admin, group_id=str(group))
    await world.sql(
        "UPDATE work_items SET priority = $2 WHERE id = $1", uuid.UUID(item["id"]), priority
    )
    return uuid.UUID(item["id"])


async def test_rows_columns_and_totals_both_ways(reports: World) -> None:
    world, a = reports, reports.a
    for group, priority in [(a.ga, "p1"), (a.ga, "p1"), (a.ga, "p3"), (a.gb, "p3")]:
        await _incident(world, group=group, priority=priority)
    result = await ran(
        world,
        a,
        a.admin,
        group_by=[{"field": "group_id"}, {"field": "priority"}],
        chart="matrix",
    )
    assert result["matrix_columns"] == ["p1", "p3"]  # in key order
    assert set(result["matrix_rows"]) == {str(a.ga), str(a.gb)}
    cells = {tuple(r["keys"]): r["values"][0] for r in result["rows"]}
    assert cells == {(str(a.ga), "p1"): 2, (str(a.ga), "p3"): 1, (str(a.gb), "p3"): 1}
    rows = {r["keys"][0]: r["values"][0] for r in result["subtotals"]}
    columns = {r["keys"][0]: r["values"][0] for r in result["column_totals"]}
    assert rows == {str(a.ga): 3, str(a.gb): 1}
    assert columns == {"p1": 2, "p3": 2}
    assert result["totals"] == [4]
    assert result["matrix_empty"] == [0]  # gb has no p1: a count of nothing
    # A column total drills to exactly that column's records.
    p3 = next(r for r in result["column_totals"] if r["keys"][0] == "p3")
    assert len(await test_reports_api.listed(world, a, a.admin, p3["drill"])) == 2


async def test_a_month_axis_shows_every_month_of_the_range(reports: World) -> None:
    world, a = reports, reports.a
    for when in ("2026-01-10T12:00:00+00:00", "2026-03-10T12:00:00+00:00"):
        item = await _incident(world, group=a.ga, priority="p1")
        await world.sql(
            "UPDATE work_items SET created_at = $2 WHERE id = $1",
            item,
            datetime.fromisoformat(when),
        )
    result = await ran(
        world,
        a,
        a.admin,
        group_by=[{"field": "priority"}, {"field": "created_at", "bucket": "month"}],
        filter={
            "field": "created_at",
            "op": "between",
            "value": ["2026-01-01T00:00:00+00:00", "2026-05-01T00:00:00+00:00"],
        },
        chart="matrix",
    )
    months = [datetime.fromisoformat(k).month for k in result["matrix_columns"]]
    assert months == [1, 2, 3, 4]  # February and April have no records, and still show
    assert [r["values"][0] for r in result["column_totals"]] == [1, 1]  # only what was counted
    assert result["totals"] == [2]


async def test_a_matrix_with_a_cut_or_one_grouping_is_refused(reports: World) -> None:
    world, a = reports, reports.a
    for definition, code in (
        ({"group_by": [{"field": "priority"}]}, "matrix_needs_two_groupings"),
        (
            {"group_by": [{"field": "group_id"}, {"field": "priority"}], "limit": 3},
            "matrix_no_limit",
        ),
    ):
        response = await world.call(
            "POST",
            "/reports/run",
            a,
            a.admin,
            json={"definition": {"entity": "incident", "chart": "matrix", **definition}},
            headers=CONSOLE,
        )
        assert response.status_code == 422, response.text
        assert response.json()["errors"][0]["code"] == code


async def test_d199_one_withheld_cell_hides_every_total_and_nothing_is_filled(
    reports: World,
) -> None:
    from app.modules.work_items.service.survey_reporting import RESPONSE  # noqa: PLC0415
    from tests.db import test_survey_reports as surveys  # noqa: PLC0415 - its seeding helpers

    world, a = reports, reports.a
    viewer = await surveys._viewer(world, a, "all")  # noqa: SLF001 - the survey tests' helpers
    split = await surveys._anonymous(world, a, ["portal"] * 6 + ["mail"] * 2)  # noqa: SLF001
    whole = await surveys._anonymous(world, a, ["portal"] * 5)  # noqa: SLF001
    both = {"field": "survey", "op": "in", "value": [str(split), str(whole)]}

    async def run(group_by: list[dict[str, str]]) -> dict[str, Any]:
        response = await world.call(
            "POST",
            "/reports/run",
            a,
            viewer,
            json={
                "definition": {
                    "entity": RESPONSE,
                    "filter": both,
                    "group_by": group_by,
                    "chart": "matrix",
                }
            },
            headers=CONSOLE,
        )
        assert response.status_code == 200, response.text
        return dict(response.json())

    channels = await run([{"field": "survey"}, {"field": "channel"}])
    assert channels["withheld_groups"] == 1  # split by mail: two responses
    assert channels["subtotals"] == []  # every row total, even whole's, which counts five
    assert channels["column_totals"] == []  # every column total, even portal's
    assert channels["totals"] == [None]
    assert channels["matrix_empty"] == [None]  # a missing cell may be a withheld one

    # A date axis on protected results: nothing is filled (a filled zero is no withheld cell,
    # and never stands in for one), and the withheld cell still hides every total.
    weeks = await run([{"field": "channel"}, {"field": "answered_at", "bucket": "week"}])
    assert len(weeks["matrix_columns"]) == 1  # the one closed week the answers fall in
    assert weeks["withheld_groups"] == 1
    assert weeks["subtotals"] == []
    assert weeks["column_totals"] == []
    assert weeks["totals"] == [None]
