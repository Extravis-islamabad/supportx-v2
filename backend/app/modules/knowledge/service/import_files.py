"""Who may see an import's file (WP-060 S7; REQ-KB-088 AC4; files port, ADR-028 item 5).

The uploaded file stays with its import for the history: whoever holds `knowledge.import` in
the tenant sees the imports and may download their files (the import screen's history), and
nobody else. The file is attached once, by the import's own upload in the request that made it
(the import has no file yet); it is never removed through the files API (history is kept).
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound, PermissionDenied
from app.modules.identity_access import Subject
from app.modules.knowledge.infra.models import KbImport
from app.modules.knowledge.service.access import IMPORT
from app.shared.files.ports import Action, Actor, Owner, OwnerType

RECORD_TYPE = "kb_import"


def _not_found() -> NotFound:
    return NotFound(code="file_owner_not_found")


async def _job(session: AsyncSession, actor: Actor, import_id: uuid.UUID) -> KbImport:
    if not isinstance(actor, Subject) or not actor.holds(IMPORT):
        raise _not_found()
    found: KbImport | None = await session.scalar(
        select(KbImport).where(KbImport.id == import_id, KbImport.deleted_at.is_(None))
    )
    if found is None:
        raise _not_found()
    return found


class ImportFileAccess:
    """`FileOwnerAccess` for knowledge imports."""

    owner_types = frozenset({OwnerType.KB_IMPORT})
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
        """View: importers. Attach: the import's own upload only. Remove: never."""
        if owner_type != OwnerType.KB_IMPORT:
            raise _not_found()
        job = await _job(session, actor, owner_id)
        if action == Action.ATTACH and (job.file_id is not None or job.created_by != actor.user_id):
            raise PermissionDenied(code="permission_denied")
        if action == Action.REMOVE:
            raise PermissionDenied(code="permission_denied")
        return Owner(OwnerType.KB_IMPORT, job.id, RECORD_TYPE, job.id)

    async def visible_owners(
        self, session: AsyncSession, actor: Actor, record_type: str, record_id: uuid.UUID
    ) -> set[tuple[OwnerType, uuid.UUID]]:
        """The import's file, for importers; NotFound otherwise."""
        if record_type != RECORD_TYPE:
            raise _not_found()
        job = await _job(session, actor, record_id)
        return {(OwnerType.KB_IMPORT, job.id)}


IMPORT_FILE_ACCESS = ImportFileAccess()
