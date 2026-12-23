"""A source's runs: started by its schedule or "run now", read by its connector (ADR-059).

The runs themselves are the shared core's (ADR-061): `start_scheduled` queues one as the
source's service identity, the core's worker reads it through the reader registered here for
the connector's kind, and `runs_of_source` lists them. One active run per source is the core's
rule; a start that meets a running one is skipped, labelled `import_source_busy`.

The reader re-checks at run start, never only at save (lane B's I1 condition 1):
- the source still exists (`import_source_gone`);
- the licence still includes discovery (`entitlement_required`, rule f);
- its service identity is still active (`import_identity_inactive`);
- its connector can read here (`import_connector_unavailable` until I2/I3 add them).
Any of these fails the run before a row is read; nothing is applied.
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import SESSION_TENANT_KEY, Database
from app.core.errors import Conflict, EntitlementRequired, NotFound, PermissionDenied
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules import licensing
from app.modules.discovery.domain import sources as rules
from app.modules.discovery.infra.models import ImportSource
from app.modules.discovery.service.sources import FEATURE, SourceRepository
from app.modules.identity_access import service_identity
from app.shared.imports import domain as core
from app.shared.imports import scheduling
from app.shared.imports.models import ImportRun
from app.shared.tenants import PausedCategory, Skip, each_tenant

log = get_logger(__name__)

SOURCE_GONE = "import_source_gone"
SOURCE_PAUSED = "import_source_paused"
# A source changes records in the background: it pauses while the licence is read-only and
# catches up on restore (ADR-061 §7, as the MonetX topology import, D-201).
WHEN_READ_ONLY = Skip(PausedCategory.TOPOLOGY_IMPORT)
DUE_PER_TICK = 50


def _tenant(session: AsyncSession) -> uuid.UUID:
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    return tenant


async def _start(session: AsyncSession, row: ImportSource, *, dry_run: bool) -> ImportRun:
    return await scheduling.start_scheduled(
        session,
        tenant_id=row.tenant_id,
        target_code=row.target,
        mode=core.ImportRunMode(row.mode),
        match_key=row.match_key,
        mapping=list(row.mapping or []),
        source_kind=row.connector,
        source_id=row.id,
        scope=dict(row.scope or {}),
        actor_id=row.service_identity_id,
        dry_run=dry_run,
    )


async def run_now(session: AsyncSession, source_id: uuid.UUID, *, dry_run: bool) -> ImportRun:
    """Queue a run of the source at once (409 import_source_busy while one is running).

    A paused source runs only when it is switched on again (409 import_source_paused). The run
    acts as the source's identity, whoever asked for it: what it may change is the identity's.
    """
    await licensing.require_feature(_tenant(session), FEATURE)
    row = await SourceRepository(session).get(source_id)
    if not row.enabled:
        raise Conflict(code=SOURCE_PAUSED)
    return await _start(session, row, dry_run=dry_run)


async def runs_of(
    session: AsyncSession, source_id: uuid.UUID, *, before: uuid.UUID | None, limit: int
) -> tuple[list[ImportRun], uuid.UUID | None]:
    """The source's runs, newest first (404 when the source is gone)."""
    await SourceRepository(session).get(source_id)
    return await scheduling.runs_of_source(session, source_id, before=before, limit=limit)


async def queue_due(session: AsyncSession, now: datetime) -> int:
    """Queue every due source's run, and move each one's next run on; how many were queued.

    Locked SKIP LOCKED, so two workers never queue one source twice. A source whose last run
    is still going is skipped this time (busy), never queued twice: its next run moves on.
    """
    due = list(
        await session.scalars(
            select(ImportSource)
            .where(
                ImportSource.deleted_at.is_(None),
                ImportSource.enabled.is_(True),
                ImportSource.next_run_at.is_not(None),
                ImportSource.next_run_at <= now,
            )
            .order_by(ImportSource.next_run_at, ImportSource.id)
            .limit(DUE_PER_TICK)
            .with_for_update(skip_locked=True)
        )
    )
    queued = 0
    for row in due:
        try:
            await _start(session, row, dry_run=False)
            queued += 1
        except scheduling.ImportSourceBusy:
            log.info("import_source_busy", source_id=str(row.id))
        except (NotFound, Conflict) as refused:  # the target gone or its mapping refused
            log.warning("import_source_not_started", source_id=str(row.id), code=refused.code)
        # A scheduler's own bookkeeping: no version bump, so an admin's open edit stays valid.
        row.next_run_at = rules.next_run_at(now, row.schedule_minutes, enabled=row.enabled)
    await session.flush()
    return queued


async def source_schedule(database: Database, settings: Settings) -> None:
    """Every minute: each writable, licensed tenant's due sources (RLS per tenant)."""
    del settings
    async for tenant in each_tenant(
        database, purpose="discovery__import_sources", when_read_only=WHEN_READ_ONLY
    ):
        if not await licensing.has_feature(tenant, FEATURE):
            continue
        try:
            async with database.tenant_session(TenantContext(tenant)) as session:
                await queue_due(session, datetime.now(UTC))
        except Exception:  # pragma: no cover - one tenant's failure must not stop the others
            log.exception("import_sources_failed", tenant_id=str(tenant))


async def read_source(session: AsyncSession, run: ImportRun) -> core.RowReader:
    """The core's reader for a discovery run: every check at run start, then the connector.

    I1 has no connector yet: a run that passes every check still fails, labelled, rather than
    pretend to read (I2 adds file drops, I3 the REST pull).
    """
    if run.source_id is None:
        raise core.ReaderRefused(SOURCE_GONE)
    row = await session.scalar(
        select(ImportSource).where(
            ImportSource.id == run.source_id, ImportSource.deleted_at.is_(None)
        )
    )
    if row is None:
        raise core.ReaderRefused(SOURCE_GONE)
    if not await licensing.has_feature(row.tenant_id, FEATURE):
        raise core.ReaderRefused(EntitlementRequired.code)
    try:
        identity = await service_identity(session, row.service_identity_id)
    except (NotFound, PermissionDenied):  # gone, or (never) not a service identity
        raise core.ReaderRefused(rules.IDENTITY_INACTIVE) from None
    if not identity.active or identity.id != run.actor_id:
        raise core.ReaderRefused(rules.IDENTITY_INACTIVE)
    raise core.ReaderRefused(rules.CONNECTOR_UNAVAILABLE)


def register() -> None:
    """Discovery reads its own kinds' runs (at import, for the workers too; idempotent)."""
    for kind in rules.ConnectorKind:
        scheduling.register_reader(kind.value, read_source)


__all__ = [
    "SOURCE_GONE",
    "SOURCE_PAUSED",
    "WHEN_READ_ONLY",
    "queue_due",
    "read_source",
    "register",
    "run_now",
    "runs_of",
    "source_schedule",
]
