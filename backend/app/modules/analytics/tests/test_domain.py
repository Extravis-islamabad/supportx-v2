"""Reporting domain and compiler without a database (WP-035)."""

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import Column, DateTime, Integer, MetaData, Select, String, Table, Uuid, select
from sqlalchemy.dialects import postgresql

from app.core.errors import PermissionDenied, ValidationFailed
from app.modules.analytics.domain.builtin import BUILTIN, BUILTIN_REPORTS
from app.modules.analytics.domain.definition import (
    AGE_BUCKETS,
    DateBucket,
    ReportDefinition,
)
from app.modules.analytics.domain.measures import MEASURES, measure_problems
from app.modules.analytics.domain.widgets import (
    BUILTIN_DASHBOARDS,
    CATALOGUE,
    LISTED,
    WIDGET_ID_MAX,
    _place,
)
from app.modules.analytics.service.compiler import (
    available_measures,
    check_whole_weeks,
    closed_weeks_only,
    compile_report,
    current_week_start,
    cut_and_withhold,
    date_zone,
    drill_all,
    drill_filter,
    records_of,
    withhold_small_groups,
)
from app.modules.analytics.service.runner import age_bounds, bucket_bounds
from app.shared.api.filters import FieldType, FilterField, ResourceFields
from app.shared.labels import missing_labels
from app.shared.reporting import Dimension, DimensionKind, ReportingSource, SmallGroups

_T = Table(
    "items",
    MetaData(),
    Column("id", Uuid),
    Column("tenant_id", Uuid),
    Column("status_category", String),
    Column("priority", String),
    Column("group_id", Uuid),
    Column("technician_id", Uuid),
    Column("created_at", DateTime(timezone=True)),
    Column("resolved_at", DateTime(timezone=True)),
    Column("reopen_count", Integer),
    Column("reassignment_count", Integer),
    Column("labels", postgresql.JSONB),
)
NOW = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)


def _source(*, without: frozenset[str] = frozenset()) -> ReportingSource:
    fields = {
        "status_category": FilterField(
            _T.c.status_category,
            FieldType.ENUM,
            values=frozenset({"open", "paused", "resolved", "closed", "canceled"}),
        ),
        "priority": FilterField(_T.c.priority, FieldType.ENUM, values=frozenset({"p1", "p2"})),
        "group_id": FilterField(_T.c.group_id, FieldType.UUID),
        "technician_id": FilterField(_T.c.technician_id, FieldType.UUID),
        "created_at": FilterField(_T.c.created_at, FieldType.DATETIME, simple=False),
        "resolved_at": FilterField(_T.c.resolved_at, FieldType.DATETIME, simple=False),
        "reopen_count": FilterField(_T.c.reopen_count, FieldType.INTEGER),
        "reassignment_count": FilterField(_T.c.reassignment_count, FieldType.INTEGER),
        "custom.tags": FilterField(_T.c.labels, FieldType.ENUM, array=True),
    }
    fields = {k: v for k, v in fields.items() if k not in without}
    return ReportingSource(
        entity="incident",
        # The "scope" a provider applies; the compiler must keep it.
        rows=select(_T).where(_T.c.group_id.is_not(None)),
        fields=ResourceFields("items", fields, _T.c.id),
        dimensions={
            "status_category": Dimension(DimensionKind.CODE, label_prefix="status_category"),
            "priority": Dimension(DimensionKind.CODE, label_prefix="priority"),
            "group_id": Dimension(DimensionKind.REFERENCE, reference="group"),
            "created_at": Dimension(DimensionKind.DATETIME),
            "resolved_at": Dimension(DimensionKind.DATETIME),
            "custom.tags": Dimension(DimensionKind.ADMIN_CODE),
        },
        list_path="incidents",
    )


def _sql(statement: Select[Any]) -> str:
    return str(statement.compile(dialect=postgresql.dialect()))  # type: ignore[no-untyped-call]  # the dialect class is unannotated


def _codes(error: ValidationFailed) -> dict[str, str]:
    return {e.field: e.code for e in error.errors}


def _definition(**values: object) -> ReportDefinition:
    return ReportDefinition.model_validate({"entity": "incident", **values})


def test_every_measure_declaration_is_complete() -> None:
    for entity in MEASURES.values():
        for spec in entity.values():
            assert measure_problems(spec) == [], spec.code


def test_req_rpt_015_every_builtin_report_is_filed_under_its_module() -> None:
    # One folder per reportable module, so the library's module tabs (D-147 template D) hold
    # each module's own reports; the database test runs every one against the real sources.
    folders = {
        "incident": "incidents",
        "service_request": "service_requests",
        "problem": "problems",
        "release": "releases",
        "asset": "assets",
        "consumable_stock": "assets",  # VMQA-87: stock levels sit with the assets' reports
        "software_licence": "assets",  # BID-058: licences sit with the assets' reports
        "change": "changes",
        # One module, two sources: CIs and their relationships (lane B's #606).
        "cmdb_ci": "cmdb",
        "cmdb_relationship": "cmdb",
        # Worklogs (REQ-RPT-017): in their record type's tab.
        "incident_worklog": "incidents",
        "service_request_worklog": "service_requests",
        # Survey results (lane C, D-195): three sources, one tab.
        "survey_invite": "surveys",
        "survey_response": "surveys",
        "survey_answer": "surveys",
    }
    for report in BUILTIN_REPORTS:
        assert folders[report.definition.entity] == report.folder, report.code
    assert {r.folder for r in BUILTIN_REPORTS} == set(folders.values())
    assert len(BUILTIN) == len(BUILTIN_REPORTS)  # codes are unique


def test_compiled_query_keeps_the_scope_and_adds_the_filter() -> None:
    compiled = compile_report(
        _definition(
            filter={"field": "priority", "op": "eq", "value": "p1"},
            group_by=[{"field": "status_category"}],
        ),
        _source(),
        now=NOW,
        zone="UTC",
    )
    sql = _sql(compiled.grouped)
    assert "items.group_id IS NOT NULL" in sql  # the provider's scope is still there
    assert "items.priority = " in sql
    assert "GROUP BY items.status_category" in sql
    assert "GROUP BY" not in _sql(compiled.totals)
    assert "items.group_id IS NOT NULL" in _sql(compiled.totals)


def test_req_rpt_001_ac2_unknown_names_are_refused_with_codes() -> None:
    cases = {
        "group_by[0].field": _definition(group_by=[{"field": "secret_column"}]),
        "measures[0]": _definition(measures=["drop_table"]),
        "group_by[0].bucket": _definition(group_by=[{"field": "created_at"}]),
    }
    for field, definition in cases.items():
        with pytest.raises(ValidationFailed) as caught:
            compile_report(definition, _source(), now=NOW, zone="UTC")
        assert field in _codes(caught.value), _codes(caught.value)
    with pytest.raises(ValidationFailed) as caught:
        compile_report(
            _definition(filter={"field": "nope", "op": "eq", "value": 1}),
            _source(),
            now=NOW,
            zone="UTC",
        )
    assert caught.value.instance_code == "invalid_filter"


def test_bucket_only_on_dates_and_multi_choice_is_not_groupable_yet() -> None:
    for group, code in (
        ({"field": "priority", "bucket": "day"}, "bucket_not_allowed"),
        ({"field": "custom.tags"}, "dimension_not_groupable"),
    ):
        with pytest.raises(ValidationFailed) as caught:
            compile_report(_definition(group_by=[group]), _source(), now=NOW, zone="UTC")
        assert _codes(caught.value) == {
            "group_by[0].field" if "bucket" not in group else "group_by[0].bucket": code
        }


def test_measures_wait_for_their_fields() -> None:
    assert "mean_time_to_resolve" not in available_measures(_source())  # no paused_seconds here
    assert "reopen_rate" in available_measures(_source())
    assert "reopen_rate" not in available_measures(_source(without=frozenset({"reopen_count"})))


def test_req_dsh_044_dates_are_cut_in_the_viewers_zone() -> None:
    compiled = compile_report(
        _definition(group_by=[{"field": "created_at", "bucket": "day"}]),
        _source(),
        now=NOW,
        zone="Asia/Karachi",
    )
    sql = _sql(compiled.grouped)
    assert "date_trunc(" in sql
    assert "timezone(" in sql


def test_req_dsh_044_ac3_daylight_saving_days_are_neither_missing_nor_doubled() -> None:
    # Bucket starts come from the database as the zone's wall-clock time, without a zone.
    def wall(year: int, month: int, day: int) -> datetime:
        return datetime(year, month, day)  # noqa: DTZ001 - a wall-clock time, as the database gives it

    zone = ZoneInfo("Europe/London")
    low, high = bucket_bounds(wall(2026, 10, 25), DateBucket.DAY, zone)  # clocks go back
    hours = (datetime.fromisoformat(high) - datetime.fromisoformat(low)).total_seconds() / 3600
    assert hours == 25
    low, high = bucket_bounds(wall(2026, 3, 29), DateBucket.DAY, zone)  # clocks go forward
    hours = (datetime.fromisoformat(high) - datetime.fromisoformat(low)).total_seconds() / 3600
    assert hours == 23
    low, high = bucket_bounds(wall(2026, 12, 1), DateBucket.MONTH, ZoneInfo("Asia/Riyadh"))
    assert (low, high) == ("2026-11-30T21:00:00+00:00", "2026-12-31T21:00:00+00:00")
    _, high = bucket_bounds(wall(2026, 10, 1), DateBucket.QUARTER, ZoneInfo("UTC"))
    assert high.startswith("2027-01-01")


def test_req_rpt_015_ac3_four_days_old_is_in_the_3_to_7_day_bucket() -> None:
    codes = [code for code, _low, _high in AGE_BUCKETS]
    index = codes.index("3_to_7_days")
    low, high = age_bounds(index, NOW)
    created = datetime(2026, 10, 23, 12, 0, tzinfo=UTC)  # four days before NOW
    assert datetime.fromisoformat(low) <= created < datetime.fromisoformat(high)


def test_req_rpt_037_drill_filter_is_the_report_filter_and_the_row() -> None:
    definition = _definition(
        filter={"field": "status_category", "op": "eq", "value": "open"},
        group_by=[{"field": "priority"}, {"field": "created_at", "bucket": "day"}],
    )
    compiled = compile_report(definition, _source(), now=NOW, zone="UTC")
    drill = drill_filter(
        definition,
        compiled.groups,
        ("p1", "2026-10-26T00:00:00"),
        bucket_bounds={1: ("2026-10-26T00:00:00+00:00", "2026-10-27T00:00:00+00:00")},
    )
    assert drill == {
        "and": [
            {"field": "status_category", "op": "eq", "value": "open"},
            {"field": "priority", "op": "eq", "value": "p1"},
            {"field": "created_at", "op": "gte", "value": "2026-10-26T00:00:00+00:00"},
            {"field": "created_at", "op": "lt", "value": "2026-10-27T00:00:00+00:00"},
        ]
    }
    # "not set" groups drill to "is empty".
    assert drill_filter(
        _definition(group_by=[{"field": "priority"}]),
        compiled.groups[:1],
        (None,),
        bucket_bounds={},
    ) == {"field": "priority", "op": "is_null"}
    # The drill filter is valid for the same source (the list accepts it).
    compile_report(_definition(filter=drill), _source(), now=NOW, zone="UTC")


def test_qa10_p4_22_a_counted_measure_s_condition_is_in_the_drill() -> None:
    # "Open incidents" counts open ones only: its drill-down lists exactly those, never all.
    kpi = _definition(measures=["open_count"], chart="kpi")
    assert drill_all(kpi) == {"field": "status_category", "op": "in", "value": ["open", "paused"]}
    filtered = _definition(
        measures=["open_count"], filter={"field": "priority", "op": "eq", "value": "p1"}
    )
    assert drill_all(filtered) == {
        "and": [
            {"field": "priority", "op": "eq", "value": "p1"},
            {"field": "status_category", "op": "in", "value": ["open", "paused"]},
        ]
    }
    # A plain count adds nothing.
    assert drill_all(_definition(measures=["count"])) is None


def test_every_ready_made_dashboard_has_a_name_and_a_description() -> None:
    """QA 2026-11-12 F-04: the Changes card read the word "Description" (no label behind it)."""
    keys = [
        k
        for code in BUILTIN_DASHBOARDS
        for k in (f"dashboard.{code}", f"dashboard.{code}.description")
    ]
    assert missing_labels(keys, ("en", "ar", "ur")) == []


# --- field access per role (ADR-047 §5) ----------------------------------------------------------


@pytest.mark.parametrize(
    "values",
    [
        {"filter": {"field": "priority", "op": "eq", "value": "p1"}},
        {"filter": {"and": [{"field": "priority", "op": "eq", "value": "p1"}]}},
        {"group_by": [{"field": "priority"}]},
        {"columns": ["priority"]},
        {"columns": ["group_id"], "sort": [{"field": "priority"}]},
    ],
)
def test_a_withheld_field_is_refused_as_not_permitted(values: dict[str, Any]) -> None:
    """Wherever a definition names it; the source has already left it out of its fields."""
    source = replace(_source(), withheld=frozenset({"priority"}))
    with pytest.raises(PermissionDenied) as refused:
        compile_report(_definition(measures=["count"], **values), source, now=NOW, zone="UTC")
    assert refused.value.instance_code == "field_not_permitted"


def test_a_definition_without_withheld_fields_compiles_as_before() -> None:
    source = replace(_source(), withheld=frozenset({"reopen_count"}))
    compile_report(
        _definition(measures=["count"], group_by=[{"field": "priority"}]),
        source,
        now=NOW,
        zone="UTC",
    )


# --- D-199: small groups of protected contributions (anonymous survey results) --------------


def _guarded(minimum: int) -> ReportingSource:
    return replace(_source(), small_groups=SmallGroups(_T.c.technician_id, minimum))


def test_a_guarded_source_counts_its_protected_rows_last_and_never_orders_by_them() -> None:
    compiled = compile_report(
        _definition(group_by=[{"field": "priority"}], measures=["count"], order="value_desc"),
        _guarded(5),
        now=NOW,
        zone="UTC",
    )
    grouped, totals = _sql(compiled.grouped), _sql(compiled.totals)
    assert compiled.minimum_group == 5
    for sql in (grouped, totals):
        assert (
            sql.split("\nFROM ")[0]
            .rstrip()
            .endswith("count(DISTINCT items.technician_id) AS protected")
        ), sql
    assert "ORDER BY protected" not in grouped
    assert compile_report(_definition(), _source(), now=NOW, zone="UTC").minimum_group is None


# minimum, groups as (key, value, protected), totals -> rows shown, totals, groups withheld
SMALL: list[tuple[str, int, list[tuple[str, int, int]], tuple[int, int], list[Any], Any, int]] = [
    # D-210: with "a" alone withheld, "b" would give it away beside the total another report
    # shows, so "b" goes too (complementary suppression).
    ("four of five is withheld", 5, [("a", 4, 4), ("b", 9, 5)], (13, 9), [], None, 2),
    (
        "the next smallest by count goes",
        5,
        [("a", 4, 4), ("b", 9, 5), ("c", 6, 6)],
        (19, 15),
        [("c", 6)],
        None,
        2,
    ),
    (
        "two withheld need no complement",
        5,
        [("a", 4, 4), ("b", 2, 2), ("c", 6, 6)],
        (12, 12),
        [("c", 6)],
        None,
        2,
    ),
    ("exactly the minimum shows", 5, [("b", 5, 5)], (5, 5), [("b", 5)], 5, 0),
    ("a raised minimum hides five", 6, [("b", 5, 5)], (5, 5), [], None, 1),
    ("three shows at the lowest minimum", 3, [("c", 3, 3)], (3, 3), [("c", 3)], 3, 0),
    ("two never shows", 3, [("c", 2, 2)], (2, 2), [], None, 1),
    ("nothing protected is never withheld", 5, [("n", 1, 0)], (1, 0), [("n", 1)], 1, 0),
    ("one protected answer hides a big group", 5, [("m", 40, 1)], (40, 1), [], None, 1),
    ("small totals alone are withheld", 5, [], (4, 4), [], None, 0),
]


@pytest.mark.parametrize(
    ("minimum", "groups", "totals", "rows", "total", "withheld"),
    [c[1:] for c in SMALL],
    ids=[c[0] for c in SMALL],
)
def test_small_groups_and_the_totals_that_would_reveal_them_are_withheld(
    minimum: int,
    groups: list[tuple[str, int, int]],
    totals: tuple[int, int],
    rows: list[Any],
    total: Any,  # noqa: ANN401 - a count or None
    withheld: int,
) -> None:
    compiled = compile_report(
        _definition(group_by=[{"field": "priority"}], measures=["count"]),
        _guarded(minimum),
        now=NOW,
        zone="UTC",
    )
    shown = withhold_small_groups(compiled, groups, totals)
    assert shown.rows == rows
    assert shown.totals == (total,)
    assert shown.groups == withheld
    assert shown.totals_withheld is (total is None)


def test_without_the_rule_nothing_is_withheld_or_dropped() -> None:
    compiled = compile_report(
        _definition(group_by=[{"field": "priority"}], measures=["count"]),
        _source(),
        now=NOW,
        zone="UTC",
    )
    shown = withhold_small_groups(compiled, [("a", 1)], (1,))
    assert (shown.rows, shown.totals, shown.groups) == ([("a", 1)], (1,), 0)


def test_a_cut_protected_result_shows_no_totals_whatever_the_cut_groups_hold() -> None:
    """D-199 top-N leak (lane B, 2026-12-06): the totals less the shown groups name the cut."""
    compiled = compile_report(
        _definition(group_by=[{"field": "priority"}], measures=["count"], limit=2),
        _guarded(5),
        now=NOW,
        zone="UTC",
    )
    # Two shown groups of 9 and 7, and one cut group of 2: 18 in all would give the 2 away.
    found = [("a", 9, 9), ("b", 7, 7), ("c", 2, 2)]
    shown, cut = cut_and_withhold(compiled, 2, found, (18, 18))
    assert cut
    assert shown.rows == [("a", 9), ("b", 7)]  # never limit + 1 rows
    assert shown.totals == (None,)
    assert shown.totals_withheld
    # Not cut: the totals stand as before.
    whole, cut = cut_and_withhold(compiled, 2, found[:2], (16, 16))
    assert not cut
    assert whole.totals == (16,)


def test_a_cut_result_without_the_rule_keeps_its_totals() -> None:
    compiled = compile_report(
        _definition(group_by=[{"field": "priority"}], measures=["count"], limit=2),
        _source(),
        now=NOW,
        zone="UTC",
    )
    shown, cut = cut_and_withhold(compiled, 2, [("a", 9), ("b", 7), ("c", 2)], (18,))
    assert cut
    assert shown.rows == [("a", 9), ("b", 7)]
    assert shown.totals == (18,)
    assert not shown.totals_withheld


# --- D-202: whole weeks or wider on anonymous survey sources --------------------------------


def _weeks(*, exempt: frozenset[str] = frozenset({"p2"})) -> ReportingSource:
    return replace(
        _source(),
        small_groups=SmallGroups(
            _T.c.technician_id, 5, whole_weeks=True, exempt=("priority", exempt)
        ),
    )


def _on(field: str, op: str, value: object = None) -> dict[str, object]:
    return {"field": field, "op": op} | ({} if value is None else {"value": value})


TODAY = _on("created_at", "today")
# The report, then the field refused (None: allowed).
WEEKS: list[tuple[str, dict[str, Any], str | None]] = [
    ("this week (D-203: never closed)", {"filter": _on("created_at", "this_week")}, "filter"),
    ("last week", {"filter": _on("created_at", "last_week")}, None),
    ("last month", {"filter": _on("resolved_at", "last_month")}, None),
    ("whether a date is set", {"filter": _on("resolved_at", "is_null")}, None),
    ("the last 30 days", {"filter": _on("created_at", "last_n_days", 30)}, "filter"),
    ("the last 7 days", {"filter": _on("created_at", "last_n_days", 7)}, "filter"),
    ("chosen dates", {"filter": _on("created_at", "gte", "2026-11-02T00:00:00Z")}, "filter"),
    ("today, inside an OR", {"filter": {"or": [_on("priority", "eq", "p1"), TODAY]}}, "filter"),
    ("not a date", {"filter": _on("priority", "eq", "p1")}, None),
    ("by week", {"group_by": [{"field": "created_at", "bucket": "week"}]}, None),
    ("by year", {"group_by": [{"field": "created_at", "bucket": "year"}]}, None),
    ("by day", {"group_by": [{"field": "created_at", "bucket": "day"}]}, "group_by[0]"),
    ("by age", {"group_by": [{"field": "created_at", "bucket": "age"}]}, "group_by[0]"),
    (
        "a date with no bucket",
        {"group_by": [{"field": "priority"}, {"field": "created_at"}]},
        "group_by[1]",
    ),
    (
        "pinned to a survey that is not anonymous",
        {"filter": {"and": [_on("priority", "eq", "p2"), TODAY]}},
        None,
    ),
    ("pinned with in", {"filter": {"and": [_on("priority", "in", ["p2"]), TODAY]}}, None),
    (
        "an anonymous one among them",
        {"filter": {"and": [_on("priority", "in", ["p1", "p2"]), TODAY]}},
        "filter",
    ),
    ("an OR never pins", {"filter": {"or": [_on("priority", "eq", "p2"), TODAY]}}, "filter"),
]


@pytest.mark.parametrize(("values", "refused"), [c[1:] for c in WEEKS], ids=[c[0] for c in WEEKS])
def test_d202_anonymous_results_take_only_whole_weeks_or_wider(
    values: dict[str, Any], refused: str | None
) -> None:
    definition = _definition(measures=["count"], **values)
    if refused is None:
        check_whole_weeks(definition, _weeks())
        return
    with pytest.raises(ValidationFailed) as error:
        check_whole_weeks(definition, _weeks())
    assert _codes(error.value) == {refused: "survey_dates_whole_weeks"}


def test_d202_only_a_whole_weeks_source_is_limited() -> None:
    days = _definition(measures=["count"], filter=_on("created_at", "last_n_days", 30))
    check_whole_weeks(days, _source())  # no rule
    check_whole_weeks(days, _guarded(5))  # D-199 alone
    with pytest.raises(ValidationFailed):
        compile_report(days, _weeks(), now=NOW, zone="UTC")  # the compiler applies it


# --- D-203: closed weeks only ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("now", "zone", "week_start", "start"),
    [
        # Friday 2026-12-04 10:00 UTC.
        ("2026-12-04T10:00:00+00:00", "UTC", "monday", "2026-11-30T00:00:00+00:00"),
        ("2026-12-04T10:00:00+00:00", "UTC", "sunday", "2026-11-29T00:00:00+00:00"),
        # 15:00 on Friday in Karachi: the same week, starting at Karachi's midnight.
        ("2026-12-04T10:00:00+00:00", "Asia/Karachi", "monday", "2026-11-30T00:00:00+05:00"),
        # Sunday 23:30 UTC is Monday 04:30 in Karachi: a new week has started there.
        ("2026-12-06T23:30:00+00:00", "Asia/Karachi", "monday", "2026-12-07T00:00:00+05:00"),
        ("2026-12-06T23:30:00+00:00", "UTC", "monday", "2026-11-30T00:00:00+00:00"),
        # On the first day of the week itself, the week starts that midnight.
        ("2026-11-30T00:00:00+00:00", "UTC", "monday", "2026-11-30T00:00:00+00:00"),
    ],
)
def test_d203_the_current_week_starts_in_the_tenant_s_zone_and_week(
    now: str, zone: str, week_start: str, start: str
) -> None:
    found = current_week_start(datetime.fromisoformat(now), zone, week_start)
    assert found == datetime.fromisoformat(start)


def test_d203_closed_weeks_apply_only_where_whole_weeks_do() -> None:
    plain = _definition(measures=["count"])
    weeks = replace(
        _source(),
        small_groups=SmallGroups(
            _T.c.technician_id,
            5,
            whole_weeks=True,
            exempt=("priority", frozenset({"p2"})),
            closed_on=_T.c.created_at,
        ),
    )
    assert closed_weeks_only(plain, _source(), NOW, "UTC", "monday") is None
    assert closed_weeks_only(plain, _guarded(5), NOW, "UTC", "monday") is None
    cut = closed_weeks_only(plain, weeks, NOW, "UTC", "monday")
    assert cut is not None
    assert "items.created_at <" in str(cut)
    pinned = _definition(measures=["count"], filter=_on("priority", "eq", "p2"))
    assert closed_weeks_only(pinned, weeks, NOW, "UTC", "monday") is None
    compiled = compile_report(plain, weeks, now=NOW, zone="UTC")
    assert "items.created_at <" in _sql(compiled.totals)


def test_725_anonymous_results_read_dates_in_the_tenant_s_zone_never_the_caller_s() -> None:
    """Lane B's #725 review: the request's zone cannot move an anonymous report's boundaries."""
    plain = _definition(measures=["count"], group_by=[{"field": "created_at", "bucket": "week"}])
    weeks = replace(
        _source(),
        small_groups=SmallGroups(
            _T.c.technician_id,
            5,
            whole_weeks=True,
            exempt=("priority", frozenset({"p2"})),
            closed_on=_T.c.created_at,
            zone="Asia/Karachi",
        ),
    )
    assert date_zone(plain, _source(), "Pacific/Kiritimati") == "Pacific/Kiritimati"
    for caller in ("Pacific/Kiritimati", "Etc/GMT+12", "UTC"):
        assert date_zone(plain, weeks, caller) == "Asia/Karachi"
        compiled = compile_report(plain, weeks, now=NOW, zone=caller)
        assert compiled.zone == "Asia/Karachi"
        bound = set(compiled.grouped.compile().params.values())
        assert "Asia/Karachi" in bound
        assert caller not in bound
    # No zone set for the tenant: UTC. Kept to a survey that is not anonymous: the caller's.
    assert weeks.small_groups is not None
    unset = replace(weeks, small_groups=replace(weeks.small_groups, zone=None))
    assert date_zone(plain, unset, "Etc/GMT+12") == "UTC"
    pinned = _definition(measures=["count"], filter=_on("priority", "eq", "p2"))
    assert date_zone(pinned, weeks, "Etc/GMT+12") == "Etc/GMT+12"


def test_every_compile_carries_the_rows_it_was_compiled_over_flows_included() -> None:
    """Lane B's review of #779: a records reader gets the narrowed rows from every compile path
    (records_of), never the caller's source; a flow compile carried none before."""
    source = _source()
    # A flow reads two more times; any datetime column stands in, as only the rows are checked.
    when = source.fields.fields["created_at"]
    fields = {**source.fields.fields, "closed_at": when, "status_changed_at": when}
    source = replace(
        source,
        fields=ResourceFields("items", fields, source.fields.id_column),
    )
    narrowed = replace(source, rows=source.rows.where(source.fields.id_column.is_not(None)))
    flow = compile_report(
        _definition(measures=["flow_created", "flow_resolved"], flow={"days": 7, "bucket": "day"}),
        narrowed,
        now=NOW,
        zone="UTC",
    )
    assert records_of(flow) is narrowed.rows
    grouped = compile_report(
        _definition(group_by=[{"field": "priority"}], measures=["count"]),
        narrowed,
        now=NOW,
        zone="UTC",
    )
    assert records_of(grouped) is narrowed.rows


def test_ready_made_dashboard_widget_ids_fit_and_are_unique() -> None:
    """Lane C (#850): every id fits, never repeats, and is its catalogue code (D-114)."""
    for code, body in BUILTIN_DASHBOARDS.items():
        ids = [w.id for w in body.widgets]
        assert len(ids) == len(set(ids)), code
        assert all(len(i) <= WIDGET_ID_MAX for i in ids), code
        assert all(i in CATALOGUE for i in ids), code
    assert "problem_time_to_root_cause_chart" in {
        w.id for w in BUILTIN_DASHBOARDS["problems"].widgets
    }
    with pytest.raises(ValueError, match="repeated"):
        _place(("problem_open", 0, 0, 3, 2), ("problem_open", 3, 0, 3, 2))


def test_every_builtin_report_can_be_added_as_a_widget_once() -> None:
    """Lane C (#850): "Add widget" lists each built-in report exactly once."""
    refs = [
        str(t.source.get("report_ref", "")).removeprefix("builtin:")
        for t in CATALOGUE.values()
        if t.source.get("report_ref") and t.listed
    ]
    assert sorted(refs) == sorted(r.code for r in BUILTIN_REPORTS)


def test_only_the_problems_dashboards_short_entry_is_held_back() -> None:
    """#850 (coordinator): exactly one entry is not listed, so none is hidden by mistake."""
    assert set(CATALOGUE) - {t.code for t in LISTED} == {"problem_time_to_root_cause_chart"}
