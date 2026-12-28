"""Vendor scorecards' arithmetic (WP-065 B8, D-229; REQ-PUR-022). Pure: no I/O.

Four measures over a period, each from SupportX's own records:

- **on-time delivery**: the share of received order lines (one receipt line each) taken in on or
  before their order's needed-by date, in the tenant's own calendar. Orders without a needed-by
  date are left out (nothing to be late against). None when nothing counted;
- **contract SLA**: incidents resolved within their resolution SLA over those with an SLA
  outcome (work_items' port decides both). None when no incident has an outcome;
- **spend**: invoiced amounts in the tenant's base currency; invoices on orders in another
  currency are never converted (D-253) and never silently dropped: they are counted apart
  (`spend_excluded`), so the screen says how many are not included;
- **incidents**: incidents raised on the items the vendor covers.

Periods are in the tenant's time zone: the last 90 days (today included), this year so far, and
last year. Each splits into calendar months (the first and last clipped to the period) for the
trend; a period's totals are the sums of its months, as every record falls in exactly one month.
"""

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, tzinfo
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum


class ScorecardPeriod(StrEnum):
    """A scorecard's period (stored codes; labels `vendor_scorecard_period.<code>`)."""

    LAST_90_DAYS = "last_90_days"
    THIS_YEAR = "this_year"
    LAST_YEAR = "last_year"


PERIODS: tuple[ScorecardPeriod, ...] = tuple(ScorecardPeriod)


class ScorecardTone(StrEnum):
    """How a percentage reads (D-229): at least 95 good, 90 to under 95 watch, under 90 poor."""

    GREEN = "green"
    AMBER = "amber"
    RED = "red"


GREEN_FROM = Decimal(95)
AMBER_FROM = Decimal(90)
DAYS_90 = 90
_TENTH = Decimal("0.1")
_HUNDRED = Decimal(100)


@dataclass(frozen=True, slots=True)
class Window:
    """A half-open span of time [start, end), tz-aware."""

    start: datetime
    end: datetime

    def holds(self, moment: datetime) -> bool:
        """Whether `moment` falls inside."""
        return self.start <= moment < self.end

    def holds_day(self, day: date, zone: tzinfo) -> bool:
        """Whether a calendar day (an invoice's date) starts inside, in the tenant's zone."""
        return self.holds(datetime.combine(day, time(), zone))


@dataclass(frozen=True, slots=True)
class Month:
    """One trend point's span: a calendar month clipped to its period, named `YYYY-MM`."""

    key: str
    window: Window


def _midnight(day: date, zone: tzinfo) -> datetime:
    return datetime.combine(day, time(), zone)


def period_window(period: ScorecardPeriod, now: datetime) -> Window:
    """The period's span ending now (`now` aware, in the tenant's zone)."""
    zone = now.tzinfo
    if zone is None:
        msg = "now must be tz-aware"
        raise ValueError(msg)
    today = now.date()
    if period is ScorecardPeriod.LAST_90_DAYS:
        return Window(_midnight(today - timedelta(days=DAYS_90 - 1), zone), now)
    this_year = _midnight(date(today.year, 1, 1), zone)
    if period is ScorecardPeriod.THIS_YEAR:
        return Window(this_year, now)
    return Window(_midnight(date(today.year - 1, 1, 1), zone), this_year)


def _next_month(day: date) -> date:
    return date(day.year + 1, 1, 1) if day.month == 12 else date(day.year, day.month + 1, 1)  # noqa: PLR2004 - December


def months(window: Window) -> list[Month]:
    """The calendar months the window touches, each clipped to it, oldest first."""
    zone = window.start.tzinfo
    if zone is None:
        msg = "windows must be tz-aware"
        raise ValueError(msg)
    found: list[Month] = []
    first = window.start.date().replace(day=1)
    while _midnight(first, zone) < window.end:
        start = max(_midnight(first, zone), window.start)
        end = min(_midnight(_next_month(first), zone), window.end)
        if start < end:
            found.append(Month(f"{first.year:04d}-{first.month:02d}", Window(start, end)))
        first = _next_month(first)
    return found


def percent(part: int, whole: int) -> Decimal | None:
    """`part` of `whole` in percent, to one decimal; None when there is nothing to divide."""
    if whole <= 0:
        return None
    return (Decimal(part) * _HUNDRED / Decimal(whole)).quantize(_TENTH, rounding=ROUND_HALF_UP)


def tone(value: Decimal | float | None) -> ScorecardTone | None:
    """The tone of a percentage; None (no tone) when there is no data."""
    if value is None:
        return None
    number = Decimal(str(value))
    if number >= GREEN_FROM:
        return ScorecardTone.GREEN
    if number >= AMBER_FROM:
        return ScorecardTone.AMBER
    return ScorecardTone.RED


@dataclass(frozen=True, slots=True)
class Delivery:
    """One receipt line: its order, when it was taken in, and the order's needed-by date."""

    order_id: uuid.UUID
    received_at: datetime
    needed_by: date | None


def on_time(delivery: Delivery, zone: tzinfo) -> bool | None:
    """On or before needed-by in the tenant's calendar; None without a needed-by date."""
    if delivery.needed_by is None:
        return None
    return delivery.received_at.astimezone(zone).date() <= delivery.needed_by


@dataclass(slots=True)
class Tally:
    """One span's sums, a month's or (added up) a period's."""

    lines: int = 0
    on_time: int = 0
    orders: set[uuid.UUID] = field(default_factory=set)
    spend: Decimal = Decimal(0)
    spend_excluded: int = 0
    incidents: "Incidents | None" = None

    def add(self, other: "Tally") -> None:
        """Fold another span's sums into this one."""
        self.lines += other.lines
        self.on_time += other.on_time
        self.orders |= other.orders
        self.spend += other.spend
        self.spend_excluded += other.spend_excluded
        if other.incidents is None or self.incidents is None:
            self.incidents = None
        else:
            self.incidents = self.incidents.plus(other.incidents)


@dataclass(frozen=True, slots=True)
class Incidents:
    """Incidents raised in a span on the vendor's items (work_items' four numbers)."""

    total: int = 0
    resolved: int = 0
    with_sla: int = 0
    within_sla: int = 0

    def plus(self, other: "Incidents") -> "Incidents":
        """Two disjoint spans' numbers added."""
        return Incidents(
            self.total + other.total,
            self.resolved + other.resolved,
            self.with_sla + other.with_sla,
            self.within_sla + other.within_sla,
        )


def tally_month(
    window: Window,
    zone: tzinfo,
    deliveries: Iterable[Delivery],
    invoices: Iterable[tuple[date, Decimal | None]],
    incidents: Incidents | None,
) -> Tally:
    """One span's on-time lines, spend and incidents (incidents already counted for it).

    An invoice's amount is None when its order is not in the base currency: counted in
    `spend_excluded`, never added.
    """
    found = Tally(incidents=incidents)
    for delivery in deliveries:
        if not window.holds(delivery.received_at):
            continue
        kept = on_time(delivery, zone)
        if kept is None:
            continue
        found.lines += 1
        found.on_time += int(kept)
        found.orders.add(delivery.order_id)
    for day, amount in invoices:
        if window.holds_day(day, zone):
            if amount is None:
                found.spend_excluded += 1
            else:
                found.spend += amount
    return found


@dataclass(frozen=True, slots=True)
class Measures:
    """A period's snapshot values, and its monthly trend (JSON-ready)."""

    on_time_pct: Decimal | None
    lines_received: int
    on_time_count: int
    orders_received: int
    sla_pct: Decimal | None
    incidents: Incidents | None
    spend: Decimal
    spend_excluded: int
    trend: list[dict[str, object]]


def _point(key: str, month: Tally) -> dict[str, object]:
    return {
        "month": key,
        "on_time_pct": _text(percent(month.on_time, month.lines)),
        "spend": str(month.spend.quantize(Decimal("0.01"))),
        "incidents": None if month.incidents is None else month.incidents.total,
    }


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def measures(per_month: Sequence[tuple[str, Tally]]) -> Measures:
    """A period's measures from its months, in order (the trend keeps them oldest first)."""
    total = Tally(incidents=Incidents())
    for _, month in per_month:
        total.add(month)
    sla = (
        None
        if total.incidents is None
        else percent(total.incidents.within_sla, total.incidents.with_sla)
    )
    return Measures(
        on_time_pct=percent(total.on_time, total.lines),
        lines_received=total.lines,
        on_time_count=total.on_time,
        orders_received=len(total.orders),
        sla_pct=sla,
        incidents=total.incidents,
        spend=total.spend.quantize(Decimal("0.01")),
        spend_excluded=total.spend_excluded,
        trend=[_point(key, month) for key, month in per_month],
    )


__all__ = [
    "PERIODS",
    "Delivery",
    "Incidents",
    "Measures",
    "Month",
    "ScorecardPeriod",
    "ScorecardTone",
    "Tally",
    "Window",
    "measures",
    "months",
    "on_time",
    "percent",
    "period_window",
    "tally_month",
    "tone",
]
