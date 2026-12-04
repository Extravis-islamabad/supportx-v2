"""Advance review and expiry reminders, and the owner's digest (REQ-KB-036; WP-060 S4).

Pure rules, no I/O. The approved trim (the coordinator, 2026-12-02) fixes the timing as module
constants: no settings columns and no settings screen. The on-the-day `review_due` reminder is
separate and unchanged (`service.notifications.remind_due_reviews`).

- **The window.** A date is reminded of while it lies in `(today, today + 14 days]`: the sweep
  never reminds of a date already past, so reminders missed while the schedule did not run (a
  read-only spell, an outage) are never sent late ("no burst on restore", ADR-055).
- **The digest.** More than `DIGEST_OVER` reminders for one owner on one day become ONE digest
  (counts per kind, no titles) instead of one message per article (AC2).
"""

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum
from uuid import UUID

REMIND_REVIEW_DAYS = 14  # REQ-KB-036 AC1, the Appendix A default
REMIND_EXPIRY_DAYS = 14
DIGEST_OVER = 5  # above this many reminders for one owner on one day: one digest (AC2)
SWEEP_CAP = 5_000  # articles reminded per tenant and run at most (logged when reached)


class ReminderKind(StrEnum):
    """What an advance reminder is about (stored in `kb_reminders.kind`)."""

    REVIEW_SOON = "review_soon"  # the review date is near
    EXPIRY_SOON = "expiry_soon"  # the expiry date is near


DAYS_AHEAD: Mapping[ReminderKind, int] = {
    ReminderKind.REVIEW_SOON: REMIND_REVIEW_DAYS,
    ReminderKind.EXPIRY_SOON: REMIND_EXPIRY_DAYS,
}


def window(kind: ReminderKind, today: date) -> tuple[date, date]:
    """The dates `kind` reminds of today: after `start` (exclusive), up to `end` (inclusive)."""
    return today, today + timedelta(days=DAYS_AHEAD[kind])


def in_window(kind: ReminderKind, target: date | None, today: date) -> bool:
    """Whether `target` (a review or expiry date) is reminded of today."""
    if target is None:
        return False
    start, end = window(kind, today)
    return start < target <= end


def wants_digest(count: int) -> bool:
    """Whether an owner's reminders of the day go as one digest (strictly above the threshold)."""
    return count > DIGEST_OVER


@dataclass(frozen=True)
class Due:
    """One reminder to send: an article, its owner, the kind and the date reminded of."""

    article_id: UUID
    owner_id: UUID
    kind: ReminderKind
    for_date: date


@dataclass(frozen=True)
class Plan:
    """How the run tells owners: single reminders, and the owners who get a digest instead.

    `digests` maps an owner to the day's counts per kind (earlier runs' reminders included).
    """

    singles: tuple[Due, ...]
    digests: Mapping[UUID, Mapping[ReminderKind, int]]


def plan(new: Iterable[Due], sent_today: Mapping[UUID, Mapping[ReminderKind, int]]) -> Plan:
    """Group the run's new reminders by owner: up to the threshold singly, above it a digest.

    `sent_today` counts what earlier runs today already reminded each owner of, so an owner
    whose reminders arrive over several runs is still counted for the whole day.
    """
    by_owner: dict[UUID, list[Due]] = defaultdict(list)
    for due in new:
        by_owner[due.owner_id].append(due)
    singles: list[Due] = []
    digests: dict[UUID, dict[ReminderKind, int]] = {}
    for owner, items in by_owner.items():
        earlier = Counter(sent_today.get(owner, {}))
        total = sum(earlier.values()) + len(items)
        if wants_digest(total):
            counts = earlier + Counter(due.kind for due in items)
            digests[owner] = {kind: counts.get(kind, 0) for kind in ReminderKind}
        else:
            singles.extend(items)
    return Plan(singles=tuple(singles), digests=digests)
