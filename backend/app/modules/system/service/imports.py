"""The shared import core's people side (ADR-061): starting, reading and running imports.

The core (app/shared/imports) can't see who someone is or what the licence allows, so this
module does those checks and hands the core an `ImportActor`. As the files API lives here, so do
the import API, the worker schedule and the file owner check for `import_run` (lane B's B2).

- **Upload (B1):** the file's bytes come in the create request and are stored through the files
  module (quota, ClamAV, encryption) to owner `import_run`, in the run's own transaction. There
  is no file-ID parameter, so no one can point a run at a file that isn't their own upload.
- **Reading (B3):** a run, its rows and their review payloads are its actor's, or anyone's who
  holds the target's permission at scope `all`; anyone else gets 404.
- **Running:** the worker reads the file back as the run's actor (a scan still running leaves
  the run queued), through the D-092 limits, and the core does the rest.
"""

import uuid
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import Database
from app.core.errors import (
    Conflict,
    EntitlementRequired,
    FieldError,
    NotFound,
    PermissionDenied,
    ValidationFailed,
)
from app.core.tenancy import TenantContext
from app.modules import licensing
from app.modules.identity_access import Subject, subject_for
from app.modules.system.service import files as file_jobs
from app.shared import sheets
from app.shared.events import EventEnvelope, record_event
from app.shared.files.ports import Action, Actor, Owner, OwnerType
from app.shared.files.service.access import read_file
from app.shared.files.service.cleanup import purge_record
from app.shared.files.service.core import FileServices
from app.shared.files.service.uploads import Target as FileTarget
from app.shared.files.service.uploads import upload
from app.shared.history.conflicts import stale_version
from app.shared.imports import domain, runs, scheduling
from app.shared.imports.domain import (
    READER_MISSING,
    ImportActorType,
    ImportDecision,
    ImportOutcome,
    ImportRowState,
    ImportRunMode,
    ImportRunStatus,
    ImportTrigger,
    SourceRow,
)
from app.shared.imports.events import ImportRowDecided, ImportRunChanged
from app.shared.imports.models import ImportRow, ImportRun
from app.shared.imports.ports import ImportActor, RowInput, Target, target, targets
from app.shared.realtime import (
    ChannelAccess,
    ChannelRequest,
    ChannelSpec,
    Publication,
    RealtimeEffects,
    RealtimeRoute,
    personal,
)
from app.shared.realtime import record as record_channel
from app.shared.tenants import Keep, PausedCategory, Refuse, each_tenant

RECORD_TYPE = "import_run"
MAX_FILE_BYTES = sheets.MAX_FILE_BYTES
FILE_SOURCE = "import"
RUN_NOT_FOUND = "import_run_not_found"
TARGET_NOT_FOUND = "import_target_not_found"
NOT_CHECKED = "import_run_not_checked"
NOT_YOURS = "import_run_not_yours"
STALLED = "import_run_stalled"
FILE_GONE = "import_file_gone"
FILE_NOT_READY = "import_file_not_ready"
OWNER_NOT_FOUND = "file_owner_not_found"
# ADR-055 (D-201): a run asked for while the licence is read-only fails, labelled; the person
# uploads it again after a restore (as the asset and knowledge imports do).
WHEN_READ_ONLY = Refuse(PausedCategory.QUEUED_JOBS)
PURGE_READ_ONLY = Keep("D-201: housekeeping keeps running")


def _not_found(code: str = RUN_NOT_FOUND) -> NotFound:
    return NotFound(code=code)


async def importable(subject: Subject, code: str) -> Target:
    """The target, if this person may import into it now (feature and right); else 404/403."""
    found = target(code)
    if found is None:
        raise _not_found(TARGET_NOT_FOUND)
    await licensing.require_feature(subject.tenant_id, found.feature)
    if not subject.holds(found.permission):
        raise PermissionDenied(code="permission_denied")
    return found


async def importable_targets(subject: Subject) -> list[Target]:
    """Every target this person may import into now."""
    from app.shared.imports.ports import targets  # noqa: PLC0415 - the registry, at call time

    return [
        candidate
        for candidate in targets()
        if subject.holds(candidate.permission)
        and await licensing.has_feature(subject.tenant_id, candidate.feature)
    ]


def sees_all(subject: Subject, run: ImportRun) -> bool:
    """Whether this person reads every run of its target (the permission at scope `all`)."""
    found = target(run.target)
    return found is not None and subject.broadest_scope(found.permission) == "all"


def may_read(subject: Subject, run: ImportRun) -> bool:
    """B3: the run's actor, or the target's permission at scope `all`."""
    mine = run.actor_type == ImportActorType.USER and run.actor_id == subject.user_id
    return mine or sees_all(subject, run)


@dataclass(frozen=True, slots=True)
class UploadReader:
    """An uploaded file's rows (a replayable reader: the same rows every time)."""

    content: bytes
    file_format: str
    limits: domain.Limits
    replayable: bool = True

    def _all(self) -> list[list[str]]:
        sheet_limits = sheets.SheetLimits(
            max_rows=self.limits.max_rows,
            max_columns=self.limits.max_columns,
            max_cell_chars=self.limits.max_cell_chars,
        )
        return list(sheets.raw_rows(self.file_format, self.content, sheet_limits))

    def header(self) -> Sequence[str]:
        """The first row of the file."""
        rows = self._all()
        return rows[0] if rows else []

    async def rows(self) -> AsyncIterator[SourceRow]:
        """The data rows, numbered as the person sees them (the header is row 1)."""
        for number, cells in enumerate(self._all()[1:], start=2):
            yield SourceRow(number, cells)


def _refused(refused: sheets.SheetRefused) -> ValidationFailed:
    return ValidationFailed(
        code=f"import_{refused.code}", params={"max_mb": MAX_FILE_BYTES // 2**20}
    )


async def _bytes(data: bytes) -> AsyncIterator[bytes]:
    yield data


async def start(  # noqa: PLR0913 - the upload's facts, explicit
    session: AsyncSession,
    services: FileServices,
    subject: Subject,
    *,
    target_code: str,
    mode: ImportRunMode,
    match_key: str | None,
    mapping: Sequence[str],
    file_name: str,
    content: bytes,
    dry_run: bool = True,
) -> ImportRun:
    """Keep the file with a new run and queue it (a dry run unless asked otherwise)."""
    found = await importable(subject, target_code)
    try:
        sheets.file_format(file_name, content)  # CSV or XLSX, or refused now
        if len(content) > MAX_FILE_BYTES:
            raise sheets.SheetRefused(sheets.FILE_TOO_LARGE)  # noqa: TRY301 - one refusal path
    except sheets.SheetRefused as refused:
        raise _refused(refused) from None
    fields = {spec.key: spec for spec in found.fields()}
    match_key = domain.default_match_key(list(fields.values()), match_key)
    problems = domain.mapping_problems(mapping, fields, match_key)
    if problems:
        raise ValidationFailed(
            errors=[
                FieldError(
                    field=f"body.mapping.{key}", code=code, message_key=f"errors.field.{code}"
                )
                for key, code in problems
            ]
        )
    run = ImportRun(
        tenant_id=subject.tenant_id,
        target=found.code,
        trigger=ImportTrigger.MANUAL.value,
        source_kind="upload",
        actor_type=ImportActorType.USER.value,
        actor_id=subject.user_id,
        mode=mode.value,
        match_key=match_key,
        mapping=list(mapping),
        dry_run=dry_run,
        status=ImportRunStatus.QUEUED.value,
        file_name=file_name[:255] or "import",
    )
    session.add(run)
    await session.flush()
    stored, _ = await upload(
        session,
        services,
        subject,
        FileTarget(OwnerType.IMPORT_RUN, run.id),
        name=run.file_name or "import",
        declared_size=len(content),
        body=_bytes(content),
        source=FILE_SOURCE,
    )
    run.file_id = stored.id
    await session.flush()
    await runs.changed(session, run)
    return run


@dataclass(frozen=True, slots=True)
class Preview:
    """A file's first rows and a suggested mapping; nothing is stored."""

    header: Sequence[str]
    rows: Sequence[Sequence[str]]
    suggested: Sequence[str]


async def preview(subject: Subject, *, target_code: str, file_name: str, content: bytes) -> Preview:
    """Read the request's own bytes (B1): the header, a few rows, the mapping it suggests."""
    found = await importable(subject, target_code)
    try:
        file_format = sheets.file_format(file_name, content)
        reader = UploadReader(content, file_format, found.limits.within(domain.Limits()))
        header = [h[: domain.MAX_CELL_CHARS] for h in reader.header()]
        rows = [row.cells async for row in reader.rows()][: domain.PREVIEW_ROWS]
    except sheets.SheetRefused as refused:
        raise _refused(refused) from None
    return Preview(header, rows, domain.suggest(header, list(found.fields())))


async def get(session: AsyncSession, subject: Subject, run_id: uuid.UUID) -> ImportRun:
    """One run this person may read (B3); 404 otherwise, never "not yours"."""
    run = await session.scalar(
        select(ImportRun).where(ImportRun.id == run_id, ImportRun.deleted_at.is_(None))
    )
    if run is None or not may_read(subject, run):
        raise _not_found()
    return run


PAGE = 50
MAX_PAGE = 200


async def recent(
    session: AsyncSession, subject: Subject, *, before: uuid.UUID | None = None, limit: int = PAGE
) -> tuple[list[ImportRun], uuid.UUID | None]:
    """The person's own runs and those of targets they read at scope `all`, newest first.

    Filtered in SQL (lane A's #988 review, point 3: never the newest N filtered in Python, which
    lost a person's older runs), a page at a time by ID (UUIDv7: newest first). Returns the page
    and the ID to go on before (None: the last page).
    """
    overseen = [t.code for t in targets() if subject.broadest_scope(t.permission) == "all"]
    mine = (ImportRun.actor_type == ImportActorType.USER.value) & (
        ImportRun.actor_id == subject.user_id
    )
    readable = or_(mine, ImportRun.target.in_(overseen)) if overseen else mine
    query = select(ImportRun).where(ImportRun.deleted_at.is_(None), readable)
    if before is not None:
        query = query.where(ImportRun.id < before)
    size = max(1, min(limit, MAX_PAGE))
    found = list(await session.scalars(query.order_by(ImportRun.id.desc()).limit(size + 1)))
    page = found[:size]
    return page, (page[-1].id if len(found) > size else None)


async def rows_of(  # noqa: PLR0913 - the run, its filter and its page, explicit
    session: AsyncSession,
    subject: Subject,
    run_id: uuid.UUID,
    *,
    outcome: str | None = None,
    after: int | None = None,
    limit: int = PAGE,
) -> tuple[list[ImportRow], int | None]:
    """The kept rows of a run this person may read (B3), a page at a time by row number.

    Lane A's #988 review, point 1: below scope `all`, a row whose record the reader may not see
    (the target's `visible`) shows neither its record nor its review payload; and every reader
    gets the payloads as the target's field access allows them (its `review_for`, ADR-047).
    The rows are detached copies: nothing read here is ever written back.
    """
    run = await get(session, subject, run_id)
    query = select(ImportRow).where(ImportRow.run_id == run.id)
    if outcome is not None:
        query = query.where(ImportRow.outcome == outcome)
    if after is not None:
        query = query.where(ImportRow.row_number > after)
    size = max(1, min(limit, MAX_PAGE))
    found = list(await session.scalars(query.order_by(ImportRow.row_number).limit(size + 1)))
    page, more = found[:size], len(found) > size
    for row in page:
        session.expunge(row)  # shown, never saved: the filtering below must not reach the table
    for row, (record_id, review) in zip(
        page, await _as_read(session, subject, run, page), strict=True
    ):
        row.record_id, row.review = record_id, review
    return page, (page[-1].row_number if more else None)


async def row_shown(
    session: AsyncSession, subject: Subject, run: ImportRun, row: ImportRow
) -> tuple[uuid.UUID | None, dict[str, Any] | None]:  # Any: the target's payload (B3)
    """One row's record and payload as this reader may see them, never stored.

    The decision's answer goes through the same reader as the list (lane A's money mask, 29 Dec;
    lane B's #1147 follow-ups), so the two always match: the stored row keeps the file's values
    for `resolve`, and nothing read here is written back.
    """
    [shown] = await _as_read(session, subject, run, [row])
    return shown


async def _as_read(
    session: AsyncSession, subject: Subject, run: ImportRun, rows: Sequence[ImportRow]
) -> list[tuple[uuid.UUID | None, dict[str, Any] | None]]:  # Any: the target's payload (B3)
    """Each row's record and payload as this reader may see them; nothing is written back.

    The one reader of kept rows (lane B's #1147 follow-up, 1), so the list and a decision's
    answer can't drift: below scope `all` a row whose record the reader may not see shows neither
    its record nor its payload (the target's `visible`), and every payload goes through the
    target's field access (`review_for`, ADR-047). A run whose target isn't registered (any more)
    shows no record and no payload (follow-up 2: fail closed, never the stored values).
    """
    if not rows:
        return []
    found_target = target(run.target)
    if found_target is None:
        return [(None, None) for _ in rows]
    reader = ImportActor(subject.tenant_id, ImportActorType.USER, subject.user_id)
    records: list[uuid.UUID | None] = [r.record_id for r in rows]
    reviews: list[Mapping[str, Any] | None] = [r.review for r in rows]
    if not sees_all(subject, run):
        seen = await found_target.visible(session, reader, records)
        records = [rid if ok else None for rid, ok in zip(records, seen, strict=True)]
        reviews = [rv if ok else None for rv, ok in zip(reviews, seen, strict=True)]
    shown = await found_target.review_for(session, reader, reviews)
    return [
        (rid, dict(rv) if rv is not None else None) for rid, rv in zip(records, shown, strict=True)
    ]


async def start_for_real(
    session: AsyncSession, subject: Subject, run_id: uuid.UUID, *, expected_version: int
) -> ImportRun:
    """Run a checked dry run for real: the same file, mode, match key and mapping (If-Match).

    Only the run's own actor (lane A's #988 review, point 2): a real run acts as its actor, so
    an overseer who may read it must not set it going as someone else.
    """
    run = await get(session, subject, run_id)
    if not (run.actor_type == ImportActorType.USER and run.actor_id == subject.user_id):
        raise PermissionDenied(code=NOT_YOURS)
    await importable(subject, run.target)
    if run.version != expected_version:
        raise await stale_version(
            session, run, expected_version=expected_version, record_type=RECORD_TYPE,
            record_id=run.id,
        )  # fmt: skip
    if run.status != ImportRunStatus.CHECKED or run.file_id is None:
        raise Conflict(code=NOT_CHECKED, params={"status": run.status})
    run.dry_run = False
    run.status = ImportRunStatus.QUEUED.value
    run.resume_after = None
    run.finished_at = None
    run.version += 1
    await session.execute(delete(ImportRow).where(ImportRow.run_id == run.id))
    await session.flush()
    await runs.changed(session, run)
    return run


async def cancel(
    session: AsyncSession, subject: Subject, run_id: uuid.UUID, *, expected_version: int
) -> ImportRun:
    """Stop a queued or running run after its current batch (B3: as the person)."""
    run = await get(session, subject, run_id)
    if run.version != expected_version:
        raise await stale_version(
            session, run, expected_version=expected_version, record_type=RECORD_TYPE,
            record_id=run.id,
        )  # fmt: skip
    if ImportRunStatus(run.status) not in domain.ACTIVE:
        raise Conflict(code="import_run_finished", params={"status": run.status})
    run.cancel_requested = True
    run.version += 1
    await session.flush()
    await runs.changed(session, run)
    return run


ROW_NOT_FOUND = "import_row_not_found"
ROW_DECIDED = "import_row_decided"
MERGE_TARGET_NEEDED = "import_merge_target_needed"


async def decide(  # noqa: PLR0913 - the row, the decision and its version, explicit
    session: AsyncSession,
    subject: Subject,
    run_id: uuid.UUID,
    row_id: uuid.UUID,
    *,
    decision: ImportDecision,
    merge_into: uuid.UUID | None,
    expected_version: int,
) -> ImportRow:
    """A person's decision on a row in review (ADR-061 §5; lane B's B3).

    Made as the PERSON, never a source's system identity; accept and merge go through the
    target's `resolve` (its services check that `merge_into` is a record they may edit, inside
    the source's scope); reject changes no record. If-Match on the row.
    """
    run = await get(session, subject, run_id)
    found = await importable(subject, run.target)
    row = await session.scalar(
        select(ImportRow)
        .where(ImportRow.id == row_id, ImportRow.run_id == run.id)
        .with_for_update()
    )
    if row is None:
        raise _not_found(ROW_NOT_FOUND)
    if row.version != expected_version:
        raise await stale_version(
            session, row, expected_version=expected_version, record_type="import_row",
            record_id=row.id,
        )  # fmt: skip
    if row.state != ImportRowState.OPEN:
        raise Conflict(code=ROW_DECIDED, params={"state": row.state or ""})
    if decision is ImportDecision.MERGE and merge_into is None:
        raise ValidationFailed(
            errors=[
                FieldError(
                    field="body.merge_into",
                    code=MERGE_TARGET_NEEDED,
                    message_key=f"errors.field.{MERGE_TARGET_NEEDED}",
                )
            ]
        )
    person = ImportActor(subject.tenant_id, ImportActorType.USER, subject.user_id)
    if decision is ImportDecision.REJECT:
        row.state = ImportRowState.REJECTED.value
    else:
        values = (row.review or {}).get("values") or {}
        result = await found.resolve(
            session,
            person,
            runs.context_of(run),
            RowInput(row.row_number, {str(k): str(v) for k, v in dict(values).items()}),
            decision=decision,
            merge_into=merge_into,
        )
        if result.outcome is ImportOutcome.FAILED:
            # The target refused (lane A's review, 12-25): nothing is decided. The transaction
            # rolls back, so the row stays open at its version and in the review queue, and the
            # person reads why, by its label, never the cell's text.
            raise ValidationFailed(
                errors=[
                    FieldError(
                        field=f"values.{problem.field}",
                        code=problem.code,
                        message_key=f"errors.field.{problem.code}",
                        params=dict(problem.params),
                    )
                    for problem in result.problems
                ]
                or [
                    FieldError(
                        field="decision",
                        code="invalid_value",
                        message_key="errors.field.invalid_value",
                    )
                ]
            )
        row.record_id = result.record_id
        row.state = (
            ImportRowState.MERGED if decision is ImportDecision.MERGE else ImportRowState.ACCEPTED
        ).value
    row.decision, row.merged_into = decision.value, merge_into
    row.decided_by, row.decided_at = subject.user_id, datetime.now(UTC)
    row.version += 1
    run.awaiting_review_count = max(0, run.awaiting_review_count - 1)
    run.version += 1
    await session.flush()
    await record_event(
        session,
        ImportRowDecided(
            run_id=run.id, row_id=row.id, decision=decision.value, decided_by=subject.user_id
        ),
        aggregate_id=run.id,
    )
    await runs.changed(session, run)
    return row


# --- the worker -----------------------------------------------------------------------------


def reader_for_uploads(services: FileServices) -> runs.ReaderFor:
    """Read a run's upload back as its actor; a scan still running leaves it queued."""

    async def read(session: AsyncSession, run: ImportRun) -> domain.RowReader:
        if run.file_id is None:
            raise domain.LimitExceeded(FILE_GONE)
        subject = await subject_for(session, run.tenant_id, run.actor_id)
        try:
            content = await read_file(
                session, services, subject, run.file_id, max_bytes=MAX_FILE_BYTES
            )
        except Conflict as waiting:
            if waiting.params.get("state") == "scanning":
                raise domain.ReaderNotReady from waiting
            raise domain.LimitExceeded(FILE_NOT_READY) from waiting
        found = target(run.target)
        limits = (found.limits if found is not None else domain.Limits()).within(domain.Limits())
        return UploadReader(content, sheets.file_format(run.file_name or "", content), limits)

    return read


async def run_imports(database: Database, settings: Settings) -> None:
    """Schedule: every tenant's queued (or interrupted) runs, oldest first.

    Each run goes through its source kind's reader: the upload reader for uploads, the
    registered one otherwise (ADR-061 §6; lane A's I1). A kind with no reader fails, labelled.
    """
    del settings
    read_upload = reader_for_uploads(file_jobs.services())
    async for turn in each_tenant(
        database, purpose="system__imports", when_read_only=WHEN_READ_ONLY
    ):
        tenant = turn.tenant_id
        async with database.tenant_session(TenantContext(tenant)) as session:
            queued = list(
                await session.execute(
                    select(ImportRun.id, ImportRun.target, ImportRun.source_kind, ImportRun.trigger)
                    .where(
                        ImportRun.status.in_([s.value for s in domain.ACTIVE]),
                        ImportRun.deleted_at.is_(None),
                    )
                    .order_by(ImportRun.created_at, ImportRun.id)
                )
            )
        for run_id, code, kind, trigger in queued:
            if not turn.writable:
                # Read-only (D-201, ADR-061 §7): a person's run fails, labelled; a scheduled run
                # is skipped, left queued for when the tenant can be written again.
                if trigger != ImportTrigger.SCHEDULED.value:
                    await runs.refuse(database, tenant, run_id, turn.refusal().code)
                continue
            read = read_upload if kind == scheduling.UPLOAD else scheduling.reader_of(kind)
            if read is None:
                await runs.refuse(database, tenant, run_id, READER_MISSING)
                continue
            # Lane B's N2: the licence is checked again when the run is picked up, not only
            # when it was made (a feature turned off meanwhile stops it, labelled).
            found = target(code)
            if found is not None and not await licensing.has_feature(tenant, found.feature):
                await runs.refuse(database, tenant, run_id, EntitlementRequired.code)
                continue
            await runs.process(database, tenant, run_id, read)


PURGE_PER_TICK = 200


async def purge(database: Database, settings: Settings) -> None:
    """Schedule, hourly, every tenant: the retention of ADR-061 §10 (B6).

    - a finished run's uploaded file is deleted after `imports_file_retention_days`, through
      the files service's own record purge (never SQL on the files tables); its header (the
      file's own headings) goes with it;
    - a row still in review after `imports_review_days` expires, and its payload is blanked;
    - a finished run and its kept rows go after `imports_run_retention_days`.
    """
    now = datetime.now(UTC)
    services = file_jobs.services()
    async for turn in each_tenant(  # Keep: each tenant's ID
        database, purpose="system__imports_purge", when_read_only=PURGE_READ_ONLY
    ):
        await _purge_tenant(database, services, turn, settings, now)


async def _purge_tenant(
    database: Database,
    services: FileServices,
    tenant: uuid.UUID,
    settings: Settings,
    now: datetime,
) -> None:
    finished = func.coalesce(ImportRun.finished_at, ImportRun.updated_at)
    ended = ImportRun.status.in_([s.value for s in domain.FINISHED])
    async with database.tenant_session(TenantContext(tenant)) as session:
        file_cutoff = now - timedelta(days=settings.imports_file_retention_days)
        with_files = list(
            await session.scalars(
                select(ImportRun)
                .where(ended, ImportRun.file_id.is_not(None), finished < file_cutoff)
                .order_by(ImportRun.created_at, ImportRun.id)
                .limit(PURGE_PER_TICK)
                .with_for_update(skip_locked=True)
            )
        )
        for run in with_files:
            gone = await purge_record(session, services, RECORD_TYPE, run.id)
            if gone.left:
                continue  # storage refused: keep the link, try again later
            run.file_id, run.file_deleted_at, run.header = None, now, None
            run.version += 1
        review_cutoff = now - timedelta(days=settings.imports_review_days)
        stale = list(
            await session.scalars(
                select(ImportRow)
                .where(ImportRow.state == ImportRowState.OPEN, ImportRow.created_at < review_cutoff)
                .limit(PURGE_PER_TICK)
                .with_for_update(skip_locked=True)
            )
        )
        for row in stale:
            row.state, row.review = ImportRowState.EXPIRED.value, None
            row.version += 1
            owner = await session.get(ImportRun, row.run_id)
            if owner is not None:
                owner.awaiting_review_count = max(0, owner.awaiting_review_count - 1)
                owner.version += 1
        # A run still active after the file's retention never ended (its file scan never came
        # back, say): it fails, so its file goes on the next tick (lane B's #988 review).
        stuck = list(
            await session.scalars(
                select(ImportRun.id)
                .where(
                    ImportRun.status.in_([s.value for s in domain.ACTIVE]),
                    ImportRun.updated_at < file_cutoff,
                )
                .limit(PURGE_PER_TICK)
            )
        )
        run_cutoff = now - timedelta(days=settings.imports_run_retention_days)
        old = list(
            await session.scalars(
                select(ImportRun.id)
                .where(ended, ImportRun.file_id.is_(None), finished < run_cutoff)
                .limit(PURGE_PER_TICK)
            )
        )
        if old:
            await session.execute(delete(ImportRun).where(ImportRun.id.in_(old)))
    for run_id in stuck:  # each in its own transaction, as the worker fails a run
        await runs.refuse(database, tenant, run_id, STALLED)


# --- realtime (§8) ----------------------------------------------------------------------------

RUN_KIND = "import_run"
IMPORT_CHANGED = "system.import_changed"


async def _run_channel(request: ChannelRequest) -> ChannelAccess | None:
    """A run's channel: whoever may read the run (B3), the API's own rule."""
    try:
        await get(request.session, request.subject, uuid.UUID(request.channel.key or ""))
    except (ValueError, NotFound):
        return None
    return ChannelAccess(presence=False)


async def _import_changed(envelope: EventEnvelope, session: AsyncSession) -> RealtimeEffects:
    """A run moved, or one of its rows was decided: its screens refresh (IDs only)."""
    del session
    payload = envelope.payload
    run_id = uuid.UUID(str(payload["run_id"]))
    channels = [record_channel(envelope.tenant_id, RUN_KIND, run_id)]
    if payload.get("actor_id"):  # the actor's own screens (their import list)
        channels.append(personal(envelope.tenant_id, uuid.UUID(str(payload["actor_id"]))))
    version = payload.get("version")
    return RealtimeEffects(
        publications=[
            Publication(
                channel,
                IMPORT_CHANGED,
                ids=(str(run_id),),
                version=int(version) if version is not None else None,
            )
            for channel in channels
        ]
    )


CHANNELS = [ChannelSpec(kind=RUN_KIND, authorize=_run_channel)]
REALTIME = [
    RealtimeRoute((ImportRunChanged.event_type, ImportRowDecided.event_type), _import_changed)
]


# --- the file's owner check (B2) -------------------------------------------------------------


class ImportRunFileAccess:
    """`FileOwnerAccess` for an import's uploaded file: private, B2."""

    owner_types = frozenset({OwnerType.IMPORT_RUN})
    record_types = frozenset({RECORD_TYPE})
    channel_kind: str | None = None

    async def check(
        self,
        session: AsyncSession,
        actor: Actor,
        owner_type: OwnerType,
        owner_id: uuid.UUID,
        action: Action,
    ) -> Owner:
        """View: the run's actor or scope `all`. Attach: its own upload, once. Remove: never."""
        if owner_type != OwnerType.IMPORT_RUN or not isinstance(actor, Subject):
            raise _not_found(OWNER_NOT_FOUND)
        run = await session.get(ImportRun, owner_id)
        if run is None or run.deleted_at is not None or not may_read(actor, run):
            raise _not_found(OWNER_NOT_FOUND)
        if action == Action.ATTACH and (run.file_id is not None or run.actor_id != actor.user_id):
            raise PermissionDenied(code="permission_denied")
        if action == Action.REMOVE:
            raise PermissionDenied(code="permission_denied")
        return Owner(OwnerType.IMPORT_RUN, run.id, RECORD_TYPE, run.id, private=True)

    async def visible_owners(
        self, session: AsyncSession, actor: Actor, record_type: str, record_id: uuid.UUID
    ) -> set[tuple[OwnerType, uuid.UUID]]:
        """The run's file, for those who may read the run; NotFound otherwise."""
        if record_type != RECORD_TYPE or not isinstance(actor, Subject):
            raise _not_found(OWNER_NOT_FOUND)
        await get(session, actor, record_id)
        return {(OwnerType.IMPORT_RUN, record_id)}


IMPORT_RUN_FILE_ACCESS = ImportRunFileAccess()

__all__ = [
    "CHANNELS",
    "IMPORT_RUN_FILE_ACCESS",
    "REALTIME",
    "Preview",
    "UploadReader",
    "cancel",
    "decide",
    "get",
    "importable",
    "importable_targets",
    "may_read",
    "preview",
    "purge",
    "recent",
    "rows_of",
    "run_imports",
    "start",
    "start_for_real",
]
