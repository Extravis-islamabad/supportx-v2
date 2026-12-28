"""Licence expiry and renewal rules (WP-065 L6; REQ-SAM-019). Pure, no I/O."""

from datetime import date, timedelta

from app.modules.assets.domain import licence_expiry as rules
from app.shared.reminders import DueReminders

EXPIRES = date(2027, 6, 30)


def test_reminders_go_at_60_30_and_7_days_once_each() -> None:
    """AC1 with the spec's lead times (Appendix A)."""
    assert rules.LEAD_TIMES == (60, 30, 7)
    assert rules.due(EXPIRES, EXPIRES - timedelta(days=60), frozenset()) == DueReminders(60, ())
    assert rules.due(EXPIRES, EXPIRES - timedelta(days=30), frozenset({60})) == DueReminders(30, ())
    assert rules.due(EXPIRES, EXPIRES - timedelta(days=30), frozenset({60, 30})) == DueReminders(
        None, ()
    )


def test_a_licence_bought_late_gets_the_nearest_reminder_only() -> None:
    assert rules.due(EXPIRES, EXPIRES - timedelta(days=10), frozenset()) == DueReminders(30, (60,))


def test_a_renewal_period_follows_the_renewal_type() -> None:
    assert rules.period_months("annual", None) == 12
    assert rules.period_months("half_yearly", None) == 6
    assert rules.period_months("quarterly", None) == 3
    assert rules.period_months("monthly", None) == 1
    assert rules.period_months("custom", 18) == 18
    assert rules.period_months(None, None) is None


def test_the_next_expiry_keeps_the_day_or_takes_the_months_last() -> None:
    assert rules.next_expiry(date(2027, 3, 31), 12) == date(2028, 3, 31)
    assert rules.next_expiry(date(2027, 1, 31), 1) == date(2027, 2, 28)
    assert rules.next_expiry(date(2027, 11, 30), 3) == date(2028, 2, 29)  # a leap year
    assert rules.next_expiry(date(2027, 12, 15), 1) == date(2028, 1, 15)


def test_a_renewal_only_moves_the_date_later() -> None:
    assert rules.renewal_problem(EXPIRES, EXPIRES) == rules.RENEW_TOO_EARLY
    assert rules.renewal_problem(EXPIRES, EXPIRES - timedelta(days=1)) == rules.RENEW_TOO_EARLY
    assert rules.renewal_problem(EXPIRES, EXPIRES + timedelta(days=1)) is None
    assert rules.renewal_problem(None, EXPIRES) is None
