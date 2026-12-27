"""The shared lead-time rule (contract renewals and licence expiry). Pure, no I/O."""

from datetime import date, timedelta

from app.shared.reminders import DueReminders, due_reminders

END = date(2027, 3, 31)
LICENCE = (60, 30, 7)


def _on(days_left: int) -> date:
    return END - timedelta(days=days_left)


def test_a_lead_time_is_reached_on_its_own_day() -> None:
    assert due_reminders(LICENCE, END, _on(30), frozenset({60})) == DueReminders(30, ())
    assert due_reminders(LICENCE, END, _on(31), frozenset({60})) == DueReminders(None, ())


def test_a_late_record_gets_the_shortest_reached_and_passes_the_longer_ones() -> None:
    assert due_reminders(LICENCE, END, _on(20), frozenset()) == DueReminders(30, (60,))
    assert due_reminders(LICENCE, END, _on(3), frozenset()) == DueReminders(7, (60, 30))


def test_the_same_day_twice_sends_nothing_more() -> None:
    first = due_reminders(LICENCE, END, _on(7), frozenset({60, 30}))
    assert first == DueReminders(7, ())
    assert due_reminders(LICENCE, END, _on(7), frozenset({60, 30, 7})) == DueReminders(None, ())


def test_past_due_sends_nothing_and_the_end_day_still_counts() -> None:
    assert due_reminders(LICENCE, END, END + timedelta(days=1), frozenset()) == DueReminders(
        None, ()
    )
    assert due_reminders(LICENCE, END, END, frozenset({60, 30})) == DueReminders(7, ())


def test_lead_times_in_any_order_or_repeated_give_the_same_answer() -> None:
    assert due_reminders((7, 60, 30, 30), END, _on(20), frozenset()) == DueReminders(30, (60,))


def test_before_every_lead_time_nothing_is_due() -> None:
    assert due_reminders(LICENCE, END, _on(61), frozenset()) == DueReminders(None, ())
    assert due_reminders((), END, _on(0), frozenset()) == DueReminders(None, ())
