"""D-210 through the real survey sources: one grouping, survey and date filters, complements.

Haider, 2026-12-07 (lane B's item 56, option a). While a tenant has an anonymous survey, a report
on its results has one grouping and filters on the survey and dates only; a run and the records
view refuse anything else with a reason. A report kept to surveys that are not anonymous is free
(D-202's exemption). And no question is left with exactly one withheld answer value: with the
response count another built-in report shows, it could be worked out (the coordinator's
condition on the one-grouping answers report).
"""

import uuid
from typing import Any

import pytest

from app.modules.work_items.service.survey_reporting import ANSWER, RESPONSE
from tests.db import test_incidents_api
from tests.db import test_survey_reports as surveys
from tests.db.test_incidents_api import CONSOLE, Org, World

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused


async def _call(
    world: World, org: Org, user: uuid.UUID, path: str, entity: str, **definition: object
) -> Any:  # noqa: ANN401 - the response
    body: dict[str, Any] = {"definition": {"entity": entity, **definition}}
    if path == "/reports/records":
        body["language"] = "en"
    return await world.call("POST", path, org, user, json=body, headers=CONSOLE)


def _code(response: Any) -> str:  # noqa: ANN401 - the response
    assert response.status_code == 422, response.text
    return str(response.json()["errors"][0]["code"])


async def test_one_grouping_and_survey_or_date_filters_on_anonymous_results(world: World) -> None:
    a = world.a
    viewer = await surveys._viewer(world, a, "all")  # noqa: SLF001 - the survey tests' helpers
    survey = await surveys._anonymous(world, a, ["portal"] * 6)  # noqa: SLF001
    of_it = {"field": "survey", "op": "eq", "value": str(survey)}
    for path in ("/reports/run", "/reports/records"):
        two = await _call(
            world, a, viewer, path, RESPONSE,
            filter=of_it, group_by=[{"field": "survey"}, {"field": "channel"}],
        )  # fmt: skip
        assert _code(two) == "survey_one_grouping", path
        other = await _call(
            world, a, viewer, path, RESPONSE,
            filter={"and": [of_it, {"field": "channel", "op": "eq", "value": "portal"}]},
            group_by=[{"field": "channel"}],
        )  # fmt: skip
        assert _code(other) == "survey_filter_limited", path
    matrix = await _call(
        world, a, viewer, "/reports/run", RESPONSE,
        filter=of_it, group_by=[{"field": "survey"}, {"field": "channel"}], chart="matrix",
    )  # fmt: skip
    assert _code(matrix) == "survey_one_grouping"  # before the matrix's own checks
    for survey_filter, code in (
        (None, "survey_one_required"),  # all surveys: less one survey would give the others
        ({"field": "survey", "op": "in", "value": [str(survey)]}, "survey_filter_limited"),
    ):
        unpinned = await _call(
            world, a, viewer, "/reports/run", RESPONSE,
            **({"filter": survey_filter} if survey_filter else {}),
            group_by=[{"field": "channel"}],
        )  # fmt: skip
        assert _code(unpinned) == code
    # Lane B's #800 re-check: "survey A, or any survey's answers last month" pins nothing.
    either = await _call(
        world, a, viewer, "/reports/run", RESPONSE,
        filter={"or": [of_it, {"field": "answered_at", "op": "last_month"}]},
        group_by=[{"field": "channel"}],
    )  # fmt: skip
    assert _code(either) == "survey_filter_limited"
    allowed = await _call(
        world, a, viewer, "/reports/run", RESPONSE,
        filter={"and": [of_it, {"field": "answered_at", "op": "last_month"}]},
        group_by=[{"field": "channel"}],
    )  # fmt: skip
    assert allowed.status_code == 200, allowed.text


async def test_a_report_kept_to_named_surveys_keeps_its_freedom(world: World) -> None:
    a = world.a
    viewer = await surveys._viewer(world, a, "all")  # noqa: SLF001
    await surveys._anonymous(world, a, ["portal"] * 6)  # noqa: SLF001 - the tenant has one
    named = await surveys._seed(world, a)  # noqa: SLF001 - a survey that is not anonymous
    free = await _call(
        world, a, viewer, "/reports/run", RESPONSE,
        filter={"and": [
            {"field": "survey", "op": "eq", "value": str(named)},
            {"field": "channel", "op": "eq", "value": "portal"},
        ]},
        group_by=[{"field": "survey"}, {"field": "channel"}],
    )  # fmt: skip
    assert free.status_code == 200, free.text


async def test_no_question_keeps_exactly_one_withheld_answer(world: World) -> None:
    """A required question answered 6 good, 5 ok, 2 bad (minimum 5): "bad" is withheld, and
    "ok" with it, or the survey's 13 responses (the responses report) less 6 and 5 give 2."""
    a = world.a
    viewer = await surveys._viewer(world, a, "all")  # noqa: SLF001
    survey = await surveys._anonymous(world, a, ["portal"] * 13)  # noqa: SLF001
    for code, how_many in (("ok", 5), ("bad", 2)):
        await world.sql(
            "UPDATE survey_answers SET value_code = $3 WHERE id IN ("
            " SELECT a.id FROM survey_answers a JOIN survey_responses r ON r.id = a.response_id"
            " WHERE r.definition_id = $1 AND a.question_key = 'overall' AND a.value_code = 'good'"
            " ORDER BY a.id LIMIT $2)",
            survey, how_many, code,
        )  # fmt: skip
    of_it = {"field": "survey", "op": "eq", "value": str(survey)}
    responses = await _call(
        world, a, viewer, "/reports/run", RESPONSE, filter=of_it, group_by=[{"field": "survey"}]
    )
    assert responses.status_code == 200, responses.text
    assert responses.json()["rows"][0]["values"][0] == 13  # what another report shows
    answers = await _call(
        world, a, viewer, "/reports/run", ANSWER,
        filter=of_it, group_by=[{"field": "survey_answer_value"}],
    )  # fmt: skip
    assert answers.status_code == 200, answers.text
    shown = {r["keys"][0].split(":", 1)[1]: r["values"][0] for r in answers.json()["rows"]}
    overall = {k: v for k, v in shown.items() if k.startswith("overall:")}
    assert overall == {"overall:good": 6}  # "bad" withheld, and "ok" with it
    assert shown.get("speed:good") == 13  # the other question has nothing withheld
    assert answers.json()["totals"] == [None]
