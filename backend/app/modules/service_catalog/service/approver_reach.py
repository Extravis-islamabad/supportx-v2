"""Who the live catalogue could ask to approve (Haider's portal pass G2, 12-15; lane A's OK).

The portal shows its Approvals entry only to people who can approve. Requests already raised
keep their own stages, and their approval rows answer for them (the caller checks those first,
lane A's condition 1). This port says who *live* items could ask next: the people named on a
stage or as its backup, the groups named, and which relative kinds are in use (a manager, a
department head…), which the caller matches against the person. It is read through the
catalogue's own parser (`stages_of`), so the stored shapes are read in one place.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.service_catalog.domain.catalog import ItemStatus
from app.modules.service_catalog.domain.items import ApproverKind
from app.modules.service_catalog.infra.models import CatalogItem
from app.modules.service_catalog.service.catalog import stages_of

# An item over its request limit asks the requested-for person's manager once more
# (request_limits.EXTRA_APPROVAL, REQ-CAT-022).
_EXTRA_APPROVAL = "extra_approval"


@dataclass(frozen=True)
class ApproverReach:
    """Who published items could ask to approve: IDs and approver kind codes only."""

    person_ids: frozenset[uuid.UUID]
    group_ids: frozenset[uuid.UUID]
    kinds: frozenset[str]


async def approver_reach(session: AsyncSession) -> ApproverReach:
    """The approvers published items name or imply (one read of their approval settings)."""
    rows = await session.execute(
        select(CatalogItem.approval, CatalogItem.over_limit).where(
            CatalogItem.status == ItemStatus.PUBLISHED.value,
            CatalogItem.deleted_at.is_(None),
        )
    )
    people: set[uuid.UUID] = set()
    groups: set[uuid.UUID] = set()
    kinds: set[str] = set()
    for approval, over_limit in rows.all():
        if over_limit == _EXTRA_APPROVAL:
            kinds.add(ApproverKind.REQUESTED_FOR_MANAGER.value)
        for stage in stages_of(approval):
            if stage.backup_id is not None:
                people.add(stage.backup_id)
            for approver in stage.approvers:
                kinds.add(approver.kind.value)
                if approver.person_id is not None:
                    people.add(approver.person_id)
                if approver.group_id is not None:
                    groups.add(approver.group_id)
    return ApproverReach(frozenset(people), frozenset(groups), frozenset(kinds))


__all__ = ["ApproverReach", "approver_reach"]
