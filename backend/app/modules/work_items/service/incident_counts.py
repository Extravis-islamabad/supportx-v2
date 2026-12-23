"""Incident counts on linked assets and CIs, for other modules' measures (D-229, WP-065 B8).

Lane B's vendor scorecards count the incidents on the items a vendor's contracts cover. This
port answers that from the link tables (`work_item_assets`, `work_item_cis`) without anyone
outside work_items reading them (CLAUDE.md rule e). It returns numbers only, never records, so
the caller's own service checks the rights for the measure (vendors.view for a scorecard).

What counts (agreed with lanes B and C, 2026-12-23):
- **incidents raised in the period**: type `incident`, `created_at` in the half-open window
  `[since, until)`, so a boundary incident is never counted in two periods. The window is on
  `created_at`, not `resolved_at`;
- not deleted, and not merged or converted (both are closed-category system statuses, so they
  are left out by status code, not by category); a canceled incident counts in `total` only;
- once per group: an incident on two of a group's items (two covered assets of one vendor)
  counts once for that group. Only live links count (an unlinked asset or CI does not);
- `resolved`: status category `resolved` or `closed` (canceled has its own category);
- `with_sla`: the resolution SLA has an outcome, `resolution_sla_state` `met` or `breached`.
  Running, warning and paused are undecided and left out, so open work never drags a
  percentage down; `stopped` (closed or canceled before it was met) has no verdict and is left
  out too. An open incident that already breached counts, as a miss;
- `resolved_within_sla`: resolved, the state is `met`, and the target was never breached.

**Two fixed statements, linear without planner statistics** (#1053), whatever the number of
items: the wanted items are bound as arrays (never built into the SQL); the links are reached
by LATERAL lookups through each link table's partial `(tenant_id, asset_id | ci_id,
work_item_id)` index; the records they name are read in one `id = ANY(...)` pass; the counts
are summed here. A plain join let the planner, with no statistics, take every table for 1 row
and loop over whole tables (quadratic: 1.6 s at 1,000 assets x 5,000 incidents).
"""

import uuid
from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, TypeVar

from sqlalchemy import Integer, String, Uuid, and_, bindparam, column, func, select, true, union
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.work_items.domain.lifecycle import DefaultStatus, StatusCategory
from app.modules.work_items.infra.models import WorkItem, WorkItemAsset, WorkItemCi

ItemKind = Literal["asset", "ci"]
ItemRef = tuple[ItemKind, uuid.UUID]

# Item references in one call (lane C's bound). One group must fit in one call, or an incident
# on items in two calls would count twice (lane B: a warranty contract can cover >10,000
# laptops), so the bound is generous and the work is chunked inside.
MAX_ITEMS = 100_000
CHUNK = 5_000  # items per link statement, and records per `id = ANY(...)` statement
_LEFT_OUT = (DefaultStatus.MERGED.value, DefaultStatus.CONVERTED.value)
_RESOLVED = (StatusCategory.RESOLVED.value, StatusCategory.CLOSED.value)
# Sets, not 2-tuples: the field-problem label guard (test_domain.py) reads any pair of quoted
# codes in parentheses as a problem code.
_KINDS = frozenset({"asset", "ci"})
_DECIDED = frozenset({"met", "breached"})
# A TypeVar, not PEP 695 syntax: the pinned Nuitka 2.8.10 cannot compile the latter (D-215).
K = TypeVar("K", bound=Hashable)


EMPTY_WINDOW = "empty_window"
UNKNOWN_KIND = "unknown_kind"
TOO_MANY_ITEMS = "too_many_items"


class CountsRefused(ValueError):
    """A call the port refuses: too many items, an unknown kind or an empty window."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class _Wanted:
    """The wanted items as parallel arrays, bound as parameters (never built into the SQL)."""

    numbers: list[int]
    kinds: list[str]
    refs: list[uuid.UUID]

    def slice(self, start: int, stop: int) -> "_Wanted":
        """Items `start` to `stop` (one chunk)."""
        return _Wanted(self.numbers[start:stop], self.kinds[start:stop], self.refs[start:stop])


@dataclass(frozen=True, slots=True)
class IncidentCount:
    """One group's incidents in the window (see the module docstring for each number)."""

    total: int = 0
    resolved: int = 0
    with_sla: int = 0
    resolved_within_sla: int = 0


def _flatten(
    keys: Sequence[Hashable],
    groups: Mapping[Any, Sequence[ItemRef]],  # Any: the caller's key type K, only looked up here
) -> _Wanted:
    """The groups as three parallel arrays (group number, kind, ID), checked and bounded."""
    wanted = _Wanted([], [], [])
    for number, key in enumerate(keys):
        for kind, ref in groups[key]:
            if kind not in _KINDS:
                raise CountsRefused(UNKNOWN_KIND)
            wanted.numbers.append(number)
            wanted.kinds.append(kind)
            wanted.refs.append(ref)
    if len(wanted.refs) > MAX_ITEMS:
        raise CountsRefused(TOO_MANY_ITEMS)
    return wanted


async def _pairs(session: AsyncSession, wanted: _Wanted) -> list[tuple[int, uuid.UUID]]:
    """(group number, work item) once each, for every live link to a wanted asset or CI."""
    items = (
        func.unnest(
            bindparam("numbers", wanted.numbers, type_=ARRAY(Integer)),
            bindparam("kinds", wanted.kinds, type_=ARRAY(String)),
            bindparam("refs", wanted.refs, type_=ARRAY(Uuid)),
        )
        .table_valued(column("number", Integer), column("kind", String), column("ref", Uuid))
        .render_derived(name="wanted")
    )  # AS wanted(number, kind, ref): unnest's columns named
    # A LATERAL lookup per wanted item with the item as its parameter, behind an OFFSET 0 fence
    # so PostgreSQL does not flatten it into a join: it can only walk the link's own index.
    on_asset = (
        select(WorkItemAsset.work_item_id)
        .where(WorkItemAsset.asset_id == items.c.ref, WorkItemAsset.deleted_at.is_(None))
        .offset(0)
        .lateral("on_asset")
    )
    on_ci = (
        select(WorkItemCi.work_item_id)
        .where(WorkItemCi.ci_id == items.c.ref, WorkItemCi.deleted_at.is_(None))
        .offset(0)
        .lateral("on_ci")
    )
    # UNION (not ALL): one row per group and incident, whichever of its items it is linked to.
    linked = union(
        select(items.c.number, on_asset.c.work_item_id)
        .select_from(items)
        .join(on_asset, true())
        .where(items.c.kind == "asset"),
        select(items.c.number, on_ci.c.work_item_id)
        .select_from(items)
        .join(on_ci, true())
        .where(items.c.kind == "ci"),
    )
    return [(int(n), w) for n, w in await session.execute(linked)]


async def _counted(
    session: AsyncSession, ids: list[uuid.UUID], since: datetime, until: datetime
) -> dict[uuid.UUID, tuple[bool, bool, bool]]:
    """The counted incidents among `ids`: (resolved, with an SLA outcome, resolved within it).

    One pass by `id = ANY(...)`: whichever index the planner picks without statistics, it is
    one scan, never one per record (a per-record lookup took a wide (tenant_id, type,
    updated_at, id) index and went quadratic in the tenant's incidents).
    """
    resolved = WorkItem.status_category.in_(_RESOLVED)
    rows = await session.execute(
        select(
            WorkItem.id,
            resolved,
            WorkItem.resolution_sla_state.in_(_DECIDED),
            and_(
                resolved,
                WorkItem.resolution_sla_state == "met",
                WorkItem.resolution_breached.is_(False),
            ),
        ).where(
            WorkItem.id == func.any(bindparam("ids", ids, type_=ARRAY(Uuid))),
            WorkItem.type == "incident",
            WorkItem.deleted_at.is_(None),
            WorkItem.status.not_in(_LEFT_OUT),
            WorkItem.created_at >= since,
            WorkItem.created_at < until,
        )
    )
    return {item: (bool(done), bool(sla), bool(within)) for item, done, sla, within in rows}


async def incident_counts_by_group(
    session: AsyncSession,
    groups: Mapping[K, Sequence[ItemRef]],
    since: datetime,
    until: datetime,
) -> dict[K, IncidentCount]:
    """Each group's incidents raised in `[since, until)`, counted once per group.

    Every key of `groups` is in the answer (zeros when nothing matches). Raises CountsRefused (a
    ValueError) for more than MAX_ITEMS item references, an unknown kind, or an empty or
    inverted window.
    """
    if until <= since:
        raise CountsRefused(EMPTY_WINDOW)
    keys = list(groups)
    wanted = _flatten(keys, groups)
    found: dict[K, IncidentCount] = {key: IncidentCount() for key in keys}
    # Chunked so no statement carries an unbounded array (lanes B and C); the pairs are a set,
    # so an incident reached through items in two chunks still counts once for its group.
    pairs: set[tuple[int, uuid.UUID]] = set()
    for start in range(0, len(wanted.refs), CHUNK):
        pairs.update(await _pairs(session, wanted.slice(start, start + CHUNK)))
    if not pairs:
        return found
    ids = list({w for _, w in pairs})
    counted: dict[uuid.UUID, tuple[bool, bool, bool]] = {}
    for start in range(0, len(ids), CHUNK):
        counted |= await _counted(session, ids[start : start + CHUNK], since, until)
    tally: dict[int, list[int]] = {}
    for number, item in pairs:
        if (flags := counted.get(item)) is not None:
            row = tally.setdefault(number, [0, 0, 0, 0])
            row[0] += 1
            for at, flag in enumerate(flags, start=1):
                row[at] += flag
    for number, (total, done, with_sla, within) in tally.items():
        found[keys[number]] = IncidentCount(total, done, with_sla, within)
    return found


async def incident_counts(
    session: AsyncSession, items: Sequence[ItemRef], since: datetime, until: datetime
) -> dict[ItemRef, IncidentCount]:
    """Each item's own incidents raised in `[since, until)` (every item is in the answer)."""
    unique = list(dict.fromkeys(items))
    return await incident_counts_by_group(session, {i: [i] for i in unique}, since, until)


__all__ = [
    "CHUNK",
    "MAX_ITEMS",
    "CountsRefused",
    "IncidentCount",
    "ItemKind",
    "ItemRef",
    "incident_counts",
    "incident_counts_by_group",
]
