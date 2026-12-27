"""Which lead-time reminder to send before a date: one rule for every module that reminds.

Pure: no I/O and no clock (`today` is passed in), and it imports no module. Contract renewals
(procurement, REQ-CON-006, D-230) and licence expiry (assets, REQ-SAM-019) both use it; each
keeps its own lead times and its own record of what was sent (module boundaries, rule 5e).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class DueReminders:
    """The lead times reached by today.

    `send`: the one to send now; `passed`: the longer ones reached in the same step, recorded as
    passed over so nobody gets a flood.
    """

    send: int | None
    passed: tuple[int, ...]


def due_reminders(
    lead_times: Iterable[int], ends_on: date, today: date, already: frozenset[int]
) -> DueReminders:
    """Which reminders to record now for a period ending `ends_on`.

    A lead time `d` is reached once `ends_on - today <= d`. Of those reached and not yet
    recorded, the shortest is sent and the longer ones are passed over: a record made 20 days
    before its end gets its 30-day reminder, not 90, 60 and 30 at once. A past end sends nothing.
    """
    left = (ends_on - today).days
    if left < 0:
        return DueReminders(None, ())
    reached = [d for d in sorted(set(lead_times), reverse=True) if left <= d and d not in already]
    if not reached:
        return DueReminders(None, ())
    shortest = min(reached)
    return DueReminders(shortest, tuple(d for d in reached if d != shortest))


__all__ = ["DueReminders", "due_reminders"]
