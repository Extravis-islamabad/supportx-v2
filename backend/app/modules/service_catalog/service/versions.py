"""Catalogue item versions (WP-047b S4a; REQ-CAT-025; the coordinator's 12-14 shape).

The item row is the live, published item: requesters read it as always. A published item's
edits wait in its draft (`catalog.update_item`) until they are published here. Each publish keeps
a version (the item's fields as field history keeps them), so a request reads the form, approval
and plan of the version it was raised on, and an admin may compare two versions or restore one
as a new draft (nothing is live until it is published, AC3).

Every write names the item's version it read (If-Match; the coordinator's condition 1), is
checked like a save (condition 2: publishing re-runs the full validation on the merged item and
an invalid draft is refused and kept), and leaves field history and an outbox event (condition
3; the routes audit them).
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound
from app.modules.identity_access import Subject
from app.modules.service_catalog.domain.catalog import ItemStatus
from app.modules.service_catalog.domain.versions import VersionDiff, compare, with_later_defaults
from app.modules.service_catalog.events import CatalogItemVersionChanged
from app.modules.service_catalog.infra.models import CatalogItem, CatalogItemVersion
from app.modules.service_catalog.service.catalog import (
    ITEM_FIELDS,
    ItemRepository,
    ItemView,
    _live,
    keep_version,
    record_item_change,
    rules_of,
    update_item,
    working_copy,
)
from app.modules.service_catalog.service.common import require_manage
from app.shared.clock import Clock, SystemClock
from app.shared.events import record_event
from app.shared.history import Change, Source


@dataclass(frozen=True)
class VersionRow:
    """One published version of an item, for the versions list."""

    number: int
    published_at: datetime
    published_by: uuid.UUID | None
    live: bool


def _conflict(row: CatalogItem, expected_version: int) -> None:
    if row.version != expected_version:
        raise Conflict(
            code="version_conflict",
            params={"expected_version": expected_version, "current_version": row.version},
        )


async def _record_version(
    session: AsyncSession, item: CatalogItem, action: str, number: int | None
) -> None:
    await record_event(
        session,
        CatalogItemVersionChanged(item_id=item.id, action=action, number=number),
        aggregate_id=item.id,
        aggregate_version=item.version,
    )


async def publish_draft(  # noqa: PLR0913 - the item, its version and who and how
    session: AsyncSession,
    subject: Subject,
    item_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
    clock: Clock | None = None,
) -> ItemView:
    """Make the draft live: the same checks as any save, on the merged item; then a version."""
    require_manage(subject)
    clock = clock or SystemClock()
    row = await _live(session, item_id)
    _conflict(row, expected_version)
    if row.status != ItemStatus.PUBLISHED.value:
        raise Conflict(code="catalog_item_not_published")
    if row.draft is None:
        raise Conflict(code="catalog_item_nothing_to_publish")
    number = (row.published_version or 0) + 1
    # Validated as a save of the merged item (condition 2): a refusal leaves the draft as it was.
    view = await update_item(
        session,
        subject,
        item_id,
        expected_version=expected_version,
        values=dict(row.draft),
        source=source,
        clock=clock,
        live=True,
        also={"draft": None, "published_version": number},
    )
    await keep_version(session, subject.user_id, view.item, clock, number=number)
    await _record_version(session, view.item, "published", number)
    return ItemView(view.item, view.rules, can_manage=True, unpublished=False)


async def discard_draft(
    session: AsyncSession,
    subject: Subject,
    item_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> ItemView:
    """Drop the draft: the live item stays as it is."""
    require_manage(subject)
    row = await _live(session, item_id)
    _conflict(row, expected_version)
    if row.draft is None:
        raise Conflict(code="catalog_item_nothing_to_discard")
    updated = await ItemRepository(session).update(
        row.id, expected_version=expected_version, changes={"draft": None}
    )
    await record_item_change(
        session, updated, [Change("draft", old=True, new=False)], kind="updated", source=source
    )
    await _record_version(session, updated, "discarded", updated.published_version)
    return ItemView(updated, rules_of(updated), can_manage=True, unpublished=False)


def _as_values(found: dict[str, Any]) -> dict[str, Any]:
    """A version's fields as a save sends them (the draft's shape)."""
    found = with_later_defaults(found)
    return {k: found[k] for k in ITEM_FIELDS if k in found}


async def restore_version(  # noqa: PLR0913 - the item, the version and who and how
    session: AsyncSession,
    subject: Subject,
    item_id: uuid.UUID,
    number: int,
    *,
    expected_version: int,
    source: Source,
    clock: Clock | None = None,
) -> ItemView:
    """An earlier version as the new draft (AC3): nothing changes until it is published.

    Saved through the draft path, so it is checked like any edit (a version naming a group that
    was removed since is refused now, not at publish).
    """
    require_manage(subject)
    row = await _live(session, item_id)
    _conflict(row, expected_version)
    if row.status != ItemStatus.PUBLISHED.value:
        raise Conflict(code="catalog_item_not_published")
    found = await _version(session, item_id, number)
    view = await update_item(
        session,
        subject,
        item_id,
        expected_version=expected_version,
        values=_as_values(found.snapshot),
        source=source,
        clock=clock,
    )
    await record_item_change(
        session,
        view.item,
        [Change("restored_from_version", None, number)],
        kind="updated",
        source=source,
    )
    await _record_version(session, view.item, "restored", number)
    return view


async def _version(session: AsyncSession, item_id: uuid.UUID, number: int) -> CatalogItemVersion:
    found = await session.scalar(
        select(CatalogItemVersion).where(
            CatalogItemVersion.item_id == item_id, CatalogItemVersion.number == number
        )
    )
    if found is None:
        raise NotFound(code="catalog_item_version_not_found")
    return found


async def list_versions(
    session: AsyncSession, subject: Subject, item_id: uuid.UUID
) -> list[VersionRow]:
    """An item's published versions, newest first (managers)."""
    require_manage(subject)
    row = await _live(session, item_id)
    found = await session.scalars(
        select(CatalogItemVersion)
        .where(CatalogItemVersion.item_id == item_id)
        .order_by(CatalogItemVersion.number.desc())
    )
    return [
        VersionRow(v.number, v.published_at, v.published_by, v.number == row.published_version)
        for v in found
    ]


async def version_fields(
    session: AsyncSession, subject: Subject, item_id: uuid.UUID, number: int
) -> dict[str, Any]:
    """One version's fields, as field history keeps them (for the comparison)."""
    require_manage(subject)
    await _live(session, item_id)
    return with_later_defaults((await _version(session, item_id, number)).snapshot)


async def get_working(session: AsyncSession, subject: Subject, item_id: uuid.UUID) -> ItemView:
    """The item as its managers edit it: the live item with its draft on top (never requesters)."""
    require_manage(subject)
    row = await _live(session, item_id)
    working = working_copy(row)
    return ItemView(working, rules_of(working), can_manage=True, unpublished=row.draft is not None)


async def compare_versions(
    session: AsyncSession, subject: Subject, item_id: uuid.UUID, older: int, newer: int
) -> VersionDiff:
    """What changed from version `older` to version `newer` (REQ-CAT-025 AC2)."""
    before = await version_fields(session, subject, item_id, older)
    after = await version_fields(session, subject, item_id, newer)
    return compare(before, after)
