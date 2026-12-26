"""A source's runs: started by its schedule or "run now", read by its connector (ADR-059).

The runs themselves are the shared core's (ADR-061): `start_scheduled` queues one as the
source's service identity, the core's worker reads it through the reader registered here for
the connector's kind, and `runs_of_source` lists them. One active run per source is the core's
rule; a start that meets a running one is skipped, labelled `import_source_busy`.

The reader re-checks at run start, never only at save (lane B's I1 condition 1):
- the source still exists (`import_source_gone`);
- the licence still includes discovery (`entitlement_required`, rule f);
- its service identity is still active (`import_identity_inactive`);
- its connector can read here (`import_connector_unavailable` for a kind with no reader).
Any of these fails the run before a row is read; nothing is applied.

A file drop (I2) is then fetched, scanned and parsed in `infra.file_drop`, its failures labelled.
A folder source (D-248) is read only in the worker, which has the folder mounted; the API never
touches it. Its schedule claims the next file when it starts the run, in the same transaction
(no new file, no run); "run now" starts the run alone and the reader claims the file into it (or
ends the run "no new file"). The reader reads the claimed file again and sends it through the
file drop's chain.
The file is read inside the reader call, so the run's row lock is held for the download (60 s at
most); a core prepare() step before the lock is lane C's agreed follow-up.
"""

import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.database import SESSION_TENANT_KEY, Database, TenantAwareSession
from app.core.errors import Conflict, EntitlementRequired, NotFound, PermissionDenied
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules import licensing
from app.modules.discovery.domain import file_drop as drop_rules
from app.modules.discovery.domain import rest_pull as rest_rules
from app.modules.discovery.domain import sources as rules
from app.modules.discovery.infra import file_drop, rest_pull
from app.modules.discovery.infra import pickup as disk
from app.modules.discovery.infra.models import ImportSource
from app.modules.discovery.service import pickup
from app.modules.discovery.service.sources import (
    FEATURE,
    SourceRepository,
    credential_for_run,
    credential_info,
)
from app.modules.identity_access import service_identity
from app.shared import sheets
from app.shared.egress import installation_allowance
from app.shared.files.infra.scanner import ClamdScanner, NoScanner, Scanner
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
FOLDER_AGAIN = timedelta(minutes=1)  # a folder with files waiting drains one file per tick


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
    # A folder source's run starts without its file: the API never touches the folder (the
    # coordinator's D-248 review). The worker's reader claims the next file into this run, or
    # ends it "no new file in the folder".
    return await _start(session, row, dry_run=dry_run)


async def _start_folder(
    session: AsyncSession, row: ImportSource, *, dry_run: bool, now: datetime
) -> tuple[ImportRun | None, bool]:
    """Claim the next file and start its run together; (None, more) when there is none.

    One savepoint holds both: a start refused (busy, a mapping gone) takes the claim back, so a
    file is never left claimed by a run that never began.
    """
    savepoint = await session.begin_nested()
    try:
        claim = await pickup.claim_next(session, row, now=now)
        if claim.file is None:
            await savepoint.commit()  # duplicates and refusals found on the way are kept
            return None, claim.more
        run = await _start(session, row, dry_run=dry_run)
        await pickup.attach(session, claim.file, run)
    except BaseException:
        await savepoint.rollback()
        raise
    await savepoint.commit()
    return run, claim.more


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
        again = False  # a folder with more files waiting is due again at the next tick
        try:
            if row.connector == rules.ConnectorKind.FOLDER:
                run, again = await _start_folder(session, row, dry_run=False, now=now)
                queued += run is not None
            else:
                await _start(session, row, dry_run=False)
                queued += 1
        except scheduling.ImportSourceBusy:
            log.info("import_source_busy", source_id=str(row.id))
            again = row.connector == rules.ConnectorKind.FOLDER  # its files still wait
        except (NotFound, Conflict) as refused:  # the target gone or its mapping refused
            log.warning("import_source_not_started", source_id=str(row.id), code=refused.code)
        except disk.PickupRefused as refused:  # the folder gone from the list or unreadable
            log.warning("import_source_not_started", source_id=str(row.id), code=refused.code)
        # A scheduler's own bookkeeping: no version bump, so an admin's open edit stays valid.
        row.next_run_at = (
            now + FOLDER_AGAIN
            if again
            else rules.next_run_at(now, row.schedule_minutes, enabled=row.enabled)
        )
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

    A file drop (I2) is fetched and read whole; a REST pull (I3) reads its first page here, so
    the run knows its header, and the rest as the core asks for rows.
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
    if row.connector == rules.ConnectorKind.FILE_DROP:
        return await _read_drop(session, row)
    if row.connector == rules.ConnectorKind.REST:
        return await _read_rest(session, row, run.id)
    if row.connector == rules.ConnectorKind.FOLDER:
        settings = get_settings()
        return await pickup.read_claimed(
            session,
            row,
            run,
            scanner=_scanner(settings),
            scan_required=settings.files_scan_required,
        )
    raise core.ReaderRefused(rules.CONNECTOR_UNAVAILABLE)


_SCANNERS: list[Scanner] = []


def _scanner(settings: Settings) -> Scanner:
    """The installation's virus scanner, built once (tests replace it with `use_scanner`)."""
    if not _SCANNERS:
        _SCANNERS.append(
            ClamdScanner.from_address(
                settings.files_clamd_address, settings.files_clamd_timeout_seconds
            )
            if settings.files_clamd_address
            else NoScanner()
        )
    return _SCANNERS[0]


def use_scanner(replacement: Scanner | None) -> None:
    """Tests: a fake scanner (None: back to the settings)."""
    _SCANNERS[:] = [] if replacement is None else [replacement]


async def _read_drop(session: AsyncSession, row: ImportSource) -> file_drop.DropRows:
    """Fetch, scan and parse the source's file (every failure a labelled code)."""
    settings = get_settings()
    values = drop_rules.with_defaults(dict(row.settings or {}))
    if drop_rules.problems(dict(row.settings or {})):  # stored before a rule tightened
        raise core.ReaderRefused(drop_rules.SETTING_INVALID)
    credential = None
    info = await credential_info(session, row.id)
    if info is not None:
        value = await credential_for_run(session, settings, row.id)
        if value is None:  # set but unreadable here: never fetch without it (fail closed)
            raise file_drop.FileDropRefused(file_drop.CREDENTIAL_UNREADABLE)
        credential = file_drop.Credential(str(info.secret_type), value)
    content = await file_drop.fetch(
        str(values["url"]),
        credential=credential,
        allowance=installation_allowance(settings),
        tenant_id=row.tenant_id,
        max_bytes=sheets.MAX_FILE_BYTES,  # the import's own file limit, never more
    )
    await file_drop.scan(content, _scanner(settings), required=settings.files_scan_required)
    return file_drop.read(
        content,
        file_format=str(values["format"]),
        header_row=int(str(values["header_row"])),
        encoding=str(values["encoding"]),
    )


def _stop_check(session: AsyncSession, run_id: uuid.UUID) -> rest_pull.Stopped:
    """Whether the run was asked to stop (cancel, pause, removal): read in its own short session.

    The pull reads its later pages after the run's locked session has closed, and a wait for a
    Retry-After must stop when a person stops the run (lane B's I3 condition 4). The core's
    worker hands the reader only the session, so this opens a sibling one on the same engine
    with the same tenant context (RLS applies as in the run's own).
    """
    bind, context = session.bind, session.info[SESSION_TENANT_KEY]
    sessions = async_sessionmaker(
        bind, expire_on_commit=False, sync_session_class=TenantAwareSession
    )

    async def stopped() -> bool:
        async with sessions(info={SESSION_TENANT_KEY: context}) as check, check.begin():
            asked = await check.scalar(
                select(ImportRun.cancel_requested).where(ImportRun.id == run_id)
            )
        return asked is not False  # a run gone, or asked to stop

    return stopped


async def _read_rest(
    session: AsyncSession, row: ImportSource, run_id: uuid.UUID
) -> rest_pull.RestRows:
    """The pull's first page now; the rest as rows are read (every failure a labelled code)."""
    settings = get_settings()
    stored = dict(row.settings or {})
    if rest_rules.problems(stored):  # stored before a rule tightened
        raise core.ReaderRefused(rest_rules.SETTING_INVALID)
    if not row.match_key:  # a restart reads again from row 1: only a match key keeps it safe
        raise core.ReaderRefused(rest_rules.MATCH_KEY_REQUIRED)
    credential = None
    info = await credential_info(session, row.id)
    if info is not None:
        value = await credential_for_run(session, settings, row.id)
        if value is None:  # set but unreadable here: never call without it (fail closed)
            raise rest_pull.RestRefused(rest_pull.CREDENTIAL_UNREADABLE)
        credential = rest_pull.Credential(str(info.secret_type), value)
    pull = rest_pull.Pull(
        settings=rest_rules.with_defaults(stored),
        credential=credential,
        allowance=installation_allowance(settings),
        tenant_id=row.tenant_id,
        stopped=_stop_check(session, run_id),
        egress=_REST_EGRESS,
        **({"sleep": _REST_SLEEP[0]} if _REST_SLEEP else {}),  # type: ignore[arg-type]  # tests' fake sleep
    )
    return await rest_pull.start(pull)


_REST_EGRESS: dict[str, object] = {}  # tests: a resolver and a mock backend (`use_rest_egress`)
_REST_SLEEP: list[Callable[[float], Awaitable[None]]] = []  # tests: a fake wait


def use_rest_egress(
    options: dict[str, object] | None,
    *,
    sleep: Callable[[float], Awaitable[None]] | None = None,
) -> None:
    """Tests: the pull's calls through a fake backend and resolver, its waits through a fake sleep.

    None (and no sleep) puts the real ones back.
    """
    _REST_EGRESS.clear()
    _REST_EGRESS.update(options or {})
    _REST_SLEEP[:] = [] if sleep is None else [sleep]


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
    "use_rest_egress",
    "use_scanner",
]
