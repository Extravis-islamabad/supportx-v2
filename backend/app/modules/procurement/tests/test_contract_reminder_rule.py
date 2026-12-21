"""Contracts keep their own lead times on the shared rule (D-230's default, REQ-CON-006 AC1)."""

from datetime import date, timedelta

from app.modules.procurement.domain.contracts import due_reminders, lead_times
from app.shared.reminders import DueReminders

END = date(2027, 6, 30)


def test_no_lead_times_set_is_the_contract_default() -> None:
    assert lead_times(None) == (90, 60, 30, 7)
    assert due_reminders(None, END, END - timedelta(days=20), frozenset()) == DueReminders(
        30, (90, 60)
    )


def test_a_contracts_own_lead_times_win() -> None:
    assert due_reminders([14], END, END - timedelta(days=14), frozenset()) == DueReminders(14, ())
