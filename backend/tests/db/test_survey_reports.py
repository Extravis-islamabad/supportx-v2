"""Survey results as report sources (lane C, D-195; on lane A's survey engine).

- Response rate counts real sendings only (test sendings never), answered and not.
- Levels and answers group within their survey and are named by the server, in the reader's
  language, from the published survey (never shown as codes).
- Results need `surveys.view_results` (granted at scope `all` only); without it, refused.
- Tenant B's results never reach tenant A's report (the reporting role, under RLS).
- No source offers a person or a record to group by, for any survey.
- D-199: an anonymous survey's group holding fewer responses than the tenant's minimum (default
  5, raised or lowered to 3 in the survey settings) is withheld, and so are the totals then;
  non-anonymous surveys are never withheld. The record type (0222) groups response rates.

Real PostgreSQL; every organisation is new (rule 5h). Invites, responses and answers are seeded
by SQL, as sending and answering arrive with SV2.
"""

import json
import uuid
from typing import Any

import httpx
import pytest

from app.modules.work_items.service.survey_reporting import ANSWER, INVITE, RESPONSE, SOURCES
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import CONSOLE, Org, World, role
from tests.db.test_survey_definitions_api import _published

pytestmark = [pytest.mark.db, MODULE_LOOP]
__all__ = ["module_world", "shared_world"]  # the fixtures, re-used

RUN = "/reports/run"
# D-203: anonymous survey results count closed weeks only. Eight days ago is always in an earlier
# week, whatever today is and whichever day the week starts on.
CLOSED_DAYS = 8


async def _seed(world: World, org: Org) -> uuid.UUID:
    """A published survey with two real sendings (one answered "good") and one test sending."""
    survey = await _published(world, org)
    definition = uuid.UUID(survey["id"])
    item = await world.create(org, org.admin)
    rows: list[tuple[uuid.UUID, bool, bool]] = [
        (uuid.uuid4(), True, False),  # answered, real
        (uuid.uuid4(), False, False),  # waiting, real
        (uuid.uuid4(), True, True),  # answered, a test: never counted
    ]
    for sent, (invite, answered, test) in enumerate(rows):  # one real sending per round (0216)
        await world.sql(
            "INSERT INTO survey_invites (id, tenant_id, definition_id, version_number,"
            " work_item_id, requester_id, expires_at, answered_at, is_test, round, sent_at)"
            " VALUES ($1, $2, $3, 1, $4, $5, now() + interval '1 day',"
            " CASE WHEN $6 THEN now() - make_interval(days => $9) END, $7, $8,"
            " now() - make_interval(days => $9))",
            invite, org.tenant, definition, uuid.UUID(item["id"]), org.requester, answered, test,
            sent, CLOSED_DAYS,
        )  # fmt: skip
        if not answered:
            continue
        response = uuid.uuid4()
        await world.sql(
            "INSERT INTO survey_responses (id, tenant_id, invite_id, definition_id,"
            " work_item_id, level, channel, answered_at)"
            " VALUES ($1, $2, $3, $4, $5, 'good', 'portal', now() - make_interval(days => $6))",
            response, org.tenant, invite, definition, uuid.UUID(item["id"]), CLOSED_DAYS,
        )  # fmt: skip
        await world.sql(
            "INSERT INTO survey_answers (id, tenant_id, response_id, question_key, value_code)"
            " VALUES ($1, $2, $3, 'overall', 'good')",
            uuid.uuid4(), org.tenant, response,
        )  # fmt: skip
    return definition


async def _viewer(world: World, org: Org, scope: str) -> uuid.UUID:
    """A person who may run reports and see survey results at `scope`."""
    made = await role(
        world,
        org,
        f"Survey results {scope} {uuid.uuid4().hex[:6]}",
        [("surveys.view_results", scope), ("reports.view", "all")],
    )
    given = await world.call("PUT", f"/users/{org.lead}/roles/{made}", org, org.admin)
    assert given.status_code == 204, given.text
    return org.lead


async def _run(
    world: World,
    org: Org,
    user: uuid.UUID,
    entity: str,
    **definition: Any,  # noqa: ANN401 - JSON
) -> httpx.Response:
    return await world.call(
        "POST",
        RUN,
        org,
        user,
        json={"definition": {"entity": entity, **definition}},
        headers=CONSOLE,
    )


async def test_the_sources_offer_no_person_or_record() -> None:
    for source in SOURCES:
        names = set(source._fields.fields) | set(source._dimensions)  # noqa: SLF001 - the test reads the declared shape
        assert not names & {
            "requester_id",
            "work_item_id",
            "created_by",
            "updated_by",
            "requester",
            "record",
        }, source.entity


async def test_response_rate_counts_real_sendings_named_by_survey(world: World) -> None:
    a = world.a
    definition = await _seed(world, a)
    viewer = await _viewer(world, a, "all")
    ran = await _run(
        world, a, viewer, INVITE, group_by=[{"field": "survey"}, {"field": "answered"}]
    )
    assert ran.status_code == 200, ran.text
    body = ran.json()
    counts = {tuple(r["keys"]): r["values"][0] for r in body["rows"]}
    assert counts == {(str(definition), True): 1, (str(definition), False): 1}
    assert body["names"]["survey"][str(definition)].startswith("After closure")


async def test_req_rpt_018_the_response_rate_is_answered_over_sent_per_survey(world: World) -> None:
    """REQ-RPT-018 AC1: responses divided by surveys sent, in the period, per survey; test
    sendings never count. AC2 (results by technician) is a decided deviation: D-199, no survey
    source names a person (Haider, 2026-11-30)."""
    a = world.a
    definition = await _seed(world, a)  # two real sendings, one answered; one test sending
    viewer = await _viewer(world, a, "all")
    ran = await _run(
        world, a, viewer, INVITE, measures=["response_rate", "count"],
        group_by=[{"field": "survey"}],
    )  # fmt: skip
    assert ran.status_code == 200, ran.text
    [row] = ran.json()["rows"]
    assert row["keys"] == [str(definition)]
    rate, sent = row["values"]
    assert round(float(rate), 2) == 50.0  # one answered of two sent, in percent
    assert sent == 2  # the test sending is left out


async def test_req_rpt_018_an_anonymous_survey_s_rate_below_the_minimum_is_withheld(
    world: World,
) -> None:
    """The coordinator's condition (D-199): a rate never shows whether one person answered. An
    anonymous survey's group below the tenant's minimum, grouped below the survey (by the record
    type; no source can group by a person, their department or site), is withheld, totals too."""
    b = world.b
    viewer = await _viewer(world, b, "all")
    await _minimum(world, b, 3)
    survey = await _anonymous(world, b, ["portal"] * 2)  # two answers: below the minimum of 3
    ran = await _run(
        world, b, viewer, INVITE, measures=["response_rate", "count"],
        filter={"field": "survey", "op": "eq", "value": str(survey)},
        group_by=[{"field": "record_type"}],
    )  # fmt: skip
    assert ran.status_code == 200, ran.text
    body = ran.json()
    assert body["rows"] == []  # the incident group's rate is not shown
    assert (body["withheld_groups"], body["totals_withheld"]) == (1, True)
    assert body["totals"] == [None, None]  # nor the totals, which would give it away


async def test_levels_and_answers_group_within_their_survey_and_are_named(world: World) -> None:
    a = world.a
    definition = await _seed(world, a)
    viewer = await _viewer(world, a, "all")
    levels = await _run(world, a, viewer, RESPONSE, group_by=[{"field": "survey_level"}])
    assert levels.status_code == 200, levels.text
    body = levels.json()
    key = f"{definition}:good"
    assert [r["keys"] for r in body["rows"]] == [[key]]
    assert body["rows"][0]["values"] == [1]  # the test sending's response never counts
    assert body["names"]["survey_level"][key].endswith(" · Good")
    answers = await _run(world, a, viewer, ANSWER, group_by=[{"field": "survey_answer_value"}])
    assert answers.status_code == 200, answers.text
    named = answers.json()["names"]["survey_answer_value"]
    assert named == {f"{definition}:overall:good": "How did we do? · Good"}


async def test_without_the_results_right_survey_reports_are_refused(world: World) -> None:
    """surveys.view_results is granted at scope all only; without it, nothing (rule-bound grants
    get an empty query, covered by the unit test of `may_report`)."""
    a = world.a
    await _seed(world, a)
    made = await role(world, a, f"Reports only {uuid.uuid4().hex[:6]}", [("reports.view", "all")])
    given = await world.call("PUT", f"/users/{a.tech_c}/roles/{made}", a, a.admin)
    assert given.status_code == 204, given.text
    ran = await _run(world, a, a.tech_c, RESPONSE)
    assert ran.status_code == 403, ran.text


async def test_another_tenants_results_never_count(world: World) -> None:
    a, b = world.a, world.b
    await _seed(world, a)
    viewer = await _viewer(world, b, "all")
    before = (await _run(world, b, viewer, INVITE)).json()["totals"]
    await _seed(world, b)
    after = (await _run(world, b, viewer, INVITE)).json()["totals"]
    assert after[0] - before[0] == 2  # B's own two real sendings, none of A's


# --- D-199: anonymous surveys' small groups --------------------------------------------------

SETTINGS = "/surveys/settings"


async def _anonymous(
    world: World,
    org: Org,
    channels: list[str],
    *,
    days_ago: int = CLOSED_DAYS,
    anonymous: bool = True,
) -> uuid.UUID:
    """An anonymous published survey answered once per entry of `channels`, about incidents.

    Sent and answered `days_ago` days ago: by default in a closed week (D-203). With
    `anonymous=False` the same answers belong to a named survey (nothing withheld).
    """
    survey = await _published(world, org, anonymous=anonymous)
    definition = uuid.UUID(survey["id"])
    item = await world.create(org, org.admin)
    for sent, channel in enumerate(channels):
        invite, response = uuid.uuid4(), uuid.uuid4()
        await world.sql(
            "INSERT INTO survey_invites (id, tenant_id, definition_id, version_number,"
            " work_item_id, requester_id, expires_at, answered_at, is_test, round, record_type,"
            " sent_at) VALUES ($1, $2, $3, 1, $4, $5, now() + interval '1 day',"
            " now() - make_interval(days => $7), false, $6, 'incident',"
            " now() - make_interval(days => $7))",
            invite, org.tenant, definition, uuid.UUID(item["id"]), org.requester, sent, days_ago,
        )  # fmt: skip
        await world.sql(
            "INSERT INTO survey_responses (id, tenant_id, invite_id, definition_id,"
            " work_item_id, level, channel, answered_at)"
            " VALUES ($1, $2, $3, $4, $5, 'good', $6, now() - make_interval(days => $7))",
            response, org.tenant, invite, definition, uuid.UUID(item["id"]), channel, days_ago,
        )  # fmt: skip
        for question in ("overall", "speed"):  # two answers, still one person
            await world.sql(
                "INSERT INTO survey_answers (id, tenant_id, response_id, question_key,"
                " value_code) VALUES ($1, $2, $3, $4, 'good')",
                uuid.uuid4(), org.tenant, response, question,
            )  # fmt: skip
    return definition


async def _of(
    world: World,
    org: Org,
    user: uuid.UUID,
    entity: str,
    survey: uuid.UUID,
    group: str = "survey",
) -> dict[str, Any]:
    ran = await _run(
        world, org, user, entity,
        filter={"field": "survey", "op": "eq", "value": str(survey)},
        group_by=[{"field": group}],
    )  # fmt: skip
    assert ran.status_code == 200, ran.text
    return dict(ran.json())


async def _minimum(world: World, org: Org, value: int) -> None:
    got = await world.call("GET", SETTINGS, org, org.admin, headers=CONSOLE)
    assert got.status_code == 200, got.text
    changed = await world.call(
        "PATCH", SETTINGS, org, org.admin, json={"anonymous_min_group": value},
        headers={"If-Match": f'"{got.json()["version"]}"', **CONSOLE},
    )  # fmt: skip
    assert changed.status_code == 200, changed.text


async def test_d199_an_anonymous_group_below_five_is_withheld_with_the_totals(
    world: World,
) -> None:
    a = world.a
    viewer = await _viewer(world, a, "all")
    four = await _anonymous(world, a, ["portal"] * 4)
    five = await _anonymous(world, a, ["portal"] * 3 + ["mail"] * 2)
    named = await _seed(world, a)  # not anonymous: one response, always shown

    for entity in (RESPONSE, ANSWER, INVITE):
        hidden = await _of(world, a, viewer, entity, four)
        assert hidden["rows"] == [], entity
        assert (hidden["withheld_groups"], hidden["totals_withheld"]) == (1, True), entity
        assert hidden["totals"] == [None], entity
        assert hidden["minimum_group"] == 5, entity
        shown = await _of(world, a, viewer, entity, five)
        assert shown["withheld_groups"] == 0, entity
        assert not shown["totals_withheld"], entity
    assert (await _of(world, a, viewer, RESPONSE, five))["rows"][0]["values"] == [5]
    # Answers count their people: ten answers from five responses is a group of five.
    assert (await _of(world, a, viewer, ANSWER, five))["rows"][0]["values"] == [10]

    # Five in all, but 3 by portal and 2 by mail: both groups go, and the totals with them
    # (5 less the groups shown would name the rest).
    split = await _of(world, a, viewer, RESPONSE, five, group="channel")
    assert split["rows"] == []
    assert split["withheld_groups"] == 2
    assert split["totals"] == [None]

    one = await _of(world, a, viewer, RESPONSE, named)
    assert one["rows"][0]["values"] == [1]
    assert one["withheld_groups"] == 0


async def test_d199_the_tenants_minimum_moves_the_boundary_both_ways(world: World) -> None:
    a = world.a
    viewer = await _viewer(world, a, "all")
    three = await _anonymous(world, a, ["portal"] * 3)
    five = await _anonymous(world, a, ["portal"] * 5)
    try:
        await _minimum(world, a, 6)  # raised: five is now too few
        raised = await _of(world, a, viewer, RESPONSE, five)
        assert raised["rows"] == []
        assert raised["minimum_group"] == 6
        await _minimum(world, a, 3)  # the lowest allowed: three shows, two would not
        lowered = await _of(world, a, viewer, RESPONSE, three)
        assert lowered["rows"][0]["values"] == [3]
        assert lowered["minimum_group"] == 3
        assert not lowered["totals_withheld"]
    finally:
        await _minimum(world, a, 5)


async def test_d199_response_rates_group_by_record_type(world: World) -> None:
    """0222 grants survey_invites.record_type to the reporting role: it groups and is labelled."""
    a = world.a
    viewer = await _viewer(world, a, "all")
    five = await _anonymous(world, a, ["portal"] * 5)
    body = await _of(world, a, viewer, INVITE, five, group="record_type")
    assert [(r["keys"], r["values"]) for r in body["rows"]] == [(["incident"], [5])]
    assert body["groups"][0]["label_prefix"] == "work_item_type"


# --- D-202: whole weeks or wider, and every run audited ----------------------------------------


async def _audits(world: World, org: Org) -> list[dict[str, Any]]:
    rows = await world.sql(
        "SELECT details FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'report.anonymous_survey_run' ORDER BY occurred_at",
        org.tenant,
    )
    # asyncpg gives jsonb back as text.
    return [
        json.loads(r["details"]) if isinstance(r["details"], str) else r["details"] for r in rows
    ]


async def test_d202_anonymous_results_refuse_day_dates_and_every_run_is_audited(
    world: World,
) -> None:
    a = world.a
    viewer = await _viewer(world, a, "all")
    five = await _anonymous(world, a, ["portal"] * 5)
    named = await _seed(world, a)  # not anonymous
    days = {"field": "answered_at", "op": "last_n_days", "value": 30}

    refused = await _run(world, a, viewer, RESPONSE, filter=days)
    assert refused.status_code == 422, refused.text
    assert {(e["field"], e["code"]) for e in refused.json()["errors"]} == {
        ("filter", "survey_dates_whole_weeks")
    }
    by_day = await _run(
        world, a, viewer, RESPONSE, group_by=[{"field": "answered_at", "bucket": "day"}]
    )
    assert by_day.status_code == 422, by_day.text

    before = len(await _audits(world, a))
    month = {
        "and": [
            {"field": "survey", "op": "eq", "value": str(five)},
            {"field": "answered_at", "op": "this_month"},
        ]
    }
    ran = await _run(
        world, a, viewer, RESPONSE, filter=month,
        group_by=[{"field": "answered_at", "bucket": "week"}],
    )  # fmt: skip
    assert ran.status_code == 200, ran.text
    audits = await _audits(world, a)
    assert len(audits) == before + 1
    entry = audits[-1]
    assert entry["via"] == "screen"
    assert entry["entity"] == RESPONSE
    assert entry["surveys"] == [str(five)]
    assert entry["group_by"] == ["answered_at"]
    assert "good" not in str(entry["filter"])  # IDs and codes of the run, never an answer

    # A report kept to a survey that is not anonymous: days allowed, and nothing to audit.
    pinned = {"and": [{"field": "survey", "op": "eq", "value": str(named)}, days]}
    free = await _run(world, a, viewer, RESPONSE, filter=pinned)
    assert free.status_code == 200, free.text
    assert len(await _audits(world, a)) == before + 1


async def test_d203_the_builtin_survey_reports_run_last_month(world: World) -> None:
    a = world.a
    viewer = await _viewer(world, a, "all")
    survey = await _anonymous(world, a, ["portal"] * 5)
    library = await world.call("GET", "/reports/library", a, viewer, headers=CONSOLE)
    assert library.status_code == 200, library.text
    offered = {r["code"]: r["definition"] for r in library.json()["builtin"]}
    pin = {"field": "survey", "op": "eq", "value": str(survey)}
    for code in ("survey_response_rate", "survey_responses_by_level", "survey_answers_by_question"):
        assert code in offered, code  # still offered with an anonymous survey present
        # D-210: one survey per report on anonymous results, so a built-in opens on the latest
        # survey (the coordinator, #800), a pin the viewer can change; its own month stays.
        assert offered[code]["filter"]["and"][0]["op"] == "last_month", code
        assert offered[code]["filter"]["and"][1] == pin, code
        ran = await world.call(
            "POST", RUN, a, viewer, json={"definition": offered[code]}, headers=CONSOLE
        )
        assert ran.status_code == 200, (code, ran.text)
        bare = {**offered[code], "filter": offered[code]["filter"]["and"][0]}
        refused = await world.call(
            "POST", RUN, a, viewer, json={"definition": bare}, headers=CONSOLE
        )
        assert refused.status_code == 422, (code, refused.text)
        assert refused.json()["errors"][0]["code"] == "survey_one_required", code


# --- D-203: anonymous results count closed weeks only -------------------------------------------


async def test_d203_a_response_this_week_counts_only_once_the_week_is_over(world: World) -> None:
    """Haider, 2026-12-04 (D-203): only what falls before the current week counts, so a run
    today and a run tomorrow never differ by this week's answers. A report kept to a survey
    that is not anonymous counts this week too."""
    b = world.b
    viewer = await _viewer(world, b, "all")
    closed = await _anonymous(world, b, ["portal"] * 5)
    this_week = await _anonymous(world, b, ["portal"] * 6, days_ago=0)
    for entity in (RESPONSE, ANSWER, INVITE):
        counted = await _of(world, b, viewer, entity, closed)
        assert len(counted["rows"]) == 1, (entity, counted)
        assert counted["rows"][0]["values"][0] >= 5, (entity, counted)
        waiting = await _of(world, b, viewer, entity, this_week)
        assert waiting["rows"] == [], (entity, waiting)  # answered this week: not yet
    # A survey that is not anonymous, kept to on its own, counts today's sendings at once.
    named = await _seed(world, b)
    await world.sql(
        "UPDATE survey_invites SET sent_at = now(), answered_at = CASE WHEN answered_at IS NULL"
        " THEN NULL ELSE now() END WHERE tenant_id = $1 AND definition_id = $2",
        b.tenant, named,
    )  # fmt: skip
    today = await _of(world, b, viewer, INVITE, named)
    assert len(today["rows"]) == 1, today
    # "This week" itself is refused, with the reason.
    refused = await _run(
        world, b, viewer, RESPONSE, filter={"field": "answered_at", "op": "this_week"}
    )
    assert refused.status_code == 422, refused.text
    assert {(e["field"], e["code"]) for e in refused.json()["errors"]} == {
        ("filter", "survey_dates_whole_weeks")
    }


async def test_d203_the_caller_s_time_zone_never_moves_an_anonymous_report_s_weeks(
    world: World,
) -> None:
    """Lane B's #725 review: the request's zone is the caller's to choose. Stepping it from +14
    to -12 must not move the cut-off, the week filters or the week buckets of anonymous results:
    they are read in the tenant's zone, so both runs are the same."""
    b = world.b
    viewer = await _viewer(world, b, "all")
    await _minimum(world, b, 3)
    survey = await _anonymous(world, b, ["portal"] * 16)
    # Spread over three weeks and more, one a day: some answers sit near a week boundary, and
    # enough weeks count three or more that D-210's complement (a lone withheld week takes the
    # next smallest with it) still leaves weeks to compare.
    await world.sql(
        "UPDATE survey_responses r SET answered_at = now() - make_interval(days => 7)"
        " - make_interval(hours => (24 * s.n)::int)"
        " FROM (SELECT id, row_number() OVER (ORDER BY id) AS n FROM survey_responses"
        " WHERE tenant_id = $1 AND definition_id = $2) s WHERE r.id = s.id",
        b.tenant, survey,
    )  # fmt: skip
    definition = {
        "entity": RESPONSE,
        "measures": ["count"],
        "filter": {"field": "survey", "op": "eq", "value": str(survey)},
        "group_by": [{"field": "answered_at", "bucket": "week"}],
    }
    answers = []
    for zone in ("Pacific/Kiritimati", "Etc/GMT+12"):
        ran = await world.call(
            "POST", RUN, b, viewer, json={"definition": definition},
            headers={**CONSOLE, "X-Time-Zone": zone},
        )  # fmt: skip
        assert ran.status_code == 200, ran.text
        answers.append(ran.json())
    early, late = answers
    assert early["rows"] == late["rows"]
    assert early["totals"] == late["totals"]
    assert early["time_zone"] == late["time_zone"] == "UTC"  # the tenant's (none set: UTC)
    assert early["rows"], early  # something was counted, so the comparison means something
