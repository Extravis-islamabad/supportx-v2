"""The import core's slice of a person's erasure (ADR-061 §10 B6; ADR-052 §4, D-171).

An import holds incoming text: the uploaded file, its column headings, the review payloads and
the problems. Erasure reaches them both ways (lane B's B6):

- **as the run's ACTOR:** their runs' files are deleted (through the files service's record
  purge), and the headings, review payloads and problems of those runs are blanked;
- **as a SUBJECT** (an import is mostly about other people): the kept rows whose record is the
  person are blanked, and any still-kept file of a run that created or updated their record is
  deleted (a file can't be partly edited). Those runs come from each target's `concerns`.

The counts and outcomes stay (they hold no one's data). Batched, resumable by phase,
idempotent, counts only.
"""

import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import ClassVar

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity_access import ERASE_BATCH, ErasureBatch, register_person_data
from app.modules.system.service import files as file_jobs
from app.modules.system.service.imports import RECORD_TYPE
from app.shared.files.service.cleanup import purge_record
from app.shared.imports.models import ImportRow, ImportRun
from app.shared.imports.ports import targets

PHASES = ("actor", "subject")


async def _forget_runs(session: AsyncSession, run_ids: list[uuid.UUID], now: datetime) -> int:
    """Delete these runs' kept files and blank their headings; how many files went."""
    if not run_ids:
        return 0
    services = file_jobs.services()
    gone = 0
    found = list(
        await session.scalars(select(ImportRun).where(ImportRun.id.in_(run_ids)).with_for_update())
    )
    for run in found:
        if run.file_id is not None:
            purged = await purge_record(session, services, RECORD_TYPE, run.id)
            if not purged.left:
                run.file_id, run.file_deleted_at = None, now
                gone += 1
        run.header = None
        run.version += 1
    return gone


async def _blank_rows(session: AsyncSession, where: object) -> int:
    result = await session.execute(
        update(ImportRow)
        .where(where)  # type: ignore[arg-type]  # a SQL condition built by the caller
        .where(or_(ImportRow.review.is_not(None), ImportRow.problems != []))
        .values(review=None, problems=[], version=ImportRow.version + 1)
    )
    return int(getattr(result, "rowcount", 0) or 0)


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
        """One phase at a time: the runs they started, then the runs about them."""
        del successor_id, keep_files  # imports move to nobody; their files are never kept
        phase = cursor or PHASES[0]
        if phase == "actor":
            mine = list(
                await session.scalars(
                    select(ImportRun.id)
                    .where(ImportRun.actor_type == "user", ImportRun.actor_id == person_id)
                    .where(or_(ImportRun.file_id.is_not(None), ImportRun.header.is_not(None)))
                    .limit(ERASE_BATCH)
                )
            )
            files = await _forget_runs(session, mine, now)
            rows = await _blank_rows(session, ImportRow.run_id.in_(mine)) if mine else 0
            more = len(mine) >= ERASE_BATCH
            return ErasureBatch(
                {"import_files_deleted": files, "import_rows_blanked": rows},
                cursor="actor" if more else "subject",
            )
        about = {run for t in targets() for run in await t.concerns(session, person_id)}
        files = await _forget_runs(session, sorted(about), now)
        rows = await _blank_rows(session, ImportRow.record_id == person_id)
        return ErasureBatch({"import_files_deleted": files, "import_rows_blanked": rows})


PORT = ImportsData()


def register() -> None:
    """Make the erasure job erase the import core's slice (at module import)."""
    register_person_data(PORT)


__all__ = ["PORT", "register"]
