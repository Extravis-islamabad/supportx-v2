"""Who may see and attach a software licence's documents (WP-065; DIBPL Annexure B item 24).

The licence agreement and its terms and conditions, uploaded to the licence through the shared
files service (files port, ADR-028 item 5), which never reads assets' tables: it asks here.
Whoever may read software (`software.view`) sees a live licence's files; attaching and removing
are for `software.manage`. The licence is read in the caller's tenant session, so RLS keeps
another tenant's licence out (no cross-tenant links). Scanning and refusing infected files is the
files service's, as for every owner (REQ-INC-079).
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound, PermissionDenied
from app.modules.assets.infra.models import SoftwareLicence
from app.modules.assets.service.licences import RECORD_TYPE
from app.modules.assets.service.realtime import LICENCE_KIND
from app.modules.assets.service.software import MANAGE, VIEW
from app.modules.identity_access import Subject
from app.shared.files.ports import Action, Actor, Owner, OwnerType


def _not_found() -> NotFound:
    return NotFound(code="file_owner_not_found")


async def _live(session: AsyncSession, licence_id: uuid.UUID) -> bool:
    found = await session.scalar(
        select(SoftwareLicence.id).where(
            SoftwareLicence.id == licence_id, SoftwareLicence.deleted_at.is_(None)
        )
    )
    return found is not None


def _may(actor: Actor, permission: str) -> bool:
    return isinstance(actor, Subject) and actor.holds(permission)


class LicenceFileAccess:
    """`FileOwnerAccess` for software licences."""

    owner_types = frozenset({OwnerType.SOFTWARE_LICENCE})
    record_types = frozenset({RECORD_TYPE})
    channel_kind: str | None = LICENCE_KIND

    async def check(
        self,
        session: AsyncSession,
        actor: Actor,
        owner_type: OwnerType,
        owner_id: uuid.UUID,
        action: Action,
    ) -> Owner:
        """The licence, if `actor` may read software (view) or manage it (attach, remove)."""
        if owner_type not in self.owner_types or not _may(actor, VIEW):
            raise _not_found()  # never says whether a licence exists to someone who can't read it
        if not await _live(session, owner_id):
            raise _not_found()
        if action != Action.VIEW and not _may(actor, MANAGE):
            raise PermissionDenied(params={"permission": MANAGE})  # it sees the licence
        return Owner(OwnerType.SOFTWARE_LICENCE, owner_id, RECORD_TYPE, owner_id)

    async def visible_owners(
        self, session: AsyncSession, actor: Actor, record_type: str, record_id: uuid.UUID
    ) -> set[tuple[OwnerType, uuid.UUID]]:
        """The licence's own files, for those who may read software."""
        if record_type != RECORD_TYPE or not _may(actor, VIEW):
            raise _not_found()
        if not await _live(session, record_id):
            raise _not_found()
        return {(OwnerType.SOFTWARE_LICENCE, record_id)}


LICENCE_DOCUMENTS = LicenceFileAccess()

__all__ = ["LICENCE_DOCUMENTS", "LicenceFileAccess"]
