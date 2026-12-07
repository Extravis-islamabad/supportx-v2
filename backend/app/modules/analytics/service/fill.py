"""Periods with no records, shown as zero (REQ-RPT-028 AC1: 12 weeks give 12 points).

A report grouped by one date bucket, in date order and without a top-N cut, gets a row for every
period of its range, with zero counts where nothing happened, so a line or bar chart never skips
an empty week. The range is the filter's own bounds on the grouped field (between, from, to, the
last N days, this or last week or month...) widened to the data's first and last period; without
bounds, the data's own span. The filling is capped at MAX_PERIODS: past it, the result says so
(`capped`), and the screen says which periods are filled; a real row is never dropped.

Never for a source with protected groups (D-199): a zero period beside withheld ones is not
reasoned about there, so nothing is filled.
"""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.modules.analytics.domain.definition import (
    CYCLIC_BUCKETS,
    DateBucket,
    ReportDefinition,
    ResultOrder,
)
from app.modules.analytics.domain.measures import MeasureKind, MeasureSpec
from app.modules.analytics.service.compiler import FIRST_WEEKDAY, CompiledGroup, days_into_week
from app.shared.api.filters import FilterAnd, FilterCondition, FilterNode, Op, relative_range

MAX_PERIODS = 400
CALENDAR = frozenset(
    {DateBucket.DAY, DateBucket.WEEK, DateBucket.MONTH, DateBucket.QUARTER, DateBucket.YEAR}
)
# A period with no records counts none of them; an average or a rate of nothing is no data.
_ZERO_WHEN_EMPTY = frozenset({MeasureKind.COUNT, MeasureKind.COUNT_WHERE, MeasureKind.TOTAL})


def empty_values(measures: Sequence[MeasureSpec]) -> tuple[int | None, ...]:
    """What a period, or a matrix cell, with no records shows: 0 for counts and sums, else none."""
    return tuple(0 if m.kind in _ZERO_WHEN_EMPTY else None for m in measures)


def cycle(bucket: DateBucket, week_start: str) -> list[int]:
    """Every value of a repeating bucket, in order.

    Hours 0 to 23; ISO weekdays from the tenant's first day of the week (Saturday: 6, 7, 1 ... 5).
    """
    if bucket == DateBucket.HOUR_OF_DAY:
        return list(range(24))
    first = FIRST_WEEKDAY.get(week_start, 0) + 1
    return [(first - 1 + i) % 7 + 1 for i in range(7)]


def fill_cycle(
    rows: Sequence[tuple[Any, ...]],
    *,
    bucket: DateBucket,
    measures: Sequence[MeasureSpec],
    week_start: str,
) -> list[tuple[Any, ...]]:
    """`rows` (key, measures...) with every hour or weekday, in the cycle's order.

    An empty one shows `empty_values`; a no-value row (null key) stays last.
    """
    found = {row[0]: row for row in rows}
    empty = empty_values(measures)
    out = [found.get(value, (value, *empty)) for value in cycle(bucket, week_start)]
    return out + [row for row in rows if row[0] is None]


@dataclass(frozen=True)
class Filled:
    """The rows with the empty periods added, and whether the filling stopped at the cap."""

    rows: list[tuple[Any, ...]]
    capped: bool


def fills(
    definition: ReportDefinition, groups: Sequence[CompiledGroup], *, protected: bool
) -> bool:
    """Whether this report's rows get their empty periods."""
    return (
        len(groups) == 1
        and (groups[0].bucket in CALENDAR or groups[0].bucket in CYCLIC_BUCKETS)
        and definition.order == ResultOrder.KEY
        and definition.limit is None
        and not protected
    )


def period_start(moment: datetime, bucket: DateBucket, week_start: str) -> datetime:
    """The wall-clock start of the period holding `moment` (naive, in the report's zone)."""
    day = moment.replace(hour=0, minute=0, second=0, microsecond=0)
    match bucket:
        case DateBucket.DAY:
            return day
        case DateBucket.WEEK:
            return day - timedelta(days=days_into_week(day.date(), week_start))
        case DateBucket.MONTH:
            return day.replace(day=1)
        case DateBucket.QUARTER:
            return day.replace(month=(day.month - 1) // 3 * 3 + 1, day=1)
        case _:
            return day.replace(month=1, day=1)


def next_period(start: datetime, bucket: DateBucket) -> datetime:
    """The start of the period after the one starting at `start`."""
    if bucket == DateBucket.DAY:
        return start + timedelta(days=1)
    if bucket == DateBucket.WEEK:
        return start + timedelta(days=7)
    months = {DateBucket.MONTH: 1, DateBucket.QUARTER: 3}.get(bucket, 12)
    index = start.year * 12 + start.month - 1 + months
    return start.replace(year=index // 12, month=index % 12 + 1)


def _local(value: Any, zone: ZoneInfo) -> datetime | None:  # noqa: ANN401 - a filter's JSON value
    """A filter bound as the zone's wall-clock time; None when it is not a date."""
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, date):
        # A plain date is its day's start; naive, like every wall-clock key here.
        return datetime(value.year, value.month, value.day, tzinfo=zone).replace(tzinfo=None)
    elif isinstance(value, str):
        try:
            moment = datetime.fromisoformat(value)
        except ValueError:
            return None
    else:
        return None
    if moment.tzinfo is None:
        return moment
    return moment.astimezone(zone).replace(tzinfo=None)


def _inclusive(value: Any, zone: ZoneInfo) -> datetime | None:  # noqa: ANN401 - a filter's JSON value
    """An `lte` bound as an exclusive one: the day after a plain date, else just after it."""
    moment = _local(value, zone)
    if moment is None:
        return None
    plain_date = isinstance(value, date) and not isinstance(value, datetime)
    if isinstance(value, str) and len(value) == len("2026-12-06"):
        plain_date = True
    return moment + (timedelta(days=1) if plain_date else timedelta(microseconds=1))


def _conditions(node: FilterNode | None) -> Iterator[FilterCondition]:
    """The conditions every record must meet: the top level and its AND groups (never an OR)."""
    if isinstance(node, FilterCondition):
        yield node
    elif isinstance(node, FilterAnd):
        for child in node.and_:
            yield from _conditions(child)


_RELATIVE = frozenset(
    {
        Op.TODAY,
        Op.YESTERDAY,
        Op.THIS_WEEK,
        Op.LAST_WEEK,
        Op.THIS_MONTH,
        Op.LAST_MONTH,
        Op.LAST_N_DAYS,
    }
)


def _bounds_of(
    condition: FilterCondition, now: datetime, zone: ZoneInfo
) -> tuple[datetime | None, datetime | None]:
    """[low, high) one condition puts on its field; (None, None) when it bounds nothing."""
    op, value = condition.op, condition.value
    if op in {Op.GT, Op.GTE}:
        return _local(value, zone), None
    if op == Op.LT:
        return None, _local(value, zone)
    if op == Op.LTE:
        # Up to and including: a plain date's whole day, an instant itself (lane A).
        return None, _inclusive(value, zone)
    if op == Op.BETWEEN and isinstance(value, list) and len(value) == 2:  # noqa: PLR2004 - [low, high]
        return _local(value[0], zone), _local(value[1], zone)
    if op in _RELATIVE:
        start, end = relative_range(op, now, value if isinstance(value, int) else None)
        return _local(start, zone), _local(end, zone)
    return None, None


def filter_bounds(
    definition: ReportDefinition, field: str, now: datetime
) -> tuple[datetime | None, datetime | None]:
    """[low, high) wall-clock bounds the filter puts on `field`; `now` is in the report's zone."""
    zone = now.tzinfo if isinstance(now.tzinfo, ZoneInfo) else ZoneInfo("UTC")
    lows: list[datetime] = []
    highs: list[datetime] = []
    for condition in _conditions(definition.filter):
        if condition.field != field:
            continue
        low, high = _bounds_of(condition, now, zone)
        if low is not None:
            lows.append(low)
        if high is not None:
            highs.append(high)
    return (max(lows) if lows else None), (min(highs) if highs else None)


def _later(starts: Sequence[datetime], period: datetime) -> list[datetime]:
    """The real periods from `period` on, in order."""
    return [p for p in starts if p >= period]


def fill_periods(
    rows: Sequence[tuple[Any, ...]],
    *,
    bucket: DateBucket,
    measures: Sequence[MeasureSpec],
    bounds: tuple[datetime | None, datetime | None],
    week_start: str,
) -> Filled:
    """`rows` (key, measures...) with a zero row for each empty period of the range, in order."""
    found = {row[0]: row for row in rows if isinstance(row[0], datetime)}
    starts = sorted(found)
    low, high = bounds
    candidates = [*starts[:1]]
    if low is not None:
        candidates.append(period_start(low, bucket, week_start))
    first = min(candidates) if candidates else None
    if first is None:
        return Filled(list(rows), capped=False)
    last_candidates = [starts[-1]] if starts else []
    if high is not None:
        # [low, high): the period holding the moment just before `high` is the last one.
        last_candidates.append(period_start(high - timedelta(microseconds=1), bucket, week_start))
    last = max(last_candidates) if last_candidates else first
    empty = empty_values(measures)
    out: list[tuple[Any, ...]] = []
    filled = 0
    capped = False
    period = first
    while period <= last:
        if filled >= MAX_PERIODS:
            # Past the cap no empty period is added, so the walk stops here: the real rows still
            # to come keep their places, and a far bound (`< 9999-12-31`) costs nothing more
            # (lane A's review of #778: never millions of steps on the event loop).
            capped = True
            out.extend(found[p] for p in _later(starts, period))
            break
        if period in found:
            out.append(found[period])
        else:
            out.append((period, *empty))
        filled += 1
        period = next_period(period, bucket)
    # A row whose key is not a period start (an empty date: "not set") keeps its place last.
    out.extend(row for row in rows if not isinstance(row[0], datetime))
    return Filled(out, capped=capped)
