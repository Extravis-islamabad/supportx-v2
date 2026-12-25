"""How a grouping's values are ordered and coloured on a report (VMQA-55, Haider 2026-12-25).

Ordinal values (priorities, statuses) read in their own order, never by count, and in the colour
the app gives them, so a PDF and the screen agree. The owning module registers a resolver per
kind (work_items: "priority" from the tenant's scale, "<entity>.status" from its statuses); a
value it doesn't know keeps the report's order and the palette.

    register_styles("priority", resolver)       the tenant's ranks and colours
    register_styles("incident.status", resolver)
"""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True, slots=True)
class ValueStyle:
    """A value's place among its kind (lower first) and its colour (None: the palette's)."""

    rank: int
    colour: str | None


StyleResolver = Callable[[AsyncSession], Awaitable[Mapping[str, ValueStyle]]]

_RESOLVERS: dict[str, StyleResolver] = {}


def register_styles(kind: str, resolver: StyleResolver) -> None:
    """Order and colour the values of `kind` (a field name, or "<entity>.<field>")."""
    _RESOLVERS[kind] = resolver


def unregister_styles(kind: str) -> None:
    """Undo `register_styles` (module shutdown, tests)."""
    _RESOLVERS.pop(kind, None)


def styles_resolver(kind: str) -> StyleResolver | None:
    """The resolver for `kind`, if a module registered one."""
    return _RESOLVERS.get(kind)
