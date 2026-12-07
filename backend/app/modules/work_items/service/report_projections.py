"""Work items' report projections and the relations their sources offer (ADR-056, 0233).

Projections (work items' own views): a record's tasks (one-to-many: state and dates only, never
a title, description, owner or cost), and its CI and asset links. A link carries no scope of its
own: its relation `points_at` the CMDB's and assets' projections, so the compiler counts a link
only when the viewer may see that CI or asset (lane A's #773 note). The parent record is already
scoped by the base source, and the compiler correlates every `many` subquery to its key.

Relations (every work item type: the columns are the engine's own): requester and technician
(identity_access's person, lane B), group, site and department (organisation), tasks, CIs and
assets. The category needs no hop: it is already a reference field of the source.
"""

from collections.abc import Mapping
from typing import Any

from sqlalchemy import ColumnElement, FromClause, column, table, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.api.filters import FieldType
from app.shared.reporting import (
    Cardinality,
    Dimension,
    DimensionKind,
    ProjectionField,
    Relation,
    register_projection,
    unregister_projection,
)

_D = DimensionKind


class _Child:
    """A record's child rows: the parent's scope is the base source's, so every row is visible."""

    key = "id"

    def __init__(self, name: str, view: FromClause, fields: Mapping[str, ProjectionField]) -> None:
        self._name = name
        self._view = view
        self._fields = fields

    @property
    def name(self) -> str:
        """`work_items.<entity>`."""
        return self._name

    @property
    def view(self) -> FromClause:
        """The `rpt_work_items_<entity>` view."""
        return self._view

    @property
    def fields(self) -> Mapping[str, ProjectionField]:
        """Every column by field name."""
        return self._fields

    async def visible_fields(self, session: AsyncSession, subject: Any) -> frozenset[str]:  # noqa: ANN401, ARG002 - Subject; no per-viewer field rule on these columns
        """All of them: none is a custom, sealed or money field."""
        return frozenset(n for n, f in self._fields.items() if not f.internal)

    async def visible_rows(self, session: AsyncSession, subject: Any) -> ColumnElement[bool]:  # noqa: ANN401, ARG002 - Subject; the parent's scope applies
        """Every row: reached only through a parent the viewer may see."""
        return true()


def _parent() -> ProjectionField:
    # The parent record: the MANY relation's foreign key, never offered on its own.
    return ProjectionField("work_item_id", FieldType.UUID, "report_field.work_item_id",
                           internal=True)  # fmt: skip


TASK = _Child(
    "work_items.task",
    table("rpt_work_items_task", column("id"), column("work_item_id"), column("status"),
          column("priority"), column("required"), column("created_at"), column("due_at"),
          column("done_at")),
    {
        "work_item_id": _parent(),
        "status": ProjectionField("status", FieldType.ENUM, "report_field.task_status",
                                  Dimension(_D.CODE, label_prefix="task_status")),
        "priority": ProjectionField("priority", FieldType.ENUM, "report_field.task_priority",
                                    Dimension(_D.CODE, label_prefix="task_priority")),
        "required": ProjectionField("required", FieldType.BOOLEAN, "report_field.task_required",
                                    Dimension(_D.BOOLEAN)),
        "created_at": ProjectionField("created_at", FieldType.DATETIME, "report_field.created_at",
                                      Dimension(_D.DATETIME)),
        "due_at": ProjectionField("due_at", FieldType.DATETIME, "report_field.task_due_at",
                                  Dimension(_D.DATETIME)),
        "done_at": ProjectionField("done_at", FieldType.DATETIME, "report_field.task_done_at",
                                   Dimension(_D.DATETIME)),
    },
)  # fmt: skip
CI_LINK = _Child(
    "work_items.ci_link",
    table("rpt_work_items_ci_link", column("id"), column("work_item_id"), column("ci_id")),
    {
        "work_item_id": _parent(),
        "ci_id": ProjectionField("ci_id", FieldType.UUID, "report_field.ci_id",
                                 Dimension(_D.REFERENCE, reference="cmdb_ci")),
    },
)  # fmt: skip
ASSET_LINK = _Child(
    "work_items.asset_link",
    table("rpt_work_items_asset_link", column("id"), column("work_item_id"), column("asset_id")),
    {
        "work_item_id": _parent(),
        "asset_id": ProjectionField("asset_id", FieldType.UUID, "report_field.asset_id",
                                    Dimension(_D.REFERENCE, reference="asset")),
    },
)  # fmt: skip

PROJECTIONS = (TASK, CI_LINK, ASSET_LINK)

_ONE = Cardinality.ONE
_MANY = Cardinality.MANY
# ADR-056 §4, lane A's list. ONE: the source's own field holding the key (the compiler joins on
# that field's column and refuses the relation when ADR-047 withholds the field); MANY: the
# projection's column holding the record's ID. Persons, CIs and assets are lane B's projections;
# the compiler skips a relation whose projection is not registered yet.
RELATIONS: tuple[Relation, ...] = (
    Relation("requester", "identity_access.person", _ONE, "requester_id",
             "relation.requester"),
    Relation("technician", "identity_access.person", _ONE, "technician_id",
             "relation.technician"),
    Relation("group", "organization.group", _ONE, "group_id", "relation.group"),
    Relation("site", "organization.site", _ONE, "site_id", "relation.site"),
    Relation("department", "organization.department", _ONE, "department_id",
             "relation.department"),
    # No task source yet: "one row per task" waits for it; the measures per record work now.
    Relation("tasks", TASK.name, _MANY, "work_item_id", "relation.tasks"),
    Relation("cis", CI_LINK.name, _MANY, "work_item_id", "relation.cis",
             points_at=("cmdb.ci", "ci_id")),
    Relation("assets", ASSET_LINK.name, _MANY, "work_item_id", "relation.assets",
             points_at=("assets.asset", "asset_id")),
)  # fmt: skip


def register() -> None:
    """Make them joinable (at import, so the workers that run reports have them too)."""
    for projection in PROJECTIONS:
        register_projection(projection)


def unregister() -> None:
    """Undo `register` (tests)."""
    for projection in PROJECTIONS:
        unregister_projection(projection.name)
