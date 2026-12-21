"""Contracts: statuses, terms and the rules every save keeps (WP-054 S1; parity 07 §32).

Pure domain code, no I/O.

* **status** changes only through named actions (MACHINE) or the daily expiry (`expires`): a
  draft is activated by hand; an active fixed-term contract becomes expired the day after its end
  date, at midnight in the tenant's time zone (REQ-CON-003 AC1); renewal (`renewed`) is S2's.
* a contract's **term** is fixed (an end date after its start) or open ended (no end date).
"""

from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

from app.shared.domain import StatusMachine

NAME_MAX = 200
# REQ-CON-002: a type's colour, one of a fixed palette that maps to the readable tag tones
# (packages/ui tones.ts, WCAG AA in every mode). Appendix A's seeds: maintenance blue, support
# teal, lease purple, warranty green, software orange (amber here).
TYPE_COLOURS = ("grey", "blue", "teal", "green", "amber", "red", "purple")
BUILT_IN_COLOURS = {
    "warranty": "green",
    "maintenance": "blue",
    "support": "teal",
    "lease": "purple",
    "rental": "purple",
    "software": "amber",
    "other": "grey",
}
TYPE_LANGUAGES = ("en", "ar", "ur")
TEXT_MAX = 10_000
# Item 44 (0280): a contract's terms and its clauses, rich text, cleaned HTML at most this long.
RICH_MAX = 50_000
REASON_MAX = 500
SITES_MAX = 50
COST_MAX = 10**12  # a sanity ceiling on numeric(14, 2)
DISPLAY_PREFIX = "CON"
EXPIRING_SOON_DAYS = 30  # the "expiring soon" view (a tenant setting with S2's notifications)


class ContractStatus(StrEnum):
    """A contract's fixed-meaning status (REQ-CON-003). Stored as a code; the UI shows a label."""

    DRAFT = "draft"
    ACTIVE = "active"
    EXPIRED = "expired"
    RENEWED = "renewed"
    CANCELED = "canceled"


class ContractTerm(StrEnum):
    """Fixed (a start and an end) or open ended (a start only)."""

    FIXED = "fixed"
    OPEN = "open"


class ContractItemKind(StrEnum):
    """What a contract covers (REQ-CON-004). Licences arrive with WP-052 (the coordinator, Q4)."""

    ASSET = "asset"
    CI = "ci"


class ContractAction(StrEnum):
    """ContractStatus actions, in the order the UI shows them."""

    ACTIVATE = "activate"
    CANCEL = "cancel"


MACHINE = StatusMachine(
    {
        ContractStatus.DRAFT: {
            ContractAction.ACTIVATE: ContractStatus.ACTIVE,
            ContractAction.CANCEL: ContractStatus.CANCELED,
        },
        ContractStatus.ACTIVE: {ContractAction.CANCEL: ContractStatus.CANCELED},
        ContractStatus.EXPIRED: {ContractAction.CANCEL: ContractStatus.CANCELED},
        ContractStatus.RENEWED: {},
        ContractStatus.CANCELED: {},
    },
    order=tuple(ContractAction),
)

# Actions that take a reason (kept in the history, shown on the History tab).
REASON_ACTIONS = frozenset({ContractAction.CANCEL})


@dataclass(frozen=True)
class Period:
    """The active period: a start, and an end for a fixed term (dates in the tenant's zone)."""

    term: str
    starts_on: date
    ends_on: date | None

    def problems(self) -> list[str]:
        """Rule codes this period breaks (empty when fine; REQ-CON-001 AC1)."""
        if self.term == ContractTerm.FIXED:
            if self.ends_on is None:
                return ["contract_end_required"]
            if self.ends_on <= self.starts_on:
                return ["contract_end_before_start"]
        elif self.ends_on is not None:
            return ["contract_open_term_has_end"]
        return []


def expires(status: str, period: Period, today: date) -> bool:
    """Whether the daily expiry moves this contract to expired on `today` (the tenant's date).

    An active fixed-term contract is expired once its end date has passed: on the day after it.
    """
    return (
        status == ContractStatus.ACTIVE
        and period.term == ContractTerm.FIXED
        and period.ends_on is not None
        and period.ends_on < today
    )


def expiring_soon(status: str, period: Period, today: date, days: int = EXPIRING_SOON_DAYS) -> bool:
    """Active, fixed term, and ending within `days` from `today` (the "expiring soon" view)."""
    return (
        status == ContractStatus.ACTIVE
        and period.term == ContractTerm.FIXED
        and period.ends_on is not None
        and today <= period.ends_on <= today + timedelta(days=days)
    )


def activate_problems(period: Period, *, vendor_active: bool) -> list[str]:
    """Why a draft cannot be activated now (empty when it can)."""
    problems = period.problems()
    if not vendor_active:
        problems.append("vendor_inactive")
    return problems


# --- renewal reminders and renewals (WP-065 B4; REQ-CON-006..008, D-230) ------------------------

DEFAULT_REMINDER_DAYS = (90, 60, 30, 7)  # D-230: the default, editable per contract
REMINDERS_MAX = 10
REMINDER_DAYS_MAX = 3650
NOTIFY_MAX = 10
RENEW_MONTHS_MAX = 120


def reminder_problems(days: list[int]) -> list[str]:
    """Why a contract's lead times are refused (whole days, positive, no repeats, a maximum)."""
    if not 1 <= len(days) <= REMINDERS_MAX:
        return ["contract_reminders_count"]
    if any(not 0 < d <= REMINDER_DAYS_MAX for d in days):
        return ["contract_reminder_days_range"]
    if len(set(days)) != len(days):
        return ["contract_reminder_days_repeat"]
    return []


def lead_times(days: list[int] | None) -> tuple[int, ...]:
    """A contract's lead times, longest first (the default when it set none)."""
    return tuple(sorted(days or DEFAULT_REMINDER_DAYS, reverse=True))


@dataclass(frozen=True)
class DueReminders:
    """The lead times reached by today.

    `send`: the one to send now; `passed`: the longer ones reached in the same step, recorded as
    passed over so nobody gets a flood.
    """

    send: int | None
    passed: tuple[int, ...]


def due_reminders(
    days: list[int] | None, ends_on: date, today: date, already: frozenset[int]
) -> DueReminders:
    """Which reminders to record now for a period ending `ends_on` (REQ-CON-006 AC1).

    A lead time `d` is reached once `ends_on - today <= d`. Of those reached and not yet
    recorded, the shortest is sent and the longer ones are passed over: a contract made 20
    days before its end gets its 30-day reminder, not 90, 60 and 30 at once.
    """
    left = (ends_on - today).days
    if left < 0:
        return DueReminders(None, ())
    reached = [d for d in lead_times(days) if left <= d and d not in already]
    if not reached:
        return DueReminders(None, ())
    shortest = min(reached)
    return DueReminders(shortest, tuple(d for d in reached if d != shortest))


def renewal_period(ends_on: date, months: int) -> tuple[date, date]:
    """The next period after `ends_on`: from the next day, `months` long (REQ-CON-008 AC1)."""
    starts = ends_on + timedelta(days=1)
    month = starts.month - 1 + months
    year = starts.year + month // 12
    month = month % 12 + 1
    day = min(starts.day, _days_in(year, month))
    return starts, date(year, month, day) - timedelta(days=1)


def _days_in(year: int, month: int) -> int:
    following = date(year + month // 12, month % 12 + 1, 1)
    return (following - timedelta(days=1)).day


RENEWABLE = frozenset({ContractStatus.ACTIVE, ContractStatus.EXPIRED})
