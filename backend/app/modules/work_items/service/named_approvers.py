"""Who is named on a record's approvals (QA10-P2-06, QA 12-13 R4-1).

Its own small module: the portal's read rule (`portal_access`) asks it, and the realtime routes
import that rule, so it must not pull in the approval engine.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.work_items.domain import approvals as rules
from app.modules.work_items.infra.models import WorkItemApproval

# Approval rows that no longer put their person on the request (see is_named_approver).
NOT_ON_IT = (rules.ApprovalState.REPLACED.value, rules.ApprovalState.SKIPPED.value)


async def is_named_approver(
    session: AsyncSession, user_id: uuid.UUID | None, record_id: uuid.UUID
) -> bool:
    """Whether the person is named on one of the record's approvals, open or decided.

    What lets an approver open the request they are asked about, read-only (QA10-P2-06): the
    administrators' rows name nobody, so they never count here. A row whose approver was replaced
    by someone else (REQ-SR-042), or whose stage was skipped so they were never asked, names a
    person who is no longer on it: they neither read the request nor hear it change (QA 12-13
    R4-1; the portal's GET and its live channel share this rule).
    """
    if user_id is None:
        return False
    found = await session.scalar(
        select(WorkItemApproval.id)
        .where(
            WorkItemApproval.work_item_id == record_id,
            WorkItemApproval.approver_id == user_id,
            WorkItemApproval.deleted_at.is_(None),
            WorkItemApproval.state.not_in(NOT_ON_IT),
        )
        .limit(1)
    )
    return found is not None
