"""Worklog minutes on work items, for other modules' measures (WP-065 B6; REQ-CON-009 AC1).

Lane B's contract entitlements count the hours spent on the work items linked to a contract
line ("2 hours on an incident linked to a 40-hour support contract leave 38"). This port answers
that from `work_item_worklogs` without anyone outside work_items reading it (CLAUDE.md rule e).
It returns numbers only (never the owner, the cost rate or the technician cost), so the caller's
own service checks the rights for its measure. Read in the caller's tenant session (RLS).

What counts (agreed with lane C, 2026-12-24):
- the worklog's own `minutes` (1 to 10,080, always agreeing with its start and end,
  domain/parts.py), summed; never recomputed from the timestamps;
- worklogs not deleted and not drafts (a draft is a running timer saved when its record was
  resolved or closed, not yet confirmed time), on work items not deleted;
- **a worklog counts whole in the window its `started_at` falls in**, half-open
  `[since, until)`: never split at a window's edge, never counted in two windows;
- all time by default; `billable_only=True` counts billable time only (0147, REQ-INC-068).
  REQ-CON-009 counts all time spent under a contract, so B6 calls it with the default.

The window takes timezone-aware instants only: a bare date is ambiguous across the tenant's
time zone, so the caller turns its period into instants. Two fixed statements per chunk of IDs
(never a join the planner could misjudge without statistics, #1053): the worklogs by
`work_item_id = ANY(...)` through `ix_wiw_tenant_item_start`, then which of those work items are
live, by `id = ANY(...)`.
"""

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import bindparam, func, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.types import Uuid

from app.modules.work_items.infra.models import WorkItem, WorkItemWorklog

MAX_ITEMS = 100_000  # work item IDs in one call
CHUNK = 5_000  # IDs per statement

EMPTY_WINDOW = "empty_window"
NAIVE_WINDOW = "naive_window"
TOO_MANY_ITEMS = "too_many_items"


class MinutesRefused(ValueError):
    """A call the port refuses: a naive, empty or inverted window, or too many IDs."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _aware(moment: datetime) -> bool:
    return moment.tzinfo is not None and moment.tzinfo.utcoffset(moment) is not None


async def _summed(
    session: AsyncSession,
    ids: list[uuid.UUID],
    since: datetime,
    until: datetime,
    *,
    billable_only: bool,
) -> dict[uuid.UUID, int]:
    statement = (
        select(WorkItemWorklog.work_item_id, func.sum(WorkItemWorklog.minutes))
        .where(
            WorkItemWorklog.work_item_id == func.any(bindparam("ids", ids, type_=ARRAY(Uuid))),
            WorkItemWorklog.deleted_at.is_(None),
            WorkItemWorklog.draft.is_(False),
            WorkItemWorklog.started_at >= since,
            WorkItemWorklog.started_at < until,
        )
        .group_by(WorkItemWorklog.work_item_id)
    )
    if billable_only:
        statement = statement.where(WorkItemWorklog.billable.is_(True))
    return {item: int(total) for item, total in await session.execute(statement)}


async def _live(session: AsyncSession, ids: list[uuid.UUID]) -> set[uuid.UUID]:
    rows = await session.scalars(
        select(WorkItem.id).where(
            WorkItem.id == func.any(bindparam("live_ids", ids, type_=ARRAY(Uuid))),
            WorkItem.deleted_at.is_(None),
        )
    )
    return set(rows)


async def worklog_minutes(
    session: AsyncSession,
    work_item_ids: Sequence[uuid.UUID],
    since: datetime,
    until: datetime,
    *,
    billable_only: bool = False,
) -> dict[uuid.UUID, int]:
    """Minutes logged on each work item with `started_at` in `[since, until)`.

    Every requested ID is in the answer (0 when none, deleted or another tenant's). Raises
    MinutesRefused (a ValueError) for a naive, empty or inverted window, or more than MAX_ITEMS
    distinct IDs.
    """
    if not (_aware(since) and _aware(until)):
        raise MinutesRefused(NAIVE_WINDOW)
    if until <= since:
        raise MinutesRefused(EMPTY_WINDOW)
    unique = list(dict.fromkeys(work_item_ids))
    if len(unique) > MAX_ITEMS:
        raise MinutesRefused(TOO_MANY_ITEMS)
    found = dict.fromkeys(unique, 0)
    for start in range(0, len(unique), CHUNK):
        chunk = unique[start : start + CHUNK]
        summed = await _summed(session, chunk, since, until, billable_only=billable_only)
        if not summed:
            continue
        live = await _live(session, list(summed))
        for item, minutes in summed.items():
            if item in live:
                found[item] = minutes
    return found


__all__ = ["CHUNK", "MAX_ITEMS", "MinutesRefused", "worklog_minutes"]
