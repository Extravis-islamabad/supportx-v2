"""Everything waiting for the person's decision, as the portal inbox lists it (Haider, 12-16).

ONE list behind the inbox, the home tile and the menu badge, so the three can never disagree
(Tariq's tile said 7 while his inbox said 6). It covers the inbox's work-item kinds (service
requests and changes) and every other kind of record's approvals (ADR-060: purchase orders,
later disposals), each already filtered by its own rules. The counts are this list's length.

Each `mine` lists at most 200 rows today; a separate PR makes them count past that (the
coordinator's total-count rule). The count is the list's length until then.
"""

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity_access import Subject
from app.modules.work_items.domain.types import CHANGE, SERVICE_REQUEST
from app.modules.work_items.service import approvals, subject_approvals

# The work-item kinds the portal inbox lists (its order on the page).
INBOX_TYPES = (SERVICE_REQUEST, CHANGE)


@dataclass(frozen=True)
class PortalInbox:
    """The person's waiting approvals: work items by kind, then other records."""

    service_requests: list[approvals.PendingApproval]
    changes: list[approvals.PendingApproval]
    subjects: list[subject_approvals.PendingSubject]
    # A read hit its limit BEFORE its filters (lane B, 12-16): `count` is then a lower bound,
    # shown as "200+", never a plain number that may be short.
    capped: bool = False

    @property
    def count(self) -> int:
        """How many decisions wait: the tile, the badge and the inbox header all show this."""
        return len(self.service_requests) + len(self.changes) + len(self.subjects)


async def portal_inbox(session: AsyncSession, subject: Subject) -> PortalInbox:
    """What waits for this person now, oldest first within each kind."""
    cut: list[bool] = []
    return PortalInbox(
        service_requests=await approvals.mine(session, subject, SERVICE_REQUEST, capped=cut),
        changes=await approvals.mine(session, subject, CHANGE, capped=cut),
        subjects=await subject_approvals.mine(session, subject, capped=cut),
        capped=any(cut),
    )


__all__ = ["INBOX_TYPES", "PortalInbox", "portal_inbox"]
