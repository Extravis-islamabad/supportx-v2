"""The ticket times behind contract service targets (B8, D-229; lane B's 9014).

Lane B measures each ticket linked to a contract against the contract's calendar-hour targets,
or its SLA policy where the contract sets none. This port answers from `work_item_contracts`
and `work_items` without anyone outside work_items reading them (CLAUDE.md rule e); its rules
are in procurement's `ticket_times_port.py`, where it is registered.

Two fixed statements per chunk, linear without planner statistics (#1053, as
`incident_counts_by_group`): the live links of the wanted contracts through the partial
`ix_wic_tenant_contract (tenant_id, contract_id, work_item_id)` index, bound as an array; then
the tickets they name by `id = ANY(...)`. Read in the caller's tenant session (RLS).
"""

import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime

from sqlalchemy import Uuid, bindparam, func, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.procurement import TicketTimes
from app.modules.work_items.domain.lifecycle import DefaultStatus, StatusCategory
from app.modules.work_items.infra.models import WorkItem, WorkItemContract

MAX_CONTRACTS = 10_000  # contract IDs in one call
CHUNK = 5_000  # contracts per link statement, and tickets per `id = ANY(...)` statement
_LEFT_OUT = (DefaultStatus.MERGED.value, DefaultStatus.CONVERTED.value)

EMPTY_WINDOW = "empty_window"
NAIVE_WINDOW = "naive_window"
TOO_MANY_CONTRACTS = "too_many_contracts"


class TimesRefused(ValueError):
    """A call the port refuses: a naive, empty or inverted window, or too many contracts."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _aware(moment: datetime) -> bool:
    return moment.tzinfo is not None and moment.tzinfo.utcoffset(moment) is not None


async def _links(
    session: AsyncSession, contracts: list[uuid.UUID]
) -> list[tuple[uuid.UUID, uuid.UUID]]:
    statement = select(WorkItemContract.contract_id, WorkItemContract.work_item_id).where(
        WorkItemContract.contract_id
        == func.any(bindparam("contracts", contracts, type_=ARRAY(Uuid))),
        WorkItemContract.deleted_at.is_(None),
    )
    return [(contract, item) for contract, item in await session.execute(statement)]


async def _tickets(
    session: AsyncSession, ids: list[uuid.UUID], since: datetime, until: datetime
) -> dict[uuid.UUID, TicketTimes]:
    statement = select(
        WorkItem.id,
        WorkItem.type,
        WorkItem.created_at,
        WorkItem.first_responded_at,
        WorkItem.resolved_at,
        WorkItem.closed_at,
        WorkItem.status_category,
        WorkItem.status_changed_at,
        WorkItem.first_response_sla_state,
        WorkItem.resolution_sla_state,
        WorkItem.first_response_breached,
        WorkItem.resolution_breached,
    ).where(
        WorkItem.id == func.any(bindparam("ids", ids, type_=ARRAY(Uuid))),
        WorkItem.deleted_at.is_(None),
        WorkItem.status.not_in(_LEFT_OUT),
        WorkItem.created_at >= since,
        WorkItem.created_at < until,
    )
    found: dict[uuid.UUID, TicketTimes] = {}
    for row in await session.execute(statement):
        ended_at, unresolved = _ended(
            row.status_category, row.closed_at, row.status_changed_at, row.resolved_at
        )
        found[row.id] = TicketTimes(
            id=row.id,
            type=row.type,
            created_at=row.created_at,
            first_responded_at=row.first_responded_at,
            resolved_at=row.resolved_at,
            status_category=row.status_category,
            ended_at=ended_at,
            ended_unresolved=unresolved,
            response_sla_state=row.first_response_sla_state,
            resolution_sla_state=row.resolution_sla_state,
            response_breached=bool(row.first_response_breached),
            resolution_breached=bool(row.resolution_breached),
        )
    return found


def _ended(
    category: str,
    closed_at: datetime | None,
    status_changed_at: datetime,
    resolved_at: datetime | None,
) -> tuple[datetime | None, bool]:
    """When the ticket ended and whether unresolved (the rules in `ticket_times_port.py`).

    Closing stamps `resolved_at = closed_at` (one `now`) when it was unset, so equal stamps mean
    no resolution before the close; a missing `resolved_at` is taken the same way.
    """
    if category == StatusCategory.CANCELED:
        return status_changed_at, True
    if category == StatusCategory.CLOSED:
        return closed_at, resolved_at is None or resolved_at == closed_at
    return None, False


async def ticket_times_for_contracts(
    session: AsyncSession,
    contract_ids: Sequence[uuid.UUID],
    *,
    since: datetime,
    until: datetime,
) -> Mapping[uuid.UUID, Sequence[TicketTimes]]:
    """Each contract's live-linked tickets created in [since, until), every asked one a key.

    Raises TimesRefused (a ValueError) for a naive, empty or inverted window, or more than
    MAX_CONTRACTS contracts. Each contract's tickets come in creation order.
    """
    if not (_aware(since) and _aware(until)):
        raise TimesRefused(NAIVE_WINDOW)
    if since >= until:
        raise TimesRefused(EMPTY_WINDOW)
    wanted = list(dict.fromkeys(contract_ids))
    if len(wanted) > MAX_CONTRACTS:
        raise TimesRefused(TOO_MANY_CONTRACTS)
    links: list[tuple[uuid.UUID, uuid.UUID]] = []
    for start in range(0, len(wanted), CHUNK):
        links += await _links(session, wanted[start : start + CHUNK])
    items = list(dict.fromkeys(item for _, item in links))
    found: dict[uuid.UUID, TicketTimes] = {}
    for start in range(0, len(items), CHUNK):
        found.update(await _tickets(session, items[start : start + CHUNK], since, until))
    result: dict[uuid.UUID, list[TicketTimes]] = {contract: [] for contract in wanted}
    for contract, item in links:
        if (ticket := found.get(item)) is not None:
            result[contract].append(ticket)
    for tickets in result.values():
        tickets.sort(key=lambda t: (t.created_at, t.id))
    return result
