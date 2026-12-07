"""Hours of the day and days of the week, and their records by cell (reports S4b; DSH-044).

Through the real run and the real records view. The hour and the weekday are the viewer's own
(X-Time-Zone, the coordinator's condition 4); a weekday-by-hour matrix (the busy-hours heatmap)
shows every day and every hour. A row or cell of these drills to the report's own records by its
typed cell (option B): exactly the records it counted, a cursor never pages another cell, a key
of the wrong kind is refused, and a removed code opens an empty page (lane B's conditions). On an
anonymous survey, a withheld cell's drill reads exactly as an empty cell's (lane B's condition 1).
"""

import uuid
from datetime import datetime
from typing import Any

import pytest

from tests.db import test_reports_api
from tests.db.test_incidents_api import CONSOLE, Org, World

pytestmark = pytest.mark.db
world = test_reports_api.world
reports = test_reports_api.reports
ran = test_reports_api.ran

KARACHI = "Asia/Karachi"  # UTC+5 all year, no daylight saving
WEEKDAY = {"field": "created_at", "bucket": "day_of_week"}
HOUR = {"field": "created_at", "bucket": "hour_of_day"}


async def _made_at(world: World, when: str) -> str:
    """An incident created at `when` (UTC)."""
    a = world.a
    item = await world.create(a, a.admin)
    await world.sql(
        "UPDATE work_items SET created_at = $2 WHERE id = $1",
        uuid.UUID(item["id"]),
        datetime.fromisoformat(when),
    )
    return str(item["id"])


async def _cell_records(
    world: World,
    org: Org,
    user: uuid.UUID,
    definition: dict[str, Any],
    cell: list[Any],
    *,
    zone: str = KARACHI,
    **page: Any,  # noqa: ANN401 - JSON
) -> Any:  # noqa: ANN401 - the response
    return await world.call(
        "POST",
        "/reports/records",
        org,
        user,
        json={"definition": definition, "language": "en", "cell": cell, **page},
        headers={**CONSOLE, "X-Time-Zone": zone},
    )


async def test_the_busy_hours_heatmap_is_on_the_viewer_s_clock(reports: World) -> None:
    world, a = reports, reports.a
    # Tue 2026-12-01 23:30 UTC is Wed 04:30 in Karachi; Wed 2026-12-02 04:10 UTC is Wed 09:10.
    await _made_at(world, "2026-12-01T23:30:00+00:00")
    await _made_at(world, "2026-12-02T04:10:00+00:00")
    period = {
        "field": "created_at",
        "op": "between",
        "value": ["2026-11-30T00:00:00+00:00", "2026-12-07T00:00:00+00:00"],
    }
    heat = await ran(
        world, a, a.admin, group_by=[WEEKDAY, HOUR], filter=period, chart="matrix", _zone=KARACHI
    )
    cells = {tuple(r["keys"]): r["values"][0] for r in heat["rows"]}
    assert cells == {(3, 4): 1, (3, 9): 1}  # both on Wednesday, Karachi time
    assert heat["matrix_rows"] == [1, 2, 3, 4, 5, 6, 7]  # every day, Monday first
    assert heat["matrix_columns"] == list(range(24))  # every hour
    assert all(r["drill"] is None for r in heat["rows"])  # by cell, never a list filter
    assert heat["time_zone"] == KARACHI
    # The same records on a UTC clock: Tuesday 23:00 and Wednesday 04:00.
    utc = await ran(world, a, a.admin, group_by=[WEEKDAY, HOUR], filter=period, chart="matrix")
    assert {tuple(r["keys"]) for r in utc["rows"]} == {(2, 23), (3, 4)}


async def test_a_weekday_row_lists_from_the_tenant_s_first_day(reports: World) -> None:
    world, a = reports, reports.a
    await _made_at(world, "2026-12-05T10:00:00+00:00")  # a Saturday
    version = (await world.call("GET", "/reports/settings", a, a.admin)).json()["version"]
    changed = await world.call(
        "PATCH",
        "/reports/settings",
        a,
        a.admin,
        json={"week_start": "sunday"},
        headers={**CONSOLE, "If-Match": f'"{version}"'},
    )
    assert changed.status_code == 200, changed.text
    days = await ran(world, a, a.admin, group_by=[WEEKDAY])
    assert [r["keys"][0] for r in days["rows"]] == [7, 1, 2, 3, 4, 5, 6]  # Sunday first


async def test_a_cell_lists_exactly_its_records_and_its_cursor_stays_in_it(
    reports: World,
) -> None:
    world, a = reports, reports.a
    nine = {await _made_at(world, f"2026-12-02T04:{m:02d}:00+00:00") for m in (5, 15)}
    await _made_at(world, "2026-12-02T06:00:00+00:00")  # Wednesday 11:00 Karachi
    definition = {"entity": "incident", "group_by": [WEEKDAY, HOUR], "chart": "matrix"}
    first = await _cell_records(world, a, a.admin, definition, [3, 9], limit=1)
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["total"] == 2
    cursor = body["next_cursor"]
    second = await _cell_records(world, a, a.admin, definition, [3, 9], limit=1, cursor=cursor)
    assert {body["records"][0]["id"], second.json()["records"][0]["id"]} == nine
    # A cursor of one cell never pages another's.
    other = await _cell_records(world, a, a.admin, definition, [3, 11], limit=1, cursor=cursor)
    assert other.status_code == 400, other.text


async def test_keys_of_the_wrong_kind_are_refused_and_a_removed_code_is_empty(
    reports: World,
) -> None:
    world, a = reports, reports.a
    hours = {"entity": "incident", "group_by": [HOUR]}
    for cell, code in (
        ([24], "invalid_cell_key"),
        ([True], "invalid_cell_key"),
        (["9"], "invalid_cell_key"),
        ([9, 1], "cell_does_not_match"),
    ):
        response = await _cell_records(world, a, a.admin, hours, cell)
        assert response.status_code == 422, response.text
        assert response.json()["errors"][0]["code"] == code
    month = {"entity": "incident", "group_by": [{"field": "created_at", "bucket": "month"}]}
    mid = await _cell_records(world, a, a.admin, month, ["2026-12-15T00:00:00"])
    assert mid.status_code == 422, mid.text  # not a month's start in the run's zone
    gone = await _cell_records(
        world, a, a.admin, {"entity": "incident", "group_by": [{"field": "priority"}]}, ["p9"]
    )
    assert gone.status_code == 200, gone.text
    assert gone.json()["total"] == 0  # a saved link to a removed code: empty, never an error
    unset = await _cell_records(
        world, a, a.admin, {"entity": "incident", "group_by": [{"field": "group_id"}]}, [None]
    )
    assert unset.status_code == 200, unset.text  # no value: matched IS NULL


async def test_d199_a_withheld_cell_drills_as_an_empty_one(reports: World) -> None:
    """Lane B's condition 1, on #789's data: split by mail (two answers) is withheld."""
    from app.modules.work_items.service.survey_reporting import RESPONSE  # noqa: PLC0415
    from tests.db import test_survey_reports as surveys  # noqa: PLC0415 - its seeding helpers

    world, a = reports, reports.a
    viewer = await surveys._viewer(world, a, "all")  # noqa: SLF001 - the survey tests' helpers
    split = await surveys._anonymous(world, a, ["portal"] * 6 + ["mail"] * 2)  # noqa: SLF001
    whole = await surveys._anonymous(world, a, ["portal"] * 5)  # noqa: SLF001
    # D-210: one grouping on anonymous results. Mail counts two answers (withheld); a channel
    # nobody answered by is an empty cell. Both drill to the same nothing.
    definition = {
        "entity": RESPONSE,
        "filter": {"field": "survey", "op": "in", "value": [str(split), str(whole)]},
        "group_by": [{"field": "channel"}],
    }
    withheld = await _cell_records(world, a, viewer, definition, ["mail"])
    empty = await _cell_records(world, a, viewer, definition, ["sms"])
    assert withheld.status_code == empty.status_code == 200
    assert withheld.json() == empty.json()  # the same shape, no records, a total of 0
    assert withheld.json()["total"] == 0


async def test_d202_an_anonymous_survey_is_never_cut_by_hour_or_weekday(reports: World) -> None:
    """Lane B's #790 review: refused only because neither is a whole-weeks bucket, so tested."""
    from app.modules.work_items.service.survey_reporting import RESPONSE  # noqa: PLC0415
    from tests.db import test_survey_reports as surveys  # noqa: PLC0415 - its seeding helpers

    world, a = reports, reports.a
    viewer = await surveys._viewer(world, a, "all")  # noqa: SLF001 - the survey tests' helpers
    survey = await surveys._anonymous(world, a, ["portal"] * 6)  # noqa: SLF001
    for bucket in ("hour_of_day", "day_of_week"):
        response = await world.call(
            "POST",
            "/reports/run",
            a,
            viewer,
            json={
                "definition": {
                    "entity": RESPONSE,
                    "filter": {"field": "survey", "op": "in", "value": [str(survey)]},
                    "group_by": [{"field": "answered_at", "bucket": bucket}],
                }
            },
            headers=CONSOLE,
        )
        assert response.status_code == 422, response.text
        assert response.json()["errors"][0]["code"] == "survey_dates_whole_weeks", bucket
