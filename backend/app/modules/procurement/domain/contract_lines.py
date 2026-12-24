"""A contract's line items and their entitlements (WP-065 B6; REQ-CON-018, REQ-CON-009; D-230).

Pure domain code, no I/O.

* A line is what the contract covers: a description, a quantity, a unit cost (money: D-164) and
  a period. A line may hold an **entitlement**: a number of hours or call-outs per period.
* **Use is fed from linked work, never typed** (REQ-CON-009 "BETTER"): a call-out is a work item
  linked to the line in the period (counted when it was linked, not when it was raised:
  procurement sees only the link, and a late link never rewrites a closed period); hours are the
  linked work items' worklog minutes in the period. Used and remaining are worked out on read, so
  nothing can drift.
* The **period** is the contract's whole term, or the current year or month of it, counted from
  the contract's start (anniversaries, not calendar years). Outside the term there is none.
* At `alert_percent` of the entitlement (80 by default) the owner is told, once per period.

Problems are (field, code, params) so the API answers RFC 9457 field errors (rule d).
"""

import calendar
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Any

from app.modules.procurement.domain.purchase_orders import CENT, COST_MAX, QUANTITY_MAX

DESCRIPTION_MAX = 300
LINES_MAX = 100
ENTITLEMENT_MAX = Decimal(1_000_000)
ALERT_DEFAULT = 80
HOUR = Decimal(60)


class LinePeriod(StrEnum):
    """Over what span a line's entitlement is counted."""

    TERM = "term"  # the contract's whole term
    PER_YEAR = "per_year"  # each year of the term, from the start date
    PER_MONTH = "per_month"  # each month of the term, from the start date


class EntitlementUnit(StrEnum):
    """What a line's entitlement counts (none: a line without one)."""

    NONE = "none"
    HOURS = "hours"
    CALL_OUTS = "call_outs"


Problem = tuple[str, str, Mapping[str, Any]]


@dataclass(frozen=True)
class Window:
    """A period: from `start` (inclusive) to `end` (exclusive; None: open ended)."""

    start: date
    end: date | None


def _add_months(day: date, months: int) -> date:
    """`day` plus `months`, on the last day of a shorter month (31 Jan + 1 → 28/29 Feb)."""
    month = day.month - 1 + months
    year = day.year + month // 12
    month = month % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def window(period: LinePeriod, starts_on: date, ends_on: date | None, today: date) -> Window | None:
    """The period `today` falls in, or None before the start or after the end of the term."""
    last = None if ends_on is None else ends_on + timedelta(days=1)  # exclusive
    if today < starts_on or (last is not None and today >= last):
        return None
    if period is LinePeriod.TERM:
        return Window(starts_on, last)
    step = 12 if period is LinePeriod.PER_YEAR else 1
    start, n = starts_on, 0
    while True:  # anniversaries from the start (a month end clamps: Jan 31 + 1 month = Feb 28)
        n += 1
        nxt = _add_months(starts_on, step * n)
        if nxt > today:
            break
        start = nxt
    end = nxt if last is None else min(nxt, last)
    return Window(start, end)


@dataclass(frozen=True)
class Usage:
    """How much of an entitlement the period has used (hours to two places, call-outs whole)."""

    entitled: Decimal
    used: Decimal
    remaining: Decimal  # never below 0: use past the entitlement shows as over
    over: Decimal
    percent: int  # of the entitlement used, rounded down, may pass 100


def usage(unit: EntitlementUnit, entitled: Decimal, *, call_outs: int, minutes: int) -> Usage:
    """Used and remaining for one line's entitlement in its current period."""
    if unit is EntitlementUnit.HOURS:
        used = (Decimal(minutes) / HOUR).quantize(CENT, rounding=ROUND_HALF_UP)
    else:
        used = Decimal(call_outs)
    remaining = max(entitled - used, Decimal(0))
    over = max(used - entitled, Decimal(0))
    percent = int(used * 100 / entitled) if entitled > 0 else 0
    return Usage(entitled, used, remaining, over, percent)


def crossed(alert_percent: int, found: Usage) -> bool:
    """Whether the period's use has reached the alert line (the notice goes once a period)."""
    return found.entitled > 0 and found.used * 100 >= found.entitled * alert_percent


def line_total(quantity: int, unit_cost: Decimal | None) -> Decimal | None:
    """Quantity times unit cost, to the cent; None while the cost is not set."""
    if unit_cost is None:
        return None
    return (unit_cost * quantity).quantize(CENT, rounding=ROUND_HALF_UP)


def problems(  # noqa: PLR0913 - a line's fields, keyword-only
    *,
    description: str,
    quantity: int,
    unit_cost: Decimal | None,
    unit: EntitlementUnit,
    entitled: Decimal | None,
    alert_percent: int,
) -> list[Problem]:
    """What is wrong with a line as sent (empty when nothing)."""
    found: list[Problem] = []
    text = description.strip()
    if not text:
        found.append(("description", "required", {}))
    elif len(text) > DESCRIPTION_MAX:
        found.append(("description", "too_long", {"max": DESCRIPTION_MAX}))
    if not 1 <= quantity <= QUANTITY_MAX:
        found.append(("quantity", "out_of_range", {"min": 1, "max": QUANTITY_MAX}))
    if unit_cost is not None and not Decimal(0) <= unit_cost < COST_MAX:
        found.append(("unit_cost", "out_of_range", {"min": 0, "max": str(COST_MAX)}))
    found += _entitlement_problems(unit, entitled)
    if not 1 <= alert_percent <= 100:  # noqa: PLR2004 - a percent
        found.append(("alert_percent", "out_of_range", {"min": 1, "max": 100}))
    return found


def _entitlement_problems(unit: EntitlementUnit, entitled: Decimal | None) -> list[Problem]:
    if unit is EntitlementUnit.NONE:
        if entitled is not None:
            return [("entitlement", "contract_line_entitlement_without_unit", {})]
        return []
    if entitled is None:
        return [("entitlement", "required", {})]
    if not Decimal(0) < entitled <= ENTITLEMENT_MAX:
        return [("entitlement", "out_of_range", {"min": 0, "max": str(ENTITLEMENT_MAX)})]
    if unit is EntitlementUnit.CALL_OUTS and entitled != entitled.to_integral_value():
        return [("entitlement", "contract_line_call_outs_whole", {})]
    return []
