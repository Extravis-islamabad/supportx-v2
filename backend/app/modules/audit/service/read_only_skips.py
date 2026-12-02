"""The system-log line for events skipped while a licence is read-only (ADR-055 §7, D-201).

Registered into app/shared/tenants.py at import (the consumer runner in workers asks the shared
port; licensing can't import audit, which imports licensing). One entry per consumer, event type
and licence state per hour, carrying the first skipped event's ID; every skipped event's ID and
type stays on its `processed_events` claim (outcome `skipped_read_only`). IDs and codes only.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit.domain.system_log import (
    SystemLogCode,
    SystemLogEntryIn,
    SystemLogSeverity,
)
from app.modules.audit.service.system_log import record_system_coalesced
from app.shared.tenants import SkippedEvent

_SAME_ON = ("consumer", "event_type", "category", "state")


async def record_skipped(session: AsyncSession, skipped: SkippedEvent) -> None:
    """One coalesced system-log line in the claim's transaction (never raises)."""
    await record_system_coalesced(
        session,
        SystemLogEntryIn(
            module="licensing",
            code=SystemLogCode.READ_ONLY_EVENTS_SKIPPED,
            severity=SystemLogSeverity.WARNING,
            params={
                "consumer": skipped.consumer,
                "event_type": skipped.event_type,
                "category": skipped.category.value,
                "state": skipped.state,
                "first_event_id": str(skipped.event_id),
            },
        ),
        same_on=_SAME_ON,
    )
