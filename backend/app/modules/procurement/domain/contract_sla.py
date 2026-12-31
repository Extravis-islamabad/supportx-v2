"""Contract service targets: is a linked ticket within its contract's targets? Pure, no I/O.

B8 (D-229, Haider 28 Dec): a contract may set a response target and a resolution target in
**calendar hours** (the clock never pauses for working hours, holidays or on-hold). Each ticket
linked to the contract is measured twice, once per measure, and each measure separately:

- against the contract's target for that measure when one is set (basis `contract`);
- otherwise against the ticket's SLA policy outcome (basis `policy`);
- with neither, the ticket is left out of that measure.

Calendar hours, contract basis (`contract_outcome`):
- Done (responded or resolved) by the deadline → met; done after it → missed.
- Not done: missed once `now` is past the deadline (an ignored ticket counts at once), else open.
- Response: a ticket resolved with no response counts as responded at resolution, as the SLA
  clock's "met at resolution" does (sla MetHow.AT_RESOLUTION).
- Ended without a resolution first (canceled, or closed unresolved; a request rejected at
  approval is one): judged at `ended_at`. Past the deadline by then → missed, else left out,
  as the policy's `stopped`. A response made before the end still counts by its own time.

SLA policy basis (`policy_outcome`), from sla's TargetState as the ticket mirrors it. A ticket
met late ends as `met`, so the sticky `breached` flag decides a miss:
- breached flag (or state) → missed; `met` → met; `running`, `warning`, `paused` → open;
- `stopped` (ended unresolved, or the policy no longer sets that target) or no SLA → left out.

Counting (`tally`): only incidents and service requests; open tickets stay out of the share; a
ticket under two contracts counts once, against the stricter target the contracts set for that
measure (the policy when neither sets one). The share is None with nothing measured, shown as
"No tickets measured", never 0% or 100%.
"""

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Any

TARGET_MIN_HOURS = 1
TARGET_MAX_HOURS = 8760  # one year
MEASURED_TYPES = frozenset({"incident", "service_request"})


class Measure(StrEnum):
    """What is measured: the first response, or the resolution."""

    RESPONSE = "response"
    RESOLUTION = "resolution"


class Outcome(StrEnum):
    """How a ticket stands against a target."""

    MET = "met"
    MISSED = "missed"
    OPEN = "open"


class Basis(StrEnum):
    """What a ticket was measured against."""

    CONTRACT = "contract"
    POLICY = "policy"


@dataclass(frozen=True, slots=True)
class TicketClock:
    """What the measure reads of a linked ticket: work_items' TicketTimes, mapped by the service."""

    id: uuid.UUID
    type: str
    created_at: datetime
    first_responded_at: datetime | None
    resolved_at: datetime | None
    ended_at: datetime | None
    ended_unresolved: bool
    response_sla_state: str | None
    resolution_sla_state: str | None
    response_breached: bool
    resolution_breached: bool


@dataclass(frozen=True)
class Targets:
    """A contract's two targets in calendar hours; None means the contract sets none."""

    response_hours: int | None = None
    resolution_hours: int | None = None

    def hours(self, measure: Measure) -> int | None:
        """The target for one measure."""
        return self.response_hours if measure is Measure.RESPONSE else self.resolution_hours


def target_problems(
    response_hours: int | None, resolution_hours: int | None
) -> list[tuple[str, str, dict[str, Any]]]:
    """Field problems for a contract's targets (rule d: RFC 9457 field errors).

    Each is empty or a whole number of hours from 1 to 8,760; response never after resolution.
    """
    problems: list[tuple[str, str, dict[str, Any]]] = []
    for name, hours in (
        ("response_target_hours", response_hours),
        ("resolution_target_hours", resolution_hours),
    ):
        if hours is not None and not TARGET_MIN_HOURS <= hours <= TARGET_MAX_HOURS:
            problems.append(
                (name, "contract_target_range", {"min": TARGET_MIN_HOURS, "max": TARGET_MAX_HOURS})
            )
    if (
        not problems
        and response_hours is not None
        and resolution_hours is not None
        and response_hours > resolution_hours
    ):
        problems.append(("response_target_hours", "contract_targets_order", {}))
    return problems


def contract_outcome(
    ticket: TicketClock, measure: Measure, target_hours: int, now: datetime
) -> Outcome | None:
    """The ticket against a contract target in calendar hours; None = left out."""
    deadline = ticket.created_at + timedelta(hours=target_hours)
    ended = ticket.ended_at or now
    responded = ticket.first_responded_at
    if (
        measure is Measure.RESPONSE
        and responded is not None
        and (not ticket.ended_unresolved or responded <= ended)
    ):
        return Outcome.MET if responded <= deadline else Outcome.MISSED
    if ticket.ended_unresolved:
        # Closing fills resolved_at with the closing instant, so it's no resolution here.
        return Outcome.MISSED if ended > deadline else None
    done = ticket.resolved_at  # for response: no response yet, so resolution stands in
    if done is not None:
        return Outcome.MET if done <= deadline else Outcome.MISSED
    return Outcome.MISSED if now > deadline else Outcome.OPEN


_OPEN_STATES = frozenset({"running", "warning", "paused"})


def policy_outcome(state: str | None, *, breached: bool) -> Outcome | None:
    """The ticket's SLA policy outcome for one target; None = left out."""
    if breached or state == "breached":
        return Outcome.MISSED
    if state == "met":
        return Outcome.MET
    if state in _OPEN_STATES:
        return Outcome.OPEN
    return None  # stopped, no SLA, or a state this code doesn't know


def measure(
    ticket: TicketClock, what: Measure, target_hours: int | None, now: datetime
) -> tuple[Outcome, Basis] | None:
    """One measure for one ticket: the contract's target if set, else its SLA policy."""
    if target_hours is not None:
        outcome = contract_outcome(ticket, what, target_hours, now)
        return None if outcome is None else (outcome, Basis.CONTRACT)
    if what is Measure.RESPONSE:
        outcome = policy_outcome(ticket.response_sla_state, breached=ticket.response_breached)
    else:
        outcome = policy_outcome(ticket.resolution_sla_state, breached=ticket.resolution_breached)
    return None if outcome is None else (outcome, Basis.POLICY)


def stricter(targets: Sequence[Targets]) -> Targets:
    """The strictest target each measure has across contracts (None where none sets one)."""
    response = [t.response_hours for t in targets if t.response_hours is not None]
    resolution = [t.resolution_hours for t in targets if t.resolution_hours is not None]
    return Targets(min(response, default=None), min(resolution, default=None))


@dataclass
class Tally:
    """One measure's counts: met, missed and open per basis, and how many were left out."""

    met: dict[Basis, int] = field(default_factory=lambda: dict.fromkeys(Basis, 0))
    missed: dict[Basis, int] = field(default_factory=lambda: dict.fromkeys(Basis, 0))
    open: dict[Basis, int] = field(default_factory=lambda: dict.fromkeys(Basis, 0))
    left_out: int = 0

    def add(self, result: tuple[Outcome, Basis] | None) -> None:
        """Count one ticket's result."""
        if result is None:
            self.left_out += 1
            return
        outcome, basis = result
        bucket = {Outcome.MET: self.met, Outcome.MISSED: self.missed, Outcome.OPEN: self.open}
        bucket[outcome][basis] += 1

    def measured(self, basis: Basis) -> int:
        """Tickets decided (met or missed) on one basis: the "N by …" counts."""
        return self.met[basis] + self.missed[basis]

    @property
    def share(self) -> Decimal | None:
        """Per cent met of those decided, one decimal; None when none were decided."""
        met = sum(self.met.values())
        decided = met + sum(self.missed.values())
        if decided == 0:
            return None
        return (Decimal(100 * met) / decided).quantize(Decimal("0.1"), ROUND_HALF_UP)


def tally(linked: Iterable[tuple[TicketClock, Targets]], now: datetime) -> dict[Measure, Tally]:
    """Both measures over linked tickets, each ticket once against the stricter targets.

    `linked` is every (ticket, contract targets) link; a ticket under two contracts appears
    twice and is counted once. Other ticket types are skipped, not left out.
    """
    tickets: dict[uuid.UUID, TicketClock] = {}
    targets: dict[uuid.UUID, list[Targets]] = {}
    for ticket, contract in linked:
        if ticket.type not in MEASURED_TYPES:
            continue
        tickets.setdefault(ticket.id, ticket)
        targets.setdefault(ticket.id, []).append(contract)
    result = {what: Tally() for what in Measure}
    for ticket_id, ticket in tickets.items():
        strictest = stricter(targets[ticket_id])
        for what in Measure:
            result[what].add(measure(ticket, what, strictest.hours(what), now))
    return result


__all__ = [
    "MEASURED_TYPES",
    "TARGET_MAX_HOURS",
    "TARGET_MIN_HOURS",
    "Basis",
    "Measure",
    "Outcome",
    "Tally",
    "Targets",
    "TicketClock",
    "contract_outcome",
    "measure",
    "policy_outcome",
    "stricter",
    "tally",
    "target_problems",
]
