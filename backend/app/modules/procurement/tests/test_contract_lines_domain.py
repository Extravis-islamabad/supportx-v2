"""Contract line items and entitlements, pure (WP-065 B6; REQ-CON-018, REQ-CON-009)."""

from datetime import date
from decimal import Decimal

from app.modules.procurement.domain import contract_lines as cl
from app.modules.procurement.domain.contract_lines import EntitlementUnit, LinePeriod, Window

START = date(2026, 1, 31)
END = date(2027, 1, 30)


def test_the_term_is_the_whole_contract_and_nothing_outside_it() -> None:
    assert cl.window(LinePeriod.TERM, START, END, date(2026, 6, 1)) == Window(
        START, date(2027, 1, 31)
    )
    assert cl.window(LinePeriod.TERM, START, END, date(2026, 1, 30)) is None  # before the start
    assert cl.window(LinePeriod.TERM, START, END, date(2027, 1, 31)) is None  # after the end
    assert cl.window(LinePeriod.TERM, START, None, date(2030, 1, 1)) == Window(START, None)


def test_a_year_counts_from_the_start_and_stops_at_the_end() -> None:
    long_end = date(2028, 6, 30)
    assert cl.window(LinePeriod.PER_YEAR, START, long_end, date(2026, 12, 1)) == Window(
        START, date(2027, 1, 31)
    )
    assert cl.window(LinePeriod.PER_YEAR, START, long_end, date(2028, 3, 1)) == Window(
        date(2028, 1, 31),
        date(2028, 7, 1),  # clipped to the term's end
    )


def test_a_month_counts_from_the_start_day_clamped_at_a_month_end() -> None:
    assert cl.window(LinePeriod.PER_MONTH, START, END, date(2026, 2, 27)) == Window(
        START, date(2026, 2, 28)
    )
    assert cl.window(LinePeriod.PER_MONTH, START, END, date(2026, 2, 28)) == Window(
        date(2026, 2, 28), date(2026, 3, 31)
    )
    assert cl.window(LinePeriod.PER_MONTH, START, END, date(2027, 1, 30)) == Window(
        date(2026, 12, 31), date(2027, 1, 31)
    )


def test_hours_from_worklog_minutes_leave_38_of_40() -> None:  # REQ-CON-009 AC1
    found = cl.usage(EntitlementUnit.HOURS, Decimal(40), call_outs=0, minutes=120)
    assert (found.used, found.remaining, found.over, found.percent) == (
        Decimal("2.00"),
        Decimal("38.00"),
        Decimal(0),
        5,
    )


def test_call_outs_12_a_year_leave_9_after_three() -> None:  # REQ-CON-018 AC1
    found = cl.usage(EntitlementUnit.CALL_OUTS, Decimal(12), call_outs=3, minutes=999)
    assert (found.used, found.remaining) == (Decimal(3), Decimal(9))


def test_use_past_the_entitlement_shows_as_over_never_negative() -> None:
    found = cl.usage(EntitlementUnit.CALL_OUTS, Decimal(2), call_outs=3, minutes=0)
    assert (found.remaining, found.over, found.percent) == (Decimal(0), Decimal(1), 150)


def test_the_alert_line_is_reached_at_80_percent() -> None:  # REQ-CON-009 AC2
    below = cl.usage(EntitlementUnit.HOURS, Decimal(40), call_outs=0, minutes=31 * 60)
    at = cl.usage(EntitlementUnit.HOURS, Decimal(40), call_outs=0, minutes=32 * 60)
    assert not cl.crossed(80, below)
    assert cl.crossed(80, at)
    assert not cl.crossed(80, cl.usage(EntitlementUnit.HOURS, Decimal(0), call_outs=0, minutes=60))


def test_a_line_total_is_to_the_cent_and_none_without_a_cost() -> None:
    assert cl.line_total(3, Decimal("33.335")) == Decimal("100.01")
    assert cl.line_total(3, None) is None


def test_problems_say_what_is_wrong_with_a_line() -> None:
    def codes(**kw: object) -> list[tuple[str, str]]:
        base: dict[str, object] = {
            "description": "On-site call-outs",
            "quantity": 1,
            "unit_cost": None,
            "unit": EntitlementUnit.CALL_OUTS,
            "entitled": Decimal(12),
            "alert_percent": 80,
        }
        return [(f, c) for f, c, _ in cl.problems(**{**base, **kw})]  # type: ignore[arg-type]  # a test's mixed keyword values

    assert codes() == []
    assert codes(description=" ") == [("description", "required")]
    assert codes(quantity=0) == [("quantity", "out_of_range")]
    assert codes(entitled=None) == [("entitlement", "required")]
    assert codes(entitled=Decimal("1.5")) == [("entitlement", "contract_line_call_outs_whole")]
    assert codes(unit=EntitlementUnit.NONE) == [
        ("entitlement", "contract_line_entitlement_without_unit")
    ]
    assert codes(unit=EntitlementUnit.NONE, entitled=None) == []
    assert codes(unit=EntitlementUnit.HOURS, entitled=Decimal("1.5")) == []
    assert codes(alert_percent=0) == [("alert_percent", "out_of_range")]
    assert codes(unit_cost=Decimal(-1)) == [("unit_cost", "out_of_range")]
