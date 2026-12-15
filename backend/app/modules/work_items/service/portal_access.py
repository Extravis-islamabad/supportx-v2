"""The portal's read rule (§11.2): who reads a record on the requester's side.

One place for the portal's record GET (`portal.get_record`) and its live channel
(`realtime._portal_channel`, QA 12-13 R4-1). Kept apart from `portal` so the realtime routes can
import it without the portal's own dependencies (the work item service and, through it, other
modules), which would widen the tests a change selects (tests/test_test_select.py).
"""

import uuid
from dataclasses import dataclass, replace

from sqlalchemy import ColumnElement, Select, false, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity_access import Subject, direct_reports, person_placement
from app.modules.work_items.domain.portal import PortalReach, Viewer
from app.modules.work_items.domain.types import (
    SERVICE_REQUEST,
    TYPES,
    WorkItemType,
    WorkItemTypeCode,
)
from app.modules.work_items.infra.models import WorkItem
from app.modules.work_items.service.named_approvers import is_named_approver

VIEW = "requests.view"
VIEW_DEPARTMENT = "work_items.view_department"
VIEW_REPORTS = "work_items.view_reports"


def _scopes(subject: Subject, permission: str) -> set[str]:
    return {grant.scope for grant in subject.grants.get(permission, ())}


async def viewer(session: AsyncSession, subject: Subject) -> Viewer:
    """The signed-in person's portal reach (the one place D2 is decided)."""
    reach = {PortalReach.OWN}
    departments: frozenset[uuid.UUID] = frozenset()
    sites: frozenset[uuid.UUID] = frozenset()
    reports: frozenset[uuid.UUID] = frozenset()
    view = _scopes(subject, VIEW)
    if "all" in view:
        reach.add(PortalReach.ALL)
    placement = await person_placement(session, subject.user_id)
    # The person's own site (as a requester), not the sites of their support groups.
    if "site" in view and placement.site_id is not None:
        reach.add(PortalReach.SITE)
        sites = frozenset({placement.site_id})
    if subject.holds(VIEW_DEPARTMENT) and placement.department_id is not None:
        reach.add(PortalReach.DEPARTMENT)
        departments = frozenset({placement.department_id})
    if subject.holds(VIEW_REPORTS):
        found = await direct_reports(session, subject.user_id)
        if found:
            reach.add(PortalReach.REPORTS)
            reports = frozenset(found)
    return Viewer(subject.user_id, frozenset(reach), departments, sites, reports)


def _people(ids: frozenset[uuid.UUID]) -> ColumnElement[bool]:
    return or_(WorkItem.requester_id.in_(ids), WorkItem.on_behalf_of_id.in_(ids))


def reach_predicate(viewer: Viewer, only: PortalReach | None = None) -> ColumnElement[bool]:
    """SQL for the records the viewer sees: all of their reach, or `only` one (a filter).

    The same rules as `domain.portal.reaches`, which the tests hold this to.
    """
    wanted = viewer.reach if only is None else viewer.reach & {only}
    if PortalReach.ALL in wanted:
        return WorkItem.id.is_not(None)
    parts: list[ColumnElement[bool]] = []
    if PortalReach.OWN in wanted:
        parts.append(_people(frozenset({viewer.user_id})))
    if PortalReach.REPORTS in wanted and viewer.report_ids:
        parts.append(_people(viewer.report_ids))
    if PortalReach.DEPARTMENT in wanted and viewer.department_ids:
        parts.append(WorkItem.department_id.in_(viewer.department_ids))
    if PortalReach.SITE in wanted and viewer.site_ids:
        parts.append(WorkItem.site_id.in_(viewer.site_ids))
    return or_(*parts) if parts else false()


def _base(wtype: WorkItemType) -> Select[WorkItem]:
    return select(WorkItem).where(WorkItem.type == wtype.code, WorkItem.deleted_at.is_(None))


async def _as_approver(
    session: AsyncSession, subject: Subject, record_id: uuid.UUID
) -> WorkItem | None:
    """The request when the person is named on one of its approvals (QA10-P2-06), else None."""
    if not await is_named_approver(session, subject.user_id, record_id):
        return None
    return await session.scalar(_base(SERVICE_REQUEST).where(WorkItem.id == record_id))


@dataclass(frozen=True)
class Readable:
    """A record the portal lets this person read, and how (the one read rule, §11.2)."""

    record: WorkItem
    seen_by: Viewer
    # Read only because the person is named on one of its approvals (QA10-P2-06).
    as_approver: bool
    # Read only through reach `all` (staff): they follow the record's own channel, never the
    # requester's side (WP-028 D4), so the portal channel refuses them (QA 12-13 R4-1, option a).
    only_all: bool = False


async def readable(
    session: AsyncSession, subject: Subject, record_id: uuid.UUID, wtype: WorkItemType
) -> Readable | None:
    """The portal's read rule: the viewer's reach, else (a request) a named approver; else None.

    The record's GET and its live channel both ask here, so whoever may read a record in the
    portal also hears it change, and nobody else (QA 12-13 R4-1).
    """
    seen_by = await viewer(session, subject)
    # The requester-side reaches first (own, reports, department, site), then a named approver,
    # then `all`, so the caller learns when only `all` reached it.
    side = replace(seen_by, reach=seen_by.reach - {PortalReach.ALL})
    record = await session.scalar(
        _base(wtype).where(WorkItem.id == record_id, reach_predicate(side))
    )
    if record is not None:
        return Readable(record, seen_by, as_approver=False)
    if wtype is SERVICE_REQUEST:
        record = await _as_approver(session, subject, record_id)
        if record is not None:
            return Readable(record, seen_by, as_approver=True)
    if PortalReach.ALL in seen_by.reach:
        record = await session.scalar(_base(wtype).where(WorkItem.id == record_id))
        if record is not None:
            return Readable(record, seen_by, as_approver=False, only_all=True)
    return None


async def hears(session: AsyncSession, subject: Subject, record_id: uuid.UUID) -> bool:
    """Whether the person follows the record on the portal's channel, whatever its type.

    Whoever the read rule lets read it on the requester's side (their own, their reports',
    department's or site's, or as a named approver), never through reach `all` alone (staff stay
    on the record channel, WP-028 D4; the coordinator's option a, QA 12-13 R4-1).
    """
    kind = await session.scalar(
        select(WorkItem.type).where(WorkItem.id == record_id, WorkItem.deleted_at.is_(None))
    )
    wtype = TYPES.get(WorkItemTypeCode(kind)) if kind else None
    if wtype is None:
        return False
    found = await readable(session, subject, record_id, wtype)
    return found is not None and not found.only_all
