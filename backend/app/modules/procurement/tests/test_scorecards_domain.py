"""Vendor scorecards' arithmetic (WP-065 B8, D-229): periods, months, on time, tones, sums."""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from itertools import pairwise
from zoneinfo import ZoneInfo

import pytest

from app.modules.procurement.domain import scorecards as rules
from app.modules.procurement.domain.scorecards import (
    Delivery,
    Incidents,
    ScorecardPeriod,
    ScorecardTone,
    Tally,
    Window,
)

KARACHI = ZoneInfo("Asia/Karachi")
NOW = datetime(2026, 12, 28, 10, 30, tzinfo=KARACHI)
ORDER = uuid.uuid4()


def _delivered(day: datetime, needed_by: date | None, order: uuid.UUID = ORDER) -> Delivery:
    return Delivery(order, day, needed_by)


def test_periods_end_now_and_last_year_ends_where_this_year_starts() -> None:
    ninety = rules.period_window(ScorecardPeriod.LAST_90_DAYS, NOW)
    assert ninety.end == NOW
    assert ninety.start == datetime(2026, 9, 30, tzinfo=KARACHI)  # 90 days, today included
    this_year = rules.period_window(ScorecardPeriod.THIS_YEAR, NOW)
    assert this_year == Window(datetime(2026, 1, 1, tzinfo=KARACHI), NOW)
    last_year = rules.period_window(ScorecardPeriod.LAST_YEAR, NOW)
    assert last_year == Window(datetime(2025, 1, 1, tzinfo=KARACHI), this_year.start)


def test_a_naive_now_is_refused() -> None:
    with pytest.raises(ValueError, match="tz-aware"):
        rules.period_window(ScorecardPeriod.THIS_YEAR, datetime(2026, 1, 1))  # noqa: DTZ001 - the point


def test_months_are_clipped_to_the_period_and_cover_it_without_gaps() -> None:
    window = rules.period_window(ScorecardPeriod.LAST_90_DAYS, NOW)
    months = rules.months(window)
    assert [m.key for m in months] == ["2026-09", "2026-10", "2026-11", "2026-12"]
    assert months[0].window.start == window.start  # 30 September, not the 1st
    assert months[-1].window.end == NOW
    for before, after in pairwise(months):
        assert before.window.end == after.window.start
    assert len(rules.months(rules.period_window(ScorecardPeriod.LAST_YEAR, NOW))) == 12


def test_on_time_is_on_or_before_needed_by_in_the_tenant_s_calendar() -> None:
    needed = date(2026, 3, 10)
    # 23:30 on the 10th in Karachi is 18:30 UTC: on time, though UTC midnight has not passed.
    late_evening = datetime(2026, 3, 10, 18, 30, tzinfo=UTC)
    assert rules.on_time(_delivered(late_evening, needed), KARACHI) is True
    # 00:30 on the 11th in Karachi is still the 10th in UTC: late in the tenant's calendar.
    after_midnight = datetime(2026, 3, 10, 19, 30, tzinfo=UTC)
    assert rules.on_time(_delivered(after_midnight, needed), KARACHI) is False
    assert rules.on_time(_delivered(late_evening, None), KARACHI) is None


def test_a_month_counts_lines_with_needed_by_and_its_invoices_only() -> None:
    month = rules.months(rules.period_window(ScorecardPeriod.THIS_YEAR, NOW))[2]  # March
    inside = datetime(2026, 3, 5, 12, tzinfo=KARACHI)
    other = uuid.uuid4()
    tally = rules.tally_month(
        month.window,
        KARACHI,
        [
            _delivered(inside, date(2026, 3, 6)),  # early
            _delivered(inside, date(2026, 3, 1), other),  # late
            _delivered(inside, None),  # no needed-by: left out
            _delivered(datetime(2026, 4, 1, 1, tzinfo=KARACHI), date(2026, 4, 2)),  # April
        ],
        [
            (date(2026, 3, 31), Decimal("100.50")),
            (date(2026, 3, 20), None),  # an order in another currency: counted apart
            (date(2026, 4, 1), Decimal(7)),
            (date(2026, 4, 2), None),  # April: not this month's
        ],
        Incidents(total=2),
    )
    assert (tally.lines, tally.on_time, tally.orders) == (2, 1, {ORDER, other})
    assert tally.spend == Decimal("100.50")
    assert tally.spend_excluded == 1


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Decimal(100), ScorecardTone.GREEN),
        (Decimal(95), ScorecardTone.GREEN),
        (Decimal("94.9"), ScorecardTone.AMBER),
        (Decimal(90), ScorecardTone.AMBER),
        (Decimal("89.9"), ScorecardTone.RED),
        (Decimal(0), ScorecardTone.RED),
        (95.0, ScorecardTone.GREEN),
        (None, None),
    ],
)
def test_tones(value: Decimal | float | None, expected: ScorecardTone | None) -> None:
    assert rules.tone(value) == expected


def test_percent_rounds_half_up_and_is_none_with_nothing_to_divide() -> None:
    assert rules.percent(2, 3) == Decimal("66.7")
    assert rules.percent(1, 8) == Decimal("12.5")
    assert rules.percent(19, 20) == Decimal("95.0")
    assert rules.percent(0, 0) is None


def _month(
    lines: int, kept: int, spend: str, incidents: Incidents | None, excluded: int = 0
) -> Tally:
    return Tally(
        lines=lines,
        on_time=kept,
        spend=Decimal(spend),
        spend_excluded=excluded,
        incidents=incidents,
    )


def test_a_period_is_the_sum_of_its_months_with_a_point_each() -> None:
    found = rules.measures(
        [
            ("2026-01", _month(4, 4, "10", Incidents(2, 2, 2, 2))),
            ("2026-02", _month(0, 0, "0", Incidents(1, 0, 1, 0), excluded=2)),
            ("2026-03", _month(6, 3, "5.5", Incidents())),
        ]
    )
    assert found.on_time_pct == Decimal("70.0")  # 7 of 10
    assert (found.lines_received, found.on_time_count) == (10, 7)
    assert found.incidents == Incidents(3, 2, 3, 2)
    assert found.sla_pct == Decimal("66.7")
    assert found.spend == Decimal("15.50")
    assert found.spend_excluded == 2
    assert found.trend == [
        {"month": "2026-01", "on_time_pct": "100.0", "spend": "10.00", "incidents": 2},
        {"month": "2026-02", "on_time_pct": None, "spend": "0.00", "incidents": 1},
        {"month": "2026-03", "on_time_pct": "50.0", "spend": "5.50", "incidents": 0},
    ]


def test_no_sla_outcome_is_no_data_never_zero_or_a_hundred() -> None:
    found = rules.measures([("2026-01", _month(0, 0, "0", Incidents(total=4, resolved=1)))])
    assert found.sla_pct is None
    assert found.on_time_pct is None
    assert found.incidents == Incidents(total=4, resolved=1)


def test_a_month_not_counted_makes_the_period_s_incidents_no_data() -> None:
    found = rules.measures(
        [
            ("2026-01", _month(1, 1, "0", Incidents(5, 5, 5, 5))),
            ("2026-02", _month(1, 1, "0", None)),
        ]
    )
    assert found.incidents is None
    assert found.sla_pct is None
    assert found.trend[1]["incidents"] is None


def test_orders_count_once_across_months() -> None:
    first = Tally(lines=1, on_time=1, orders={ORDER}, incidents=Incidents())
    second = Tally(lines=2, on_time=2, orders={ORDER}, incidents=Incidents())
    assert rules.measures([("2026-01", first), ("2026-02", second)]).orders_received == 1


def test_months_need_tz_aware_windows() -> None:
    naive = datetime(2026, 1, 1)  # noqa: DTZ001 - the point
    with pytest.raises(ValueError, match="tz-aware"):
        rules.months(Window(naive, naive + timedelta(days=1)))
