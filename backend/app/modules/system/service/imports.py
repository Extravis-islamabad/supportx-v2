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
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import Database
from app.core.errors import Conflict, FieldError, NotFound, PermissionDenied, ValidationFailed
from app.core.tenancy import TenantContext
from app.modules import licensing
from app.modules.identity_access import Subject, subject_for
from app.modules.system.service import files as file_jobs
from app.shared import sheets
from app.shared.files.ports import Action, Actor, Owner, OwnerType
from app.shared.files.service.access import read_file
from app.shared.files.service.core import FileServices
from app.shared.files.service.uploads import Target as FileTarget
from app.shared.files.service.uploads import upload
from app.shared.history.conflicts import stale_version
from app.shared.imports import domain, runs
from app.shared.imports.domain import (
    ImportActorType,
    ImportRunMode,
    ImportRunStatus,
    ImportTrigger,
    SourceRow,
)
from app.shared.imports.models import ImportRow, ImportRun
from app.shared.imports.ports import Target, target
from app.shared.tenants import PausedCategory, Refuse, each_tenant

RECORD_TYPE = "import_run"
MAX_FILE_BYTES = sheets.MAX_FILE_BYTES
FILE_SOURCE = "import"
RUN_NOT_FOUND = "import_run_not_found"
TARGET_NOT_FOUND = "import_target_not_found"
NOT_CHECKED = "import_run_not_checked"
FILE_GONE = "import_file_gone"
FILE_NOT_READY = "import_file_not_ready"
OWNER_NOT_FOUND = "file_owner_not_found"
# ADR-055 (D-201): a run asked for while the licence is read-only fails, labelled; the person
# uploads it again after a restore (as the asset and knowledge imports do).
WHEN_READ_ONLY = Refuse(PausedCategory.QUEUED_JOBS)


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


async def recent(session: AsyncSession, subject: Subject, limit: int = 50) -> list[ImportRun]:
    """The person's own runs, and those of targets they read at scope `all`, newest first."""
    found = await session.scalars(
        select(ImportRun)
        .where(ImportRun.deleted_at.is_(None))
        .order_by(ImportRun.created_at.desc(), ImportRun.id.desc())
        .limit(500)
    )
    return [run for run in found if may_read(subject, run)][:limit]


async def rows_of(
    session: AsyncSession, subject: Subject, run_id: uuid.UUID, *, outcome: str | None = None
) -> list[ImportRow]:
    """The kept rows of a run this person may read (B3).

    Review payloads below scope `all` are the target's to filter (its `visible`).
    """
    run = await get(session, subject, run_id)
    query = select(ImportRow).where(ImportRow.run_id == run.id).order_by(ImportRow.row_number)
    if outcome is not None:
        query = query.where(ImportRow.outcome == outcome)
    return list(await session.scalars(query))


async def start_for_real(
    session: AsyncSession, subject: Subject, run_id: uuid.UUID, *, expected_version: int
) -> ImportRun:
    """Run a checked dry run for real: the same file, mode, match key and mapping (If-Match)."""
    run = await get(session, subject, run_id)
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
    """Schedule: every tenant's queued (or interrupted) upload runs, oldest first."""
    del settings
    read = reader_for_uploads(file_jobs.services())
    async for turn in each_tenant(
        database, purpose="system__imports", when_read_only=WHEN_READ_ONLY
    ):
        tenant = turn.tenant_id
        async with database.tenant_session(TenantContext(tenant)) as session:
            queued = list(
                await session.scalars(
                    select(ImportRun.id)
                    .where(
                        ImportRun.status.in_([s.value for s in domain.ACTIVE]),
                        ImportRun.source_kind == "upload",
                        ImportRun.deleted_at.is_(None),
                    )
                    .order_by(ImportRun.created_at, ImportRun.id)
                )
            )
        if not turn.writable:  # read-only (D-201): each queued run fails, labelled
            for run_id in queued:
                await runs.refuse(database, tenant, run_id, turn.refusal().code)
            continue
        for run_id in queued:
            await runs.process(database, tenant, run_id, read)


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
    "IMPORT_RUN_FILE_ACCESS",
    "Preview",
    "UploadReader",
    "cancel",
    "get",
    "importable",
    "importable_targets",
    "may_read",
    "preview",
    "recent",
    "rows_of",
    "run_imports",
    "start",
    "start_for_real",
]
