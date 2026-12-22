"""Who may see and attach a contract's documents (WP-065; DIBPL Annexure B item 44).

The agreement and its signed copies, uploaded to the contract through the shared files service
(files port, ADR-028 item 5), which never reads procurement's tables: it asks here.

The rights (coordinator 12-23, pending Haider's 24 Dec answer): an agreement usually shows the
price, and a contract's cost has its own right (D-164, withheld on read), so reading the
documents needs `contracts.view_costs`; attaching and removing need `contracts.edit` as well
(nobody manages files they can't open). Both live in READ and MANAGE below, so loosening either
is a one-line change.

A trashed contract's files are for those who may see the trash (`contracts.delete`), as its
channel, and only to read: nothing is attached to or removed from a contract in the trash (as
#1014, which needs a live owner for every change; lane A's #1051 review). The contract is read
in the caller's tenant session, so RLS keeps another tenant's out.
Scanning and refusing infected files is the files service's, as for every owner (REQ-INC-079).
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound, PermissionDenied
from app.modules.identity_access import Subject
from app.modules.procurement.infra.models import Contract
from app.modules.procurement.service.contracts import DELETE, EDIT, RECORD_TYPE, VIEW_COSTS
from app.modules.procurement.service.realtime import CONTRACT_KIND
from app.shared.files.ports import Action, Actor, Owner, OwnerType

READ: tuple[str, ...] = (VIEW_COSTS,)  # every right needed to see the documents
MANAGE: tuple[str, ...] = (EDIT, VIEW_COSTS)  # every right needed to attach or remove one


def _not_found() -> NotFound:
    return NotFound(code="file_owner_not_found")


def _holds(actor: Actor, rights: tuple[str, ...]) -> bool:
    return isinstance(actor, Subject) and all(actor.holds(r) for r in rights)


async def _visible(
    session: AsyncSession, actor: Actor, contract_id: uuid.UUID, *, change: bool = False
) -> bool:
    """Whether the contract exists for this reader.

    Live, or (to read only, never to change) trashed when they may see the trash.
    """
    found = await session.execute(
        select(Contract.id, Contract.deleted_at).where(Contract.id == contract_id)
    )
    row = found.first()
    if row is None:
        return False
    if row.deleted_at is None:
        return True
    return not change and _holds(actor, (DELETE,))


class ContractFileAccess:
    """`FileOwnerAccess` for contracts."""

    owner_types = frozenset({OwnerType.CONTRACT})
    record_types = frozenset({RECORD_TYPE})
    channel_kind: str | None = CONTRACT_KIND

    async def check(
        self,
        session: AsyncSession,
        actor: Actor,
        owner_type: OwnerType,
        owner_id: uuid.UUID,
        action: Action,
    ) -> Owner:
        """The contract, if `actor` may read its documents (view) or manage them (attach/remove)."""
        if owner_type not in self.owner_types or not _holds(actor, READ):
            raise _not_found()  # never says whether a contract exists to someone who can't read
        if not await _visible(session, actor, owner_id, change=action != Action.VIEW):
            raise _not_found()  # a trashed contract's files are only read, never changed
        if action != Action.VIEW and not _holds(actor, MANAGE):
            raise PermissionDenied(params={"permission": EDIT})  # it sees the documents
        return Owner(OwnerType.CONTRACT, owner_id, RECORD_TYPE, owner_id)

    async def visible_owners(
        self, session: AsyncSession, actor: Actor, record_type: str, record_id: uuid.UUID
    ) -> set[tuple[OwnerType, uuid.UUID]]:
        """The contract's own files, for those who may read its documents."""
        if record_type != RECORD_TYPE or not _holds(actor, READ):
            raise _not_found()
        if not await _visible(session, actor, record_id):
            raise _not_found()
        return {(OwnerType.CONTRACT, record_id)}


CONTRACT_DOCUMENTS = ContractFileAccess()

__all__ = ["CONTRACT_DOCUMENTS", "MANAGE", "READ", "ContractFileAccess"]
