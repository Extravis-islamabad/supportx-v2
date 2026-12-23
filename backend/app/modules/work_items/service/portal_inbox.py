"""Everything waiting for the person's decision, as the portal inbox lists it (Haider, 12-16).

ONE list behind the inbox, the home tile and the menu badge, so the three can never disagree
(Tariq's tile said 7 while his inbox said 6). It covers the inbox's work-item kinds (service
requests and changes) and every other kind of record's approvals (ADR-060: purchase orders,
later disposals), each filtered by its own rules in SQL.

The count is EXACT: each kind's own filter counted with no limit (`count_mine`), never a page's
length (the coordinator's total-count rule). The list comes a page at a time, oldest first
across all kinds, so every approval an approver is asked to decide is reachable (the
coordinator, #996 follow-up): each kind is read after the page's cursor, the three are merged by
(created_at, id), and the next cursor is the last one shown.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity_access import Subject
from app.modules.work_items.domain.types import CHANGE, SERVICE_REQUEST
from app.modules.work_items.service import approvals, subject_approvals

# The work-item kinds the portal inbox lists (its order on the page).
INBOX_TYPES = (SERVICE_REQUEST, CHANGE)
PAGE = 200  # approvals per page of the inbox, all kinds together

Cursor = tuple[datetime, uuid.UUID]  # (created_at, id) of the last approval shown


@dataclass(frozen=True)
class PortalInbox:
    """One page of the person's waiting approvals, by kind, the exact total, and what follows."""

    service_requests: list[approvals.PendingApproval]
    changes: list[approvals.PendingApproval]
    subjects: list[subject_approvals.PendingSubject]
    count: int  # every one waiting, on every page: the tile, badge and header
    next_after: Cursor | None  # where the next page starts; None on the last page

    @property
    def capped(self) -> bool:
        """More wait than this page shows."""
        return self.next_after is not None


async def count_waiting(session: AsyncSession, subject: Subject) -> int:
    """How many decisions wait for this person, every kind, no limit."""
    return (
        await approvals.count_mine(session, subject, SERVICE_REQUEST)
        + await approvals.count_mine(session, subject, CHANGE)
        + await subject_approvals.count_mine(session, subject)
    )


async def portal_inbox(
    session: AsyncSession, subject: Subject, *, after: Cursor | None = None, page: int = PAGE
) -> PortalInbox:
    """A page of what waits for this person, oldest first across kinds, and how many in all."""
    # Each kind's next page+1 after the cursor; the merged first `page` are this page's rows.
    requests = await approvals.mine(session, subject, SERVICE_REQUEST, after=after, limit=page + 1)
    changes = await approvals.mine(session, subject, CHANGE, after=after, limit=page + 1)
    others = await subject_approvals.mine(session, subject, after=after, limit=page + 1)
    keyed: list[tuple[Cursor, str, object]] = [
        *(((p.approval.created_at, p.approval.id), "sr", p) for p in requests),
        *(((p.approval.created_at, p.approval.id), "change", p) for p in changes),
        *(((p.row.created_at, p.row.id), "other", p) for p in others),
    ]
    keyed.sort(key=lambda entry: entry[0])
    shown, more = keyed[:page], len(keyed) > page
    picked = {id(entry[2]) for entry in shown}
    return PortalInbox(
        service_requests=[p for p in requests if id(p) in picked],
        changes=[p for p in changes if id(p) in picked],
        subjects=[p for p in others if id(p) in picked],
        count=await count_waiting(session, subject),
        next_after=shown[-1][0] if more and shown else None,
    )


__all__ = ["INBOX_TYPES", "PAGE", "Cursor", "PortalInbox", "count_waiting", "portal_inbox"]
