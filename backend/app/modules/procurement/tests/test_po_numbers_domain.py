"""D-234's number rules, without I/O: format, counters, validation and the mid-year switch."""

import pytest

from app.modules.procurement.domain import po_numbers as rules
from app.modules.procurement.domain.po_numbers import NumberFormat

DEFAULT = NumberFormat()
BANK = NumberFormat(prefix="PO", with_year=True, padding=4)


def test_the_default_keeps_the_old_numbers() -> None:
    assert rules.format_number(DEFAULT, 2026, 142) == "PO-142"


@pytest.mark.parametrize(
    ("fmt", "number", "expected"),
    [
        (BANK, 142, "PO-2026-0142"),
        (BANK, 12345, "PO-2026-12345"),  # longer than the padding: never cut
        (NumberFormat(prefix="PUR", padding=6), 7, "PUR-000007"),
        (NumberFormat(with_year=True), 3, "PO-2026-3"),
    ],
)
def test_formats(fmt: NumberFormat, number: int, expected: str) -> None:
    assert rules.format_number(fmt, 2026, number) == expected


def test_the_longest_number_fits_the_column() -> None:
    longest = NumberFormat(prefix="ABCDEF", with_year=True, padding=rules.PADDING_MAX)
    assert len(rules.format_number(longest, 2026, 1)) == rules.DISPLAY_ID_LENGTH


def test_one_counter_unless_restarting_each_year() -> None:
    assert rules.counter_key(BANK, 2026) == rules.counter_key(BANK, 2027) == "PO"
    yearly = NumberFormat(with_year=True, padding=4, restart_yearly=True)
    assert (rules.counter_key(yearly, 2026), rules.counter_key(yearly, 2027)) == (
        "PO_2026",
        "PO_2027",
    )


@pytest.mark.parametrize(
    ("fmt", "found"),
    [
        (NumberFormat(prefix="po"), [("prefix", rules.PREFIX_INVALID)]),
        (NumberFormat(prefix="P"), [("prefix", rules.PREFIX_INVALID)]),
        (NumberFormat(prefix="PO-1"), [("prefix", rules.PREFIX_INVALID)]),
        (NumberFormat(padding=9), [("padding", rules.PADDING_RANGE)]),
        (NumberFormat(padding=-1), [("padding", rules.PADDING_RANGE)]),
        (NumberFormat(restart_yearly=True), [("restart_yearly", rules.RESTART_NEEDS_YEAR)]),
        (NumberFormat(with_year=True, restart_yearly=True), []),
    ],
)
def test_problems(fmt: NumberFormat, found: list[tuple[str, str]]) -> None:
    assert rules.problems(fmt) == found


def test_turning_the_year_off_while_restarting_is_refused_on_the_year() -> None:
    before = NumberFormat(with_year=True, restart_yearly=True)
    after = NumberFormat(with_year=False, restart_yearly=True)
    assert rules.problems(after, before=before) == [("with_year", rules.RESTART_NEEDS_YEAR)]


def test_the_mid_year_switch() -> None:
    off, on = BANK, NumberFormat(with_year=True, padding=4, restart_yearly=True)
    assert rules.switch(off, on) == rules.Switch(start_year_from_continuous=True)
    assert rules.switch(on, off) == rules.Switch(raise_continuous_past_year=True)
    assert rules.switch(off, NumberFormat(prefix="PUR", with_year=True)) == rules.Switch()
