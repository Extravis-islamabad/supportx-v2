"""Procurement's slice of a person's erasure (ADR-052 §4; WP-054 S1).

A contract names its owner, the person answerable for it. That is the organisation's record, not
the person's own data, so it must keep working once they are gone: the owner passes to the
successor (D4), trashed contracts too, so a restored one never names an erased person. A covered
item's `added_by` is an audit column like `created_by`: it points at the person's anonymised row
(ADR-052 step 5) and is left as it is. A vendor names its manager (item 34), who receives its
scorecards and reminders: it passes to the successor the same way, trashed vendors too.

Band 500-599 (lane B: owned objects handed to the successor). Each call does one bounded batch (at
most `ERASE_BATCH` contracts) and says where to go on; a second full run finds nothing and counts
zero. Each changed contract gets its field history (source system, reason `erased_on_request`)
and the usual change event. Counts by kind only, never data.
"""

import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import ClassVar

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity_access import ERASE_BATCH, ErasureBatch, register_person_data
from app.modules.procurement.infra.models import Contract, Vendor
from app.modules.procurement.service.contracts import hand_over_owner
from app.modules.procurement.service.vendors import hand_over_manager

KIND = "contract_owners_handed_over"
VENDOR_KIND = "vendor_managers_handed_over"
VENDORS_STAGE = "v:"  # the cursor's prefix once the contracts are done


async def _batch(
    session: AsyncSession,
    person_id: uuid.UUID,
    successor_id: uuid.UUID,
    after: uuid.UUID | None,
) -> tuple[dict[str, int], uuid.UUID | None]:
    """One batch of the contracts the person owns, live or trashed."""
    query = (
        select(Contract)
        .where(Contract.owner_id == person_id)
        .order_by(Contract.id)
        .limit(ERASE_BATCH)
        .with_for_update()
    )
    if after is not None:
        query = query.where(Contract.id > after)
    rows = list((await session.scalars(query)).all())
    for row in rows:
        await hand_over_owner(session, row, person_id, successor_id)
    last = rows[-1].id if len(rows) == ERASE_BATCH else None
    return ({KIND: len(rows)} if rows else {}), last


async def _vendor_batch(
    session: AsyncSession,
    person_id: uuid.UUID,
    successor_id: uuid.UUID,
    after: uuid.UUID | None,
) -> tuple[dict[str, int], uuid.UUID | None]:
    """One batch of the vendors the person manages, live or trashed (item 34)."""
    query = (
        select(Vendor)
        .where(Vendor.owner_id == person_id)
        .order_by(Vendor.id)
        .limit(ERASE_BATCH)
        .with_for_update()
    )
    if after is not None:
        query = query.where(Vendor.id > after)
    rows = list((await session.scalars(query)).all())
    for row in rows:
        await hand_over_manager(session, row, person_id, successor_id)
    last = rows[-1].id if len(rows) == ERASE_BATCH else None
    return ({VENDOR_KIND: len(rows)} if rows else {}), last


class Procurement:
    """`procurement`: no contract or vendor names them as its owner (band 500-599)."""

    module: ClassVar[str] = "procurement"
    order: ClassVar[int] = 545
    kinds: ClassVar[frozenset[str]] = frozenset({KIND, VENDOR_KIND})

    async def erase_person(  # noqa: PLR0913 - the port contract
        self,
        session: AsyncSession,
        person_id: uuid.UUID,
        *,
        successor_id: uuid.UUID,
        keep_files: Mapping[uuid.UUID, str],
        now: datetime,
        cursor: str | None,
    ) -> ErasureBatch:
        """One batch of contracts, then of vendors (cursor `v:…`), and where to go on."""
        del keep_files, now  # no files or times of their own here
        if cursor is None or not cursor.startswith(VENDORS_STAGE):
            after = uuid.UUID(cursor) if cursor else None
            counts, last = await _batch(session, person_id, successor_id, after)
            if last is not None:
                return ErasureBatch(counts, str(last))
            # Contracts done: the vendors next, from the start (in this same call).
            more, last_vendor = await _vendor_batch(session, person_id, successor_id, None)
            following = None if last_vendor is None else f"{VENDORS_STAGE}{last_vendor}"
            return ErasureBatch({**counts, **more}, following)
        rest = cursor.removeprefix(VENDORS_STAGE)
        counts, last = await _vendor_batch(
            session, person_id, successor_id, uuid.UUID(rest) if rest else None
        )
        return ErasureBatch(counts, None if last is None else f"{VENDORS_STAGE}{last}")


PORT = Procurement()


def register() -> None:
    """Register the port (procurement's import does; idempotent)."""
    register_person_data(PORT)
