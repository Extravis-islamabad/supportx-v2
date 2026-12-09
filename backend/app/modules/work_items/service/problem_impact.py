"""A problem's impact and evidence from the incidents it causes (WP-044b; REQ-PRB-032, -033).

Counted only over the caused incidents the subject may see, so the figures never leak a record
they could not open. `partial` says some caused incidents were left out, so the screen shows
"from the incidents you can see" instead of presenting a smaller number as the whole.
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import Select, distinct, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity_access import Subject
from app.modules.work_items.domain.lifecycle import FINAL_CATEGORIES, StatusCategory
from app.modules.work_items.domain.parts import LinkKind
from app.modules.work_items.domain.types import INCIDENT
from app.modules.work_items.infra.models import WorkItem, WorkItemLink, WorkItemWorklog
from app.modules.work_items.service import problems
from app.modules.work_items.service import work_items as items

_DONE = (StatusCategory.RESOLVED.value, *(c.value for c in FINAL_CATEGORIES))


@dataclass(frozen=True)
class Impact:
    """Counts over the visible caused incidents."""

    incidents: int
    open_incidents: int
    by_priority: dict[str, int]
    by_site: dict[uuid.UUID | None, int]
    people: int  # distinct requesters (and those they raised it for)
    minutes: int  # time logged on those incidents
    open_seconds: int  # total time they were open (until resolved, or until now)
    weekly: list[tuple[datetime, int]]  # reported per week (UTC, from Monday), every one of the
    # last TREND_WEEKS weeks, oldest first, zero when none
    partial: bool
    # REQ-PRB-073 AC2: around the resolution, BEFORE_AFTER_WEEKS weeks either side; empty until
    # the problem is resolved. (offset, start, count): -4..-1 before, 1..4 after.
    around_fix: list[tuple[int, datetime, int]] = field(default_factory=list)


TREND_WEEKS = 8
BEFORE_AFTER_WEEKS = 4


def around(resolved_at: datetime) -> list[tuple[int, datetime]]:
    """The weeks either side of a fix (REQ-PRB-073 AC2), oldest first: (offset, start).

    Seven-day windows from the resolution moment itself, not calendar weeks, so "the week
    before" and "the week after" are equally long whatever day the fix landed.
    """
    week = timedelta(weeks=1)
    before = [(-n, resolved_at - n * week) for n in range(BEFORE_AFTER_WEEKS, 0, -1)]
    after = [(n, resolved_at + (n - 1) * week) for n in range(1, BEFORE_AFTER_WEEKS + 1)]
    return before + after


def _last_weeks(now: datetime) -> list[datetime]:
    """The Monday 00:00 UTC of the last TREND_WEEKS weeks, oldest first (this week last)."""
    monday = (now - timedelta(days=now.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return [monday - timedelta(weeks=n) for n in range(TREND_WEEKS - 1, -1, -1)]


def _caused(problem_id: uuid.UUID) -> Select[uuid.UUID]:
    """The incidents the problem causes (live links)."""
    return select(WorkItemLink.source_id).where(
        WorkItemLink.target_id == problem_id,
        WorkItemLink.kind == LinkKind.CAUSED_BY.value,
        WorkItemLink.deleted_at.is_(None),
    )


async def impact(session: AsyncSession, subject: Subject, problem_id: uuid.UUID) -> Impact:
    """The problem's impact (404 when the subject may not see the problem)."""
    problem = await problems.problem_of(session, subject, problem_id)
    caused = _caused(problem_id)
    visible = items.staff_rows(subject, INCIDENT).where(WorkItem.id.in_(caused)).subquery("visible")
    all_caused = await session.scalar(
        select(func.count())
        .select_from(WorkItem)
        .where(WorkItem.id.in_(caused), WorkItem.deleted_at.is_(None))
    )
    priorities: dict[str, int] = {}
    for priority, count in await session.execute(
        select(visible.c.priority, func.count()).group_by(visible.c.priority)
    ):
        priorities[str(priority)] = int(count)
    sites: dict[uuid.UUID | None, int] = {}
    for site_id, count in await session.execute(
        select(visible.c.site_id, func.count()).group_by(visible.c.site_id)
    ):
        sites[site_id] = int(count)
    open_count = await session.scalar(
        select(func.count()).select_from(visible).where(visible.c.status_category.not_in(_DONE))
    )
    requesters = select(visible.c.requester_id.label("person")).union(
        select(visible.c.on_behalf_of_id).where(visible.c.on_behalf_of_id.is_not(None))
    )
    people = await session.scalar(select(func.count(distinct(requesters.subquery().c.person))))
    minutes = await session.scalar(
        select(func.coalesce(func.sum(WorkItemWorklog.minutes), 0)).where(
            WorkItemWorklog.work_item_id.in_(select(visible.c.id)),
            WorkItemWorklog.deleted_at.is_(None),
        )
    )
    # "Until now" uses the app's clock, which stamps created_at and resolved_at, never the
    # database's (they can drift apart); a span is never negative.
    until = func.coalesce(visible.c.resolved_at, literal(datetime.now(UTC)))
    span = func.extract("epoch", until - visible.c.created_at)
    open_seconds = await session.scalar(select(func.coalesce(func.sum(func.greatest(span, 0)), 0)))
    week = func.date_trunc("week", func.timezone("UTC", visible.c.created_at))
    counted = {
        start.replace(tzinfo=UTC): int(count)
        for start, count in await session.execute(
            select(week, func.count())
            .where(visible.c.created_at >= _last_weeks(datetime.now(UTC))[0])
            .group_by(week)
        )
    }
    weekly = [(start, counted.get(start, 0)) for start in _last_weeks(datetime.now(UTC))]
    around_fix: list[tuple[int, datetime, int]] = []
    if problem.resolved_at is not None:
        windows = around(problem.resolved_at)
        start = windows[0][1]
        end = problem.resolved_at + timedelta(weeks=BEFORE_AFTER_WEEKS)
        offset = func.floor(
            func.extract("epoch", visible.c.created_at - literal(problem.resolved_at)) / 604800
        )
        seen = {
            int(o): int(c)
            for o, c in await session.execute(
                select(offset, func.count())
                .where(visible.c.created_at >= start, visible.c.created_at < end)
                .group_by(offset)
            )
        }
        # floor(...) is -4..-1 before the fix and 0..3 after it: the n-th week after is n - 1.
        around_fix = [(n, begins, seen.get(n if n < 0 else n - 1, 0)) for n, begins in windows]
    total = sum(priorities.values())
    return Impact(
        incidents=total,
        open_incidents=int(open_count or 0),
        by_priority=priorities,
        by_site=sites,
        people=int(people or 0),
        minutes=int(minutes or 0),
        open_seconds=int(open_seconds or 0),
        weekly=weekly,
        partial=int(all_caused or 0) > total,
        around_fix=around_fix,
    )


# Evidence sources not there yet (REQ-PRB-032): changes and releases on the affected items join
# when those types are registered (WP-045, lane C's releases), other problems on the same items
# with the CMDB (lane B). Named so the panel says what is missing; never faked.
PENDING_SOURCES = ("changes", "releases", "same_items")
EVIDENCE_LIMIT = 200


@dataclass(frozen=True)
class EvidenceIncident:
    """One caused incident on the timeline, by when it was reported."""

    id: uuid.UUID
    display_id: str
    subject: str
    priority: str
    status: str
    status_category: str
    site_id: uuid.UUID | None
    reported_at: datetime
    resolved_at: datetime | None


@dataclass(frozen=True)
class Evidence:
    """The evidence panel's timeline (REQ-PRB-032)."""

    incidents: list[EvidenceIncident]
    left_out: bool  # caused incidents the subject may not see, or past the limit
    pending_sources: tuple[str, ...]


async def evidence(session: AsyncSession, subject: Subject, problem_id: uuid.UUID) -> Evidence:
    """The visible caused incidents, oldest report first (404 when the problem is not visible)."""
    await problems.problem_of(session, subject, problem_id)
    caused = _caused(problem_id)
    rows = list(
        await session.scalars(
            items.staff_rows(subject, INCIDENT)
            .where(WorkItem.id.in_(caused))
            .order_by(WorkItem.created_at, WorkItem.id)
            .limit(EVIDENCE_LIMIT + 1)
        )
    )
    total = await session.scalar(
        select(func.count())
        .select_from(WorkItem)
        .where(WorkItem.id.in_(caused), WorkItem.deleted_at.is_(None))
    )
    shown = rows[:EVIDENCE_LIMIT]
    return Evidence(
        incidents=[
            EvidenceIncident(
                id=r.id,
                display_id=r.display_id,
                subject=r.subject,
                priority=r.priority,
                status=r.status,
                status_category=r.status_category,
                site_id=r.site_id,
                reported_at=r.created_at,
                resolved_at=r.resolved_at,
            )
            for r in shown
        ],
        left_out=int(total or 0) > len(shown),
        pending_sources=PENDING_SOURCES,
    )
