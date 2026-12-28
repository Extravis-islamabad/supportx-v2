"""The reporting port (WP-035, ADR-033).

A module that owns a reportable entity registers a `SourceProvider`. For a signed-in subject it
returns a `ReportingSource`: the module's own list query with its scope filter already applied
(the very query the list uses), the filter allowlist, and which of those fields can be grouped
and how they are labelled. The analytics module only wraps that query in aggregates, so a report
can never count a record the viewer could not list (REQ-RPT-002, D-052), and analytics never
names another module's tables (CLAUDE.md rule e).
"""

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Protocol

from sqlalchemy import ColumnElement, FromClause, Select
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.api.filters import ResourceFields

if TYPE_CHECKING:
    from app.shared.reporting.projections import Relation


class DimensionKind(StrEnum):
    """How a groupable field's values are shown."""

    CODE = "code"  # built-in code: label key f"{label_prefix}.{code}"
    ADMIN_CODE = "admin_code"  # admin-defined code (status, level, custom choice): admin label
    REFERENCE = "reference"  # id of another record (group, site, user…): shown by its name
    DATETIME = "datetime"  # grouped by day, week, month, quarter or year in the viewer's zone
    NUMBER = "number"  # grouped by value; summed and averaged by measures
    BOOLEAN = "boolean"
    # The value is its own words, shown as it is (rule d holds: it is data, not a code). ONLY for
    # people's or things' own words (a name, a title); never a code, an enum or a status, which
    # keep CODE or ADMIN_CODE. Every TEXT dimension is on an allow-list in analytics' tests (lane
    # B's #S6 condition), so a code field cannot quietly use it.
    TEXT = "text"


@dataclass(frozen=True)
class Dimension:
    """A field of the source that a report may group by."""

    kind: DimensionKind
    label_prefix: str | None = None  # CODE only, e.g. "priority"
    reference: str | None = None  # REFERENCE only: "group", "site", "department", "user"…
    # REQ-DSH-040: a field naming one person. None: every `reference="user"` field is one (deny
    # by default, lane B), so a new person field is protected without anyone remembering to; a
    # source opts one out only with `person=False` and its reason beside it.
    person: bool | None = None

    @property
    def is_person(self) -> bool:
        """Whether grouping or filtering by this field gives measures about one person."""
        if self.person is not None:
            return self.person
        return self.kind == DimensionKind.REFERENCE and self.reference == "user"


@dataclass(frozen=True)
class SmallGroups:
    """Groups too small to show without pointing at someone (D-199: anonymous survey results).

    `counted` is, per row, the identity of one protected contribution (an anonymous survey's
    response) or NULL. A group, or the totals, counting between 1 and `minimum - 1` of them is
    withheld; when any group is withheld the totals are too, or they would give it away.
    """

    counted: ColumnElement[Any]
    minimum: int
    # D-202: dates only in whole calendar weeks or wider (this or last week or month; grouped by
    # week, month, quarter or year), so two runs never differ by a day. Unless the filter pins
    # `exempt[0]` to values in `exempt[1]` (a survey that is not anonymous).
    whole_weeks: bool = False
    exempt: tuple[str, frozenset[str]] | None = None
    # D-203: with `whole_weeks`, only rows whose `closed_on` falls before the start of the current
    # week count (closed periods only), so nothing answered this week shows until it is over.
    closed_on: ColumnElement[Any] | None = None
    # Lane B's #725 review: with `whole_weeks`, every date boundary (the cut-off, the week and
    # month filters, the buckets) is in the tenant's zone, never the caller's, so moving the
    # request's time zone cannot shift them. None: UTC.
    zone: str | None = None
    # D-210 (Haider, 2026-12-07; lane B's item 56): with `whole_weeks`, a report keeps to ONE
    # grouping, pins exactly one value of this field with `eq` (the survey; lane B's #800
    # review), and filters on nothing else but dates. Empty: no such limit.
    filter_fields: frozenset[str] = frozenset()
    # The survey a built-in report opens on where D-210 asks for one (the coordinator, #800):
    # the tenant's most recent published survey. A pin the user can change; None: no survey yet.
    default_pin: str | None = None
    # D-210's complementary rule: per grouping field, which part of the result a group's key adds
    # up within (an answer value: its question). A part is never left with exactly one withheld
    # group, or the part's total less the groups shown would give it away. A field absent here:
    # the whole result is one part.
    partitions: Mapping[str, Callable[[Any], Any]] = field(default_factory=dict)


@dataclass(frozen=True)
class PeopleAccess:
    """Who is viewing, and how far they may see measures about one named person (REQ-DSH-040).

    `scope` is the viewer's broadest `reports.view_people_measures` grant: "all", "group" (the
    records of their own support groups, `group_ids`) or None (only their own figures).
    Analytics sets it from the subject for every source it hands out (runner.resolve_provider).
    """

    viewer_id: uuid.UUID
    scope: str | None
    group_ids: frozenset[uuid.UUID] = frozenset()


@dataclass(frozen=True)
class ReportingSource:
    """One entity, as the subject may see it."""

    entity: str
    # The module's scope-filtered list query. Analytics replaces its columns and adds WHERE,
    # GROUP BY and aggregates; it never removes the scope filter.
    rows: Select[Any]
    fields: ResourceFields  # the list's filter allowlist, custom fields included
    dimensions: Mapping[str, Dimension]  # keys are names in `fields`
    list_path: str  # drill-down opens this list with the same filter, e.g. "incidents"
    # Its list takes no report filter (consumable stock): a row opens the report's own records
    # of its cell instead, as an hour grouping does, never some other list.
    drills_by_cell: bool = False
    # Fields the viewer's roles hide or mask (ADR-047 §5): already out of `fields` and
    # `dimensions`; named here so a definition using one is refused as not permitted (never as
    # unknown, never shown blank).
    withheld: frozenset[str] = frozenset()
    # Results about people who were promised anonymity: small groups are never shown, and a
    # records export lists only rows that are not protected (D-199).
    small_groups: SmallGroups | None = None
    # REQ-DSH-040: the viewer's right to measures about one person. None: not known, which
    # counts as no right at all (the compiler refuses a per-person report outright).
    people: PeopleAccess | None = None
    # ADR-056: the projections this entity links to, declared by its owner; none by default.
    relations: tuple["Relation", ...] = ()
    # Set by analytics (ADR-056), never by a source's owner: per ONE relation, the projection's
    # alias and the LEFT JOIN's ON clause (key = foreign key AND the owner's visible_rows), joined
    # only when a definition names one of its fields; and the related fields about one person
    # (any field of a person projection), which count as persons in check_people (REQ-DSH-040).
    joins: Mapping[str, tuple[FromClause, ColumnElement[bool]]] = field(default_factory=dict)
    persons: frozenset[str] = frozenset()


class SourceProvider(Protocol):
    """Registered by the owning module at startup."""

    @property
    def entity(self) -> str:
        """Entity code, e.g. "incident"."""
        ...

    @property
    def feature(self) -> str:
        """Licence feature that must be on for the entity to be reported on."""
        ...

    @property
    def permission(self) -> str:
        """The list permission, e.g. "incidents.view"; reports need it too."""
        ...

    async def source(self, session: AsyncSession, subject: Any) -> ReportingSource:  # noqa: ANN401 - identity_access.Subject; shared code cannot import a module
        """The entity as `subject` may see it."""
        ...


class UnknownEntityError(LookupError):
    """No module has registered this entity."""


_PROVIDERS: dict[str, SourceProvider] = {}


def register_source(provider: SourceProvider) -> None:
    """Make an entity reportable (call from the owning module's startup)."""
    _PROVIDERS[provider.entity] = provider


def unregister_source(entity: str) -> None:
    """Undo `register_source` (module shutdown, tests)."""
    _PROVIDERS.pop(entity, None)


def provider_for(entity: str) -> SourceProvider:
    """The provider of `entity`; UnknownEntityError when none is registered."""
    try:
        return _PROVIDERS[entity]
    except KeyError:
        raise UnknownEntityError(entity) from None


def registered_entities() -> tuple[str, ...]:
    """Entities that can be reported on in this process."""
    return tuple(sorted(_PROVIDERS))
