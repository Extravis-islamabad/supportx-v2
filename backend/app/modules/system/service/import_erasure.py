"""The import core's slice of a person's erasure (ADR-061 §10 B6; ADR-052 §4, D-171).

An import holds incoming text: the uploaded file, its column headings, the review payloads and
the problems. Erasure reaches them both ways (lane B's B6):

- **as the run's ACTOR:** their runs' files are deleted (through the files service's record
  purge) and their headings blanked; then the kept rows of ALL their runs are blanked, whether
  or not the file is still there (lane B's #988 review: a run past file retention still keeps
  its rows for up to a year);
- **as a SUBJECT** (an import is mostly about other people): any still-kept file of a run that
  created or updated their record is deleted (a file can't be partly edited; the runs come from
  each target's `concerns`), the rows whose record is them are blanked, and so are the rows in
  review whose payload names them (each target's `mentions`, the row-level hook).

The counts and outcomes stay (they hold no one's data). Batched, resumable by phase with a
cursor, idempotent, counts only. A file storage refuses to delete stays linked for the
retention purge to try again, and the cursor moves past it, so a refusal never loops.
"""

import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import ClassVar

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity_access import ERASE_BATCH, ErasureBatch, register_person_data
from app.modules.system.service import files as file_jobs
from app.modules.system.service.imports import RECORD_TYPE
from app.shared.files.service.cleanup import purge_record
from app.shared.imports.domain import ImportActorType
from app.shared.imports.models import ImportRow, ImportRun
from app.shared.imports.ports import target, targets

# Phases in order; a cursor is "<phase>" or "<phase>:<last id>" (IDs only, never data).
FILES, ROWS, ABOUT, MENTIONS = "files", "rows", "about", "mentions"
_NEEDS_BLANK = or_(ImportRow.review.is_not(None), ImportRow.problems != [])


def _split(cursor: str | None) -> tuple[str, uuid.UUID | None]:
    if not cursor:
        return FILES, None
    phase, _, after = cursor.partition(":")
    return phase, uuid.UUID(after) if after else None


async def _forget_runs(session: AsyncSession, runs: Sequence[ImportRun], now: datetime) -> int:
    """Delete these runs' kept files and blank their headings; how many files went."""
    services = file_jobs.services() if any(r.file_id is not None for r in runs) else None
    gone = 0
    for run in runs:
        if run.file_id is not None and services is not None:
            purged = await purge_record(session, services, RECORD_TYPE, run.id)
            if not purged.left:
                run.file_id, run.file_deleted_at = None, now
                gone += 1
        run.header = None
        run.version += 1
    return gone


async def _blank(session: AsyncSession, row_ids: Sequence[uuid.UUID]) -> int:
    if not row_ids:
        return 0
    result = await session.execute(
        update(ImportRow)
        .where(ImportRow.id.in_(row_ids))
        .values(review=None, problems=[], version=ImportRow.version + 1)
    )
    return int(getattr(result, "rowcount", 0) or 0)


def _next(phase: str, page: Sequence[uuid.UUID], following: str | None) -> str | None:
    """The same phase after this page's last ID when the page was full, else the next phase."""
    return f"{phase}:{page[-1]}" if len(page) >= ERASE_BATCH else following


class ImportsData:
    """system (imports): files deleted, headings and incoming text blanked (band 900)."""

    module: ClassVar[str] = "system"
    order: ClassVar[int] = 940
    kinds: ClassVar[frozenset[str]] = frozenset({"import_files_deleted", "import_rows_blanked"})

    async def erase_person(  # noqa: PLR0913 - the port contract (ADR-052 §4)
        self,
        session: AsyncSession,
        person_id: uuid.UUID,
        *,
        successor_id: uuid.UUID,
        keep_files: Mapping[uuid.UUID, str],
        now: datetime,
        cursor: str | None,
    ) -> ErasureBatch:
        """One bounded page of one phase: their files, their rows, rows about them."""
        del successor_id, keep_files  # imports move to nobody; their files are never kept
        phase, after = _split(cursor)
        theirs = (ImportRun.actor_type == ImportActorType.USER.value) & (
            ImportRun.actor_id == person_id
        )
        if phase == FILES:
            query = select(ImportRun).where(
                theirs, or_(ImportRun.file_id.is_not(None), ImportRun.header.is_not(None))
            )
            if after is not None:
                query = query.where(ImportRun.id > after)
            page = list(
                await session.scalars(
                    query.order_by(ImportRun.id).limit(ERASE_BATCH).with_for_update()
                )
            )
            files = await _forget_runs(session, page, now)
            return ErasureBatch(
                {"import_files_deleted": files, "import_rows_blanked": 0},
                cursor=_next(FILES, [r.id for r in page], ROWS),
            )
        if phase == ROWS:  # every run of theirs, file or no file
            ids = list(
                await session.scalars(
                    select(ImportRow.id)
                    .join(ImportRun, ImportRun.id == ImportRow.run_id)
                    .where(theirs, _NEEDS_BLANK)
                    .order_by(ImportRow.id)
                    .limit(ERASE_BATCH)
                )
            )
            rows = await _blank(session, ids)
            return ErasureBatch(
                {"import_files_deleted": 0, "import_rows_blanked": rows},
                cursor=_next(ROWS, ids, ABOUT),
            )
        if phase == ABOUT:  # runs that made or changed their record, and rows naming it
            about = sorted({run for t in targets() for run in await t.concerns(session, person_id)})
            found = list(
                await session.scalars(
                    select(ImportRun).where(ImportRun.id.in_(about)).with_for_update()
                )
            ) if about else []  # fmt: skip
            files = await _forget_runs(session, found, now)
            ids = list(
                await session.scalars(
                    select(ImportRow.id).where(ImportRow.record_id == person_id, _NEEDS_BLANK)
                )
            )
            rows = await _blank(session, ids)
            return ErasureBatch(
                {"import_files_deleted": files, "import_rows_blanked": rows}, cursor=MENTIONS
            )
        # MENTIONS: rows in review whose payload names them (the target's row-level hook).
        in_review = (
            select(ImportRow.id, ImportRow.review, ImportRun.target)
            .join(ImportRun, ImportRun.id == ImportRow.run_id)
            .where(ImportRow.review.is_not(None))
        )
        if after is not None:
            in_review = in_review.where(ImportRow.id > after)
        page_rows = list(await session.execute(in_review.order_by(ImportRow.id).limit(ERASE_BATCH)))
        hits: list[uuid.UUID] = []
        for row_id, review, code in page_rows:
            found_target = target(code)
            if found_target is not None and found_target.mentions(review, person_id):
                hits.append(row_id)
        rows = await _blank(session, hits)
        return ErasureBatch(
            {"import_files_deleted": 0, "import_rows_blanked": rows},
            cursor=_next(MENTIONS, [r[0] for r in page_rows], None),
        )


PORT = ImportsData()


def register() -> None:
    """Make the erasure job erase the import core's slice (at module import)."""
    register_person_data(PORT)


__all__ = ["PORT", "register"]
