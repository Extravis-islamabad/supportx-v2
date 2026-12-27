"""Who uses a site, group or department (WP-021): removing one in use is refused.

The organization module cannot read other modules' tables (CLAUDE.md rule e), so modules that
point at a unit register a check here when they are imported (people in identity_access,
records in work_items). Each check counts the live rows that use the unit.

A module may also register a `names` lister (REQ-ADM-032, D-236): what in it would still act
on the unit, named for the person about to disable it, so disabling warns and lists (never
blocks). The owning module decides what that viewer may see, as it holds its own policy;
organization only passes the viewer through (lanes A and B, ADM-032).
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

UnitType = Literal["site", "group", "department"]
UsageCheck = Callable[[AsyncSession, uuid.UUID], Awaitable[int]]
NAMES_LIMIT = 20  # names per kind of user; the count says how many more there are


@dataclass(frozen=True)
class NamedUse:
    """What would act on a unit: how many, and their names when the viewer may see them.

    `names` None: the viewer may not see those things (only the count is shown).
    `fallback`: the unit is a default destination (routing's fallback group), worded on its
    own ("new tickets that match no rule will have no group"), never as a name.
    """

    count: int
    names: tuple[str, ...] | None
    fallback: bool = False


# The viewer is an identity_access Subject; organization does not import it, only passes it.
UsageNames = Callable[[AsyncSession, object, uuid.UUID, int], Awaitable[NamedUse]]


@dataclass(frozen=True)
class _Entry:
    what: str
    check: UsageCheck
    names: UsageNames | None = None


_CHECKS: dict[UnitType, list[_Entry]] = {"site": [], "group": [], "department": []}


def register_usage(
    kind: UnitType, what: str, check: UsageCheck, names: UsageNames | None = None
) -> None:
    """Add a check: `what` names the users of the unit ("people", "records") in the 409.

    `names` (optional): what would still act on the unit, for the disable warning (`used_by`).
    """
    entries = _CHECKS[kind]
    if all(entry.what != what for entry in entries):
        entries.append(_Entry(what, check, names))


async def usage(session: AsyncSession, kind: UnitType, unit_id: uuid.UUID) -> dict[str, int]:
    """How many of each kind of row use the unit (only kinds with at least one)."""
    found: dict[str, int] = {}
    for entry in _CHECKS[kind]:
        count = await entry.check(session, unit_id)
        if count:
            found[entry.what] = count
    return found


async def used_by(
    session: AsyncSession, viewer: object, kind: UnitType, unit_id: uuid.UUID
) -> dict[str, NamedUse]:
    """What would still act on the unit, by kind, for this viewer (only kinds with something).

    At most NAMES_LIMIT names per kind; `count` is the whole number. Each owning module decides
    what counts (enabled rules only, for automation) and whether this viewer may see names.
    """
    found: dict[str, NamedUse] = {}
    for entry in _CHECKS[kind]:
        if entry.names is None:
            continue
        named = await entry.names(session, viewer, unit_id, NAMES_LIMIT)
        if named.names is not None and len(named.names) > NAMES_LIMIT:
            # The contract is organization's (lane B, #1000): never more than NAMES_LIMIT names,
            # whatever a lister returns; the count keeps the whole number.
            named = NamedUse(named.count, named.names[:NAMES_LIMIT], named.fallback)
        if named.count or named.fallback:
            found[entry.what] = named
    return found


__all__ = [
    "NAMES_LIMIT",
    "NamedUse",
    "UnitType",
    "UsageCheck",
    "UsageNames",
    "register_usage",
    "usage",
    "used_by",
]
