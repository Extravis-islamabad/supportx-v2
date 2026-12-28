"""Folder pickup's service (D-248; WP-065; ADR-059 "Folder pickup").

A folder source's run reads one file, the oldest new one, from one of the folders the operator
listed for the tenant:
- **claim** (in the transaction that starts a scheduled run, or by the reader for a run someone
  started by hand: the API never touches the folder): look at the folder, leave out what is not a
  finished plain file of the source's kind and what was seen before unchanged, read candidates
  one at a time, and claim the first whose checksum this source never imported. Same content
  under a new name is recorded as a duplicate, never imported again; a refused file is recorded
  with its code. The checksum's claim is a unique index: two workers never import one file.
- **read** (the core's reader, in the worker): the claimed file is read again and must still
  have the claimed checksum, then goes through the file drop's own chain (scan, sniff, strict
  decode, the shared sheet reader).
- **finish** (on `system.import_run.changed`): the file's outcome is recorded, it is moved into
  the folder's archive only when the operator mounted it writable and asked for that, one audit
  entry is written per file, and the sources page hears a signal (IDs only).

Nothing here logs a path or a file's content: names, sizes, checksums and codes only, and the
file name only where the tenant's own admins see it (history, audit).
"""

import asyncio
import hashlib
import uuid
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import func, select, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import SESSION_TENANT_KEY
from app.modules.audit import WORKER, AuditActorType, record
from app.modules.discovery.domain import pickup as rules
from app.modules.discovery.events import PickupFileChanged, PickupOutcome
from app.modules.discovery.infra import file_drop
from app.modules.discovery.infra import pickup as disk
from app.modules.discovery.infra.models import ImportPickupFile, ImportSource
from app.shared import sheets
from app.shared.events import EventEnvelope, record_event
from app.shared.files.infra.scanner import Scanner
from app.shared.imports import domain as core
from app.shared.imports.models import ImportRun

log = structlog.get_logger(__name__)

AUDIT_ACTION = "discovery.pickup_file"
CHANGED = "import_pickup_changed"  # the claimed file is no longer what was claimed
NO_FILE = "import_pickup_no_file"  # nothing new in the folder (a manual run asked for one)
CLAIM_HELD = ("claimed", "imported", "failed")  # outcomes that hold a checksum's claim
COUNTED = CLAIM_HELD  # what the per-day cap counts


@dataclass
class Claim:
    """What a look at the folder found: the claimed file (if any) and whether more wait."""

    file: ImportPickupFile | None
    more: bool
    skipped: Counter[str] = field(default_factory=Counter)


def _tenant(session: AsyncSession) -> uuid.UUID:
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    return tenant


def installation_folders(settings: Settings) -> list[rules.Folder]:
    """The operator's folders, or none at all when the list is refused (logged by name)."""
    folders = [rules.Folder(f.name, str(f.tenant), f.path) for f in settings.import_pickup_folders]
    if problems := config_problems(settings):
        log.error("import_pickup_folders_refused", problems=problems)
        return []
    return folders


def config_problems(settings: Settings) -> list[str]:
    """What is wrong with the operator's folder list (folder names only, never a path)."""
    folders = [rules.Folder(f.name, str(f.tenant), f.path) for f in settings.import_pickup_folders]
    return rules.config_problems(settings.import_pickup_root, folders)


def offered(session: AsyncSession, settings: Settings | None = None) -> list[str]:
    """The folder names the caller's tenant may pick (none when nothing is listed)."""
    folders = installation_folders(settings or get_settings())
    return rules.offered(folders, str(_tenant(session)))


def _store(settings: Settings, row: ImportSource) -> disk.FolderStore:
    folder = rules.folder_for(
        installation_folders(settings), str(row.tenant_id), (row.settings or {}).get("folder")
    )
    if folder is None or settings.import_pickup_root is None:
        raise disk.PickupRefused(rules.FOLDER_NOT_OFFERED)
    return disk.FolderStore(settings.import_pickup_root, folder.path)


def _look(
    store: disk.FolderStore, file_format: str, now: datetime, settle: int
) -> tuple[list[rules.Entry], Counter[str]]:
    with store.opened() as opened:
        entries = opened.entries()
    eligible: list[rules.Entry] = []
    skipped: Counter[str] = Counter()
    for entry in entries:
        reason = rules.skip_reason(entry, file_format, now, settle)
        if reason is None:
            eligible.append(entry)
        else:
            skipped[reason] += 1
    return rules.oldest_first(eligible), skipped


def _read(store: disk.FolderStore, entry: rules.Entry) -> disk.ReadFile:
    with store.opened() as opened:
        return opened.read(entry, sheets.MAX_FILE_BYTES)  # I2's limit, never more


async def _seen(
    session: AsyncSession, source_id: uuid.UUID, entries: Sequence[rules.Entry]
) -> set[tuple[str, int, datetime]]:
    if not entries:
        return set()
    keys = [(e.name, e.size, e.mtime) for e in entries]
    rows = await session.execute(
        select(ImportPickupFile.name, ImportPickupFile.size, ImportPickupFile.mtime).where(
            ImportPickupFile.source_id == source_id,
            tuple_(ImportPickupFile.name, ImportPickupFile.size, ImportPickupFile.mtime).in_(keys),
        )
    )
    return {(n, s, m) for n, s, m in rows.all()}


async def _today(session: AsyncSession, source_id: uuid.UUID, now: datetime) -> int:
    count = await session.scalar(
        select(func.count()).where(
            ImportPickupFile.source_id == source_id,
            ImportPickupFile.created_at >= now - timedelta(days=1),
            ImportPickupFile.outcome.in_(COUNTED),
        )
    )
    return int(count or 0)


async def _holder(session: AsyncSession, source_id: uuid.UUID, sha: str) -> ImportPickupFile | None:
    found: ImportPickupFile | None = await session.scalar(
        select(ImportPickupFile).where(
            ImportPickupFile.source_id == source_id,
            ImportPickupFile.sha256 == sha,
            ImportPickupFile.outcome.in_(CLAIM_HELD),
        )
    )
    return found


async def _recorded(  # noqa: PLR0913 - one file's facts, keyword-only
    session: AsyncSession,
    row: ImportSource,
    entry: rules.Entry,
    *,
    outcome: PickupOutcome,
    sha: str | None = None,
    code: str | None = None,
    duplicate_of: uuid.UUID | None = None,
) -> ImportPickupFile:
    """A file row that is final at once (a duplicate or a refusal): written, audited, signalled."""
    file = ImportPickupFile(
        tenant_id=row.tenant_id,
        source_id=row.id,
        name=entry.name,
        size=entry.size,
        mtime=entry.mtime,
        sha256=sha,
        outcome=outcome,
        code=code,
        duplicate_of=duplicate_of,
    )
    session.add(file)
    await session.flush()
    await _audit(session, row, file)
    await _signal(session, file)
    return file


async def claim_next(
    session: AsyncSession, row: ImportSource, *, now: datetime, settings: Settings | None = None
) -> Claim:
    """Claim the oldest new file of a folder source (PickupRefused when the folder can't be used).

    Runs in the caller's transaction: the run that reads the file starts in the same one, so a
    claim never outlives a run that failed to start.
    """
    settings = settings or get_settings()
    store = _store(settings, row)
    if await _today(session, row.id, now) >= settings.import_pickup_per_day:
        log.info("import_pickup_daily_cap", source_id=str(row.id))
        return Claim(None, more=False)
    file_format = str(rules.with_defaults(row.settings or {})["format"])
    candidates, skipped = await asyncio.to_thread(
        _look, store, file_format, now, settings.import_pickup_settle_seconds
    )
    seen = await _seen(session, row.id, candidates)
    fresh = [e for e in candidates if (e.name, e.size, e.mtime) not in seen]
    skipped[rules.SKIP_SEEN] += len(candidates) - len(fresh)
    for n, entry in enumerate(fresh[: rules.READS_MAX]):
        claimed = await _try(session, row, store, entry, skipped)
        if claimed is not None:
            return Claim(claimed, more=len(fresh) > n + 1, skipped=skipped)
    return Claim(None, more=len(fresh) > rules.READS_MAX, skipped=skipped)


async def _try(
    session: AsyncSession,
    row: ImportSource,
    store: disk.FolderStore,
    entry: rules.Entry,
    skipped: Counter[str],
) -> ImportPickupFile | None:
    try:
        read = await asyncio.to_thread(_read, store, entry)
    except disk.FileChanged:
        skipped[rules.SKIP_UNSETTLED] += 1
        return None
    except disk.PickupRefused as refused:
        await _recorded(session, row, entry, outcome="refused", code=refused.code)
        return None
    sha = hashlib.sha256(read.content).hexdigest()
    listed = rules.Entry(entry.name, regular=True, size=read.size, mtime=read.mtime)
    holder = await _holder(session, row.id, sha)
    if holder is not None:
        await _recorded(session, row, listed, outcome="duplicate", sha=sha, duplicate_of=holder.id)
        return None
    file = ImportPickupFile(
        tenant_id=row.tenant_id,
        source_id=row.id,
        name=listed.name,
        size=listed.size,
        mtime=listed.mtime,
        sha256=sha,
        outcome="claimed",
    )
    savepoint = await session.begin_nested()
    session.add(file)
    try:
        await session.flush()
    except IntegrityError:  # another worker claimed the same content a moment ago
        await savepoint.rollback()
        holder = await _holder(session, row.id, sha)
        await _recorded(
            session,
            row,
            listed,
            outcome="duplicate",
            sha=sha,
            duplicate_of=holder.id if holder else None,
        )
        return None
    await savepoint.commit()
    return file


async def attach(session: AsyncSession, file: ImportPickupFile, run: ImportRun) -> None:
    """Link the claimed file to the run that reads it (same transaction), and signal."""
    file.run_id = run.id
    await session.flush()
    await _signal(session, file)


async def read_claimed(  # noqa: PLR0913 - the run, its source and the scan policy, keyword-only
    session: AsyncSession,
    row: ImportSource,
    run: ImportRun,
    *,
    scanner: Scanner,
    scan_required: bool,
    settings: Settings | None = None,
) -> file_drop.DropRows:
    """The core's reader for a folder run: the claimed file, checked again, through I2's chain."""
    settings = settings or get_settings()
    file = await session.scalar(select(ImportPickupFile).where(ImportPickupFile.run_id == run.id))
    if file is None:
        # "Run now": the run started without a file; claim the next one into it here, in the
        # run's own transaction (a refusal fails the run and keeps what the look recorded).
        claim = await claim_next(session, row, now=datetime.now(UTC), settings=settings)
        if claim.file is None:
            raise core.ReaderRefused(NO_FILE)
        await attach(session, claim.file, run)
        file = claim.file
    store = _store(settings, row)
    entry = rules.Entry(file.name, regular=True, size=file.size, mtime=file.mtime)
    try:
        read = await asyncio.to_thread(_read, store, entry)
    except disk.FileChanged:
        raise core.ReaderRefused(CHANGED) from None
    if hashlib.sha256(read.content).hexdigest() != file.sha256:
        raise core.ReaderRefused(CHANGED)
    values = rules.with_defaults(row.settings or {})
    await file_drop.scan(read.content, scanner, required=scan_required)
    return file_drop.read(
        read.content,
        file_format=str(values["format"]),
        header_row=int(str(values["header_row"])),
        encoding=str(values["encoding"]),
    )


async def finish(
    session: AsyncSession, envelope: EventEnvelope, settings: Settings | None = None
) -> None:
    """On a run's end: the file's outcome, the archive when allowed, its audit and a signal.

    Idempotent: a file already past `claimed` is left alone (a replayed event changes nothing).
    """
    if envelope.payload.get("status") not in core.FINISHED:
        return
    run_id = uuid.UUID(str(envelope.payload["run_id"]))
    file = await session.scalar(
        select(ImportPickupFile)
        .where(ImportPickupFile.run_id == run_id, ImportPickupFile.outcome == "claimed")
        .with_for_update()
    )
    if file is None:
        return
    run = await session.get(ImportRun, run_id)
    row = await session.get(ImportSource, file.source_id)
    if run is None or row is None:  # pragma: no cover - both are kept (RESTRICT, soft delete)
        return
    status = str(envelope.payload["status"])
    if run.dry_run:
        file.outcome = "checked"  # a dry run never uses the file up
    elif status == core.ImportRunStatus.DONE:
        file.outcome = "imported"
    else:
        file.outcome = "failed"
        # The run's labelled failure; a cancelled run has none (its status says it all).
        file.code = run.failure if status == core.ImportRunStatus.FAILED else None
    settings = settings or get_settings()
    if file.outcome == "imported" and settings.import_pickup_archive:
        file.archived_at = await _archived(settings, row, file)
    await session.flush()
    await _audit(session, row, file)
    await _signal(session, file)


async def _archived(
    settings: Settings, row: ImportSource, file: ImportPickupFile
) -> datetime | None:
    now = datetime.now(UTC)
    try:
        store = _store(settings, row)
    except disk.PickupRefused:
        return None

    def move() -> bool:
        with store.opened() as opened:
            return opened.archive(file.name, now.date().isoformat())

    try:
        moved = await asyncio.to_thread(move)
    except disk.PickupRefused:
        moved = False
    if not moved:
        log.info("import_pickup_kept_in_place", source_id=str(row.id), file_id=str(file.id))
    return now if moved else None


async def _audit(session: AsyncSession, row: ImportSource, file: ImportPickupFile) -> None:
    await record(
        session,
        action_code=AUDIT_ACTION,
        facts=WORKER,
        object_type="import_source",
        object_id=row.id,
        details={
            "file_id": str(file.id),
            "folder": (row.settings or {}).get("folder"),
            "name": file.name,
            "size": file.size,
            "sha256": file.sha256,
            "outcome": file.outcome,
            "code": file.code,
            "run_id": str(file.run_id) if file.run_id else None,
            "archived": file.archived_at is not None,
        },
        actor=(AuditActorType.SYSTEM, None),
    )


async def _signal(session: AsyncSession, file: ImportPickupFile) -> None:
    await record_event(
        session,
        PickupFileChanged(
            source_id=file.source_id,
            file_id=file.id,
            outcome=file.outcome,  # type: ignore[arg-type]  # stored codes are the Literal's
            version=file.version,
        ),
        aggregate_id=file.source_id,
        aggregate_version=file.version,
    )


async def files_of(
    session: AsyncSession, source_id: uuid.UUID, *, limit: int = 50
) -> list[ImportPickupFile]:
    """A folder source's files, newest first (the history's per-file rows)."""
    return list(
        await session.scalars(
            select(ImportPickupFile)
            .where(ImportPickupFile.source_id == source_id)
            .order_by(ImportPickupFile.created_at.desc(), ImportPickupFile.id.desc())
            .limit(limit)
        )
    )


__all__ = [
    "AUDIT_ACTION",
    "CHANGED",
    "NO_FILE",
    "Claim",
    "attach",
    "claim_next",
    "config_problems",
    "files_of",
    "finish",
    "installation_folders",
    "offered",
    "read_claimed",
]
