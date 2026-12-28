"""What a requester sees beside their request (R-08, Haider 12-17; D-241).

The portal's record page gets the console's two columns: the conversation on one side, and on
the other where the request stands. Haider's fields, as the requester may see them:

- status (the portal status, never the internal workflow's) and priority;
- the due date, ALWAYS (D-241: not gated by the tenant's portal setting); once it has passed and
  the request is still open, the page says "Taking longer than expected" beside the original
  date, never "Overdue by…";
- who has it: the technician's NAME only (D-180/181: names shown by default, masked where the
  session masks names), else "not assigned yet"; the group's and the site's names;
- when it was raised, and for whom when raised on someone's behalf.

Never contact details, SLA policy names, targets, timers or breaches, private notes, or cost.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import organization
from app.modules.identity_access import user_names
from app.modules.work_items.domain.lifecycle import DONE_CATEGORIES
from app.modules.work_items.infra.models import WorkItem

# Statuses where a passed due date no longer matters: the request is done (or withdrawn).
_SETTLED = frozenset(category.value for category in DONE_CATEGORIES)


@dataclass(frozen=True)
class PortalPanel:
    """Where a request stands, as its requester's side may see it."""

    priority: str
    due_at: datetime | None
    late: bool
    technician: str | None
    group: str | None
    site: str | None
    raised_at: datetime
    raised_for: str | None


async def panel_of(session: AsyncSession, record: WorkItem, *, now: datetime) -> PortalPanel:
    """The panel of one request (names through the same lookups as every other screen)."""
    people = [str(p) for p in (record.technician_id, record.on_behalf_of_id) if p is not None]
    names = await user_names(session, people) if people else {}
    groups = (
        await organization.support_group_names(session, [record.group_id])
        if record.group_id is not None
        else {}
    )
    sites = (
        await organization.site_names(session, [record.site_id])
        if record.site_id is not None
        else {}
    )
    return PortalPanel(
        priority=record.priority,
        due_at=record.resolution_due_at,
        late=_late(record, now),
        technician=names.get(str(record.technician_id)) if record.technician_id else None,
        group=groups.get(record.group_id) if record.group_id is not None else None,
        site=sites.get(record.site_id) if record.site_id is not None else None,
        raised_at=record.created_at,
        raised_for=names.get(str(record.on_behalf_of_id)) if record.on_behalf_of_id else None,
    )


def _late(record: WorkItem, now: datetime) -> bool:
    """Past its due time and still open (the page says "Taking longer than expected")."""
    due = record.resolution_due_at
    return due is not None and due < now and record.status_category not in _SETTLED


@dataclass(frozen=True)
class Standing:
    """A list row's share of the panel (R-07): who has it, and whether it is late."""

    technician: str | None
    late: bool


async def standing_of(
    session: AsyncSession, records: Sequence[WorkItem], *, now: datetime
) -> dict[uuid.UUID, Standing]:
    """Each listed record's technician (a name, masked as everywhere) and lateness, one lookup."""
    people = sorted({str(r.technician_id) for r in records if r.technician_id is not None})
    names = await user_names(session, people) if people else {}
    return {
        r.id: Standing(
            technician=names.get(str(r.technician_id)) if r.technician_id is not None else None,
            late=_late(r, now),
        )
        for r in records
    }


__all__ = ["PortalPanel", "Standing", "panel_of", "standing_of"]
