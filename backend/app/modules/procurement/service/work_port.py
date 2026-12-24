"""Work items' reads that contract lines need, registered by work_items (WP-065 B6).

Procurement can't import work_items (work_items → assets → procurement), so work_items registers
these two at import (`work_items/service/procurement_port.py`), as it registers the approvals
engine (ADR-060). Both are lane C's ports (rule 8, 2026-12-24); their rules are theirs:

- `worklog_minutes(session, ids, since, until)`: minutes per work item, whole in the window the
  worklog's start falls in, tz-aware instants only, not drafts or deleted;
- `visible_incidents(session, subject, ids)`: {id: (display ID, subject or None)} of the
  incidents the person may open, at most 1,000 IDs a call; only visible IDs are keys.

Without them registered, contract line usage fails closed (`contract_work_unavailable`), never
reading as zero.
"""

import uuid
from collections.abc import Awaitable, Sequence
from datetime import datetime
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict
from app.modules.identity_access import Subject


class WorklogMinutes(Protocol):
    """work_items' `worklog_minutes`."""

    def __call__(
        self,
        session: AsyncSession,
        work_item_ids: Sequence[uuid.UUID],
        since: datetime,
        until: datetime,
    ) -> Awaitable[dict[uuid.UUID, int]]:
        """Minutes logged on each work item with its start in [since, until)."""
        ...


class VisibleIncidents(Protocol):
    """work_items' `visible_incidents`."""

    def __call__(
        self, session: AsyncSession, subject: Subject, ids: Sequence[uuid.UUID]
    ) -> Awaitable[dict[uuid.UUID, tuple[str, str | None]]]:
        """The incidents among `ids` the person may open, named."""
        ...


_MINUTES: list[WorklogMinutes] = []
_VISIBLE: list[VisibleIncidents] = []


def register_contract_work(minutes: WorklogMinutes, visible: VisibleIncidents) -> None:
    """Called by work_items at import (idempotent: the last registration wins)."""
    _MINUTES[:] = [minutes]
    _VISIBLE[:] = [visible]


def worklog_minutes() -> WorklogMinutes:
    """The registered minutes read; fails closed without one."""
    if not _MINUTES:
        raise Conflict(code="contract_work_unavailable")
    return _MINUTES[0]


def visible_incidents() -> VisibleIncidents:
    """The registered visibility read; fails closed without one."""
    if not _VISIBLE:
        raise Conflict(code="contract_work_unavailable")
    return _VISIBLE[0]


__all__ = [
    "VisibleIncidents",
    "WorklogMinutes",
    "register_contract_work",
    "visible_incidents",
    "worklog_minutes",
]
