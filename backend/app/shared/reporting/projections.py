"""Projections: related entities in reports (ADR-056, REQ-RPT-025).

A module exposes one of its entities to other modules' reports as a projection: a read-only
`rpt_<module>_<name>` view it creates over its own tables (tenant filtered with
`NULLIF(current_setting('app.tenant_id', true), '')::uuid`, no sealed, secret or contact
columns), registered here. A source names the projections it relates to (`Relation`) on the
foreign key; analytics' compiler left-joins on the projection's key. What a viewer may see is
the owner's decision, never analytics': `visible_fields` per column (ADR-047, money rules) and
`visible_rows` per row (scope, ADR-053), the latter put in the join's ON clause and inside every
`many` subquery, so a hidden related row reads as empty and is never counted.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

from sqlalchemy import ColumnElement, FromClause
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.api.filters import FieldType
from app.shared.reporting.ports import Dimension


@dataclass(frozen=True)
class ProjectionField:
    """One column of a projection.

    `internal`: a scope column the owner's `visible_rows` predicate needs (type, site, state,
    groups); never offered as a field, grouped, filtered or returned (ADR-056 §3).
    """

    column: str  # the view's column name
    type: FieldType
    label: str  # label key, e.g. "field.site"
    dimension: Dimension | None = None  # how it groups and is named; None: not groupable
    internal: bool = False


class ReportProjection(Protocol):
    """Registered by the owning module at startup, one per projection."""

    @property
    def name(self) -> str:
        """`<module>.<entity>`, e.g. "organization.site", "identity_access.person"."""
        ...

    @property
    def view(self) -> FromClause:
        """The `rpt_<module>_<name>` view (a `sqlalchemy.table(...)` of its columns)."""
        ...

    @property
    def key(self) -> str:
        """The view's key column, joined to a source's foreign key (usually "id")."""
        ...

    @property
    def fields(self) -> Mapping[str, ProjectionField]:
        """Every column by its field name, internal scope columns included."""
        ...

    async def visible_fields(self, session: AsyncSession, subject: Any) -> frozenset[str]:  # noqa: ANN401 - identity_access.Subject; shared code cannot import a module
        """Field names (never internal ones) `subject` may see: ADR-047, money rules."""
        ...

    async def visible_rows(self, session: AsyncSession, subject: Any) -> ColumnElement[bool]:  # noqa: ANN401 - identity_access.Subject; shared code cannot import a module
        """The rows `subject` may see, over `view`'s columns (ADR-053).

        Every row is an explicit `sqlalchemy.true()`: there is no "None means all", so a scope
        left out by mistake fails the type check instead of showing everything (lane B).
        """
        ...


class Cardinality(StrEnum):
    """How many related rows one source row has."""

    ONE = "one"  # requester, site, group: joined, its fields addressed as `requester.site`
    MANY = "many"  # tasks: a measure per row (count, latest, earliest), or one row per child


@dataclass(frozen=True)
class Relation:
    """A source's link to a projection, declared by the source's owner (ADR-056 §4).

    ONE: `foreign_key` is the source's column holding the projection's key. MANY: `foreign_key`
    is the projection's column holding the source's ID (tasks.parent_id), and `child_entity` is
    the registered source for "one row per child".
    """

    name: str  # how fields are addressed, e.g. "requester" -> "requester.department"
    projection: str  # a registered projection's name
    cardinality: Cardinality
    foreign_key: ColumnElement[Any] | str
    label: str  # label key, e.g. "relation.requester"
    child_entity: str | None = None  # MANY only
    # MANY only: when each child row points at another scoped entity (work items' CI link rows
    # point at a CI), the projection it points at and the child's column holding its key. The
    # compiler then counts a child only when that entity's `visible_rows` lets the viewer see it,
    # as well as the child projection's own `visible_rows` (lane A's review of the port).
    points_at: tuple[str, str] | None = None


class UnknownProjectionError(LookupError):
    """No module has registered this projection."""


class DuplicateProjectionError(ValueError):
    """Two different projections registered under one name: the second would win silently."""


_PROJECTIONS: dict[str, ReportProjection] = {}


def register_projection(projection: ReportProjection) -> None:
    """Make a projection joinable (call from the owning module's startup).

    Registering the same object again is harmless (a restarted startup); a different object
    under a taken name raises, so a module never replaces another's projection by mistake.
    """
    existing = _PROJECTIONS.get(projection.name)
    if existing is not None and existing is not projection:
        raise DuplicateProjectionError(projection.name)
    _PROJECTIONS[projection.name] = projection


def unregister_projection(name: str) -> None:
    """Undo `register_projection` (module shutdown, tests)."""
    _PROJECTIONS.pop(name, None)


def projection_for(name: str) -> ReportProjection:
    """The projection `name`; UnknownProjectionError when none is registered."""
    try:
        return _PROJECTIONS[name]
    except KeyError:
        raise UnknownProjectionError(name) from None


def registered_projections() -> tuple[str, ...]:
    """Projections that can be joined in this process."""
    return tuple(sorted(_PROJECTIONS))


def offered(projection: ReportProjection, visible: frozenset[str]) -> dict[str, ProjectionField]:
    """The fields a viewer is offered: visible and never internal."""
    return {
        name: field
        for name, field in projection.fields.items()
        if name in visible and not field.internal
    }
