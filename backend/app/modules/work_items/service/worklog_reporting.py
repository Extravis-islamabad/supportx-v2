"""Worklogs as a report source, one per work item type (REQ-RPT-017; plan reviewed by lanes A, B).

Built by lane C under rule 8 (work_items is lane A's): the rows come from 0237's
`rpt_work_items_worklog` view (no description, no rate, no drafts, nothing removed).

- **Visibility:** a worklog counts only when its record is one of the viewer's visible records of
  that type: the type's own list rule (`staff_rows`), as the record page shows a record's
  worklogs to whoever may see the record. Never a rule of its own.
- **People (D-204, lane B):** hours, billable hours and technician cost per named person are
  effort and pay figures, so every `*_worklog` entity is protected as a whole in analytics'
  people rules: per-person figures need `reports.view_people_measures` (own figures without it;
  own groups at "group"). Hours by group stay open.
- **Money (D-184, lane B):** the technician cost only when `view_costs` covers the list's reach,
  wherever it is named: a filter, a grouping, a column or a measure (a "cost > 0" filter would
  tell who has a rate). It is the technicians' time cost only; a record's whole cost also has its
  other costs and task costs, so it is named "technician cost", never "cost".
"""

from collections.abc import Mapping
from typing import Any

from sqlalchemy import Boolean, Integer, Numeric, String, case, column, select, table
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity_access import Subject
from app.modules.work_items.domain import field_access as field_rules
from app.modules.work_items.domain.classification import Priority
from app.modules.work_items.domain.parts import WorklogType
from app.modules.work_items.domain.types import TYPES, WorkItemType
from app.modules.work_items.infra.models import WorkItem
from app.modules.work_items.service.access import costs_cover_listing
from app.modules.work_items.service.work_items import staff_rows
from app.shared.api.filters import FieldType, FilterField, ResourceFields
from app.shared.reporting import (
    Dimension,
    DimensionKind,
    ReportingSource,
    register_source,
    unregister_source,
)

VIEW = table(
    "rpt_work_items_worklog",
    column("id", UUID(as_uuid=True)),
    column("work_item_id", UUID(as_uuid=True)),
    column("work_item_type", String),
    column("group_id", UUID(as_uuid=True)),
    column("category_id", UUID(as_uuid=True)),
    column("priority", String),
    column("owner_id", UUID(as_uuid=True)),
    column("worklog_type", String),
    column("started_at"),
    column("minutes", Integer),
    column("billable", Boolean),
    column("technician_cost", Numeric(14, 2)),
)
ENTITY_SUFFIX = "_worklog"
LIST_PATH = "worklogs"  # no list page of their own: reports on them do not drill down (R1)
COST = "technician_cost"
# The record's own fields carried along (one hop, the same module): its field rules apply.
RECORD_FIELDS = ("group_id", "category_id", "priority")

_HOURS = VIEW.c.minutes / 60.0
FIELDS = ResourceFields(
    "worklogs",
    {
        "owner_id": FilterField(VIEW.c.owner_id, FieldType.UUID),
        "worklog_type": FilterField(
            VIEW.c.worklog_type, FieldType.ENUM, values=frozenset(t.value for t in WorklogType)
        ),
        "started_at": FilterField(VIEW.c.started_at, FieldType.DATETIME, sortable=True),
        "billable": FilterField(VIEW.c.billable, FieldType.BOOLEAN),
        "group_id": FilterField(VIEW.c.group_id, FieldType.UUID),
        "category_id": FilterField(VIEW.c.category_id, FieldType.UUID),
        "priority": FilterField(
            VIEW.c.priority, FieldType.ENUM, values=frozenset(p.value for p in Priority)
        ),
        "minutes": FilterField(VIEW.c.minutes, FieldType.INTEGER),
        "hours": FilterField(_HOURS, FieldType.DECIMAL),
        "billable_hours": FilterField(
            case((VIEW.c.billable.is_(True), _HOURS), else_=0.0), FieldType.DECIMAL
        ),
        COST: FilterField(VIEW.c.technician_cost, FieldType.DECIMAL),
    },
    VIEW.c.id,
)

_D = DimensionKind
DIMENSIONS: Mapping[str, Dimension] = {
    "owner_id": Dimension(_D.REFERENCE, reference="user"),  # a person (D-180 masking applies)
    "worklog_type": Dimension(_D.CODE, label_prefix="worklog_type"),
    "started_at": Dimension(_D.DATETIME),
    "billable": Dimension(_D.BOOLEAN),
    "group_id": Dimension(_D.REFERENCE, reference="group"),
    "category_id": Dimension(_D.REFERENCE, reference="category"),
    "priority": Dimension(_D.CODE, label_prefix="priority"),
}


class WorklogSource:
    """The worklogs of one work item type, on its records the viewer may see."""

    def __init__(self, wtype: WorkItemType) -> None:
        self._wtype = wtype

    @property
    def entity(self) -> str:
        """E.g. "incident_worklog"."""
        return f"{self._wtype.code.value}{ENTITY_SUFFIX}"

    @property
    def feature(self) -> str:
        """The type's licence feature."""
        return self._wtype.feature

    @property
    def permission(self) -> str:
        """The type's list permission: whoever may list its records may report on its time."""
        return f"{self._wtype.permission_prefix}.view"

    async def source(self, session: AsyncSession, subject: Any) -> ReportingSource:  # noqa: ANN401 - Subject; the port is typed for shared code
        """Worklogs on the type's records `subject` may see, the cost only with its right."""
        del session  # no per-tenant fields: the view's columns are fixed
        if not isinstance(subject, Subject):
            raise TypeError(subject)
        visible = staff_rows(subject, self._wtype).with_only_columns(WorkItem.id)
        rows = (
            select(VIEW)
            .where(VIEW.c.work_item_type == self._wtype.code.value)
            .where(VIEW.c.work_item_id.in_(visible))
        )
        withheld = frozenset() if costs_cover_listing(subject, self._wtype) else frozenset({COST})
        # The record's fields follow the viewer's field rules for the type (ADR-047 §5, lane A's
        # #822 review), as on the type's own source: a report naming one is refused, never shown.
        # Today's rules may not restrict group, category or priority (core fields), so this holds
        # whatever the catalogue lets an admin restrict later.
        unseen = field_rules.unseen(subject.field_access, self._wtype.code.value).all
        withheld = withheld | (unseen & frozenset(RECORD_FIELDS))
        fields = {n: f for n, f in FIELDS.fields.items() if n not in withheld}
        return ReportingSource(
            entity=self.entity,
            rows=rows,
            fields=ResourceFields(FIELDS.name, fields, FIELDS.id_column),
            dimensions={n: d for n, d in DIMENSIONS.items() if n not in withheld},
            list_path=LIST_PATH,
            withheld=withheld,
        )


def register() -> None:
    """Make every built work item type's worklogs reportable (module startup)."""
    for wtype in TYPES.values():
        register_source(WorklogSource(wtype))


def unregister() -> None:
    """Undo `register` (module shutdown)."""
    for wtype in TYPES.values():
        unregister_source(f"{wtype.code.value}{ENTITY_SUFFIX}")
