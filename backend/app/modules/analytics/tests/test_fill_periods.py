"""Empty periods shown as zero (REQ-RPT-028 AC1) and weeks by the tenant's first day (AC2)."""

# ruff: noqa: DTZ001 - grouping keys are naive wall-clock times in the report's zone, on purpose

import time
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.modules.analytics.domain.definition import DateBucket, ReportDefinition, ResultOrder
from app.modules.analytics.domain.measures import MeasureKind, MeasureSpec, Unit
from app.modules.analytics.service.compiler import CompiledGroup, days_into_week
from app.modules.analytics.service.fill import (
    MAX_PERIODS,
    fill_periods,
    fills,
    filter_bounds,
    period_start,
)
from app.shared.reporting import Dimension, DimensionKind

COUNT = MeasureSpec("count", MeasureKind.COUNT, Unit.COUNT)
AVERAGE = MeasureSpec("avg_x", MeasureKind.AVERAGE, Unit.COUNT, field="x")
CREATED = CompiledGroup("created_at", Dimension(DimensionKind.DATETIME), DateBucket.WEEK)
ZONE = ZoneInfo("Asia/Riyadh")


def _definition(**extra: object) -> ReportDefinition:
    return ReportDefinition.model_validate(
        {"entity": "incident", "group_by": [{"field": "created_at", "bucket": "week"}], **extra}
    )


def test_ac1_twelve_weeks_give_twelve_points_including_empty_weeks() -> None:
    now = datetime(2026, 12, 6, 12, 0, tzinfo=ZONE)  # a Sunday
    definition = _definition(
        filter={"field": "created_at", "op": "last_n_days", "value": 7 * 12 - 1}
    )
    weeks = [datetime(2026, 9, 21), datetime(2026, 11, 2), datetime(2026, 11, 30)]  # Mondays
    rows = [(weeks[0], 4, 2.0), (weeks[1], 1, 3.0), (weeks[2], 2, 1.0)]
    filled = fill_periods(
        rows,
        bucket=DateBucket.WEEK,
        measures=[COUNT, AVERAGE],
        bounds=filter_bounds(definition, "created_at", now),
        week_start="monday",
    )
    keys = [r[0] for r in filled.rows]
    assert len(keys) == 12
    assert keys == sorted(keys)
    assert keys[0] == datetime(2026, 9, 14)  # the week holding the filter's first day
    assert keys[-1] == weeks[2]
    empty = [r for r in filled.rows if r[0] not in weeks]
    assert all(r[1:] == (0, None) for r in empty)  # no records: a count of 0, no average
    assert not filled.capped


def test_ac2_a_saturday_week_starts_on_saturday() -> None:
    wednesday = datetime(2026, 12, 9, 15, 30)
    assert period_start(wednesday, DateBucket.WEEK, "saturday") == datetime(2026, 12, 5)
    assert period_start(wednesday, DateBucket.WEEK, "sunday") == datetime(2026, 12, 6)
    assert period_start(wednesday, DateBucket.WEEK, "monday") == datetime(2026, 12, 7)
    assert days_into_week(date(2026, 12, 5), "saturday") == 0
    filled = fill_periods(
        [(datetime(2026, 11, 21), 1), (datetime(2026, 12, 5), 3)],
        bucket=DateBucket.WEEK,
        measures=[COUNT],
        bounds=(None, None),
        week_start="saturday",
    )
    assert [r[0] for r in filled.rows] == [
        datetime(2026, 11, 21),
        datetime(2026, 11, 28),
        datetime(2026, 12, 5),
    ]


def test_months_quarters_and_a_not_set_row_kept_last() -> None:
    filled = fill_periods(
        [(datetime(2026, 1, 1), 2), (datetime(2026, 4, 1), 1), (None, 5)],
        bucket=DateBucket.MONTH,
        measures=[COUNT],
        bounds=(None, None),
        week_start="monday",
    )
    assert [r[0] for r in filled.rows] == [
        datetime(2026, 1, 1),
        datetime(2026, 2, 1),
        datetime(2026, 3, 1),
        datetime(2026, 4, 1),
        None,
    ]
    assert period_start(datetime(2026, 8, 17), DateBucket.QUARTER, "monday") == datetime(2026, 7, 1)


def test_the_filling_stops_at_the_cap_and_says_so_but_never_drops_a_row() -> None:
    late = datetime(2029, 1, 1)
    filled = fill_periods(
        [(datetime(2026, 1, 1), 1), (late, 2)],
        bucket=DateBucket.DAY,
        measures=[COUNT],
        bounds=(None, None),
        week_start="monday",
    )
    assert filled.capped
    assert filled.rows[-1] == (late, 2)
    assert len(filled.rows) == MAX_PERIODS + 1


@pytest.mark.parametrize(
    ("extra", "protected", "expected"),
    [
        ({}, False, True),
        ({"order": ResultOrder.VALUE_DESC}, False, False),  # top-N by value: no fill
        ({"limit": 5}, False, False),
        ({}, True, False),  # D-199 sources are never filled
    ],
)
def test_which_reports_are_filled(
    extra: dict[str, object], protected: bool, expected: bool
) -> None:
    assert fills(_definition(**extra), [CREATED], protected=protected) is expected


def test_bounds_come_from_and_groups_never_from_an_or() -> None:
    now = datetime(2026, 12, 6, tzinfo=ZONE)
    between = _definition(
        filter={
            "and": [
                {"field": "created_at", "op": "between", "value": ["2026-10-01", "2026-11-01"]},
                {"field": "priority", "op": "eq", "value": "p1"},
            ]
        }
    )
    assert filter_bounds(between, "created_at", now) == (
        datetime(2026, 10, 1),
        datetime(2026, 11, 1),
    )
    either = _definition(
        filter={
            "or": [
                {"field": "created_at", "op": "gte", "value": "2026-10-01"},
                {"field": "priority", "op": "eq", "value": "p1"},
            ]
        }
    )
    assert filter_bounds(either, "created_at", now) == (None, None)


def test_a_far_bound_stops_at_the_cap_at_once() -> None:
    """Lane A's review of #778: `created_at < 9999-12-31` by day never walks millions of days."""
    started = time.perf_counter()
    filled = fill_periods(
        [(datetime(2026, 1, 1), 1)],
        bucket=DateBucket.DAY,
        measures=[COUNT],
        bounds=(datetime(2026, 1, 1), datetime(9999, 12, 31)),
        week_start="monday",
    )
    assert time.perf_counter() - started < 0.5
    assert filled.capped
    assert len(filled.rows) == MAX_PERIODS
    assert filled.rows[0] == (datetime(2026, 1, 1), 1)


def test_lte_a_plain_date_includes_that_day() -> None:
    now = datetime(2026, 12, 6, tzinfo=ZONE)
    upto = _definition(
        group_by=[{"field": "created_at", "bucket": "day"}],
        filter={
            "and": [
                {"field": "created_at", "op": "gte", "value": "2026-11-01"},
                {"field": "created_at", "op": "lte", "value": "2026-11-03"},
            ]
        },
    )
    low, high = filter_bounds(upto, "created_at", now)
    assert (low, high) == (datetime(2026, 11, 1), datetime(2026, 11, 4))
    filled = fill_periods(
        [], bucket=DateBucket.DAY, measures=[COUNT], bounds=(low, high), week_start="monday"
    )
    assert [r[0] for r in filled.rows] == [datetime(2026, 11, d) for d in (1, 2, 3)]
