"""The records behind a report on screen (REQ-RPT-032 AC1, REQ-RPT-026): /reports/records.

- Exactly the records the viewer could list, for every scope (D-052), never another tenant's.
- Paged by a cursor bound to the viewer and the definition; pages cover every record once, and
  the total is the full count ("41 records").
- The same checks as a run: a withheld field is refused as `field_not_permitted` without its
  values (ADR-047), requesters may not read reports (REQ-RPT-048).
- Cells are named, never raw codes: the priority reads as its label.
"""

import uuid
from typing import Any

import httpx
import pytest

from tests.db import test_reports_api
from tests.db.test_custom_fields_api import add_field, choices
from tests.db.test_field_access_reads import _custom_field, _rule
from tests.db.test_incidents_api import CONSOLE, Org, World

pytestmark = pytest.mark.db
world = test_reports_api.world
reports = test_reports_api.reports
seed = test_reports_api.seed
listed = test_reports_api.listed

RECORDS = "/reports/records"


async def _records(
    world: World,
    org: Org,
    user: uuid.UUID,
    definition: dict[str, Any],
    **page: Any,  # noqa: ANN401 - JSON
) -> httpx.Response:
    return await world.call(
        "POST",
        RECORDS,
        org,
        user,
        json={"definition": {"entity": "incident", **definition}, "language": "en", **page},
        headers=CONSOLE,
    )


async def _all_pages(
    world: World, org: Org, user: uuid.UUID, definition: dict[str, Any], limit: int
) -> tuple[list[str], list[dict[str, Any]]]:
    ids: list[str] = []
    pages: list[dict[str, Any]] = []
    cursor = None
    while True:
        response = await _records(world, org, user, definition, limit=limit, cursor=cursor)
        assert response.status_code == 200, response.text
        body = response.json()
        pages.append(body)
        ids += [r["id"] for r in body["records"]]
        cursor = body["next_cursor"]
        if cursor is None:
            return ids, pages


async def test_records_are_exactly_what_each_viewer_could_list_paged_once_each(
    reports: World,
) -> None:
    world, a = reports, reports.a
    await seed(world)
    definition = {"columns": ["display_id", "priority"], "measures": ["count"]}
    for user in (a.admin, a.lead, a.tech_a, a.tech_b):
        ids, pages = await _all_pages(world, a, user, definition, limit=2)
        visible = await listed(world, a, user, None)
        assert len(ids) == len(set(ids)), user  # no record on two pages
        assert set(ids) == visible, user
        assert {p["total"] for p in pages} == {len(visible)}, user
        assert not any(p["total_capped"] for p in pages)
        assert all(len(p["records"]) <= 2 for p in pages)
    # Another tenant sees only its own.
    ids, _ = await _all_pages(world, world.b, world.b.admin, definition, limit=50)
    assert len(ids) == 1


async def test_columns_have_labels_and_cells_are_named_never_codes(reports: World) -> None:
    world, a = reports, reports.a
    await seed(world)
    response = await _records(
        world, a, a.admin, {"columns": ["display_id", "priority"], "measures": ["count"]}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["fields"] == ["display_id", "priority"]
    assert body["headers"][1] == "Priority"
    assert body["list_path"]
    priorities = {r["cells"][1] for r in body["records"]}
    assert priorities, body
    assert not priorities & {"p1", "p2", "p3", "p4", "low", "medium", "high", "critical"}


async def test_a_cursor_is_bound_to_its_definition_and_its_viewer(reports: World) -> None:
    world, a = reports, reports.a
    await seed(world)
    definition = {"columns": ["display_id"], "measures": ["count"]}
    first = (await _records(world, a, a.admin, definition, limit=2)).json()
    cursor = first["next_cursor"]
    assert cursor
    changed = {**definition, "filter": {"field": "group_id", "op": "eq", "value": str(a.ga)}}
    other_definition = await _records(world, a, a.admin, changed, limit=2, cursor=cursor)
    assert other_definition.status_code == 400
    assert other_definition.json()["code"] == "invalid_cursor"
    other_viewer = await _records(world, a, a.lead, definition, limit=2, cursor=cursor)
    assert other_viewer.status_code == 400


async def test_a_withheld_column_is_refused_without_its_values(reports: World) -> None:
    world, a = reports, reports.a
    band = await _custom_field(world, a, "Salary band")
    await world.create(a, a.admin, group_id=str(a.ga), custom={band: "B7"})
    await _rule(world, a, "technician", f"custom.{band}", "masked")
    definition = {"columns": ["display_id", f"custom.{band}"], "measures": ["count"]}
    refused = await _records(world, a, a.tech_a, definition)
    assert refused.status_code == 403, refused.text
    assert refused.json()["code"] == "field_not_permitted"
    assert "B7" not in refused.text
    allowed = await _records(world, a, a.admin, definition)
    assert allowed.status_code == 200, allowed.text
    assert "B7" in {c for r in allowed.json()["records"] for c in r["cells"]}


async def test_requesters_may_not_read_records_and_the_page_size_is_capped(
    reports: World,
) -> None:
    world, a = reports, reports.a
    assert (await _records(world, a, a.requester, {"measures": ["count"]})).status_code == 403
    too_many = await _records(world, a, a.admin, {"measures": ["count"]}, limit=101)
    assert too_many.status_code == 422


async def test_d199_records_never_list_an_anonymous_survey_s_responses(reports: World) -> None:
    """Lane B's review of #777: one row is one person's answer, so an anonymous survey's
    responses are never listed and count 0; a named survey's are listed as before."""
    from app.modules.work_items.service.survey_reporting import RESPONSE  # noqa: PLC0415
    from tests.db import test_survey_reports as surveys  # noqa: PLC0415 - its seeding helpers

    world, a = reports, reports.a
    viewer = await surveys._viewer(world, a, "all")  # noqa: SLF001 - the survey tests' helpers
    anonymous = await surveys._anonymous(world, a, ["portal"] * 6)  # noqa: SLF001
    named = await surveys._seed(world, a)  # noqa: SLF001 - one response, not anonymous

    async def page(survey: uuid.UUID) -> dict[str, Any]:
        response = await world.call(
            "POST",
            RECORDS,
            a,
            viewer,
            json={
                "definition": {
                    "entity": RESPONSE,
                    "filter": {"field": "survey", "op": "eq", "value": str(survey)},
                },
                "language": "en",
            },
            headers=CONSOLE,
        )
        assert response.status_code == 200, response.text
        return dict(response.json())

    hidden = await page(anonymous)
    assert hidden["records"] == []
    assert hidden["total"] == 0
    shown = await page(named)
    assert len(shown["records"]) == 1
    assert shown["total"] == 1


async def test_a_multiple_choice_column_is_not_a_sort_key(reports: World) -> None:
    """Lane B: a multiple choice has no one value to order by, nor a keyset to page on."""
    world, a = reports, reports.a
    await add_field(
        world,
        a,
        field_type="multi_choice",
        labels={"en": "Systems"},
        choices=choices("Mail", "VPN"),
    )
    refused = await _records(
        world,
        a,
        a.admin,
        {"columns": ["display_id"], "sort": [{"field": "custom.systems"}], "measures": ["count"]},
    )
    assert refused.status_code == 422, refused.text
    assert {e["code"] for e in refused.json()["errors"]} == {"column_not_sortable"}
