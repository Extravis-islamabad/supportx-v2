"""The ticket times behind contract service targets, registered by work_items (B8, D-229).

Lane B's contract service targets (placeholder 9014) measure each ticket linked to a contract
against the contract's calendar-hour targets, or against its SLA policy where the contract sets
none. Procurement can't import work_items (work_items → assets → procurement), so work_items
registers `ticket_times_for_contracts` here at import, as it registers the contract work reads
(`work_port.py`). Lane A's port (agreed with lane B, 29 Dec; rule 8):

`ticket_times_for_contracts(session, contract_ids, *, since, until)`
    → {contract_id: [TicketTimes, ...]}, every asked contract a key (empty: no tickets).

- The tickets linked to each contract (#1141's links, live ones only), **every type**: the caller
  keeps incidents and service requests. Created in the half-open window `[since, until)`, so a
  boundary ticket is never counted in two periods; tz-aware instants only.
- Left out: deleted tickets, and merged or converted ones (as `incident_counts_by_group`).
- A ticket linked to two contracts appears under both; the caller counts it once per vendor.
- Times and codes only, never a subject, a person or a requester.

The SLA fields (sla's TargetState, mirrored on the ticket): `*_sla_state` is `running`,
`warning` (running past its warning point), `paused`, `met`, `breached` (past due and still
open), `stopped` (closed or canceled before it was met) or None (no SLA). **A ticket met late
ends as `met`**: `*_breached` is True once the target was ever breached, so the outcome is
missed when the flag is set, met when the state is `met` and it is not, open while running,
warning or paused, and none when stopped or without an SLA.

`status_category` is the ticket's status meaning now: `open`, `paused`, `resolved`, `closed` or
`canceled`. How a ticket ended, as work_items stamps it:
- `ended_at`: `closed_at` when the category is `closed`; the last status change when it is
  `canceled` (the cancel itself: a canceled ticket never gets `closed_at`, and undoing the cancel
  moves it out of `canceled`); None otherwise.
- `ended_unresolved`: True when canceled, or when closed without a resolution before it (closing
  stamps `resolved_at` with the same instant as `closed_at` when it was unset, so a ticket never
  resolved before closing has `resolved_at == closed_at`; a rejected request is one). False
  otherwise, including a ticket resolved and then closed.
The caller judges a ticket at `ended_at` only when `ended_unresolved` is set, otherwise at
`resolved_at` (lane B's plan §3).

Without it registered, the measure fails closed (`vendor_scorecard_unavailable`), never zero.
"""

import uuid
from collections.abc import Awaitable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict


@dataclass(frozen=True, slots=True)
class TicketTimes:
    """One linked ticket's times and SLA codes, as work_items reads them."""

    id: uuid.UUID
    type: str
    created_at: datetime
    first_responded_at: datetime | None
    resolved_at: datetime | None
    status_category: str
    ended_at: datetime | None
    ended_unresolved: bool
    response_sla_state: str | None
    resolution_sla_state: str | None
    response_breached: bool
    resolution_breached: bool


class TicketTimesForContracts(Protocol):
    """work_items' `ticket_times_for_contracts`."""

    def __call__(
        self,
        session: AsyncSession,
        contract_ids: Sequence[uuid.UUID],
        *,
        since: datetime,
        until: datetime,
    ) -> Awaitable[Mapping[uuid.UUID, Sequence[TicketTimes]]]:
        """Each contract's linked tickets created in [since, until); every key answered."""
        ...


_TIMES: list[TicketTimesForContracts] = []


def register_ticket_times(times: TicketTimesForContracts) -> None:
    """Called by work_items at import (idempotent: the last registration wins)."""
    _TIMES[:] = [times]


def ticket_times() -> TicketTimesForContracts:
    """The registered read; fails closed without one."""
    if not _TIMES:
        raise Conflict(code="vendor_scorecard_unavailable")
    return _TIMES[0]


__all__ = [
    "TicketTimes",
    "TicketTimesForContracts",
    "register_ticket_times",
    "ticket_times",
]
