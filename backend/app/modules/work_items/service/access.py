"""Who may see and change which work items (WP-020; ADR-022 policy layer; D-052).

The scopes of every `<type>.<action>` permission mean, for work items:

* `all`   every record of the type;
* `site`  records whose site is one of the user's sites;
* `group` records of the user's support groups, **plus the unassigned queue of the user's sites**
          (no group and no technician yet, D-052): the built-in technician holds `group`, so a
          new ticket nobody has picked up is visible to the technicians of its site;
* `own`   records the user requested, is the on-behalf-of person of, or is assigned to. Creating
          a record does not make it yours: a technician who logs a call and hands it to another
          group stops seeing it (after a warning, D-053).

Followers who kept access after handing a record over (D-068, `work_item_followers.grants_access`)
reach that one record for `view` and `add_note` only, whatever their scope (`shared_scope`): they
can read it, see it live and add private notes, never edit, assign or change its status.

The built-in technician role holds view and the working permissions at `group` and `own`
(D-052); admins widen them to `all` per role. Lists, single records, realtime channels and
(later) search and AI use these same predicates (architecture.md §11.2).
"""

import uuid
from collections.abc import Mapping
from typing import Any, Literal

from sqlalchemy import BigInteger, ColumnElement, String, and_, false, func, literal, or_, select

from app.core.authorization import ALL_SCOPES, PermissionSpec, Scope
from app.modules.identity_access import (
    CHANGE_MANAGER,
    PROBLEM_MANAGER,
    RELEASE_MANAGER,
    REPORT_VIEWER,
    SERVICE_DESK_MANAGER,
    SITE_ADMIN,
    TEAM_LEAD,
    ResourceType,
    Subject,
)
from app.modules.work_items.domain.change_risk import RiskLevel
from app.modules.work_items.domain.changes import CHANGE_MODEL, OUTCOME_OF_STATUS, STAGES
from app.modules.work_items.domain.classification import Impact, Priority, PrioritySource, Urgency
from app.modules.work_items.domain.lifecycle import DefaultStatus, ProblemStatus, StatusCategory
from app.modules.work_items.domain.releases import RELEASE_MODEL, DowntimePhase, ReleaseRisk
from app.modules.work_items.domain.service_requests import ApprovalStatus
from app.modules.work_items.domain.types import Channel, WorkItemType, WorkItemTypeCode
from app.modules.work_items.infra.models import (
    WorkItem,
    WorkItemApproval,
    WorkItemChangeDetails,
    WorkItemDowntime,
    WorkItemFollower,
    WorkItemReleaseDetails,
    WorkItemRoleHolder,
    WorkItemStageSchedule,
)
from app.modules.work_items.service.followers import RECORD_TYPE as HISTORY_RECORD_TYPE
from app.shared.api.filters import FieldType, FilterField, ResourceFields
from app.shared.history import FieldChange

NOT_OWN: tuple[Scope, ...] = ("all", "site", "group")


def _in_sites(site_ids: frozenset[uuid.UUID]) -> ColumnElement[bool]:
    return WorkItem.site_id.in_(site_ids)


def _in_groups(group_ids: frozenset[uuid.UUID]) -> ColumnElement[bool]:
    return WorkItem.group_id.in_(group_ids)


def unassigned_in_sites(site_ids: frozenset[uuid.UUID]) -> ColumnElement[bool]:
    """Records nobody has picked up yet (no group, no technician) at one of `site_ids`."""
    return and_(
        WorkItem.group_id.is_(None),
        WorkItem.technician_id.is_(None),
        WorkItem.site_id.in_(site_ids),
    )


def _site_queue(subject: Subject) -> ColumnElement[bool] | None:
    return unassigned_in_sites(subject.site_ids) if subject.site_ids else None


def followed_with_access(subject: Subject) -> ColumnElement[bool]:
    """Records the subject follows with access (D-068): kept after handing them over."""
    return WorkItem.id.in_(
        select(WorkItemFollower.work_item_id).where(
            WorkItemFollower.user_id == subject.user_id,
            WorkItemFollower.grants_access.is_(True),
            WorkItemFollower.deleted_at.is_(None),
        )
    )


def role_holder_of(subject: Subject) -> ColumnElement[bool]:
    """Records where the subject holds a named role, in person or through a group (WP-058a s4).

    The `own` scope's extra records (lane B's review): a holder reaches the record with whatever
    an own-scope grant of theirs allows, in lists, on the record, live and in search alike.
    """
    held = select(WorkItemRoleHolder.work_item_id).where(
        or_(
            WorkItemRoleHolder.user_id == subject.user_id,
            WorkItemRoleHolder.group_id.in_(subject.group_ids) if subject.group_ids else false(),
        )
    )
    return WorkItem.id.in_(held)


# What a follower with access may do on that record (REQ-INC-151 AC2).
SHARED_ACTIONS = frozenset({"view", "add_note"})


# A target's state as lists show it (sla's SlaStamp; labels `sla_target_state.*`).
SLA_STATES = ("running", "warning", "paused", "met", "breached", "stopped")


def _enum(column: object, values: object) -> FilterField:
    return FilterField(column, FieldType.ENUM, values=frozenset(str(v) for v in values))  # type: ignore[attr-defined]  # StrEnum classes iterate


FIELDS = ResourceFields(
    name="work_items",
    fields={
        "id": FilterField(WorkItem.id, FieldType.UUID),
        "display_id": FilterField(WorkItem.display_id, FieldType.STRING, sortable=True),
        "display_number": FilterField(WorkItem.display_number, FieldType.INTEGER, sortable=True),
        "subject": FilterField(WorkItem.subject, FieldType.STRING, sortable=True),
        # The staged types' statuses too: a change or release list filters by its own status
        # (the change screens; "Pending approval" is the change statuses awaiting approval).
        "status": _enum(
            WorkItem.status,
            [
                *DefaultStatus,
                *(s.code for s in CHANGE_MODEL.statuses),
                *(s.code for s in RELEASE_MODEL.statuses),
            ],
        ),
        "status_category": _enum(WorkItem.status_category, StatusCategory),
        "priority": FilterField(
            WorkItem.priority,
            FieldType.ENUM,
            values=frozenset(Priority),
            sortable=True,
        ),
        "priority_source": _enum(WorkItem.priority_source, PrioritySource),
        "impact": _enum(WorkItem.impact, Impact),
        "urgency": _enum(WorkItem.urgency, Urgency),
        "channel": _enum(WorkItem.channel, Channel),
        "requester_id": FilterField(WorkItem.requester_id, FieldType.UUID),
        "on_behalf_of_id": FilterField(WorkItem.on_behalf_of_id, FieldType.UUID),
        "technician_id": FilterField(WorkItem.technician_id, FieldType.UUID),
        "group_id": FilterField(WorkItem.group_id, FieldType.UUID),
        "site_id": FilterField(WorkItem.site_id, FieldType.UUID),
        "category_id": FilterField(WorkItem.category_id, FieldType.UUID),
        "level": FilterField(WorkItem.level, FieldType.STRING, sortable=True),
        # REQ-INC-093: lists and reports group and filter by the closure code.
        "closure_code": FilterField(WorkItem.closure_code, FieldType.STRING, sortable=True),
        "template_id": FilterField(WorkItem.template_id, FieldType.UUID),
        # Service requests (WP-030, REQ-SR-009): by item and by approval status.
        "catalog_item_id": FilterField(WorkItem.catalog_item_id, FieldType.UUID),
        "approval_status": _enum(WorkItem.approval_status, ApprovalStatus),
        "sla_policy_id": FilterField(WorkItem.sla_policy_id, FieldType.UUID),
        "created_by": FilterField(WorkItem.created_by, FieldType.UUID),
        "updated_by": FilterField(WorkItem.updated_by, FieldType.UUID),
        "reopen_count": FilterField(WorkItem.reopen_count, FieldType.INTEGER, sortable=True),
        "reassignment_count": FilterField(WorkItem.reassignment_count, FieldType.INTEGER),
        "created_at": FilterField(
            WorkItem.created_at, FieldType.DATETIME, sortable=True, simple=False
        ),
        "updated_at": FilterField(
            WorkItem.updated_at, FieldType.DATETIME, sortable=True, simple=False
        ),
        "status_changed_at": FilterField(
            WorkItem.status_changed_at, FieldType.DATETIME, sortable=True, simple=False
        ),
        "first_assigned_at": FilterField(
            WorkItem.first_assigned_at, FieldType.DATETIME, sortable=True, simple=False
        ),
        "resolved_at": FilterField(
            WorkItem.resolved_at, FieldType.DATETIME, sortable=True, simple=False
        ),
        "closed_at": FilterField(
            WorkItem.closed_at, FieldType.DATETIME, sortable=True, simple=False
        ),
        # Haider, 2026-11-10: "restored from trash" (the latest restore), for SLA reports.
        "restored_at": FilterField(
            WorkItem.restored_at, FieldType.DATETIME, sortable=True, simple=False
        ),
        "resolution_due_at": FilterField(
            WorkItem.resolution_due_at, FieldType.DATETIME, sortable=True, simple=False
        ),
        "first_response_due_at": FilterField(
            WorkItem.first_response_due_at, FieldType.DATETIME, sortable=True, simple=False
        ),
        # Each target's SLA state and breached flag (WP-025 session 3): list columns, filters
        # and the "about to breach" and "breached" views (REQ-SLA-019 AC2, REQ-SLA-020 AC4).
        "first_response_sla_state": _enum(WorkItem.first_response_sla_state, SLA_STATES),
        "resolution_sla_state": _enum(WorkItem.resolution_sla_state, SLA_STATES),
        "first_response_breached": FilterField(WorkItem.first_response_breached, FieldType.BOOLEAN),
        "resolution_breached": FilterField(WorkItem.resolution_breached, FieldType.BOOLEAN),
        # REQ-SLA-006 (0241): the update cadence, counted apart from resolution (AC3).
        "update_due_at": FilterField(
            WorkItem.update_due_at, FieldType.DATETIME, sortable=True, simple=False
        ),
        "update_sla_state": _enum(WorkItem.update_sla_state, SLA_STATES),
        "update_breached": FilterField(WorkItem.update_breached, FieldType.BOOLEAN),
        "last_public_update_at": FilterField(
            WorkItem.last_public_update_at, FieldType.DATETIME, sortable=True, simple=False
        ),
        # REQ-SLA-018 AC3 (WP-048a S2): paused business time on the SLA, as a filter and column.
        "sla_paused_seconds": FilterField(
            WorkItem.sla_paused_seconds, FieldType.INTEGER, sortable=True
        ),
        # REQ-SLA-021 AC3: the reason given for a breach, a report dimension and a list filter.
        "sla_breach_reason_id": FilterField(WorkItem.sla_breach_reason_id, FieldType.UUID),
        # Reporting needs these too (WP-035, D-100 D9); they filter the list just the same.
        "first_responded_at": FilterField(
            WorkItem.first_responded_at, FieldType.DATETIME, sortable=True, simple=False
        ),
        "paused_seconds": FilterField(WorkItem.paused_seconds, FieldType.INTEGER),
        "department_id": FilterField(WorkItem.department_id, FieldType.UUID),
        "desk_id": FilterField(WorkItem.desk_id, FieldType.UUID),
    },
    id_column=WorkItem.id,
    default_sort=("-updated_at",),
)


# --- type-own fields (WP-044c D15, WP-045d S4c; REQ-CHG-116) ----------------------------------
# Fields only one type has. Its report source and its list both take them, so a chart's drill-down
# opens the list with the very filter the chart counted (AC2); other types never offer them.
# A change's figures live on its own rows; each is a correlated subquery on the change's key
# (tenant_id first, the primary keys' order), read only for the rows the list's scope keeps.


def _change(column: Any) -> Any:  # noqa: ANN401 - SQLAlchemy column and scalar subquery
    return (
        select(column)
        .where(
            WorkItemChangeDetails.tenant_id == WorkItem.tenant_id,
            WorkItemChangeDetails.work_item_id == WorkItem.id,
        )
        .scalar_subquery()
    )


def _implementation(column: Any) -> Any:  # noqa: ANN401 - SQLAlchemy column and scalar subquery
    return (
        select(column)
        .where(
            WorkItemStageSchedule.tenant_id == WorkItem.tenant_id,
            WorkItemStageSchedule.work_item_id == WorkItem.id,
            WorkItemStageSchedule.stage == IMPLEMENTATION,
        )
        .scalar_subquery()
    )


def _downtime_seconds(phase: DowntimePhase) -> Any:  # noqa: ANN401 - a scalar subquery
    seconds = func.extract("epoch", WorkItemDowntime.ends_at - WorkItemDowntime.starts_at)
    return (
        select(func.coalesce(func.sum(seconds), 0).cast(BigInteger))
        .where(
            WorkItemDowntime.tenant_id == WorkItem.tenant_id,
            WorkItemDowntime.work_item_id == WorkItem.id,
            WorkItemDowntime.phase == phase.value,
            WorkItemDowntime.deleted_at.is_(None),
        )
        .scalar_subquery()
    )


IMPLEMENTATION = "implementation"
# REQ-PRB-073 AC1: time to root cause runs from creation to the problem's first move into "root
# cause found" (a major problem's guided cycle calls it "cause confirmed"), read from its history
# (field_changes, readable by the reporting role since 0027; the record-and-time index serves
# it). Null until it has been there, and for a custom life cycle (ADR-049) without either status:
# "not reached", never a guess (lane A).
_ROOT_CAUSE_FOUND_AT = (
    select(func.min(FieldChange.occurred_at))
    .where(
        FieldChange.tenant_id == WorkItem.tenant_id,
        FieldChange.record_type == HISTORY_RECORD_TYPE,
        FieldChange.record_id == WorkItem.id,
        FieldChange.field == "status",
        FieldChange.new_value.in_(
            [
                func.to_jsonb(literal(code.value, String))
                for code in (ProblemStatus.ROOT_CAUSE_FOUND, ProblemStatus.CAUSE_CONFIRMED)
            ]
        ),
    )
    .correlate(WorkItem)
    .scalar_subquery()
)

PROBLEM_FIELDS: Mapping[str, FilterField] = {
    "problem_type": FilterField(WorkItem.problem_type, FieldType.STRING),
    "root_cause_category": FilterField(WorkItem.root_cause_category, FieldType.STRING),
    "known_error_at": FilterField(WorkItem.known_error_at, FieldType.DATETIME, simple=False),
    "accepted_at": FilterField(WorkItem.accepted_at, FieldType.DATETIME, simple=False),
    "root_cause_found_at": FilterField(_ROOT_CAUSE_FOUND_AT, FieldType.DATETIME, simple=False),
}


def _first_stage_move(stage: str, side: Literal["into", "out_of"]) -> ColumnElement[Any]:
    """The change's first move into (or out of) `stage`, from its history (REQ-CHG-116).

    Only the stage field's own rows and their timestamps are read (coordinator): never another
    field's values. The first submission begins at creation (a change is raised in it).
    """
    if stage == STAGES[0] and side == "into":
        return WorkItem.__table__.c.created_at
    column = FieldChange.new_value if side == "into" else FieldChange.old_value
    return (
        select(func.min(FieldChange.occurred_at))
        .where(
            FieldChange.tenant_id == WorkItem.tenant_id,
            FieldChange.record_type == HISTORY_RECORD_TYPE,
            FieldChange.record_id == WorkItem.id,
            FieldChange.field == "stage",
            column == func.to_jsonb(literal(stage, String)),
        )
        .correlate(WorkItem)
        .scalar_subquery()
    )


def _time_in_stage(stage: str) -> ColumnElement[Any]:
    """Seconds from the first move into `stage` to the first move out of it: the first visit.

    Null until it has left the stage (a rework loop back into it is not added: the labels say
    "first visit", so a reader is not misled).
    """
    return func.extract(
        "epoch", _first_stage_move(stage, "out_of") - _first_stage_move(stage, "into")
    ).cast(BigInteger)


# REQ-CHG-116 "time per stage": one field per stage, `time_in_<stage>_seconds`.
TIME_IN_STAGE: Mapping[str, str] = {stage: f"time_in_{stage}_seconds" for stage in STAGES}

CHANGE_FIELDS: Mapping[str, FilterField] = {
    **{
        name: FilterField(_time_in_stage(stage), FieldType.INTEGER, simple=False)
        for stage, name in TIME_IN_STAGE.items()
    },
    "stage": FilterField(WorkItem.stage, FieldType.STRING),
    "stage_path": FilterField(WorkItem.stage_path, FieldType.STRING),  # "emergency": the path
    "change_type": FilterField(_change(WorkItemChangeDetails.change_type), FieldType.STRING),
    "change_reason": FilterField(_change(WorkItemChangeDetails.change_reason), FieldType.STRING),
    "risk": _enum(_change(WorkItemChangeDetails.risk), RiskLevel),
    "retrospective": FilterField(_change(WorkItemChangeDetails.retrospective), FieldType.BOOLEAN),
    # A blocking freeze passed: the change manager's override or the emergency CAB's (D-156).
    "freeze_overridden": FilterField(
        _change(
            or_(
                WorkItemChangeDetails.freeze_override_at.is_not(None),
                WorkItemChangeDetails.freeze_cab_passed_at.is_not(None),
            )
        ),
        FieldType.BOOLEAN,
    ),
    # A change's implementation outcomes (REQ-CHG-032): successful (with issues or not), failed,
    # backed out.
    "implementation_outcome": _enum(
        _implementation(WorkItemStageSchedule.outcome),
        sorted({o for allowed in OUTCOME_OF_STATUS.values() for o in allowed}),
    ),
    # Actual implementation time only: a change without both actual times has none.
    "implementation_seconds": FilterField(
        _implementation(
            func.extract(
                "epoch", WorkItemStageSchedule.actual_end - WorkItemStageSchedule.actual_start
            ).cast(BigInteger)
        ),
        FieldType.INTEGER,
    ),
    "planned_downtime_seconds": FilterField(
        _downtime_seconds(DowntimePhase.PLANNED), FieldType.INTEGER
    ),
    "actual_downtime_seconds": FilterField(
        _downtime_seconds(DowntimePhase.ACTUAL), FieldType.INTEGER
    ),
}


def _release(column: Any) -> Any:  # noqa: ANN401 - SQLAlchemy column and scalar subquery
    return (
        select(column)
        .where(
            WorkItemReleaseDetails.tenant_id == WorkItem.tenant_id,
            WorkItemReleaseDetails.work_item_id == WorkItem.id,
        )
        .scalar_subquery()
    )


def _deployment(column: Any) -> Any:  # noqa: ANN401 - SQLAlchemy column and scalar subquery
    return (
        select(column)
        .where(
            WorkItemStageSchedule.tenant_id == WorkItem.tenant_id,
            WorkItemStageSchedule.work_item_id == WorkItem.id,
            WorkItemStageSchedule.stage == DEPLOYMENT,
        )
        .scalar_subquery()
    )


DEPLOYMENT = "deployment"
# Overdue: an open record whose CURRENT stage is past its planned end and not yet ended. Never a
# stage it skipped or left behind, nor a closed or cancelled record (lane A's #443 review): those
# would otherwise stay "overdue" for ever.
_OVERDUE_STAGE = and_(
    WorkItem.status_category.in_((StatusCategory.OPEN, StatusCategory.PAUSED)),
    select(WorkItemStageSchedule.work_item_id)
    .where(
        WorkItemStageSchedule.tenant_id == WorkItem.tenant_id,
        WorkItemStageSchedule.work_item_id == WorkItem.id,
        WorkItemStageSchedule.stage == WorkItem.stage,
        WorkItemStageSchedule.scheduled_end < func.now(),
        WorkItemStageSchedule.actual_end.is_(None),
    )
    .exists(),
)
# The mean time from an approval being asked to its decision, over the record's decided ones
# (REQ-REL-060: approval turnaround). Reads only granted columns (0150): never a comment.
_TURNAROUND = (
    select(
        func.avg(
            func.extract("epoch", WorkItemApproval.decided_at - WorkItemApproval.created_at)
        ).cast(BigInteger)
    )
    .where(
        WorkItemApproval.tenant_id == WorkItem.tenant_id,
        WorkItemApproval.work_item_id == WorkItem.id,
        WorkItemApproval.decided_at.is_not(None),
        WorkItemApproval.deleted_at.is_(None),
    )
    .scalar_subquery()
)
# Releases' own figures (WP-058b S5b, REQ-REL-060): where it is, what kind, why, how risky, its
# people, whether its deployment ended on time (AC2: before its stage's scheduled end), whether
# a stage is overdue, and approval turnaround. Never the notes or anyone's words.
RELEASE_FIELDS: Mapping[str, FilterField] = {
    "stage": FilterField(WorkItem.stage, FieldType.STRING),
    "stage_path": FilterField(WorkItem.stage_path, FieldType.STRING),
    "release_type": FilterField(_release(WorkItemReleaseDetails.release_type), FieldType.STRING),
    "release_reason": FilterField(
        _release(WorkItemReleaseDetails.release_reason), FieldType.STRING
    ),
    "risk": _enum(_release(WorkItemReleaseDetails.risk), ReleaseRisk),
    # The manager's and engineer's fields, kept equal to the role holders on every write (S5a).
    "release_manager_id": FilterField(
        _release(WorkItemReleaseDetails.release_manager_id), FieldType.UUID
    ),
    "release_engineer_id": FilterField(
        _release(WorkItemReleaseDetails.release_engineer_id), FieldType.UUID
    ),
    "deployment_ended": FilterField(
        _deployment(WorkItemStageSchedule.actual_end.is_not(None)), FieldType.BOOLEAN
    ),
    "deployed_on_time": FilterField(
        _deployment(
            and_(
                WorkItemStageSchedule.actual_end.is_not(None),
                WorkItemStageSchedule.scheduled_end.is_not(None),
                WorkItemStageSchedule.actual_end <= WorkItemStageSchedule.scheduled_end,
            )
        ),
        FieldType.BOOLEAN,
    ),
    # Ended after its planned end (QA 12-14 R4-20): with `deployed_on_time`, the deployments
    # that can be judged at all. One with no scheduled end is neither on time nor late.
    "deployed_late": FilterField(
        _deployment(
            and_(
                WorkItemStageSchedule.actual_end.is_not(None),
                WorkItemStageSchedule.scheduled_end.is_not(None),
                WorkItemStageSchedule.actual_end > WorkItemStageSchedule.scheduled_end,
            )
        ),
        FieldType.BOOLEAN,
    ),
    "stage_overdue": FilterField(_OVERDUE_STAGE, FieldType.BOOLEAN),
    "approval_turnaround_seconds": FilterField(_TURNAROUND, FieldType.INTEGER),
}
# WP-046b S4 (REQ-INC-141): the major marker filters lists and views; when it was declared.
INCIDENT_FIELDS: Mapping[str, FilterField] = {
    "major": FilterField(WorkItem.major, FieldType.BOOLEAN),
    "major_declared_at": FilterField(
        WorkItem.major_declared_at, FieldType.DATETIME, sortable=True, simple=False
    ),
}
# WP-047b S1 (REQ-CAT-021 AC2): a request's estimate and its frozen charge, for the charge-back
# report by department and item (money: withheld from reports without view_costs, D-184).
SERVICE_REQUEST_FIELDS: Mapping[str, FilterField] = {
    "estimated_cost": FilterField(WorkItem.estimated_cost, FieldType.DECIMAL, simple=False),
    "approved_estimate": FilterField(WorkItem.approved_estimate, FieldType.DECIMAL, simple=False),
    "charged_amount": FilterField(WorkItem.charged_amount, FieldType.DECIMAL, simple=False),
    "charge_department_id": FilterField(
        WorkItem.charge_department_id, FieldType.UUID, simple=False
    ),
    "charge_cost_centre": FilterField(WorkItem.charge_cost_centre, FieldType.STRING, simple=False),
    "charged_at": FilterField(WorkItem.charged_at, FieldType.DATETIME, sortable=True, simple=False),
}
# A request's money (D-184): never filtered, sorted, shown or reported without the type's cost
# right (lane C's #633 review: a filter `estimated_cost gt N` would reveal the value).
MONEY_FIELDS = frozenset(
    {
        "estimated_cost",
        "approved_estimate",
        "charged_amount",
        "charge_department_id",
        "charge_cost_centre",
        "charged_at",
    }
)


def money_withheld(subject: Subject, wtype: WorkItemType) -> frozenset[str]:
    """The money fields a list, view or report withholds from `subject` on `wtype`.

    Lists and reports span every record the reader may list, so the cost right must cover the
    list right's reach (lane C's #633 condition): `view_costs` at `all`, or at the same scope as
    `view`, and never through a conditional grant. A lead with `view: all` and `view_costs:
    group` gets the money withheld here; the record page still checks each record (D-184).
    """
    if wtype.code is not WorkItemTypeCode.SERVICE_REQUEST:
        return frozenset()
    return frozenset() if _costs_cover_listing(subject, wtype) else MONEY_FIELDS


def costs_cover_listing(subject: Subject, wtype: WorkItemType) -> bool:
    """Whether `view_costs` covers every record `subject` may list of `wtype` (D-184).

    For money in lists and reports: a request's charges, and the technician cost of worklogs
    (REQ-RPT-017, lane B). At `all`, or at the same scope as `view`, never through a condition.
    """
    return _costs_cover_listing(subject, wtype)


def _costs_cover_listing(subject: Subject, wtype: WorkItemType) -> bool:
    costs = subject.grants.get(wtype.permission(VIEW_COSTS), ())
    plain = [g.scope for g in costs if not g.condition]
    if not plain:
        return False
    if "all" in plain:
        return True
    listing = subject.broadest_scope(wtype.permission("view"))
    return listing is not None and listing in plain


_TYPE_FIELDS: Mapping[WorkItemTypeCode, Mapping[str, FilterField]] = {
    WorkItemTypeCode.SERVICE_REQUEST: SERVICE_REQUEST_FIELDS,
    WorkItemTypeCode.INCIDENT: INCIDENT_FIELDS,
    WorkItemTypeCode.PROBLEM: PROBLEM_FIELDS,
    WorkItemTypeCode.CHANGE: CHANGE_FIELDS,
    WorkItemTypeCode.RELEASE: RELEASE_FIELDS,
}


def type_fields(wtype: WorkItemType) -> Mapping[str, FilterField]:
    """The fields only this type has (empty for most)."""
    return _TYPE_FIELDS.get(wtype.code, {})


RESOURCE = ResourceType(
    name="work_items",
    fields=FIELDS,
    owner_columns=(
        WorkItem.requester_id,
        WorkItem.on_behalf_of_id,
        WorkItem.technician_id,
    ),
    site_scope=_in_sites,
    group_scope=_in_groups,
    group_scope_extra=_site_queue,
    owner_extra=role_holder_of,
    shared_scope=followed_with_access,
    shared_actions=SHARED_ACTIONS,
)

# action -> (scopes it may be granted at, built-in technician scopes). D-052: group + own.
_TECH: tuple[tuple[str, Scope], ...] = (("technician", "group"), ("technician", "own"))
_ACTIONS: tuple[tuple[str, tuple[Scope, ...], tuple[tuple[str, Scope], ...]], ...] = (
    ("view", ALL_SCOPES, _TECH),
    ("create", ("all",), (("technician", "all"),)),
    ("edit", ALL_SCOPES, _TECH),
    ("assign", ALL_SCOPES, _TECH),
    ("take", NOT_OWN, (("technician", "group"),)),
    ("change_priority", ALL_SCOPES, _TECH),
    ("resolve", ALL_SCOPES, _TECH),
    ("close", ALL_SCOPES, _TECH),
    ("reopen", ALL_SCOPES, _TECH),
    ("cancel", ALL_SCOPES, _TECH),
    ("delete", ("all",), ()),
    # WP-020b: private notes; public replies and notes (and making a note public); followers.
    ("add_note", ALL_SCOPES, _TECH),
    ("reply", ALL_SCOPES, _TECH),
    ("manage_followers", ALL_SCOPES, _TECH),
    # WP-025: due dates set by hand (D-115 D11): not for technicians by default (least
    # privilege). Admins hold every permission; a group lead gets it through a role.
    ("edit_due_dates", ALL_SCOPES, ()),
)


# WP-042 built-in roles (agreed with lanes A and B): the service desk manager everywhere, a site
# admin works their site's records (no create, delete or due dates), a report viewer reads.
_SITE_WORK = frozenset(
    {
        "view",
        "edit",
        "assign",
        "take",
        "change_priority",
        "resolve",
        "close",
        "reopen",
        "cancel",
        "add_note",
        "reply",
        "manage_followers",
    }
)


def _role_defaults(action: str) -> tuple[tuple[str, Scope], ...]:
    found: list[tuple[str, Scope]] = [(SERVICE_DESK_MANAGER, "all")]
    if action in _SITE_WORK:
        found.append((SITE_ADMIN, "site"))
    if action == "view":
        found.append((REPORT_VIEWER, "all"))
    return tuple(found)


# Service requests (WP-030): these five keys keep the system-role grants identity has always
# given them (SYSTEM_ROLE_GRANTS: technicians all, requesters view and close own, create all);
# the type declares no defaults of its own for them, so nothing is added or widened.
IDENTITY_GRANTED = frozenset({"view", "create", "edit", "assign", "close"})


# Problems (WP-044a, agreed with lane B): what identity's reserved `problems.view` (all) and
# `problems.manage` (group) gave technicians, in the engine's actions: they see every problem,
# create them, and work their groups' problems. Never delete (admins), never due dates by hand.
_PROBLEM_TECH: dict[str, tuple[tuple[str, Scope], ...]] = {
    "view": (("technician", "all"),),
    "create": (("technician", "all"),),
    "delete": (),
    "edit_due_dates": (),
}
_PROBLEM_GROUP: tuple[tuple[str, Scope], ...] = (("technician", "group"),)


def _type_defaults(
    wtype: WorkItemType, action: str, defaults: tuple[tuple[str, Scope], ...]
) -> tuple[tuple[str, Scope], ...]:
    if wtype.code is WorkItemTypeCode.SERVICE_REQUEST:
        # Service requests keep identity's system-role grants for these keys (WP-030, nothing
        # widened for technicians or requesters).
        return () if action in IDENTITY_GRANTED else defaults
    if wtype.code is WorkItemTypeCode.PROBLEM:
        # The problem manager (WP-044c D14, Appendix A) holds every problem permission.
        return (*_PROBLEM_TECH.get(action, _PROBLEM_GROUP), (PROBLEM_MANAGER, "all"))
    if wtype.code is WorkItemTypeCode.INCIDENT and action == "view":
        # ... and reads the incidents problems are about (linking, evidence, impact).
        return (*defaults, (PROBLEM_MANAGER, "all"))
    if wtype.code is WorkItemTypeCode.RELEASE:
        # Releases (WP-058a): technicians keep only identity's releases.view grant; the type
        # adds no technician defaults, so nothing is widened (lane B review). The release
        # manager (D-153) holds every release permission at "all" but delete: the trash stays
        # with the service desk manager and admins, as for the other types (lane B's review).
        return () if action == "delete" else ((RELEASE_MANAGER, "all"),)
    if wtype.code is WorkItemTypeCode.CHANGE:
        # Changes (WP-045a): technicians keep identity's changes.view and changes.create (all);
        # the engine adds working their groups' changes, never delete or due dates by hand.
        kept = {"view", "create", "delete", "edit_due_dates"}
        return () if action in kept else (("technician", "group"),)
    return defaults


def permissions(wtype: WorkItemType) -> tuple[PermissionSpec, ...]:
    """The permission catalogue entries of one type."""
    is_sr = wtype.code is WorkItemTypeCode.SERVICE_REQUEST
    is_release = wtype.code is WorkItemTypeCode.RELEASE
    return (
        tuple(
            PermissionSpec(
                wtype.permission(action),
                wtype.feature,
                # requests.assign keeps the scopes it always had (never "own": lane B, #182)
                NOT_OWN if is_sr and action == "assign" else scopes,
                # The type's own system-role defaults (service requests keep identity's grants,
                # problems their technician grants, releases none); the WP-042 built-in roles
                # still get theirs.
                defaults=(*_type_defaults(wtype, action, defaults), *_role_defaults(action)),
            )
            for action, scopes, defaults in _ACTIONS
        )
        + (APPROVE_SPECS if is_sr else ())
        + (PROBLEM_SPECS if wtype.code is WorkItemTypeCode.PROBLEM else ())
        + (RELEASE_APPROVE_SPECS if is_release else ())
        + (CHANGE_APPROVE_SPECS if wtype.code is WorkItemTypeCode.CHANGE else ())
        + (INCIDENT_SPECS if wtype.code is WorkItemTypeCode.INCIDENT else ())
        + (_cost_spec(wtype) if wtype.code in COST_TYPES else ())
        + _share_specs(wtype)
    )


# D-176 (Haider, 2026-11-18; lane C blocks): who may share a saved view beyond themselves.
# `share_views`: with their own groups and members of those groups (technicians and up).
# `share_views_wide`: with everyone, other groups and roles. Team leads hold it at `group` scope,
# meaning only the groups they lead (organization's group-manager answer, D-152), never everyone
# or roles; service desk managers hold it everywhere; tenant admins hold every right. Requesters
# hold neither. Views already shared stay as they are; widening an audience later needs the right.
SHARE_VIEWS = "share_views"
SHARE_VIEWS_WIDE = "share_views_wide"


def _share_specs(wtype: WorkItemType) -> tuple[PermissionSpec, ...]:
    # Releases are change control (WP-058): technicians and team leads keep only `view` there, so
    # sharing release views is the release manager's and the service desk managers' by default.
    if wtype.code is WorkItemTypeCode.RELEASE:
        own: tuple[tuple[str, Scope], ...] = (
            (RELEASE_MANAGER, "all"),
            (SERVICE_DESK_MANAGER, "all"),
        )
        wide: tuple[tuple[str, Scope], ...] = ((SERVICE_DESK_MANAGER, "all"),)
    else:
        # The check is membership (their own groups), so `group` for those who work groups; a
        # team lead never holds `all` on the desk's records (D-152).
        own = (("technician", "group"), (TEAM_LEAD, "group"), (SERVICE_DESK_MANAGER, "all"))
        wide = ((TEAM_LEAD, "group"), (SERVICE_DESK_MANAGER, "all"))
    return (
        PermissionSpec(
            wtype.permission(SHARE_VIEWS), wtype.feature, ("all", "group"), defaults=own
        ),
        PermissionSpec(
            wtype.permission(SHARE_VIEWS_WIDE), wtype.feature, ("all", "group"), defaults=wide
        ),
    )


# WP-046a S3 (REQ-INC-068 AC2, D-164): who sees money on a record: worklog cost rates,
# technician and other costs, cost totals, and a task's extra cost. One right per type with
# worklogs; without it the API, UI and exports show none of it. Seeded for the service desk
# manager on every type, the change manager on changes and the release manager on releases
# (tenant admins hold every right); team leads only if an admin grants it.
VIEW_COSTS = "view_costs"
COST_TYPES = frozenset(
    {
        WorkItemTypeCode.INCIDENT,
        WorkItemTypeCode.PROBLEM,
        WorkItemTypeCode.CHANGE,
        WorkItemTypeCode.RELEASE,
        WorkItemTypeCode.SERVICE_REQUEST,  # its tasks carry an extra cost (S1)
    }
)


def _cost_spec(wtype: WorkItemType) -> tuple[PermissionSpec, ...]:
    return (
        PermissionSpec(
            wtype.permission(VIEW_COSTS),
            wtype.feature,
            ALL_SCOPES,
            defaults=((SERVICE_DESK_MANAGER, "all"), *_COST_MANAGERS.get(wtype.code, ())),
        ),
    )


# D-164: the type's own manager sees its costs too.
_COST_MANAGERS: dict[WorkItemTypeCode, tuple[tuple[str, Scope], ...]] = {
    WorkItemTypeCode.CHANGE: ((CHANGE_MANAGER, "all"),),
    WorkItemTypeCode.RELEASE: ((RELEASE_MANAGER, "all"),),
}


# Problems only (WP-044b, REQ-PRB-070, D-140 Q7): changing the analysis, and seeing the root
# cause, which may describe a security weakness. Technicians hold both for their groups'
# problems (they work them); everyone else who sees a problem reads it without its root cause
# unless an admin widens it. Enforced in the API, history and search, not only the screen.
EDIT_ANALYSIS = "edit_analysis"
VIEW_ROOT_CAUSE = "view_root_cause"
# WP-044b s3 (REQ-PRB-034, -036): the solution (workaround) and the known error flag.
EDIT_SOLUTION = "edit_solution"
MARK_KNOWN_ERROR = "mark_known_error"
PROBLEM_SPECS: tuple[PermissionSpec, ...] = (
    *(
        PermissionSpec(
            f"problems.{action}",
            "problem",
            ALL_SCOPES,
            defaults=(("technician", "group"), (PROBLEM_MANAGER, "all"), *_role_defaults(action)),
        )
        for action in (EDIT_ANALYSIS, VIEW_ROOT_CAUSE, EDIT_SOLUTION, MARK_KNOWN_ERROR)
    ),
    # Deciding a problem's approvals when named (s4): technicians and the service desk
    # managers, as the problem manager role does in Appendix A.
    PermissionSpec(
        "problems.approve",
        "problem",
        ("all",),
        defaults=(
            ("technician", "all"),
            (SERVICE_DESK_MANAGER, "all"),
            (PROBLEM_MANAGER, "all"),
        ),
    ),
)


# The approval engine (WP-030 s2, REQ-SR-063): anyone holding the type's approve permission may
# be named an approver, requester or technician (REQ-SR-022 AC2), so both system roles hold it.
# Approval administrators (REQ-SR-023) decide approvals that resolved to no active person; only
# the tenant admin holds that by default (least privilege).
APPROVE = "approve"
# Releases (WP-058a s5; lane B's review): a release sign-off is a change-control duty, so only the
# admin roles hold it by default; an approver without it is routed to approve_any, never stuck.
# The release manager signs off too (D-153); the stage approvals' segregation still keeps anyone
# from approving a stage of a release they requested or own.
RELEASE_APPROVE_SPECS: tuple[PermissionSpec, ...] = (
    PermissionSpec(
        "releases.approve",
        "release",
        ("all",),
        defaults=(*_role_defaults("approve"), (RELEASE_MANAGER, "all")),
    ),
    # WP-058b S2 (the coordinator, 2026-11-11; as changes.override_freeze): passing a blocking
    # freeze for a release is the release manager's, decided at its scope on that release, with
    # a reason, audited. Administrators hold every permission; no technician or team lead does.
    PermissionSpec(
        "releases.override_freeze",
        "release",
        ("all", "site", "group"),
        defaults=((RELEASE_MANAGER, "all"),),
    ),
)
# changes.approve keeps identity's scopes (not own) and grants (WP-045a).
CHANGE_APPROVE_SPECS: tuple[PermissionSpec, ...] = (
    PermissionSpec(
        "changes.approve", "change", ("all", "site", "group"), defaults=_role_defaults("approve")
    ),
    # D-144: keep a change going without its approval, with a reason, audited, and a mandatory
    # review. Nobody holds it by default but administrators; the change manager role (D-153)
    # gets it when lane B's role model lands.
    PermissionSpec("changes.emergency_override", "change", ("all", "site", "group")),
    # Haider (2026-11-10): change boards are run by the change manager and administrators only,
    # not by every service desk configurer. Administrators hold it; the change manager role
    # (D-153) gets it with the role model.
    PermissionSpec("changes.manage_boards", "change", ("all",)),
    # WP-045c (the coordinator, 2026-11-11): freeze and maintenance windows are run by the
    # change manager and administrators; passing a blocking freeze for a change is the change
    # manager's, decided at its scope on that change (lane B). Administrators hold every
    # permission, so they may override too, as with the emergency override (D-144).
    PermissionSpec("changes.manage_windows", "change", ("all",)),
    PermissionSpec("changes.override_freeze", "change", ("all", "site", "group")),
)
# WP-046b S1. Deciding an incident's approvals when named (REQ-INC-083): technicians and the
# service desk managers, as for problems; a requester is never an incident's approver by default.
# Editing a closed incident's fields (REQ-INC-101): only the service desk managers by default (the
# coordinator, 2026-11-14; administrators hold every permission), grantable, each use audited,
# with a reason; a tenant's full lock on closed incidents outranks it (lane B).
EDIT_CLOSED = "edit_closed"
DECLARE_MAJOR = "declare_major"
UNDO_MERGE = "undo_merge"
INCIDENT_SPECS: tuple[PermissionSpec, ...] = (
    PermissionSpec(
        "incidents.approve",
        "incident",
        ("all",),
        defaults=(("technician", "all"), (SERVICE_DESK_MANAGER, "all")),
    ),
    PermissionSpec(
        f"incidents.{EDIT_CLOSED}",
        "incident",
        ("all", "site", "group"),
        defaults=((SERVICE_DESK_MANAGER, "all"),),
    ),
    # WP-046b S4 (REQ-INC-141, D-043): declaring an incident major and ending it, the same holders
    # (coordinator, 2026-11-14); a reason each time, audited, no recent sign-in (coordinator).
    PermissionSpec(
        f"incidents.{DECLARE_MAJOR}",
        "incident",
        ("all", "site", "group"),
        defaults=((SERVICE_DESK_MANAGER, "all"),),
    ),
    # WP-046b S2 (REQ-INC-150): undoing a merge, the same holders (coordinator, 2026-11-14);
    # the route also asks for a recent sign-in, each use audited (lane B).
    PermissionSpec(
        f"incidents.{UNDO_MERGE}",
        "incident",
        ("all", "site", "group"),
        defaults=((SERVICE_DESK_MANAGER, "all"),),
    ),
)
APPROVE_ANY = "work_items.approve_any"
MANAGE_DELEGATIONS = "requests.manage_delegations"
APPROVE_SPECS: tuple[PermissionSpec, ...] = (
    PermissionSpec(
        "requests.approve",
        "service_request",
        ("all",),
        defaults=(("technician", "all"), ("requester", "all")),
    ),
    PermissionSpec(APPROVE_ANY, "service_request", ("all",)),
    # WP-047a S2b (REQ-SR-042): adjust a request's running approval (add or replace an approver,
    # add a stage, remind), with a reason. Seeded for the service desk manager only, as the
    # cost rights are (D-164; the coordinator's Q2); tenant admins hold every right. Lane B
    # reviews the defaults.
    PermissionSpec(
        "requests.modify_approvers",
        "service_request",
        ALL_SCOPES,
        defaults=((SERVICE_DESK_MANAGER, "all"),),
    ),
    # WP-047a S3b (REQ-SR-035, the coordinator's Q1; lane B confirmed the defaults): set, change
    # or end someone else's approval delegation. A person manages their own with no right at
    # all; this is for the service desk manager (and tenant admins, who hold every right).
    PermissionSpec(
        MANAGE_DELEGATIONS, "service_request", ("all",), defaults=((SERVICE_DESK_MANAGER, "all"),)
    ),
)
