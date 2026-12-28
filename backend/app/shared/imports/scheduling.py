"""Scheduled runs: a source's run started by its own schedule, not a person (ADR-061 §6, §7).

Lane A's import sources (discovery, I1) call these; they hold the source row, its schedule and
its permission checks. The core only makes the run, keeps one active run per source, and
reads its rows through the reader the source's module registered for its `source_kind`
(uploads keep the core's own reader). Shared infrastructure, so any module may call it; it
imports no module.
"""

import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, FieldError, NotFound, ValidationFailed
from app.shared.imports import domain
from app.shared.imports.domain import (
    ImportActorType,
    ImportRunMode,
    ImportRunStatus,
    ImportTrigger,
)
from app.shared.imports.models import ImportRun
from app.shared.imports.ports import target
from app.shared.imports.runs import ReaderFor, changed

UPLOAD = "upload"  # the core's own source kind: its reader is the upload one, never registered
TARGET_NOT_FOUND = "import_target_not_found"
_ONE_ACTIVE = "uq_import_runs_one_active_per_source"
MAX_PAGE = 100

_READERS: dict[str, ReaderFor] = {}


class ImportSourceBusy(Conflict):
    """The source already has a run queued or running: this start is skipped, labelled."""

    code = domain.SOURCE_BUSY


def register_reader(source_kind: str, reader: ReaderFor) -> None:
    """A module's reader for its source kind, once at import (like a target)."""
    if source_kind == UPLOAD:
        msg = "upload is the core's own source kind"
        raise ValueError(msg)
    _READERS[source_kind] = reader


def unregister_reader(source_kind: str) -> None:
    """Tests only."""
    _READERS.pop(source_kind, None)


def reader_of(source_kind: str) -> ReaderFor | None:
    """The registered reader of a source kind, or None (the run then fails, labelled)."""
    return _READERS.get(source_kind)


async def _busy(session: AsyncSession, source_id: uuid.UUID) -> bool:
    found = await session.scalar(
        select(ImportRun.id)
        .where(
            ImportRun.source_id == source_id,
            ImportRun.status.in_([s.value for s in domain.ACTIVE]),
            ImportRun.deleted_at.is_(None),
        )
        .limit(1)
    )
    return found is not None


async def start_scheduled(  # noqa: PLR0913 - the source's facts, explicit (lane A's I1)
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    target_code: str,
    mode: ImportRunMode,
    match_key: str | None,
    mapping: Sequence[str],
    source_kind: str,
    source_id: uuid.UUID,
    scope: Mapping[str, Any],
    actor_id: uuid.UUID,
    dry_run: bool = False,
) -> ImportRun:
    """Queue a source's run in the caller's transaction, as its service identity.

    Raises ImportSourceBusy when the source already has an active run (checked first; the
    one-active-per-source index is the backstop when two starts race), NotFound for an unknown
    target and ValidationFailed for a mapping the target can't take, as an upload gets. The
    licence and the service identity are checked again when the worker picks the run up.
    """
    if source_kind == UPLOAD:
        msg = "an upload run starts from an upload, never a schedule"
        raise ValueError(msg)
    found = target(target_code)
    if found is None:
        raise NotFound(code=TARGET_NOT_FOUND)
    fields = {spec.key: spec for spec in found.fields()}
    match_key = domain.default_match_key(list(fields.values()), match_key)
    problems = domain.mapping_problems(mapping, fields, match_key)
    if problems:
        raise ValidationFailed(
            errors=[
                FieldError(field=f"mapping.{key}", code=code, message_key=f"errors.field.{code}")
                for key, code in problems
            ]
        )
    if await _busy(session, source_id):
        raise ImportSourceBusy
    run = ImportRun(
        tenant_id=tenant_id,
        target=found.code,
        trigger=ImportTrigger.SCHEDULED.value,
        source_kind=source_kind,
        source_id=source_id,
        scope=dict(scope),
        actor_type=ImportActorType.SYSTEM.value,
        actor_id=actor_id,
        mode=mode.value,
        match_key=match_key,
        mapping=list(mapping),
        dry_run=dry_run,
        status=ImportRunStatus.QUEUED.value,
    )
    savepoint = await session.begin_nested()
    session.add(run)
    try:
        await session.flush()
    except IntegrityError as exc:
        await savepoint.rollback()
        if _ONE_ACTIVE in str(exc.orig):
            raise ImportSourceBusy from None  # a concurrent start won the race
        raise
    await savepoint.commit()
    await changed(session, run)
    return run


async def runs_of_source(
    session: AsyncSession,
    source_id: uuid.UUID,
    *,
    before: uuid.UUID | None = None,
    limit: int = 50,
) -> tuple[list[ImportRun], uuid.UUID | None]:
    """A source's runs, newest first (UUIDv7), a page at a time by ID, under RLS.

    No permission check here: the calling module checks its own (lane A's discovery service).
    Returns the page and the ID to go on before (None: the last page).
    """
    query = select(ImportRun).where(
        ImportRun.source_id == source_id, ImportRun.deleted_at.is_(None)
    )
    if before is not None:
        query = query.where(ImportRun.id < before)
    size = max(1, min(limit, MAX_PAGE))
    found = list(await session.scalars(query.order_by(ImportRun.id.desc()).limit(size + 1)))
    page = found[:size]
    return page, (page[-1].id if len(found) > size else None)


async def cancel_source_runs(
    session: AsyncSession, source_id: uuid.UUID, *, tenant_id: uuid.UUID | None = None
) -> int:
    """Ask every active run of a source to stop at its next batch; how many were newly asked.

    The I2 rule "a source removed mid-run stops between batches" (lane B's condition, WP-065):
    a running run stops before its next batch (nothing after the last committed batch is
    applied), a queued one at its first. One run at a time, exactly as a person's cancel
    (version bumped, the live update sent), so If-Match and realtime keep one path; a run
    already asked is left alone. Under RLS, and filtered by `tenant_id` too when the caller has
    it. Locks each run FOR UPDATE, so it waits for a running batch (which holds its run) to
    commit: up to one batch.
    """
    query = select(ImportRun).where(
        ImportRun.source_id == source_id,
        ImportRun.status.in_([s.value for s in domain.ACTIVE]),
        ImportRun.deleted_at.is_(None),
        ImportRun.cancel_requested.is_not(True),
    )
    if tenant_id is not None:
        query = query.where(ImportRun.tenant_id == tenant_id)
    asked = 0
    for run in await session.scalars(query.order_by(ImportRun.id).with_for_update()):
        run.cancel_requested = True
        run.version += 1
        await session.flush()
        await changed(session, run)
        asked += 1
    return asked


__all__ = [
    "UPLOAD",
    "ImportSourceBusy",
    "cancel_source_runs",
    "reader_of",
    "register_reader",
    "runs_of_source",
    "start_scheduled",
    "unregister_reader",
]
