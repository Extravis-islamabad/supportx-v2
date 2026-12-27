"""Purchase order numbers as a tenant setting (D-234). Pure: no I/O.

- **Format:** `{prefix}-{YYYY-}{number zero-padded}`. The default (`PO`, no year, no padding)
  gives `PO-142`, as before; a bank may choose `PO-2026-0142`.
- **The year** is the year the order is raised, in the tenant's time zone (the caller passes it).
- **Counters:** one continuous counter (`PO`, the row orders always used, so nothing restarts
  or repeats). With "restart each year" on, one counter per year (`PO_2027`), allowed only while
  the year is part of the format, so a number never repeats.
- **Existing numbers never change:** the format is applied when an order is created only.
"""

import re
from dataclasses import dataclass

CONTINUOUS_KEY = "PO"  # the counter orders have always used (display_id_sequences)
PREFIX_PATTERN = re.compile(r"^[A-Z]{2,6}$")  # the rule of every display prefix
PADDING_MAX = 8  # PREFIX(6) + "-" + YYYY + "-" + 8 digits = 20, the column's length
DISPLAY_ID_LENGTH = 20

# Field problems (codes; the API words them, rule 5d).
PREFIX_INVALID = "po_prefix_invalid"
PADDING_RANGE = "po_padding_range"
RESTART_NEEDS_YEAR = "po_restart_needs_year"


@dataclass(frozen=True, slots=True)
class NumberFormat:
    """How a tenant's purchase order numbers look (the defaults keep `PO-142`)."""

    prefix: str = "PO"
    with_year: bool = False
    padding: int = 0
    restart_yearly: bool = False


def counter_key(fmt: NumberFormat, year: int) -> str:
    """The counter a new order draws from: per year when restarting, else the continuous one."""
    return f"{CONTINUOUS_KEY}_{year}" if fmt.restart_yearly else CONTINUOUS_KEY


def format_number(fmt: NumberFormat, year: int, number: int) -> str:
    """`PO-142`, `PO-0142`, `PO-2026-0142` …: a number longer than the padding is not cut."""
    digits = str(number).zfill(fmt.padding) if fmt.padding else str(number)
    return f"{fmt.prefix}-{year}-{digits}" if fmt.with_year else f"{fmt.prefix}-{digits}"


def problems(fmt: NumberFormat, *, before: NumberFormat | None = None) -> list[tuple[str, str]]:
    """(field, code) for a format that can't be saved.

    `before`: the saved format. Turning the year off while restart is on is refused, named on
    `with_year` (D-234: refused, not silently turned off, so the admin sees why).
    """
    found: list[tuple[str, str]] = []
    if not PREFIX_PATTERN.fullmatch(fmt.prefix):
        found.append(("prefix", PREFIX_INVALID))
    if not 0 <= fmt.padding <= PADDING_MAX:
        found.append(("padding", PADDING_RANGE))
    if fmt.restart_yearly and not fmt.with_year:
        year_dropped = before is not None and before.with_year and before.restart_yearly
        found.append(("with_year" if year_dropped else "restart_yearly", RESTART_NEEDS_YEAR))
    return found


@dataclass(frozen=True, slots=True)
class Switch:
    """What a saved format change does to the counters, so no number repeats (D-234)."""

    # Turning restart on mid-year: this year's counter starts after the continuous counter.
    start_year_from_continuous: bool = False
    # Turning restart off: the continuous counter goes past this year's last number.
    raise_continuous_past_year: bool = False


def switch(before: NumberFormat, after: NumberFormat) -> Switch:
    """The counter step a change needs (nothing for a prefix, padding or year-shown change)."""
    if after.restart_yearly and not before.restart_yearly:
        return Switch(start_year_from_continuous=True)
    if before.restart_yearly and not after.restart_yearly:
        return Switch(raise_continuous_past_year=True)
    return Switch()
