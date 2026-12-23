"""The portal home's summary of the person's own work (WP-032 D1; REQ-PRT-002).

Their own open requests (incidents and service requests they raised or that are for them) by
the status they are told, the approvals waiting for them, and their open tasks. Counts only:
the lists stay on their own pages. Each "My requests" tab's open count is counted as that tab
lists it (the viewer's whole reach), so a tile never says 3 over a tab that shows none (G1).
The home refetches it on the person's channels, so it moves within a second of a technician's
change (AC1).
"""

import uuid
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, Row, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity_access import Subject
from app.modules.work_items.domain.lifecycle import StatusCategory
from app.modules.work_items.domain.parts import TaskStatus
from app.modules.work_items.domain.portal import PortalStatus, Viewer, portal_status
from app.modules.work_items.domain.types import INCIDENT, SERVICE_REQUEST, WorkItemType
from app.modules.work_items.infra.models import WorkItem, WorkItemApproval, WorkItemTask
from app.modules.work_items.service import approvals
from app.modules.work_items.service.may_approve import may_approve
from app.modules.work_items.service.portal import OPEN_CATEGORIES
from app.modules.work_items.service.portal_access import reach_predicate, viewer
from app.modules.work_items.service.portal_inbox import PAGE, count_waiting


@dataclass(frozen=True)
class PortalSummary:
    """Counts for the home page."""

    open_by_status: dict[PortalStatus, int]
    approvals: int
    approvals_capped: bool  # more wait than the inbox's first page shows
    tasks: int
    # Per "My requests" tab, by status: the same rows the tab's open list shows.
    open_by_type: dict[str, dict[PortalStatus, int]]
    # G2 (Haider, 12-15): the Approvals entry shows for people who approve (may_approve) or
    # decided something lately (decided_recently, the inbox's "recently decided" window).
    may_approve: bool
    decided_recently: int
    # R-04 (Haider 12-17): open records in the tabs' reach due in the next DUE_SOON_DAYS days,
    # by the due date the requester is shown (D-241); already late ones are not "due soon".
    due_soon: int = 0


DUE_SOON_DAYS = 7


def _mine(user_id: uuid.UUID) -> ColumnElement[bool]:
    return or_(WorkItem.requester_id == user_id, WorkItem.on_behalf_of_id == user_id)


async def summary(session: AsyncSession, subject: Subject) -> PortalSummary:
    """The signed-in person's own open requests, pending approvals and open tasks."""
    rows = await session.execute(
        select(WorkItem.status, WorkItem.status_category, func.count())
        .where(
            _mine(subject.user_id),
            WorkItem.type.in_([INCIDENT.code.value, SERVICE_REQUEST.code.value]),
            WorkItem.status_category.in_([c.value for c in OPEN_CATEGORIES]),
            WorkItem.deleted_at.is_(None),
        )
        .group_by(WorkItem.status, WorkItem.status_category)
    )
    by = _by_status(rows.all())
    # One list for the inbox, the tile and the badge (Haider 12-16): never a parallel count.
    waiting = await count_waiting(session, subject)
    tasks = await session.scalar(
        select(func.count())
        .select_from(WorkItemTask)
        .join(WorkItem, WorkItem.id == WorkItemTask.work_item_id)
        .where(
            WorkItemTask.owner_id == subject.user_id,
            WorkItemTask.status.in_([TaskStatus.OPEN.value, TaskStatus.IN_PROGRESS.value]),
            WorkItemTask.deleted_at.is_(None),
            WorkItem.deleted_at.is_(None),
        )
    )
    seen_by = await viewer(session, subject)
    by_type = {
        wtype.code.value: await _open_as_listed(session, seen_by, wtype)
        for wtype in (INCIDENT, SERVICE_REQUEST)
    }
    now = datetime.now(UTC)
    due_soon = await session.scalar(
        select(func.count()).where(
            WorkItem.type.in_([INCIDENT.code.value, SERVICE_REQUEST.code.value]),
            WorkItem.deleted_at.is_(None),
            reach_predicate(seen_by),
            WorkItem.status_category.in_([c.value for c in OPEN_CATEGORIES]),
            WorkItem.resolution_due_at >= now,
            WorkItem.resolution_due_at < now + timedelta(days=DUE_SOON_DAYS),
        )
    )
    since = now - timedelta(days=approvals.DECIDED_DAYS)
    decided = await session.scalar(
        select(func.count())
        .select_from(WorkItemApproval)
        .where(
            WorkItemApproval.decided_by == subject.user_id,
            WorkItemApproval.decided_at >= since,
            WorkItemApproval.deleted_at.is_(None),
        )
    )
    return PortalSummary(
        open_by_status=by,
        approvals=waiting,
        approvals_capped=waiting > PAGE,
        tasks=int(tasks or 0),
        open_by_type=by_type,
        may_approve=await may_approve(session, subject),
        decided_recently=int(decided or 0),
        due_soon=int(due_soon or 0),
    )


async def _open_as_listed(
    session: AsyncSession, seen_by: Viewer, wtype: WorkItemType
) -> dict[PortalStatus, int]:
    """Open records of one type by portal status, with the tab's own filter (list_records)."""
    rows = await session.execute(
        select(WorkItem.status, WorkItem.status_category, func.count())
        .where(
            WorkItem.type == wtype.code,
            WorkItem.deleted_at.is_(None),
            reach_predicate(seen_by),
            WorkItem.status_category.in_([c.value for c in OPEN_CATEGORIES]),
        )
        .group_by(WorkItem.status, WorkItem.status_category)
    )
    return _by_status(rows.all())


def _by_status(rows: Sequence[Row[str, str, int]]) -> dict[PortalStatus, int]:
    """Counts per (status, category) folded into the statuses a requester is told."""
    by: Counter[PortalStatus] = Counter()
    for code, category, n in rows:
        by[portal_status(code, StatusCategory(category))] += n
    return dict(by)


__all__ = ["DUE_SOON_DAYS", "PortalSummary", "summary"]
