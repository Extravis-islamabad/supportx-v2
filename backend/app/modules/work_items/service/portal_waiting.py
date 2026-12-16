"""What each of a requester's service requests waits on (Haider's portal pass, fix 4, 12-15).

"Waiting for approval by Tariq Mehmood" while an approval is pending, else the fulfilment step
it is at ("Install", or "step 2 of 3" for an internal one), else nothing. Names only, through
identity_access's `user_names` (D-180: names shown, contact details never); an approval the
administrators hold says so, without listing them. One read per kind for a whole page.
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity_access import user_names
from app.modules.work_items.domain import approvals as rules
from app.modules.work_items.domain.parts import TaskStatus
from app.modules.work_items.infra.models import WorkItemApproval, WorkItemTask


@dataclass(frozen=True)
class Waiting:
    """An approval (its approvers' names; `administrators` when they hold it) or a step."""

    kind: str  # "approval" or "step"
    names: tuple[str, ...] = ()
    administrators: bool = False
    step: str | None = None  # None for an internal step: "step n of m" only
    position: int | None = None
    total: int | None = None


APPROVAL = "approval"
STEP = "step"


async def waiting_on(
    session: AsyncSession, record_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, Waiting]:
    """For each record, what it waits on now; records waiting on nothing are left out."""
    if not record_ids:
        return {}
    pending = await session.execute(
        select(WorkItemApproval.work_item_id, WorkItemApproval.approver_id)
        .where(
            WorkItemApproval.work_item_id.in_(record_ids),
            WorkItemApproval.state == rules.ApprovalState.PENDING.value,
            WorkItemApproval.deleted_at.is_(None),
        )
        .order_by(WorkItemApproval.stage, WorkItemApproval.created_at)
    )
    approvers: dict[uuid.UUID, list[uuid.UUID | None]] = defaultdict(list)
    for record_id, approver_id in pending.all():
        if record_id is not None:  # an approval of another subject (ADR-060) has no work item
            approvers[record_id].append(approver_id)
    names = await user_names(
        session, sorted({str(p) for ps in approvers.values() for p in ps if p is not None})
    )
    found: dict[uuid.UUID, Waiting] = {}
    for record_id, people in approvers.items():
        shown = tuple(
            dict.fromkeys(names[str(p)] for p in people if p is not None and str(p) in names)
        )
        found[record_id] = Waiting(APPROVAL, shown, administrators=None in people)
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
        )
    return found


__all__ = ["APPROVAL", "STEP", "Waiting", "waiting_on"]
