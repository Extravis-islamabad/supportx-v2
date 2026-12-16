"""A published announcement whose window runs out tells its followers (WP-062b; REQ-PRT-009 AC3).

Taking one down already raises "ended" (notifications.py); a window that simply runs out raised
nothing. A sweep every few minutes, per tenant with its context set, records one
`AnnouncementWindowEnded` per (announcement, publish_until), through the outbox only (the
coordinator's conditions). Its event ID is stable (`stable_event_id`), so a re-run writes nothing
and an edited window is a new one that ends again.

The dedup horizon (lane B's condition 3): the outbox only remembers rows it still keeps
(`outbox_retention_hours`), so the look-back stays below that: 24 hours, or less when retention
is shorter. A window missed for longer than that (the worker down) is not announced late.
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import SESSION_TENANT_KEY, Database
from app.core.tenancy import TenantContext
from app.modules.announcements.domain.announcement import AnnouncementStatus
from app.modules.announcements.events import AnnouncementWindowEnded
from app.modules.announcements.infra.models import Announcement
from app.shared.events import record_event, stable_event_id
from app.shared.tenants import PausedCategory, Skip, each_tenant

EVERY_SECONDS = 300
LOOK_BACK = timedelta(hours=24)
# Kept clear of the outbox's own horizon, so a row it still holds is what makes a re-run a no-op.
_MARGIN = timedelta(hours=1)
# A read-only tenant (D-201): like reminders, followers are not told until it is writable again.
WHEN_READ_ONLY = Skip(PausedCategory.REMINDERS)
PURPOSE = "announcements__window_ended"


def look_back(settings: Settings) -> timedelta:
    """How far back a run looks: 24 h, but always under the outbox's retention less a margin."""
    retention = timedelta(hours=settings.outbox_retention_hours)
    return max(min(LOOK_BACK, retention - _MARGIN), timedelta(seconds=EVERY_SECONDS * 2))


async def ended_windows(session: AsyncSession, now: datetime, back: timedelta) -> int:
    """Record the windows that ran out in (now - back, now]; how many were recorded new."""
    tenant = session.info[SESSION_TENANT_KEY].tenant_id
    rows = (
        await session.execute(
            select(Announcement.id, Announcement.publish_until).where(
                Announcement.status == AnnouncementStatus.PUBLISHED.value,
                Announcement.deleted_at.is_(None),
                Announcement.publish_until.is_not(None),
                Announcement.publish_until <= now,
                Announcement.publish_until > now - back,
            )
        )
    ).all()
    recorded = 0
    for announcement_id, until in rows:
        if until is None:  # pragma: no cover - the query asks for a window
            continue
        key = f"announcement:{announcement_id}:{until.isoformat()}"
        written = await record_event(
            session,
            AnnouncementWindowEnded(announcement_id=announcement_id, publish_until=until),
            aggregate_id=announcement_id,
            occurred_at=until,
            event_id=stable_event_id(tenant, key, until),
        )
        recorded += written is not None
    return recorded


# Per tenant, the end of its last completed run in this process (lane B's #986 note): later runs
# look back only from there, so a window is re-tried once or twice, not for 24 hours (each re-try
# is one duplicate-key line in the database log). A tenant skipped while read-only, or a process
# just started, has no entry and gets the full look-back.
_done: dict[uuid.UUID, datetime] = {}


def back_for(tenant: uuid.UUID, now: datetime, settings: Settings) -> timedelta:
    """How far this tenant's run looks back: since its last run here, else the full look-back."""
    full = look_back(settings)
    last = _done.get(tenant)
    if last is None:
        return full
    return min(full, now - last + timedelta(seconds=EVERY_SECONDS))


async def ended_schedule(database: Database, settings: Settings) -> None:
    """Every few minutes, every tenant: windows that ran out since the last runs."""
    now = datetime.now(UTC)
    async for tenant in each_tenant(
        database, purpose="announcements__window_ended", when_read_only=WHEN_READ_ONLY
    ):
        async with database.tenant_session(TenantContext(tenant)) as session:
            await ended_windows(session, now, back_for(tenant, now, settings))
        _done[tenant] = now


__all__ = [
    "EVERY_SECONDS",
    "PURPOSE",
    "WHEN_READ_ONLY",
    "back_for",
    "ended_schedule",
    "ended_windows",
    "look_back",
]
