"""Work items as reporting sources (WP-035 port, ADR-033, D-100 D9).

Each type hands analytics its own list query (`staff_rows`, scope filter included) and the
list's filter fields, so a report never counts a record the viewer could not list.
"""

from collections.abc import Mapping
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import metadata
from app.modules.identity_access import Subject
from app.modules.work_items.domain import field_access as field_rules
from app.modules.work_items.domain.types import TYPES, WorkItemType, WorkItemTypeCode
from app.modules.work_items.service import (
    custom_values,
    report_projections,
    survey_reporting,
    worklog_reporting,
)
from app.modules.work_items.service.access import (
    FIELDS,
    TIME_IN_STAGE,
    money_withheld,
    type_fields,
)
from app.modules.work_items.service.work_items import staff_rows
from app.shared.api.filters import FieldType, ResourceFields
from app.shared.reporting import (
    Dimension,
    DimensionKind,
    ReportingSource,
    register_source,
    unregister_source,
)

_D = DimensionKind
DIMENSIONS: Mapping[str, Dimension] = {
    "priority": Dimension(_D.CODE, label_prefix="priority"),
    "status_category": Dimension(_D.CODE, label_prefix="status_category"),
    "channel": Dimension(_D.CODE, label_prefix="work_item_channel"),
    "impact": Dimension(_D.CODE, label_prefix="impact"),
    "urgency": Dimension(_D.CODE, label_prefix="urgency"),
    "status": Dimension(_D.ADMIN_CODE),
    "level": Dimension(_D.ADMIN_CODE),
    "closure_code": Dimension(_D.ADMIN_CODE),  # REQ-INC-093: reports group by it
    "group_id": Dimension(_D.REFERENCE, reference="group"),
    "site_id": Dimension(_D.REFERENCE, reference="site"),
    "department_id": Dimension(_D.REFERENCE, reference="department"),
    "technician_id": Dimension(_D.REFERENCE, reference="user"),
    "requester_id": Dimension(_D.REFERENCE, reference="user"),
    "category_id": Dimension(_D.REFERENCE, reference="category"),
    "created_at": Dimension(_D.DATETIME),
    "resolved_at": Dimension(_D.DATETIME),
    "closed_at": Dimension(_D.DATETIME),
    # The latest restore from the trash (Haider, 2026-11-10): "restored from trash" in SLA
    # reports, as the clock keeps running while a record is in the trash.
    "restored_at": Dimension(_D.DATETIME),
    "reopen_count": Dimension(_D.NUMBER),
    "reassignment_count": Dimension(_D.NUMBER),
    "paused_seconds": Dimension(_D.NUMBER),
    "sla_paused_seconds": Dimension(_D.NUMBER),  # REQ-SLA-018 / -039 (WP-048a S2)
    # SLA results (WP-025 session 3): each target's state, named by `sla_target_state.*`, and
    # whether it was ever breached; the same values the record's SLA panel shows (§3.2).
    "first_response_sla_state": Dimension(_D.CODE, label_prefix="sla_target_state"),
    "resolution_sla_state": Dimension(_D.CODE, label_prefix="sla_target_state"),
    "first_response_breached": Dimension(_D.BOOLEAN),
    "resolution_breached": Dimension(_D.BOOLEAN),
    # REQ-SLA-006 AC3: update breaches apart from resolution breaches.
    "update_sla_state": Dimension(_D.CODE, label_prefix="sla_target_state"),
    "update_breached": Dimension(_D.BOOLEAN),
    "update_due_at": Dimension(_D.DATETIME),
    "last_public_update_at": Dimension(_D.DATETIME),
    # REQ-SLA-021 AC3: why it was breached (sla's list; names from sla's resolver).
    "sla_breach_reason_id": Dimension(_D.REFERENCE, reference="sla_breach_reason"),
}


# Problems' own figures (WP-044c D15, the report source lane C's WP-063 screens use): what kind,
# the root cause category (never the root cause text, D-140 Q7), whether it is a known error, and
# when it was accepted without a fix. The fields are the type's own (access.type_fields), so the
# problem list takes them too and incident filters and reports never offer them.
PROBLEM_DIMENSIONS: Mapping[str, Dimension] = {
    "problem_type": Dimension(_D.ADMIN_CODE),
    "root_cause_category": Dimension(_D.ADMIN_CODE),
    "known_error_at": Dimension(_D.DATETIME),
    "accepted_at": Dimension(_D.DATETIME),
    # REQ-PRB-073 AC1: the first move into "root cause found" (access._ROOT_CAUSE_FOUND_AT).
    "root_cause_found_at": Dimension(_D.DATETIME),
}
# Changes' own figures (WP-045d S4c, REQ-CHG-116): where it is, what kind, why, how risky, and
# how it went (the implementation's outcome and time, downtime planned and actual, freezes
# passed). Never the plans, the risk answers or anyone's reasons in words.
CHANGE_DIMENSIONS: Mapping[str, Dimension] = {
    "stage": Dimension(_D.CODE, label_prefix="work_item_stage"),
    "stage_path": Dimension(_D.CODE, label_prefix="stage_path"),
    "change_type": Dimension(_D.ADMIN_CODE),
    "change_reason": Dimension(_D.ADMIN_CODE),
    "risk": Dimension(_D.CODE, label_prefix="risk_level"),
    "retrospective": Dimension(_D.BOOLEAN),
    "freeze_overridden": Dimension(_D.BOOLEAN),
    "implementation_outcome": Dimension(_D.CODE, label_prefix="stage_outcome"),
    "implementation_seconds": Dimension(_D.NUMBER),
    # REQ-CHG-116: the first visit of each stage, in seconds (access.TIME_IN_STAGE).
    **{name: Dimension(_D.NUMBER) for name in TIME_IN_STAGE.values()},
    "planned_downtime_seconds": Dimension(_D.NUMBER),
    "actual_downtime_seconds": Dimension(_D.NUMBER),
}
# Releases' own figures (WP-058b S5b, REQ-REL-060).
RELEASE_DIMENSIONS: Mapping[str, Dimension] = {
    "stage": Dimension(_D.CODE, label_prefix="work_item_stage"),
    "stage_path": Dimension(_D.CODE, label_prefix="stage_path"),
    "release_type": Dimension(_D.ADMIN_CODE),
    "release_reason": Dimension(_D.ADMIN_CODE),
    "risk": Dimension(_D.CODE, label_prefix="release_risk"),
    "release_manager_id": Dimension(_D.REFERENCE, reference="user"),
    "release_engineer_id": Dimension(_D.REFERENCE, reference="user"),
    "deployed_on_time": Dimension(_D.BOOLEAN),
    "stage_overdue": Dimension(_D.BOOLEAN),
    "approval_turnaround_seconds": Dimension(_D.NUMBER),
}
# WP-047b S1 (REQ-CAT-021 AC2): charge-back by department, item and month; the amounts summed.
SERVICE_REQUEST_DIMENSIONS: Mapping[str, Dimension] = {
    "catalog_item_id": Dimension(_D.REFERENCE, reference="catalog_item"),
    "charge_department_id": Dimension(_D.REFERENCE, reference="department"),
    "charged_at": Dimension(_D.DATETIME),
    "estimated_cost": Dimension(_D.NUMBER),
    "charged_amount": Dimension(_D.NUMBER),
}
TYPE_DIMENSIONS: Mapping[WorkItemTypeCode, Mapping[str, Dimension]] = {
    WorkItemTypeCode.SERVICE_REQUEST: SERVICE_REQUEST_DIMENSIONS,
    WorkItemTypeCode.PROBLEM: PROBLEM_DIMENSIONS,
    WorkItemTypeCode.CHANGE: CHANGE_DIMENSIONS,
    WorkItemTypeCode.RELEASE: RELEASE_DIMENSIONS,
}


class WorkItemSource:
    """The reporting provider of one work item type."""

    def __init__(self, wtype: WorkItemType) -> None:
        self._wtype = wtype

    @property
    def entity(self) -> str:
        """Entity code: the type code, e.g. "incident"."""
        return self._wtype.code.value

    @property
    def feature(self) -> str:
        """The type's licence feature."""
        return self._wtype.feature

    @property
    def permission(self) -> str:
        """The list permission."""
        return f"{self._wtype.permission_prefix}.view"

    async def source(self, session: AsyncSession, subject: Any) -> ReportingSource:  # noqa: ANN401 - Subject; the port is typed for shared code
        """The type's list query, scope-filtered for `subject`, with its filter fields."""
        if not isinstance(subject, Subject):
            raise TypeError(subject)
        custom = await metadata.filter_fields(session, self.entity, "work_items")
        dimensions = {**DIMENSIONS, **TYPE_DIMENSIONS.get(self._wtype.code, {})}
        own = type_fields(self._wtype)
        for name, spec in custom.items():
            # Single choices group by their admin label; multi-choice is not groupable (MVP).
            if spec.type == FieldType.ENUM and not spec.array:
                dimensions[name] = Dimension(_D.ADMIN_CODE)
        # Not the fields the viewer's roles hide or mask (ADR-047 §5): a report, a dashboard or an
        # export naming one is refused by the compiler, never shown blank.
        withheld = field_rules.unseen(subject.field_access, self._wtype.code.value).all
        # Nor a field sealed at rest (WP-057 S3b-2): its stored values are ciphertext, so SQL can
        # neither filter, group nor sort them; a report naming one is refused the same way.
        sealed = await custom_values.not_plain_keys(session, self.entity)
        withheld = withheld | {f"custom.{key}" for key in sealed}
        # A request's money only with its cost right (WP-047b S1; D-184): the charge-back
        # report is for those who may see costs, in filters, group-bys and columns alike.
        withheld = withheld | money_withheld(subject, self._wtype)
        fields = {n: f for n, f in {**FIELDS.fields, **own, **custom}.items() if n not in withheld}
        return ReportingSource(
            entity=self.entity,
            rows=staff_rows(subject, self._wtype),
            fields=ResourceFields(FIELDS.name, fields, FIELDS.id_column),
            dimensions={n: d for n, d in dimensions.items() if n not in withheld},
            list_path=self._wtype.path,
            withheld=withheld,
            relations=report_projections.RELATIONS,
        )


def register_sources() -> None:
    """Make every built work item type reportable, and survey results (module startup)."""
    for wtype in TYPES.values():
        register_source(WorkItemSource(wtype))
    survey_reporting.register()
    worklog_reporting.register()  # REQ-RPT-017: each type's worklogs (0237)
    report_projections.register()


def unregister_sources() -> None:
    """Undo `register_sources` (module shutdown)."""
    for wtype in TYPES.values():
        unregister_source(wtype.code.value)
    survey_reporting.unregister()
    worklog_reporting.unregister()
    report_projections.unregister()
