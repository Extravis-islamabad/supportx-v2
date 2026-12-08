"""Old notifications are removed automatically (WP-056 S2a; REQ-NTF-003 AC3, REQ-NTF-028 AC3).

The spec says "removed automatically", so these are deletes, not archives (coordinator's
condition 4). Appendix A: notification-centre entries after 90 days, the delivery log after 180.
A delivery still on its way (`queued`, or `waiting` for outgoing mail to be set up) is never
removed by age alone: only finished ones (sent, failed, suppressed) are.

Daily, in every tenant, each in its own session (RLS), also while the licence is read-only
(housekeeping). Each batch is its own transaction, so a large tenant never holds one long lock
(lane B). A run that removed anything writes one audit entry with the counts. Work item history
is never touched: it lives in work_items and is not a notification.
"""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import Database
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules.audit import WORKER, record
from app.modules.notifications.events import NotificationsPurged
from app.modules.notifications.infra.models import Notification, NotificationDelivery
from app.shared.clock import system_clock
from app.shared.events import record_event
from app.shared.tenants import Keep, each_tenant

log = get_logger(__name__)

PURPOSE = "notifications__retention"
WHEN_READ_ONLY = Keep("D-201: housekeeping keeps running")
ENTRY_DAYS = 90  # Appendix A: the notification centre
DELIVERY_DAYS = 180  # Appendix A: the delivery log
BATCH = 5_000
FINISHED = ("sent", "failed", "suppressed")  # never "queued" or "waiting": still on their way
ACTION = "notification.retention_purged"


async def _entries_batch(session: AsyncSession, before: datetime) -> int:
    ids = select(Notification.id).where(Notification.created_at < before).limit(BATCH)
    result = await session.execute(
        delete(Notification)
        .where(Notification.id.in_(ids))
        .execution_options(synchronize_session=False)
    )
    return int(getattr(result, "rowcount", 0) or 0)


async def _deliveries_batch(session: AsyncSession, before: datetime) -> int:
    ids = (
        select(NotificationDelivery.id)
        .where(NotificationDelivery.created_at < before, NotificationDelivery.state.in_(FINISHED))
        .limit(BATCH)
    )
    result = await session.execute(
        delete(NotificationDelivery)
        .where(NotificationDelivery.id.in_(ids))
        .execution_options(synchronize_session=False)
    )
    return int(getattr(result, "rowcount", 0) or 0)


async def purge_tenant(database: Database, tenant_id: uuid.UUID, now: datetime) -> tuple[int, int]:
    """One tenant's old entries and finished deliveries, batch by batch: (entries, deliveries)."""
    context = TenantContext(tenant_id)
    counts = [0, 0]
    steps = (
        (0, _entries_batch, now - timedelta(days=ENTRY_DAYS)),
        (1, _deliveries_batch, now - timedelta(days=DELIVERY_DAYS)),
    )
    for slot, batch, before in steps:
        while True:
            async with database.tenant_session(context) as session:
                done = await batch(session, before)
            counts[slot] += done
            if done < BATCH:
                break
    entries, deliveries = counts
    if entries or deliveries:
        async with database.tenant_session(context) as session:
            await record(
                session,
                action_code=ACTION,
                facts=WORKER,
                object_type="notifications",
                details={
                    "entries": entries,
                    "deliveries": deliveries,
                    "entry_days": ENTRY_DAYS,
                    "delivery_days": DELIVERY_DAYS,
                },
            )
            # Rule c: open notification centres refetch (counts only, one per tenant run).
            await record_event(
                session,
                NotificationsPurged(entries=entries, deliveries=deliveries),
                aggregate_id=tenant_id,
            )
        log.info(
            "notifications_purged", tenant_id=str(tenant_id), entries=entries, deliveries=deliveries
        )
    return entries, deliveries


async def retention_schedule(database: Database, settings: Settings) -> None:
    """Daily, in every tenant: entries past 90 days and finished deliveries past 180 go."""
    del settings
    now = system_clock.now()
    async for tenant in each_tenant(database, purpose=PURPOSE, when_read_only=WHEN_READ_ONLY):
        try:
            await purge_tenant(database, tenant, now)
        except Exception as error:  # noqa: BLE001 - one tenant's failure must not stop the others
            log.warning(
                "notifications_purge_failed", tenant_id=str(tenant), error=type(error).__name__
            )
