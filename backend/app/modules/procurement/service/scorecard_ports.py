"""Other modules' reads that vendor scorecards need, registered by those modules (WP-065 B8).

Procurement can't import work_items or assets (work_items → assets → procurement), so each
registers its read here at import, as work_items registers the approvals engine and the contract
work reads (`work_port.py`):

- work_items: `incident_counts_by_group` (lane A's port, #1055), the incidents raised in a window
  on each group's assets and CIs, once per group, with how many were resolved and within SLA;
- assets: the live assets naming each vendor (its `vendor_id`), by ID only; disposed and
  retired ones included (lane A's condition: their incidents happened while in service).

Size: procurement batches vendors so one call carries at most ITEMS_PER_CALL item references
(`service/scorecards.py` `_incidents`); work_items then chunks every call into statements of
its own CHUNK (5,000) items and records (`incident_counts_by_group`), deduplicating each
incident per group across chunks. Only counts leave procurement: never an asset's ID.

Without them registered, a scorecard fails closed (`vendor_scorecard_unavailable`), never
reading as zero.
"""

import uuid
from collections.abc import Awaitable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict

ItemKind = Literal["asset", "ci"]
ItemRef = tuple[ItemKind, uuid.UUID]
# work_items' MAX_ITEMS: the item references one call may carry. A group (one vendor's items)
# must fit in one call, or an incident on items in two calls would count twice.
ITEMS_PER_CALL = 100_000


@dataclass(frozen=True, slots=True)
class IncidentTally:
    """One group's incidents in the window, as work_items counts them."""

    total: int
    resolved: int
    with_sla: int
    resolved_within_sla: int


class IncidentCounts(Protocol):
    """work_items' `incident_counts_by_group`, keyed by vendor."""

    def __call__(
        self,
        session: AsyncSession,
        groups: Mapping[uuid.UUID, Sequence[ItemRef]],
        since: datetime,
        until: datetime,
    ) -> Awaitable[Mapping[uuid.UUID, IncidentTally]]:
        """Each group's incidents raised in [since, until); every key answered."""
        ...


class VendorAssets(Protocol):
    """assets' live assets per vendor."""

    def __call__(
        self, session: AsyncSession, vendor_ids: Sequence[uuid.UUID]
    ) -> Awaitable[Mapping[uuid.UUID, Sequence[uuid.UUID]]]:
        """{vendor: its live assets' IDs}, every asked vendor a key (empty: none)."""
        ...


_COUNTS: list[IncidentCounts] = []
_ASSETS: list[VendorAssets] = []


def register_incident_counts(counts: IncidentCounts) -> None:
    """Called by work_items at import (idempotent: the last registration wins)."""
    _COUNTS[:] = [counts]


def register_vendor_assets(assets: VendorAssets) -> None:
    """Called by assets at import (idempotent: the last registration wins)."""
    _ASSETS[:] = [assets]


def incident_counts() -> IncidentCounts:
    """The registered incident counts; fails closed without one."""
    if not _COUNTS:
        raise Conflict(code="vendor_scorecard_unavailable")
    return _COUNTS[0]


def vendor_assets() -> VendorAssets:
    """The registered asset read; fails closed without one."""
    if not _ASSETS:
        raise Conflict(code="vendor_scorecard_unavailable")
    return _ASSETS[0]


__all__ = [
    "ITEMS_PER_CALL",
    "IncidentCounts",
    "IncidentTally",
    "ItemKind",
    "ItemRef",
    "VendorAssets",
    "incident_counts",
    "register_incident_counts",
    "register_vendor_assets",
    "vendor_assets",
]
