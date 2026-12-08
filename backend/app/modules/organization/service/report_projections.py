"""Sites, departments and support groups as report projections (ADR-056, migration 0233).

Another module's report reaches them only through these views, by a relation on its own key
(an incident's `site_id`, `department_id`, `group_id`). They are reference data every staff
reader may see by name, so every row is visible and no field is withheld; a removed one keeps
its key and name (an old incident still names its site) and nothing else (the view nulls the
rest).
"""

from collections.abc import Mapping
from typing import Any

from sqlalchemy import ColumnElement, FromClause, column, table, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.api.filters import FieldType
from app.shared.reporting import (
    Dimension,
    DimensionKind,
    ProjectionField,
    register_projection,
    unregister_projection,
)

_REF = DimensionKind.REFERENCE


class _Reference:
    """One organisation entity's projection: every row and every field visible to staff."""

    key = "id"

    def __init__(self, name: str, view: FromClause, fields: Mapping[str, ProjectionField]) -> None:
        self._name = name
        self._view = view
        self._fields = fields

    @property
    def name(self) -> str:
        """`organization.<entity>`."""
        return self._name

    @property
    def view(self) -> FromClause:
        """The `rpt_organization_<entity>` view."""
        return self._view

    @property
    def fields(self) -> Mapping[str, ProjectionField]:
        """Every column by field name."""
        return self._fields

    async def visible_fields(self, session: AsyncSession, subject: Any) -> frozenset[str]:  # noqa: ANN401, ARG002 - Subject; reference data, the same for every staff reader
        """All of them: names of sites, departments and groups are shown to every staff reader."""
        return frozenset(n for n, f in self._fields.items() if not f.internal)

    async def visible_rows(self, session: AsyncSession, subject: Any) -> ColumnElement[bool]:  # noqa: ANN401, ARG002 - Subject; reference data, the same for every staff reader
        """Every row (the view already keeps to the tenant)."""
        return true()


def _name_and_removed(reference: str) -> dict[str, ProjectionField]:
    return {
        # Grouped by its key, shown by the name lookup every report already uses.
        "id": ProjectionField("id", FieldType.UUID, f"report_field.{reference}_id",
                              Dimension(_REF, reference=reference)),
        "name": ProjectionField("name", FieldType.STRING, "report_field.name"),
        "removed": ProjectionField("removed", FieldType.BOOLEAN, "report_field.removed",
                                   Dimension(DimensionKind.BOOLEAN)),
    }  # fmt: skip


SITE = _Reference(
    "organization.site",
    table("rpt_organization_site", column("id"), column("name"), column("time_zone"),
          column("removed")),
    {
        **_name_and_removed("site"),
        "time_zone": ProjectionField("time_zone", FieldType.STRING, "report_field.time_zone"),
    },
)  # fmt: skip
DEPARTMENT = _Reference(
    "organization.department",
    table("rpt_organization_department", column("id"), column("name"), column("site_id"),
          column("removed")),
    {
        **_name_and_removed("department"),
        "site_id": ProjectionField("site_id", FieldType.UUID, "report_field.site_id",
                                   Dimension(_REF, reference="site")),
    },
)  # fmt: skip
GROUP = _Reference(
    "organization.group",
    table("rpt_organization_group", column("id"), column("name"), column("removed")),
    _name_and_removed("group"),
)

PROJECTIONS = (SITE, DEPARTMENT, GROUP)


def register() -> None:
    """Make them joinable (at import, so the workers that run reports have them too)."""
    for projection in PROJECTIONS:
        register_projection(projection)


def unregister() -> None:
    """Undo `register` (tests)."""
    for projection in PROJECTIONS:
        unregister_projection(projection.name)
