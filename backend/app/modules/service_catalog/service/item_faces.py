"""What a catalogue item looks like on someone else's screen: its names and its icon.

The approvals inbox (Haider's portal pass, 12-15) shows the item a request is for. The approver
must see what they are deciding, so this is never filtered by the item's audience, and retired or
deleted items are included (as report names are). The LIVE item: names and icon aren't versioned
for the requester (lane A, 12-15).
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.service_catalog.infra.models import CatalogItem


@dataclass(frozen=True)
class ItemFace:
    """An item's names by language and its icon code (null: the default icon)."""

    names: Mapping[str, str]
    icon: str | None


async def item_faces(session: AsyncSession, ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, ItemFace]:
    """The faces of `ids` that exist in this tenant (RLS), keyed by item ID."""
    if not ids:
        return {}
    rows = await session.execute(
        select(CatalogItem.id, CatalogItem.names, CatalogItem.icon).where(
            CatalogItem.id.in_(set(ids))
        )
    )
    return {
        row.id: ItemFace(
            names={str(k): str(v) for k, v in dict(row.names or {}).items() if v},
            icon=row.icon,
        )
        for row in rows
    }
