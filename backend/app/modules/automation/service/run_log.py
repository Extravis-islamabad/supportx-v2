"""The tenant-wide automation run log (WP-048a S3; REQ-RUL-027 AC2).

Every rule, routing, assignment and trigger step, newest first, kept 30 days, filtered with the
shared DSL: one rule (`automation_id`), a kind, an outcome ("failed"), a record type, a time.
A reader sees the record types they may: `automation.view` and `automation.manage` all of them,
an area right its own type only (the coordinator, 2026-12-06). Rows name rules, codes and loads,
never record values.
"""

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.automation.infra.models import AutomationRun
from app.modules.automation.service.access import AREA_RIGHTS, MANAGE, VIEW
from app.modules.identity_access import Subject
from app.shared.api.filters import FieldType, FilterField, ResourceFields
from app.shared.api.listing import ListQuery, PageResult, paginate

KINDS = frozenset(
    {"business_rule", "routing", "assignment", "trigger", "loop_guard", "failure_alert"}
)

RUN_FIELDS = ResourceFields(
    name="automation_runs",
    fields={
        "automation_id": FilterField(AutomationRun.automation_id, FieldType.UUID),
        "kind": FilterField(AutomationRun.kind, FieldType.ENUM, values=KINDS),
        "outcome": FilterField(AutomationRun.outcome, FieldType.STRING),
        "record_type": FilterField(AutomationRun.record_type, FieldType.STRING),
        "record_id": FilterField(AutomationRun.record_id, FieldType.UUID),
        "occurred_at": FilterField(
            AutomationRun.occurred_at, FieldType.DATETIME, sortable=True, simple=False
        ),
    },
    id_column=AutomationRun.id,
    default_sort=("-occurred_at",),
)


def readable_types(subject: Subject) -> frozenset[str] | None:
    """The record types whose runs the reader sees (None: every type)."""
    if subject.holds(VIEW) or subject.holds(MANAGE):
        return None
    return frozenset(t for t, right in AREA_RIGHTS.items() if subject.holds(right))


def run_rows(subject: Subject) -> Select[AutomationRun]:
    """The runs this reader may see."""
    query = select(AutomationRun)
    types = readable_types(subject)
    if types is not None:
        query = query.where(AutomationRun.record_type.in_(sorted(types)))
    return query


async def list_runs(
    session: AsyncSession, subject: Subject, query: ListQuery
) -> PageResult[AutomationRun]:
    """One page of the log."""
    return await paginate(session, run_rows(subject), query)
