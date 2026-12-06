"""CIs as a report projection (ADR-056; lane B): `rpt_cmdb_ci`, migration 0234.

Another module's report reaches a CI's fields (an incident's CIs) through this, never through
`cmdb_cis`:

- **Fields** are the CI reporting source's own (name, type, state, site, impact, criticality,
  owner person and group, managing group, source, created), with its dimensions and the CMDB's
  field labels. No attributes or custom values.
- **Field access** (ADR-047): a field the reader's rules hide or mask is not offered, as the CI
  source leaves it out (`cis.withheld`; today only custom fields are rule-able, and none are
  here, so it is a guard for later).
- **Rows** are the CI list's own: `ci_scope` (role scope, ADR-053's type, state, site, group
  and criticality rules) moved onto the view's columns. A type rule's subtree still reads
  `cmdb_ci_types`, which the reporting role may read (0200). The internal columns are there for
  grant conditions on the list's fields; never offered.
"""

from collections.abc import Mapping
from typing import Any

import sqlalchemy as sa
from sqlalchemy import ColumnElement, FromClause, Table
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.cmdb.infra.models import Ci
from app.modules.cmdb.service import cis
from app.modules.cmdb.service.catalogue import VIEW
from app.modules.cmdb.service.reporting import CI_DIMENSIONS
from app.modules.identity_access import Subject
from app.shared.api.filters import FieldType
from app.shared.reporting import ProjectionField, register_projection, unregister_projection

NAME = "cmdb.ci"
VIEW_NAME = "rpt_cmdb_ci"
_F = FieldType

# (column, type, label key); offered ones group as the CI source's dimensions do.
_OFFERED: tuple[tuple[str, FieldType, str], ...] = (
    ("name", _F.STRING, "cmdb.field.name"),
    ("type_id", _F.UUID, "cmdb.field.type_id"),
    ("state_id", _F.UUID, "cmdb.field.state_id"),
    ("site_id", _F.UUID, "cmdb.field.site_id"),
    ("business_impact", _F.ENUM, "cmdb.field.business_impact"),
    ("criticality", _F.ENUM, "cmdb.field.criticality"),
    ("owner_user_id", _F.UUID, "cmdb.field.owner_user_id"),
    ("owner_group_id", _F.UUID, "cmdb.field.owner_group_id"),
    ("managed_by_group_id", _F.UUID, "cmdb.field.managed_by_group_id"),
    ("source", _F.ENUM, "cmdb.field.source"),
    ("created_at", _F.DATETIME, "report_field.created_at"),
)
# Internal: the rest of what the CI list's grant conditions may name (CI_FIELDS).
_INTERNAL: tuple[tuple[str, FieldType, str], ...] = (
    ("display_id", _F.STRING, "report_field.display_id"),
    ("asset_id", _F.UUID, "cmdb.field.asset_id"),
    ("updated_at", _F.DATETIME, "report_field.updated_at"),
)
FIELDS: Mapping[str, ProjectionField] = {
    **{
        name: ProjectionField(name, kind, label, CI_DIMENSIONS.get(name))
        for name, kind, label in _OFFERED
    },
    **{name: ProjectionField(name, kind, label, internal=True) for name, kind, label in _INTERNAL},
}

_SQL_TYPES: Mapping[FieldType, Any] = {
    _F.STRING: sa.String(),
    _F.ENUM: sa.String(),
    _F.UUID: sa.Uuid(),
    _F.DATETIME: sa.DateTime(timezone=True),
}
VIEW_TABLE = sa.table(
    VIEW_NAME,
    sa.column("tenant_id", sa.Uuid()),
    sa.column("id", sa.Uuid()),
    *(sa.column(f.column, _SQL_TYPES[f.type]) for f in FIELDS.values()),
)
TARGETS: Mapping[Table, FromClause] = {Ci.__table__: VIEW_TABLE}  # type: ignore[dict-item]  # a mapped class's __table__ is its Table


def _subject(subject: Any) -> Subject:  # noqa: ANN401 - the port is typed for shared code
    if not isinstance(subject, Subject):
        raise TypeError(subject)
    return subject


def visible_field_names(subject: Subject, withheld: frozenset[str]) -> frozenset[str]:
    """Offered fields: none without `cmdb.view`; never a withheld one (ADR-047)."""
    if not subject.holds(VIEW):
        return frozenset()
    return frozenset(
        name for name, field in FIELDS.items() if not field.internal and name not in withheld
    )


def visible_predicate(subject: Subject) -> ColumnElement[bool]:
    """The rows of the view `subject` may see: the CI list's own predicate, moved."""
    return cis.ci_scope(subject, on=TARGETS)


class CiProjection:
    """`cmdb.ci`, registered at import (ADR-056 §3)."""

    @property
    def name(self) -> str:
        """`<module>.<entity>`."""
        return NAME

    @property
    def view(self) -> FromClause:
        """The view's columns."""
        return VIEW_TABLE

    @property
    def key(self) -> str:
        """Joined to a source's CI ID."""
        return "id"

    @property
    def fields(self) -> Mapping[str, ProjectionField]:
        """Every column by name, internal ones included."""
        return FIELDS

    async def visible_fields(self, session: AsyncSession, subject: Any) -> frozenset[str]:  # noqa: ANN401 - Subject; the port is typed for shared code
        """The offered fields minus what the reader's field rules hide or mask."""
        reader = _subject(subject)
        return visible_field_names(reader, await cis.withheld(session, reader))

    async def visible_rows(self, session: AsyncSession, subject: Any) -> ColumnElement[bool]:  # noqa: ANN401 - Subject; the port is typed for shared code
        """The list's scope and ADR-053 rules over the view; `true()` for full access."""
        del session
        return visible_predicate(_subject(subject))


PROJECTION = CiProjection()


def register() -> None:
    """Make CIs joinable in other modules' reports (at import, like the sources)."""
    register_projection(PROJECTION)


def unregister() -> None:
    """Undo `register` (tests)."""
    unregister_projection(NAME)
