"""Discovery events on realtime (WP-011 pattern; docs/architecture/realtime.md).

A tenant-wide signal with no IDs, as MonetX connections have: the sources page refetches
(under discovery.view) when a source changes or one of its runs moves on. A run's progress is the
core's `system.import_run.changed`; only a source's runs (a `source_id`) raise the signal, so an
upload never does.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.events import EventEnvelope
from app.shared.imports.models import ImportRun
from app.shared.realtime import Publication, RealtimeEffects, RealtimeRoute, broadcast

SOURCES_CHANGED = "discovery.sources_changed"


def _signal(envelope: EventEnvelope) -> RealtimeEffects:
    return RealtimeEffects(
        publications=[Publication(broadcast(envelope.tenant_id), SOURCES_CHANGED)]
    )


async def _source_changed(envelope: EventEnvelope, session: AsyncSession) -> RealtimeEffects:
    del session
    return _signal(envelope)


async def _run_changed(envelope: EventEnvelope, session: AsyncSession) -> RealtimeEffects:
    source = await session.scalar(
        select(ImportRun.source_id).where(
            ImportRun.id == uuid.UUID(str(envelope.payload["run_id"]))
        )
    )
    return _signal(envelope) if source is not None else RealtimeEffects()


ROUTES = [
    RealtimeRoute(
        ("discovery.import_source.changed", "discovery.pickup_file.changed"), _source_changed
    ),
    RealtimeRoute(("system.import_run.changed",), _run_changed),
]

__all__ = ["ROUTES", "SOURCES_CHANGED"]
