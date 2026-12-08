"""SLA set-up on realtime (WP-025 session 1): calendars and holiday lists changed.

One ID-free-of-content message to the tenant: the calendar and holiday screens (and the site
and group forms that pick a calendar) refetch what they show. It carries the IDs of the
calendars and lists that changed, never names or dates (rule c).
"""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.events import EventEnvelope
from app.shared.realtime import Publication, RealtimeEffects, RealtimeRoute, broadcast, personal

CHANGED = "sla.setup.changed"
REAPPLY = "sla.reapply.changed"  # WP-048a S2: the admin's re-apply job moved on (IDs only)


def _ids(envelope: EventEnvelope) -> tuple[str, ...]:
    payload = envelope.payload
    found = [
        payload.get("calendar_id"),
        payload.get("list_id"),
        payload.get("policy_id"),
        payload.get("reason_id"),
        payload.get("site_id"),
        *payload.get("calendar_ids", []),
    ]
    return tuple(dict.fromkeys(str(i) for i in found if i))


async def _changed(envelope: EventEnvelope, session: AsyncSession) -> RealtimeEffects:
    del session
    return RealtimeEffects(
        publications=[Publication(broadcast(envelope.tenant_id), CHANGED, ids=_ids(envelope))]
    )


async def _reapply(envelope: EventEnvelope, session: AsyncSession) -> RealtimeEffects:
    del session
    payload = envelope.payload
    who = uuid.UUID(str(payload["requested_by"]))
    return RealtimeEffects(
        publications=[
            Publication(personal(envelope.tenant_id, who), REAPPLY, ids=(str(payload["job_id"]),))
        ]
    )


ROUTES = [
    RealtimeRoute(
        (
            "sla.calendar.saved",
            "sla.calendar.deleted",
            "sla.holiday_list.saved",
            "sla.holiday_list.deleted",
            "sla.policy.saved",
            "sla.policy.deleted",
            "sla.policies.reordered",
            "sla.settings.saved",
            # WP-048a S1: the screens and the admins' banner follow these at once (rule c).
            "sla.breach_reason.saved",
            "sla.tenant_settings.saved",
            "sla.site_mode.saved",
        ),
        _changed,
    ),
    RealtimeRoute(("sla.reapply.progressed",), _reapply),
]
