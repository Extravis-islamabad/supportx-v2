"""ai on realtime (WP-037, 038).

- A settings change reaches every screen of the tenant at once: a tenant-wide signal naming the
  changed fields only; screens refetch and hide or show AI features (REQ-AI-027).
- A summary made or gone stale is announced on its record's channel (`t:{tenant}:wi:{id}` for
  work items), whose subscription is already checked by the owning module; the page refetches
  through the API, which checks again. Only the record ID and whether it is stale go out.
- A call written to the AI log, or its outcome given, refreshes the log page of whoever holds
  `ai.view_logs` (any scope: the log itself is tenant-wide). No ID goes out, and bursts coalesce
  (WP-059a S4; #667 review, rule c).
"""

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ai.events import AiCallLogged, AiSettingsChanged, AiSummaryChanged
from app.modules.ai.service.settings import LOGS_VIEW
from app.shared.events import EventEnvelope
from app.shared.realtime import (
    Channel,
    ChannelAccess,
    ChannelRequest,
    ChannelSpec,
    Publication,
    RealtimeEffects,
    RealtimeRoute,
    broadcast,
    queue,
    record,
)

# Record types and their record channel kind (architecture.md §8.1).
RECORD_CHANNELS = {"incident": "wi"}


async def _settings_changed(envelope: EventEnvelope, session: AsyncSession) -> RealtimeEffects:
    del session
    fields = tuple(envelope.payload.get("changed_fields", ()))
    return RealtimeEffects(
        publications=[
            Publication(broadcast(envelope.tenant_id), "ai.settings_changed", fields=fields)
        ]
    )


async def _summary_changed(envelope: EventEnvelope, session: AsyncSession) -> RealtimeEffects:
    del session
    kind = RECORD_CHANNELS.get(str(envelope.payload.get("record_type")))
    if kind is None:
        return RealtimeEffects(publications=[])
    record_id = uuid.UUID(str(envelope.payload["record_id"]))
    return RealtimeEffects(
        publications=[
            Publication(
                record(envelope.tenant_id, kind, record_id),
                "ai.summary_changed",
                fields=("stale",) if envelope.payload.get("stale") else ("summary",),
            )
        ]
    )


CALLS_LIST = "ai_calls"
CALLS_CHANGED = "ai_calls.changed"


def calls_channels(subject: Any, tenant_id: uuid.UUID) -> Sequence[Channel]:  # noqa: ANN401 - the identity module's Subject
    """The AI log's one channel, for a holder of `ai.view_logs` at any scope (as the list).

    One tenant-wide channel is right only while the log itself is tenant-wide at every scope
    (call_log.list_calls). If the log is ever scoped, this channel must become per-scope in the
    same change, or a scoped reader would be told of calls they may not list (lane B, #667).
    """
    return [queue(tenant_id, CALLS_LIST)] if LOGS_VIEW in subject.grants else []


async def _authorize_calls(request: ChannelRequest) -> ChannelAccess | None:
    wanted = request.channel.name
    if any(c.name == wanted for c in calls_channels(request.subject, request.tenant_id)):
        return ChannelAccess()
    return None


CHANNELS = [
    ChannelSpec(
        kind="queue",
        list_name=CALLS_LIST,
        authorize=_authorize_calls,
        channels_for=calls_channels,
    )
]


async def _call_logged(envelope: EventEnvelope, session: AsyncSession) -> RealtimeEffects:
    del session
    channel = queue(envelope.tenant_id, CALLS_LIST)
    return RealtimeEffects(publications=[Publication(channel, CALLS_CHANGED, coalesce=True)])


ROUTES = [
    RealtimeRoute((AiSettingsChanged.event_type,), _settings_changed),
    RealtimeRoute((AiSummaryChanged.event_type,), _summary_changed),
    RealtimeRoute((AiCallLogged.event_type,), _call_logged),
]
