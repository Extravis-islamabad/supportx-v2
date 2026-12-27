"""What each of a requester's service requests waits on (Haider's portal pass, fix 4, 12-15).

"Waiting for approval by Tariq Mehmood" while an approval is pending, else the fulfilment step
it is at ("Install", or "step 2 of 3" for an internal one), else nothing. Names only, through
identity_access's `user_names` (D-180: names shown, contact details never); an approval the
administrators hold says so, without listing them. One read per kind for a whole page.
"""

import contextlib
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity_access import user_names
from app.modules.organization import support_group_names
from app.modules.work_items.domain import approvals as rules
from app.modules.work_items.domain import stage_snapshot
from app.modules.work_items.domain.parts import TaskStatus
from app.modules.work_items.infra.models import WorkItem, WorkItemApproval, WorkItemTask


@dataclass(frozen=True)
class Waiting:
    """An approval (its approvers' names; `administrators` when they hold it) or a step."""

    kind: str  # "approval" or "step"
    names: tuple[str, ...] = ()
    administrators: bool = False
    step: str | None = None  # None for an internal step: "step n of m" only
    position: int | None = None  # an approval: its stage; a step: its place in the plan
    total: int | None = None  # an approval: the request's stages; a step: the plan's steps
    group: str | None = None  # a step: the group working on it ("With IT Service Desk")


APPROVAL = "approval"
STEP = "step"


async def waiting_on(
    session: AsyncSession, record_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, Waiting]:
    """For each record, what it waits on now; records waiting on nothing are left out."""
    if not record_ids:
        return {}
    pending = await session.execute(
        select(WorkItemApproval.work_item_id, WorkItemApproval.approver_id, WorkItemApproval.stage)
        .where(
            WorkItemApproval.work_item_id.in_(record_ids),
            WorkItemApproval.state == rules.ApprovalState.PENDING.value,
            WorkItemApproval.deleted_at.is_(None),
        )
        .order_by(WorkItemApproval.stage, WorkItemApproval.created_at)
    )
    approvers: dict[uuid.UUID, list[uuid.UUID | None]] = defaultdict(list)
    at_stage: dict[uuid.UUID, int] = {}
    for record_id, approver_id, stage in pending.all():
        if record_id is not None:  # an approval of another subject (ADR-060) has no work item
            approvers[record_id].append(approver_id)
            at_stage[record_id] = min(at_stage.get(record_id, stage), stage)
    stages = await _stage_counts(session, list(approvers))
    names = await user_names(
        session, sorted({str(p) for ps in approvers.values() for p in ps if p is not None})
    )
    found: dict[uuid.UUID, Waiting] = {}
    for record_id, people in approvers.items():
        shown = tuple(
            dict.fromkeys(names[str(p)] for p in people if p is not None and str(p) in names)
        )
        total = stages.get(record_id, 1)
        found[record_id] = Waiting(
            APPROVAL,
            shown,
            administrators=None in people,
            # Haider 12-16: "(step 1 of 2)" after the names, only when there is more than one.
            position=at_stage[record_id] if total > 1 else None,
            total=total if total > 1 else None,
        )
    rest = [r for r in record_ids if r not in found]
    if not rest:
        return found
    tasks = await session.scalars(
        select(WorkItemTask)
        .where(
            WorkItemTask.work_item_id.in_(rest),
            WorkItemTask.from_plan.is_(True),
            WorkItemTask.deleted_at.is_(None),
            WorkItemTask.status != TaskStatus.CANCELED.value,
        )
        .order_by(WorkItemTask.work_item_id, WorkItemTask.position, WorkItemTask.id)
    )
    plans: dict[uuid.UUID, list[WorkItemTask]] = defaultdict(list)
    for task in tasks:
        plans[task.work_item_id].append(task)
    groups = await _group_names(session, list(plans))
    for record_id, plan in plans.items():
        current = next(
            ((i, t) for i, t in enumerate(plan) if t.status != TaskStatus.DONE.value), None
        )
        if current is None:
            continue
        index, task = current
        found[record_id] = Waiting(
            STEP,
            step=None if task.internal else task.title,
            position=index + 1,
            total=len(plan),
            group=groups.get(record_id),
        )
    return found


async def _stage_counts(
    session: AsyncSession, record_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, int]:
    """Each request's number of approval stages.

    Its snapshot's count (WP-047a S2a), else the highest stage it has rows for (a request from
    before snapshots). A stage whose condition may skip it still counts, so when a later stage
    is skipped the total reads one more than the request runs (lane A, #996: a known limit;
    counting only the stages it will run needs the conditions evaluated here).
    """
    if not record_ids:
        return {}
    rows = await session.execute(
        select(WorkItem.id, WorkItem.approval_stages).where(WorkItem.id.in_(record_ids))
    )
    counts: dict[uuid.UUID, int] = {}
    for record_id, raw in rows:
        with contextlib.suppress(stage_snapshot.SnapshotShapeError):
            if raw is not None:
                counts[record_id] = len(stage_snapshot.from_json(raw))
    missing = [r for r in record_ids if r not in counts]
    if missing:
        highest = await session.execute(
            select(WorkItemApproval.work_item_id, func.max(WorkItemApproval.stage))
            .where(
                WorkItemApproval.work_item_id.in_(missing),
                WorkItemApproval.deleted_at.is_(None),
            )
            .group_by(WorkItemApproval.work_item_id)
        )
        for record_id, top in highest:
            if record_id is not None and top is not None:
                counts[record_id] = int(top)
    return counts


async def _group_names(
    session: AsyncSession, record_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, str]:
    """The name of the group each request is with (organization's public interface)."""
    if not record_ids:
        return {}
    rows = await session.execute(
        select(WorkItem.id, WorkItem.group_id).where(
            WorkItem.id.in_(record_ids), WorkItem.group_id.is_not(None)
        )
    )
    of = {r: g for r, g in rows if g is not None}
    names = await support_group_names(session, sorted(set(of.values())))
    return {r: names[g] for r, g in of.items() if g in names}


__all__ = ["APPROVAL", "STEP", "Waiting", "waiting_on"]
