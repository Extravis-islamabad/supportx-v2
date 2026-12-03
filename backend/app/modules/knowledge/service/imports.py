"""Importing articles from CSV or Excel (WP-060 S7; REQ-KB-088), in the background.

The asset import's job pattern (assets/service/imports.py, itself the people import's): the API
keeps the file and queues the import at once; a schedule in the consumers worker reads it with
knowledge's limits (domain/imports.py, through app/shared/sheets.py) and applies the rows in
batches, one transaction per batch of BATCH rows and one savepoint per row. A bad row is
reported (row, column, code) and the others are kept. Each batch commits its progress with an
event (`knowledge.import.progressed`, to the importer's personal channel), so the screen moves.

- **The file** is a stored file of the shared files service (owner `kb_import`): encrypted, in
  the storage quota, virus-scanned before the job opens it, and kept with the import for its
  history (AC4). The job reads it as the importer, through the files service's own checks.
- **Dry run first (AC1):** every row goes through the same service calls inside a savepoint
  that is always rolled back, so nothing is saved (no article, topic, history, event or ID
  number); it ends `checked` with what each row would do and the topics it would make.
  Running it (`start_run`) queues the same file for real.
- **As the importer:** every row is the importer's own change, through the article and topic
  services (`create_article`, `update_article`, `new_draft`, `save_draft`, `create_topic`,
  `submit` and `approve`): each keeps its own permission check, sanitising (AC2, nh3 in
  `sanitize_html`), versions, history, search text and outbox event.
- **Topics (AC3):** each part of `topic_path` is found by name under its parent (any language,
  case ignored); a missing one is made with its parent's audience (top level: every technician,
  no requesters) and listed in the import's result.
- **Drafts unless published:** articles are saved as drafts; they are published only when the
  importer ticked "publish", holds `knowledge.approve` at scope `all`, and the tenant allows
  approving one's own version (REQ-KB-028): otherwise they stay drafts, as the importer's.
- **Updates** match `display_id` (create_update only): the row's language gets a new draft
  version (or the open draft is saved over); a version in review is refused.
"""

import time
import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import SESSION_TENANT_KEY, Database
from app.core.errors import (
    AppError,
    Conflict,
    NotFound,
    PermissionDenied,
    ValidationFailed,
)
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules.identity_access import Subject, person_by_email, subject_for
from app.modules.knowledge.domain.imports import (
    FILE_NOT_READY,
    FILE_PURGED,
    FILE_RETENTION_DAYS,
    IMPORT_LIMITS,
    IMPORTER_INACTIVE,
    IMPORTER_NOT_ALLOWED,
    MAX_IMPORT_PROBLEMS,
    MAX_IMPORT_ROWS,
    ArticleRow,
    ImportRefused,
    KbImportMode,
    KbImportOutcome,
    KbImportStatus,
    RowProblem,
    check_row,
    path_key,
    read_rows,
)
from app.modules.knowledge.domain.knowledge import VersionStatus
from app.modules.knowledge.events import KbImportProgressed
from app.modules.knowledge.infra.models import KbArticle, KbImport, KbTopic
from app.modules.knowledge.service import review
from app.modules.knowledge.service.access import APPROVE, IMPORT, is_staff, require, staff_sees
from app.modules.knowledge.service.articles import (
    article_types,
    create_article,
    get_article,
    new_draft,
    save_draft,
    settings_row,
    update_article,
)
from app.modules.knowledge.service.import_files import RECORD_TYPE
from app.modules.knowledge.service.topics import AUDIENCE_FIELDS, create_topic
from app.shared import sheets
from app.shared.clock import system_clock
from app.shared.db.repository import Repository
from app.shared.events import record_event
from app.shared.files.ports import OwnerType
from app.shared.files.service.access import read_file
from app.shared.files.service.cleanup import purge_record
from app.shared.files.service.core import FileServices
from app.shared.files.service.uploads import Target, upload
from app.shared.history.conflicts import stale_version
from app.shared.tenants import PausedCategory, Refuse, each_tenant

log = get_logger(__name__)

BATCH = 100  # rows per transaction
BATCH_SECONDS = 5.0  # and at most about this long: the ID counter's row lock ends with it
SOURCE: Literal["import"] = "import"
FILE_SOURCE = "knowledge"  # the files service's source for knowledge uploads
PENDING_PER_TICK = 20
PURGE_PER_TICK = 50  # finished imports whose file is purged per tenant and tick
# File format names and caps, sent as values so labels isolate them (the people import's rule).
FORMAT_WORDS = {
    "csv": "CSV (UTF-8)",
    "xlsx": ".xlsx",
    "max_rows": str(MAX_IMPORT_ROWS),
    "max_mb": str(IMPORT_LIMITS.max_file_bytes // 2**20),
}
_SERVICES: list[FileServices] = []


def file_services(settings: Settings) -> FileServices:
    """The worker's file services, built from settings once (tests replace them)."""
    if not _SERVICES:
        _SERVICES.append(FileServices.from_settings(settings))
    return _SERVICES[0]


def use_services(replacement: FileServices | None) -> None:
    """Tests: real storage with a fake scanner (None: back to the settings)."""
    _SERVICES[:] = [] if replacement is None else [replacement]


class ImportRepository(Repository[KbImport]):
    """Article imports of the session's tenant."""

    model = KbImport


def may_publish(subject: Subject) -> bool:
    """Publishing on import needs `knowledge.approve` at scope `all` (the plan's S7 rule)."""
    return subject.broadest_scope(APPROVE) == "all"


async def _bytes(data: bytes) -> AsyncIterator[bytes]:
    yield data


async def start_import(  # noqa: PLR0913 - the upload's facts, explicit
    session: AsyncSession,
    services: FileServices,
    subject: Subject,
    *,
    mode: KbImportMode,
    publish: bool,
    file_name: str,
    content: bytes,
    dry_run: bool = True,
) -> KbImport:
    """Keep the file and queue it (a dry run unless asked otherwise).

    Only its kind and size are checked here; the job reads it with every limit. `publish` is
    kept only when the importer may publish (else the articles are drafts, as asked by S7).
    """
    require(subject, IMPORT)
    try:
        file_format = sheets.file_format(file_name, content)
        if len(content) > IMPORT_LIMITS.max_file_bytes:
            raise sheets.SheetRefused(sheets.FILE_TOO_LARGE)  # noqa: TRY301 - the job's refusal
    except sheets.SheetRefused as refused:
        raise ValidationFailed(code=f"kb_import_{refused.code}", params=FORMAT_WORDS) from None
    job = await ImportRepository(session).add(
        KbImport(
            mode=mode.value,
            dry_run=dry_run,
            publish=publish and may_publish(subject),
            file_name=file_name[:255] or "import",
            file_format=file_format,
            status=KbImportStatus.QUEUED.value,
            problems=[],
            results=[],
            topics_created=[],
        )
    )
    stored, _ = await upload(
        session,
        services,
        subject,
        Target(OwnerType.KB_IMPORT, job.id),
        name=job.file_name,
        declared_size=len(content),
        body=_bytes(content),
        source=FILE_SOURCE,
    )
    job.file_id = stored.id
    await session.flush()
    await _progress(session, job)
    return job


async def get_import(session: AsyncSession, subject: Subject, import_id: uuid.UUID) -> KbImport:
    """One import of the tenant (the history is shared by everyone who may import)."""
    require(subject, IMPORT)
    found: KbImport | None = await session.scalar(
        select(KbImport).where(KbImport.id == import_id, KbImport.deleted_at.is_(None))
    )
    if found is None:
        raise NotFound(code="kb_import_not_found")
    return found


async def recent_imports(
    session: AsyncSession, subject: Subject, *, limit: int = 50
) -> list[KbImport]:
    """The tenant's latest imports, newest first: who ran each, its file and results (AC4)."""
    require(subject, IMPORT)
    rows = await session.scalars(
        select(KbImport)
        .where(KbImport.deleted_at.is_(None))
        .order_by(KbImport.created_at.desc(), KbImport.id.desc())
        .limit(limit)
    )
    return list(rows)


async def start_run(
    session: AsyncSession, subject: Subject, import_id: uuid.UUID, *, expected_version: int
) -> KbImport:
    """Run one's own checked dry run for real: the same file, mode and publish (If-Match)."""
    job = await get_import(session, subject, import_id)
    if job.created_by != subject.user_id:
        raise PermissionDenied(code="kb_import_not_yours")
    if job.version != expected_version:
        raise await stale_version(
            session, job, expected_version=expected_version, record_type="kb_import",
            record_id=job.id,
        )  # fmt: skip
    if job.status != KbImportStatus.CHECKED or not job.dry_run:
        raise Conflict(code="kb_import_not_checked", params={"status": job.status})
    if job.file_id is None:  # past FILE_RETENTION_DAYS: the file is gone, upload it again
        raise Conflict(code="kb_import_file_purged")
    job.dry_run = False
    job.publish = job.publish and may_publish(subject)
    job.status = KbImportStatus.QUEUED.value
    job.processed = job.created_count = job.updated_count = job.failed_count = 0
    job.topics_planned = 0
    job.problems, job.results, job.topics_created = [], [], []
    job.finished_at = None
    job.version += 1
    await session.flush()
    await _progress(session, job)
    return job


async def _progress(session: AsyncSession, job: KbImport) -> None:
    if job.created_by is None:  # pragma: no cover - imports are only started by people
        return
    await record_event(
        session,
        KbImportProgressed(
            import_id=job.id,
            requested_by=job.created_by,
            status=job.status,  # type: ignore[arg-type]  # CHECK constraint: a status code
            processed=job.processed,
            total=job.total,
            created_count=job.created_count,
            updated_count=job.updated_count,
            failed_count=job.failed_count,
        ),
        aggregate_id=job.id,
    )


# --- the worker -----------------------------------------------------------------------------------


# D-201: queued jobs are refused while the licence is read-only (ADR-055); the admin uploads the
# file again after a restore. Purging old files is a write too, so it waits for the restore.
WHEN_READ_ONLY = Refuse(PausedCategory.QUEUED_JOBS)


async def run_kb_imports(database: Database, settings: Settings) -> None:
    """Schedule: every tenant's queued imports (and any a stopped run left running), in order."""
    services = file_services(settings)
    async for turn in each_tenant(
        database, purpose="knowledge__imports", when_read_only=WHEN_READ_ONLY
    ):
        tenant = turn.tenant_id
        if not turn.writable:
            for ref in await _pending(database, tenant):
                await _finish(database, tenant, ref, failure=turn.refusal().code)
            continue
        for ref in await _pending(database, tenant):
            try:
                await _run(database, services, tenant, ref)
            except Exception:  # one broken import must not stop the others; it is logged
                log.exception("kb_import_failed", import_id=str(ref[0]))
                await _finish(database, tenant, ref, failure="unexpected")
        try:
            await purge_old_files(database, services, tenant)
        except Exception:  # storage down: the files wait for a later tick; logged
            log.exception("kb_import_purge_failed", tenant_id=str(tenant))


async def purge_old_files(
    database: Database, services: FileServices, tenant: uuid.UUID, *, now: datetime | None = None
) -> int:
    """Delete the kept file of imports finished more than FILE_RETENTION_DAYS ago.

    Through the files service's own record purge (`purge_record`: the object, the row, the
    tenant's usage), as other owners purge theirs; never SQL on the files tables. The import
    keeps its counts, results and problems; `file_purged_at` says the file is gone. A file
    storage refused to delete stays linked and is tried again on a later tick. Returns how many
    imports lost their file.
    """
    moment = now or datetime.now(UTC)
    cutoff = moment - timedelta(days=FILE_RETENTION_DAYS)
    finished = func.coalesce(KbImport.finished_at, KbImport.checked_at, KbImport.created_at)
    done = 0
    async with database.tenant_session(TenantContext(tenant)) as session:
        jobs = list(
            await session.scalars(
                select(KbImport)
                .where(
                    KbImport.status.in_(
                        (KbImportStatus.DONE, KbImportStatus.FAILED, KbImportStatus.CHECKED)
                    ),
                    KbImport.file_id.is_not(None),
                    finished < cutoff,
                )
                .order_by(KbImport.created_at, KbImport.id)
                .limit(PURGE_PER_TICK)
                .with_for_update(skip_locked=True)
            )
        )
        for job in jobs:
            purged = await purge_record(session, services, RECORD_TYPE, job.id)
            if purged.left:
                continue  # storage refused: keep the link, try again later
            job.file_id, job.file_purged_at = None, moment
            job.version += 1
            done += 1
    if done:
        log.info("kb_import_files_purged", imports=done)
    return done


async def _pending(database: Database, tenant: uuid.UUID) -> list[tuple[uuid.UUID, uuid.UUID]]:
    async with database.tenant_session(TenantContext(tenant)) as session:
        rows = (
            await session.execute(
                select(KbImport.id, KbImport.created_by)
                .where(
                    KbImport.status.in_((KbImportStatus.QUEUED, KbImportStatus.RUNNING)),
                    KbImport.deleted_at.is_(None),
                    KbImport.created_by.is_not(None),
                )
                .order_by(KbImport.created_at, KbImport.id)
                .limit(PENDING_PER_TICK)
            )
        ).all()
    return [(row.id, row.created_by) for row in rows]


def _check_importer(subject: Subject) -> None:
    """ImportRefused unless the importer may still import (labelled failure codes)."""
    if not subject.grants and not subject.is_tenant_admin:
        raise ImportRefused(IMPORTER_INACTIVE)
    if not subject.holds(IMPORT):
        raise ImportRefused(IMPORTER_NOT_ALLOWED)


async def _read(
    session: AsyncSession, services: FileServices, subject: Subject, job: KbImport
) -> list[tuple[int, dict[str, str]]] | None:
    """The file's rows; None while the scan has not cleared it. ImportRefused: never readable."""
    if job.file_id is None:
        raise ImportRefused(FILE_PURGED if job.file_purged_at is not None else FILE_NOT_READY)
    try:
        content = await read_file(
            session, services, subject, job.file_id, max_bytes=IMPORT_LIMITS.max_file_bytes
        )
    except Conflict as waiting:
        if waiting.params.get("state") == "scanning":
            return None  # the virus scan has not finished: try on the next tick
        raise ImportRefused(FILE_NOT_READY) from waiting
    except (NotFound, ValidationFailed) as gone:
        raise ImportRefused(FILE_NOT_READY) from gone
    return read_rows(job.file_format, content)


async def _run(
    database: Database,
    services: FileServices,
    tenant: uuid.UUID,
    ref: tuple[uuid.UUID, uuid.UUID],
) -> None:
    import_id, importer = ref
    context = TenantContext(tenant, importer)  # the rows are the importer's own changes
    async with database.tenant_session(context) as session:
        job = await session.get(KbImport, import_id)
        if job is None:
            return
        subject = await subject_for(session, tenant, importer)
        try:
            # Re-checked at run time, before the file is opened: a deactivated or erased
            # importer compiles to a subject that holds nothing; one who lost the right too.
            _check_importer(subject)
            rows = await _read(session, services, subject, job)
        except ImportRefused as refused:
            job.status, job.failure = KbImportStatus.FAILED.value, refused.code
            job.failure_detail = (refused.detail or "")[:100] or None
            job.finished_at = datetime.now(UTC)
            job.version += 1
            await _progress(session, job)
            return
        if rows is None:
            return
        offset = job.processed
        if job.status != KbImportStatus.RUNNING:
            job.status, job.total = KbImportStatus.RUNNING.value, len(rows)
            job.version += 1
            await _progress(session, job)
    plan = Plan(tenant=tenant, importer=importer)  # this job's own, never shared
    while offset < len(rows):
        async with database.tenant_session(context) as session:
            offset = await _batch(session, import_id, rows, offset, plan)
    await _finish(database, tenant, ref)


@dataclass(slots=True)
class Plan:
    """What a job remembers across its batches, for one tenant and one importer.

    `planned`: the topic paths this job has made, or (in a dry run, rolled back) would make,
    so each new topic is counted once. `owners`: e-mail -> person ID or problem code. A dry run
    resumed by a fresh worker (after a crash) starts a new Plan: its counts are advisory then.
    """

    tenant: uuid.UUID
    importer: uuid.UUID
    planned: set[tuple[str, ...]] = field(default_factory=set)
    owners: dict[str, uuid.UUID | str] = field(default_factory=dict)
    default_type: str | None = None

    def check(self, session: AsyncSession) -> None:
        """A Plan serves only its own tenant and importer."""
        context = session.info.get(SESSION_TENANT_KEY)
        if not isinstance(context, TenantContext) or (context.tenant_id, context.user_id) != (
            self.tenant,
            self.importer,
        ):
            msg = "an import's plan serves only its own tenant and importer"
            raise RuntimeError(msg)


@dataclass(slots=True)
class _Tally:
    """One transaction's outcomes, written to the import once at its end."""

    problems: list[dict[str, Any]]
    results: list[dict[str, Any]]
    topics: list[uuid.UUID]
    created: int = 0
    updated: int = 0
    failed: int = 0
    planned: int = 0

    def problem(self, number: int, problem: RowProblem) -> None:
        self.failed += 1
        if len(self.problems) < MAX_IMPORT_PROBLEMS:
            self.problems.append({"row": number, "field": problem.field, "code": problem.code})

    def done(self, number: int, done: "RowDone") -> None:
        if done.outcome == KbImportOutcome.CREATED:
            self.created += 1
        else:
            self.updated += 1
        self.planned += len(done.new_paths)
        self.topics.extend(done.new_topics)
        if len(self.results) < MAX_IMPORT_ROWS:
            self.results.append(
                {"row": number, "outcome": done.outcome.value, "new_topics": len(done.new_paths)}
            )


@dataclass(frozen=True, slots=True)
class RowDone:
    """What one row did: its outcome, and the topics it made (new to this job)."""

    outcome: KbImportOutcome
    new_topics: tuple[uuid.UUID, ...] = ()
    new_paths: tuple[tuple[str, ...], ...] = ()


@dataclass(frozen=True, slots=True)
class _How:
    subject: Subject
    mode: KbImportMode
    dry_run: bool
    publish: bool
    plan: Plan


async def _batch(
    session: AsyncSession,
    import_id: uuid.UUID,
    rows: Sequence[tuple[int, dict[str, str]]],
    offset: int,
    plan: Plan,
) -> int:
    """One transaction: up to BATCH rows from `offset`, each in its own savepoint."""
    job = await session.get(KbImport, import_id, with_for_update=True)
    if job is None or job.created_by is None:  # pragma: no cover - never hard-deleted
        return len(rows)
    plan.check(session)
    subject = await subject_for(session, plan.tenant, job.created_by)
    settings = await settings_row(session)
    how = _How(
        subject=subject,
        mode=KbImportMode(job.mode),
        dry_run=job.dry_run,
        # Re-checked each batch: rights or the self-approval setting may have changed.
        publish=job.publish and may_publish(subject) and settings.self_approval,
        plan=plan,
    )
    tally = _Tally(
        problems=list(job.problems), results=list(job.results), topics=list(job.topics_created)
    )
    deadline = time.monotonic() + BATCH_SECONDS
    done = 0
    for number, values in rows[offset : offset + BATCH]:
        if done and time.monotonic() >= deadline:
            break
        done += 1
        savepoint = await session.begin_nested()
        try:
            outcome = await apply_row(session, how, number, values)
        except RowProblem as problem:
            await savepoint.rollback()
            tally.problem(number, problem)
            continue
        except IntegrityError:
            await savepoint.rollback()  # a value the database refuses: a bad row too
            tally.problem(number, RowProblem(field="row", code="invalid_value"))
            continue
        except BaseException:
            await savepoint.rollback()
            raise
        if how.dry_run:
            await savepoint.rollback()  # AC1: a dry run saves nothing
        else:
            await savepoint.commit()
        plan.planned.update(outcome.new_paths)
        tally.done(number, outcome)
    job.processed += done
    job.created_count += tally.created
    job.updated_count += tally.updated
    job.failed_count += tally.failed
    job.topics_planned += tally.planned
    job.problems = tally.problems
    job.results = tally.results
    job.topics_created = [] if how.dry_run else tally.topics
    job.version += 1
    await _progress(session, job)
    return offset + done


async def _finish(
    database: Database,
    tenant: uuid.UUID,
    ref: tuple[uuid.UUID, uuid.UUID],
    *,
    failure: str | None = None,
) -> None:
    async with database.tenant_session(TenantContext(tenant, ref[1])) as session:
        job = await session.get(KbImport, ref[0], with_for_update=True)
        finished = (KbImportStatus.DONE, KbImportStatus.FAILED, KbImportStatus.CHECKED)
        if job is None or job.status in finished:
            return
        now = datetime.now(UTC)
        if failure is not None:
            job.status, job.failure, job.finished_at = KbImportStatus.FAILED.value, failure, now
        elif job.dry_run:
            job.status, job.checked_at = KbImportStatus.CHECKED.value, now
        else:
            job.status, job.finished_at = KbImportStatus.DONE.value, now  # the file is kept
        job.version += 1
        await _progress(session, job)


# --- one row ----------------------------------------------------------------------------------


async def apply_row(
    session: AsyncSession, how: _How, number: int, values: dict[str, str]
) -> RowDone:
    """Check one row and apply it through the services, as the importer; RowProblem if refused."""
    row = check_row(number, values, how.mode, system_clock.now().date())
    try:
        owner_id = await _owner(session, how, row.owner_email)
        existing = await _existing(session, row.display_id)
        topic_id, new_topics, new_paths = await _topic(session, how, row)
        if existing is None:
            outcome = await _create(session, how, row, topic_id, owner_id)
        else:
            outcome = await _update(session, how, row, existing, topic_id, owner_id)
    except ValidationFailed as invalid:
        first = invalid.errors[0] if invalid.errors else None
        column = _COLUMN_OF.get(first.field.removeprefix("body."), "row") if first else "row"
        raise RowProblem(column, first.code if first else invalid.instance_code) from invalid
    except AppError as refused:  # permission, not found, conflicts: the row is refused
        raise RowProblem(field="row", code=refused.instance_code) from refused
    return RowDone(outcome, new_topics, new_paths)


# The services' field names, as the file's columns.
_COLUMN_OF = {
    "title": "title",
    "body_html": "body_html",
    "keywords": "keywords",
    "type_code": "type",
    "topic_id": "topic_path",
    "parent_id": "topic_path",
    "names": "topic_path",
    "review_on": "review_on",
    "expires_on": "expires_on",
    "owner_id": "owner_email",
}


async def _owner(session: AsyncSession, how: _How, email: str | None) -> uuid.UUID | None:
    """The owner the row names: an active staff member of the tenant (identity's public port)."""
    if email is None:
        return None
    plan = how.plan
    if email not in plan.owners:
        person = await person_by_email(session, email)
        if person is None:
            plan.owners[email] = "owner_not_found"
        elif not is_staff(await subject_for(session, plan.tenant, person)):
            plan.owners[email] = "owner_not_staff"
        else:
            plan.owners[email] = person
    found = plan.owners[email]
    if isinstance(found, str):
        raise RowProblem(field="owner_email", code=found)
    return found


async def _existing(session: AsyncSession, display_id: str | None) -> uuid.UUID | None:
    if display_id is None:
        return None
    found: uuid.UUID | None = await session.scalar(
        select(KbArticle.id).where(
            func.upper(KbArticle.display_id) == display_id, KbArticle.deleted_at.is_(None)
        )
    )
    if found is None:
        raise RowProblem(field="display_id", code="kb_import_no_match")
    return found


async def _child(
    session: AsyncSession, subject: Subject, parent_id: uuid.UUID | None, name: str
) -> KbTopic | None:
    """The live topic of this name (any language, case ignored) under the parent."""
    parent = KbTopic.parent_id.is_(None) if parent_id is None else KbTopic.parent_id == parent_id
    candidates = await session.scalars(
        select(KbTopic)
        .where(parent, KbTopic.deleted_at.is_(None), staff_sees(subject, article=False))
        .order_by(KbTopic.sort_order, KbTopic.id)
    )
    wanted = name.casefold()
    return next(
        (t for t in candidates if any(v.casefold() == wanted for v in t.names.values())), None
    )


async def _topic(
    session: AsyncSession, how: _How, row: ArticleRow
) -> tuple[uuid.UUID, tuple[uuid.UUID, ...], tuple[tuple[str, ...], ...]]:
    """The row's topic, making the missing parts of its path (AC3) through `create_topic`.

    Returns the topic, the topics made, and the made paths new to this job (counted once).
    """
    parent: KbTopic | None = None
    made: list[uuid.UUID] = []
    new_paths: list[tuple[str, ...]] = []
    for depth, name in enumerate(row.topic_path, start=1):
        found = await _child(session, how.subject, parent.id if parent else None, name)
        if found is None:
            audience = (
                {k: getattr(parent, k) for k in AUDIENCE_FIELDS} if parent is not None else {}
            )
            found = await create_topic(
                session,
                how.subject,
                {
                    "names": {row.language.value: name},
                    "parent_id": parent.id if parent is not None else None,
                    **audience,
                },
                source=SOURCE,
            )
            made.append(found.id)
            key = path_key(row.topic_path[:depth])
            if key not in how.plan.planned:
                new_paths.append(key)
        parent = found
    assert parent is not None  # noqa: S101 - topic_path() refuses an empty path
    return parent.id, tuple(made), tuple(new_paths)


async def _type_code(session: AsyncSession, how: _How, row: ArticleRow) -> str:
    if row.type_code is not None:
        return row.type_code
    if how.plan.default_type is None:
        live = [t for t in await article_types(session) if t.retired_at is None]
        if not live:
            raise RowProblem(field="type", code="unknown_article_type")
        how.plan.default_type = live[0].code
    return how.plan.default_type


async def _create(
    session: AsyncSession,
    how: _How,
    row: ArticleRow,
    topic_id: uuid.UUID,
    owner_id: uuid.UUID | None,
) -> KbImportOutcome:
    view = await create_article(
        session,
        how.subject,
        {
            "topic_id": topic_id,
            "type_code": await _type_code(session, how, row),
            "language": row.language.value,
            "title": row.title,
            "body_html": row.body_html,  # sanitised by the service (AC2)
            "keywords": list(row.keywords),
            "review_on": row.review_on,
            "expires_on": row.expires_on,
        },
        source=SOURCE,
    )
    article = view.article
    if owner_id is not None and owner_id != article.owner_id:
        await update_article(
            session, how.subject, article.id, {"owner_id": owner_id},
            expected_version=article.version, source=SOURCE,
        )  # fmt: skip
    await _maybe_publish(session, how, article.id, row.language.value)
    return KbImportOutcome.CREATED


async def _update(  # noqa: PLR0913, PLR0917 - the row and what it was resolved to, explicit
    session: AsyncSession,
    how: _How,
    row: ArticleRow,
    article_id: uuid.UUID,
    topic_id: uuid.UUID,
    owner_id: uuid.UUID | None,
) -> KbImportOutcome:
    language = row.language.value
    view = await get_article(session, how.subject, article_id)
    if not view.can_edit:
        raise PermissionDenied(code="kb_article_not_editable")
    changes: dict[str, Any] = {"topic_id": topic_id}
    if row.type_code is not None:
        changes["type_code"] = row.type_code
    if owner_id is not None:
        changes["owner_id"] = owner_id
    if row.review_on is not None:
        changes["review_on"] = row.review_on
    if row.expires_on is not None:
        changes["expires_on"] = row.expires_on
    await update_article(
        session, how.subject, article_id, changes,
        expected_version=view.article.version, source=SOURCE,
    )  # fmt: skip
    draft = view.drafts.get(language)
    if draft is not None and draft.status == VersionStatus.IN_REVIEW:
        raise RowProblem(field="row", code="kb_draft_in_review")
    if draft is None:
        draft = await new_draft(session, how.subject, article_id, language, source=SOURCE)
    await save_draft(
        session, how.subject, article_id, language,
        {"title": row.title, "body_html": row.body_html, "keywords": list(row.keywords)},
        expected_version=draft.version, source=SOURCE,
    )  # fmt: skip
    await _maybe_publish(session, how, article_id, language)
    return KbImportOutcome.UPDATED


async def _maybe_publish(
    session: AsyncSession, how: _How, article_id: uuid.UUID, language: str
) -> None:
    """Submit and approve the row's draft, only when this import publishes."""
    if not how.publish:
        return
    draft = (await get_article(session, how.subject, article_id)).drafts[language]
    submitted = await review.submit(
        session, how.subject, article_id, language,
        note=None, expected_version=draft.version, source=SOURCE,
    )  # fmt: skip
    await review.approve(
        session, how.subject, article_id, language,
        expected_version=submitted.version, source=SOURCE,
    )  # fmt: skip
