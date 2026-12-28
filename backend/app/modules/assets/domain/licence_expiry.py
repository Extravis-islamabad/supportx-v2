"""Licence expiry and renewal rules (WP-065 L6; REQ-SAM-019). Pure: no I/O, no clock.

Reminders go 60, 30 and 7 days before a licence expires, to its owner (the spec's Appendix A),
by the shared lead-time rule (app/shared/reminders.py, as contract renewals). A renewal moves the
expiry date on by the licence's renewal period; its history keeps the previous one (AC2).
"""

from datetime import date, timedelta

from app.shared.reminders import DueReminders, due_reminders

LEAD_TIMES = (60, 30, 7)  # REQ-SAM-019, Appendix A
HORIZON_DAYS = max(LEAD_TIMES)
RENEWAL_MONTHS = {"monthly": 1, "quarterly": 3, "half_yearly": 6, "annual": 12}
RENEW_TOO_EARLY = "software_licence_renew_not_later"


def due(expires_on: date, today: date, already: frozenset[int]) -> DueReminders:
    """The reminder to send now for a licence expiring `expires_on` (and the passed-over ones)."""
    return due_reminders(LEAD_TIMES, expires_on, today, already)


def period_months(renewal: str | None, renewal_months: int | None) -> int | None:
    """How many months a renewal adds (custom: its own count); None for one that doesn't renew."""
    if renewal == "custom":
        return renewal_months
    return RENEWAL_MONTHS.get(renewal or "")


def next_expiry(expires_on: date, months: int) -> date:
    """The same day `months` later, or the month's last day when shorter (31 Jan → 28 Feb)."""
    index = expires_on.month - 1 + months
    year, month = expires_on.year + index // 12, index % 12 + 1
    following = date(year + month // 12, month % 12 + 1, 1)
    return date(year, month, min(expires_on.day, (following - timedelta(days=1)).day))


def renewal_problem(current: date | None, new: date) -> str | None:
    """A renewal moves the expiry date later, never back or to the same day."""
    if current is not None and new <= current:
        return RENEW_TOO_EARLY
    return None


__all__ = [
    "HORIZON_DAYS",
    "LEAD_TIMES",
    "RENEW_TOO_EARLY",
    "due",
    "next_expiry",
    "period_months",
    "renewal_problem",
]
