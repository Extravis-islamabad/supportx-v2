"""Work item HTTP API: one router per type, `/api/v1/<type path>` (WP-020; ADR-026). No logic here.

`build_router(INCIDENT)` gives `/api/v1/incidents/...`; later types get their own paths, schemas
and permissions from the same factory (D3). Writes use If-Match (409 says who changed what);
create takes an Idempotency-Key. Status changes only through `/actions/{action}`; group and
technician only through `/assign` and `/take`.
"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authorization import require_permission, require_signed_in
from app.core.database import TenantSession
from app.core.errors import BadRequest, Conflict, ProblemDetail
from app.core.recent_auth import RecentAuth
from app.modules import sla
from app.modules.ai import GATEWAY_STATE, Gateway
from app.modules.audit import AuditNote, RequestFacts, audited, entries_for_changes
from app.modules.audit import record as record_audit
from app.modules.automation import may_manage as may_manage_automation
from app.modules.automation import refusal_error, shown_detail
from app.modules.identity_access import PolicyService, Subject, get_policy, user_contacts
from app.modules.work_items.api.announce_routes import add_announce_routes
from app.modules.work_items.api.answer_routes import add_answer_routes
from app.modules.work_items.api.approval_routes import add_approval_routes
from app.modules.work_items.api.approver_change_routes import add_approver_change_routes
from app.modules.work_items.api.asset_routes import add_asset_routes
from app.modules.work_items.api.checklist_routes import (
    add_checklist_collection_routes,
    add_checklist_routes,
)
from app.modules.work_items.api.children_routes import add_children_routes
from app.modules.work_items.api.ci_routes import add_ci_routes
from app.modules.work_items.api.clarification_routes import add_clarification_routes
from app.modules.work_items.api.conversation_routes import (
    add_collection_routes,
    add_record_routes,
)
from app.modules.work_items.api.convert_routes import add_convert_routes
from app.modules.work_items.api.lifecycle_routes import add_lifecycle_routes
from app.modules.work_items.api.list_routes import (
    add_list_routes,
    list_body_dependency,
    list_dependency,
)
from app.modules.work_items.api.major_routes import add_major_routes
from app.modules.work_items.api.merge_routes import add_incident_merge_routes
from app.modules.work_items.api.notify_routes import add_notify_routes
from app.modules.work_items.api.parts_routes import add_parts_collection_routes, add_parts_routes
from app.modules.work_items.api.people import PersonOut, people_out
from app.modules.work_items.api.problem_routes import (
    add_approval_request_route,
    add_problem_routes,
)
from app.modules.work_items.api.settings_routes import add_settings_routes
from app.modules.work_items.domain import change_risk as risk_rules
from app.modules.work_items.domain import field_access as field_rules
from app.modules.work_items.domain import reapproval as reapproval_rules
from app.modules.work_items.domain import service_requests as sr_rules
from app.modules.work_items.domain.approvals import RouteReason
from app.modules.work_items.domain.change_risk import RiskLevel
from app.modules.work_items.domain.changes import DETAIL_FIELDS as CHANGE_DETAIL_FIELDS
from app.modules.work_items.domain.classification import (
    PRIORITY_REASON_MAX,
    Impact,
    Priority,
    PrioritySource,
    Scale,
    Urgency,
)
from app.modules.work_items.domain.conversation import FirstResponseAction
from app.modules.work_items.domain.lifecycle import (
    REASON_TEXT_MAX,
    USER_ACTIONS,
    ReasonList,
    ReasonMode,
    StatusCategory,
    WorkItemAction,
)
from app.modules.work_items.domain.lists import BoardGroupBy
from app.modules.work_items.domain.mail_commands import CommandField
from app.modules.work_items.domain.reapproval import OnChange, Watched
from app.modules.work_items.domain.releases import (
    BUILD_REF_MAX,
    DETAIL_FIELDS,
    VERSION_MAX,
    DowntimePhase,
    ReleaseRisk,
    StageOutcome,
)
from app.modules.work_items.domain.requester_rules import CancellationDeciders, RequesterCancel
from app.modules.work_items.domain.service_requests import ApprovalStatus, OnBehalfScope
from app.modules.work_items.domain.stages import RailState
from app.modules.work_items.domain.templates import IMPACT_DETAILS_MAX, REASON_LISTS, PickList
from app.modules.work_items.domain.types import (
    DESCRIPTION_MAX,
    INCIDENT,
    STANDARD_LIFECYCLE,
    SUBJECT_MAX,
    TAGS_MAX,
    Channel,
    WorkItemType,
    WorkItemTypeCode,
)
from app.modules.work_items.infra.models import WorkItem, WorkItemCategory, WorkItemDowntime
from app.modules.work_items.service import (
    answer_names,
    asset_links,
    change_links,
    ci_links,
    custom_values,
    drafts,
    form_links,
    reads,
    record_copies,
    release_links,
    requester_requests,
    resolution,
    restarts,
    stage_approvals,
)
from app.modules.work_items.service import change_boards as board_service
from app.modules.work_items.service import change_risk as risk_service
from app.modules.work_items.service import duplicates as duplicates_service
from app.modules.work_items.service import problems as problem_service
from app.modules.work_items.service import reapproval as reapproval_service
from app.modules.work_items.service import search as search_service
from app.modules.work_items.service import settings as settings_service
from app.modules.work_items.service import work_items as service
from app.modules.work_items.service.catalogue import Catalogue, ReasonInfo
from app.modules.work_items.service.closing import MoveInput, requester_channel_states
from app.modules.work_items.service.record_copies import RecordCopyPart
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.listing import ListQuery, Page, PageResult, request_zone
from app.shared.api.ratelimit import rate_limit
from app.shared.files.service.core import FileServices
from app.shared.history import Actors, ChangeKind, HistoryEntry, Source, source_of
from app.shared.labels import strip_isolates

Responses = dict[int | str, dict[str, object]]
RESPONSES: Responses = {
    401: {"model": ProblemDetail, "description": "Not signed in."},
    403: {"model": ProblemDetail, "description": "Missing permission or licence feature."},
    404: {"model": ProblemDetail, "description": "No such record visible to you."},
}
CONFLICT: Responses = {
    409: {
        "model": ProblemDetail,
        "description": "version_conflict (who changed what), invalid_transition, record_closed, "
        "would_lose_access, already_taken or already_yours.",
    }
}


# --- schemas --------------------------------------------------------------------------------------


# REQ-AST-025: the record types that link assets (the incident and request forms, e-mail).
_WITH_ASSETS = frozenset({WorkItemTypeCode.INCIDENT, WorkItemTypeCode.SERVICE_REQUEST})


class BreachReasonIn(BaseModel):
    """Why a record's SLA was breached: one of the tenant's enabled reasons (REQ-SLA-021)."""

    model_config = ConfigDict(extra="forbid")

    reason_id: uuid.UUID


class WorkItemIn(BaseModel):
    """A new record. Group and technician need the assign permission."""

    model_config = ConfigDict(extra="forbid")

    subject: str | None = Field(
        default=None,
        max_length=SUBJECT_MAX * 2,
        description="Required, except on a service request whose item has a subject template: "
        "left out, the template fills it from the answers.",
    )
    description: str | None = Field(
        default=None, max_length=DESCRIPTION_MAX * 2, description="Rich text (HTML), sanitised."
    )
    requester_id: uuid.UUID
    on_behalf_of_id: uuid.UUID | None = None
    channel: Channel | None = Field(
        default=None, description="Only phone or walk_up may be chosen; others are set for you."
    )
    site_id: uuid.UUID | None = Field(default=None, description="Default: the requester's site.")
    department_id: uuid.UUID | None = Field(
        default=None, description="Default: the requester's department (WP-021)."
    )
    group_id: uuid.UUID | None = None
    technician_id: uuid.UUID | None = None
    asset_ids: list[uuid.UUID] | None = Field(
        default=None,
        max_length=20,
        description="Assets to link (REQ-AST-025; incidents and requests, the assets feature).",
    )
    ci_ids: list[uuid.UUID] | None = Field(
        default=None,
        max_length=50,
        description="CIs to link as the record is raised, whatever its template shows (WP-053 "
        "S5, REQ-SR-019 AC1; incidents, requests, problems, changes and releases; each one you "
        "may link). Without the cmdb feature in the plan, a create with ci_ids is refused "
        "(403 entitlement_required).",
    )
    category_id: uuid.UUID | None = None
    impact: Impact | None = None
    impact_details: str | None = Field(
        default=None, max_length=IMPACT_DETAILS_MAX * 2, description="Plain text."
    )
    notify_emails: list[str] | None = Field(
        default=None,
        max_length=40,
        description="Incidents: addresses that get public replies, never notes (20 kept at most).",
    )
    urgency: Urgency | None = None
    level: str | None = Field(default=None, max_length=40, description="A `level` list code.")
    # Problems only (WP-044a s2, REQ-PRB-005, -006); refused on other types.
    problem_type: str | None = Field(
        default=None, max_length=40, description="Problems: a `problem_type` list code."
    )
    root_cause_category: str | None = Field(
        default=None, max_length=40, description="Problems: a `root_cause` list code."
    )
    outage_started_at: datetime | None = Field(
        default=None, description="Problems: when the outage began."
    )
    outage_ended_at: datetime | None = Field(
        default=None, description="Problems: when it ended (not before it began)."
    )
    root_cause: str | None = Field(
        default=None,
        max_length=DESCRIPTION_MAX * 2,
        description="Problems: the root cause, rich text (needs problems.edit_analysis and "
        "problems.view_root_cause).",
    )
    symptoms: str | None = Field(
        default=None,
        max_length=DESCRIPTION_MAX * 2,
        description="Problems: the symptoms, rich text (needs problems.edit_analysis).",
    )
    workaround: str | None = Field(
        default=None,
        max_length=DESCRIPTION_MAX * 2,
        description="Problems: the workaround, rich text (needs problems.edit_solution).",
    )
    review_summary: str | None = Field(
        default=None,
        max_length=DESCRIPTION_MAX * 2,
        description="Problems: the review's summary (needs problems.edit_analysis).",
    )
    review_lessons: str | None = Field(
        default=None, max_length=DESCRIPTION_MAX * 2, description="Problems: lessons learned."
    )
    review_actions: str | None = Field(
        default=None, max_length=DESCRIPTION_MAX * 2, description="Problems: follow-up actions."
    )
    change_type: str | None = Field(
        default=None, max_length=40, description="Changes only: a change type code (REQ-CHG-005)."
    )
    retrospective: bool | None = Field(
        default=None,
        description=(
            "Changes only: work already done (REQ-CHG-004); needs actual_start and actual_end, "
            "both past; it enters at the review."
        ),
    )
    actual_start: datetime | None = Field(default=None, description="Changes only, retrospective.")
    actual_end: datetime | None = Field(default=None, description="Changes only, retrospective.")
    from_record_id: uuid.UUID | None = Field(
        default=None,
        description=(
            "Changes only: the incident, request, problem or release it is made from; linked "
            "as change_for on both (REQ-CHG-002)."
        ),
    )
    change_reason: str | None = Field(
        default=None, max_length=40, description="Changes only: a reason for change code."
    )
    template_id: uuid.UUID | None = Field(
        default=None, description="Default: the tenant's default template (its rules apply)."
    )
    catalog_item_id: uuid.UUID | None = Field(
        default=None, description="Service requests only, and required there (REQ-SR-001)."
    )
    answers: dict[str, Any] | None = Field(
        default=None, description="Service requests: the item form's answers by question key."
    )
    quantity: int | None = Field(
        default=None,
        ge=1,
        le=10_000,
        description="Service requests whose item asks one (REQ-SR-014; Professional): how many, "
        "up to the item's max_quantity.",
    )
    needed_by: datetime | None = Field(
        default=None,
        description="Service requests whose item asks it (REQ-SR-015): when it is needed.",
    )
    custom: dict[str, Any] | None = Field(
        default=None, description="Custom field values by key (GET /custom-fields?entity=...)."
    )
    priority: Priority | None = Field(
        default=None, description="Set by hand (needs change_priority and a reason)."
    )
    priority_reason: str | None = Field(default=None, max_length=PRIORITY_REASON_MAX)
    tags: list[str] = Field(default_factory=list, max_length=TAGS_MAX * 2)
    confirm_lose_access: bool = Field(
        default=False, description="Confirm handing it to people you cannot see records of."
    )
    keep_following: bool | None = Field(
        default=None,
        description="With confirm_lose_access: keep following it (null: tenant default, D-068).",
    )
    draft_form_key: str | None = Field(
        default=None,
        max_length=40,
        description="The form whose kept draft goes with this save (yours only; REQ-INC-019).",
    )


class WorkItemPatch(BaseModel):
    """Fields to change (only those sent). Not status, group or technician."""

    model_config = ConfigDict(extra="forbid")

    subject: str | None = Field(default=None, max_length=SUBJECT_MAX * 2)
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX * 2)
    requester_id: uuid.UUID | None = None
    on_behalf_of_id: uuid.UUID | None = None
    channel: Channel | None = None
    site_id: uuid.UUID | None = None
    department_id: uuid.UUID | None = None
    category_id: uuid.UUID | None = None
    impact: Impact | None = None
    impact_details: str | None = Field(default=None, max_length=IMPACT_DETAILS_MAX * 2)
    notify_emails: list[str] | None = Field(
        default=None,
        max_length=40,
        description="Incidents: addresses that get public replies, never notes (20 kept at most).",
    )
    urgency: Urgency | None = None
    level: str | None = Field(default=None, max_length=40)
    # Problems only (WP-044a s2, REQ-PRB-005, -006); refused on other types.
    problem_type: str | None = Field(
        default=None, max_length=40, description="Problems: a `problem_type` list code."
    )
    root_cause_category: str | None = Field(
        default=None, max_length=40, description="Problems: a `root_cause` list code."
    )
    outage_started_at: datetime | None = Field(
        default=None, description="Problems: when the outage began."
    )
    outage_ended_at: datetime | None = Field(
        default=None, description="Problems: when it ended (not before it began)."
    )
    root_cause: str | None = Field(
        default=None,
        max_length=DESCRIPTION_MAX * 2,
        description="Problems: the root cause, rich text (needs problems.edit_analysis and "
        "problems.view_root_cause).",
    )
    symptoms: str | None = Field(
        default=None,
        max_length=DESCRIPTION_MAX * 2,
        description="Problems: the symptoms, rich text (needs problems.edit_analysis).",
    )
    workaround: str | None = Field(
        default=None,
        max_length=DESCRIPTION_MAX * 2,
        description="Problems: the workaround, rich text (needs problems.edit_solution).",
    )
    review_summary: str | None = Field(
        default=None,
        max_length=DESCRIPTION_MAX * 2,
        description="Problems: the review's summary (needs problems.edit_analysis).",
    )
    review_lessons: str | None = Field(
        default=None, max_length=DESCRIPTION_MAX * 2, description="Problems: lessons learned."
    )
    review_actions: str | None = Field(
        default=None, max_length=DESCRIPTION_MAX * 2, description="Problems: follow-up actions."
    )
    custom: dict[str, Any] | None = Field(
        default=None, description="Custom values to change by key (null clears one); others kept."
    )
    priority: Priority | None = Field(
        default=None,
        description="A value sets it by hand (with a reason); null: back to the matrix.",
    )
    priority_reason: str | None = Field(default=None, max_length=PRIORITY_REASON_MAX)
    first_contact_resolution: StrictBool | None = Field(
        default=None, description="Resolved at first contact (REQ-INC-102); suggested at resolve."
    )
    edit_reason: str | None = Field(
        default=None,
        max_length=1000,
        description=(
            "Why (REQ-INC-124), kept in history. Required to edit a closed incident (with"
            " incidents.edit_closed) and for the fields the tenant names."
        ),
    )
    tags: list[str] | None = Field(default=None, max_length=TAGS_MAX * 2)
    confirm_lose_access: bool = False
    keep_following: bool | None = Field(
        default=None,
        description="With confirm_lose_access: keep following it (null: tenant default, D-068).",
    )


RESOLUTION_MAX = DESCRIPTION_MAX * 2  # rich text, like the description


class ResolutionRejectIn(BaseModel):
    """Why it is not fixed: the requester's own words, shown as a public reply."""

    model_config = ConfigDict(extra="forbid")

    comment: str = Field(max_length=RESOLUTION_MAX)


class ResolutionAnswerOut(BaseModel):
    """What the requester's answer did (requesters see no more of the record here)."""

    display_id: str
    status: str
    closed: bool = Field(description="False on confirm: a technician closes it (closure rules).")

    @classmethod
    def of(cls, answered: "resolution.Answered") -> "ResolutionAnswerOut":
        """From the service's answer."""
        return cls(
            display_id=answered.record.display_id,
            status=answered.record.status,
            closed=answered.closed,
        )


class WorkItemTransitionIn(BaseModel):
    """The reason, when the transition asks for one."""

    model_config = ConfigDict(extra="forbid")

    reason_code: str | None = Field(default=None, max_length=40)
    reason_text: str | None = Field(default=None, max_length=REASON_TEXT_MAX)
    group_id: uuid.UUID | None = Field(
        default=None,
        description="Start work on an unassigned record: which of your groups (as with Take).",
    )
    resolution: str | None = Field(
        default=None,
        max_length=RESOLUTION_MAX,
        description="Resolve: the fix, rich text (sanitised). REQ-INC-090.",
    )
    closure_code: str | None = Field(
        default=None, max_length=40, description="Close: a closure code. REQ-INC-093."
    )
    confirm_open_work: bool = Field(
        default=False,
        description="Resolve or close although work is still open (the warning was shown).",
    )


class WorkItemAssignIn(BaseModel):
    """New group and technician (either may be null). Moving between groups needs a reason."""

    model_config = ConfigDict(extra="forbid")

    group_id: uuid.UUID | None = None
    technician_id: uuid.UUID | None = None
    reason_code: str | None = Field(default=None, max_length=40)
    reason_text: str | None = Field(default=None, max_length=PRIORITY_REASON_MAX)
    confirm_lose_access: bool = Field(
        default=False, description="You confirmed it leaves your reach (D-053)."
    )
    keep_following: bool | None = Field(
        default=None,
        description="With confirm_lose_access: keep following it (null: tenant default, D-068).",
    )


class WorkItemDueDateIn(BaseModel):
    """A due date set by hand (null clears it and the SLA calculates it again), and why."""

    model_config = ConfigDict(extra="forbid")

    due_at: datetime | None = Field(description="The new due moment (UTC); null clears it.")
    reason: str = Field(min_length=1, max_length=500)


SlaKind = Literal["first_response", "resolution"]  # the targets a due date can be set on
# REQ-SLA-006: the panel also shows the update cadence (no due date by hand: it is per window).
SlaTargetKind = Literal["first_response", "resolution", "update"]
SlaState = Literal["running", "paused", "met", "breached", "stopped"]
# A target as lists show it: `warning` is a running target past its warning point.
SlaShownState = Literal["running", "warning", "paused", "met", "breached", "stopped"]
SlaMetHow = Literal["on_time", "late", "at_resolution"]
SlaReason = Literal["created", "priority_changed", "condition_changed", "policy_changed"]
SlaChosenBy = Literal["catalog_item", "conditions", "default"]


class SlaManualOut(BaseModel):
    """A due date set by hand: who, why and when (REQ-SLA-028 AC3)."""

    due_at: datetime
    by_id: uuid.UUID | None
    by_name: str | None
    reason: str | None
    at: datetime | None


SlaLevelAnchor = Literal["due", "warning"]
SlaRunState = Literal["waiting", "ran", "cancelled"]


class SlaLevelRunOut(BaseModel):
    """One escalation level of a target: when it runs; whether it waits, ran or was cancelled."""

    position: int
    anchor: SlaLevelAnchor
    offset_seconds: int = Field(description="Business seconds from the anchor; negative: before.")
    state: SlaRunState
    due_at: datetime | None = Field(description="None while waiting: held by a pause.")
    ran_at: datetime | None
    failed_actions: int = Field(description="Actions that could not be done (REQ-SLA-024 AC3).")


class SlaPauseOut(BaseModel):
    """One pause (REQ-SLA-018): its cause is the record's status code then (a label in the UI)."""

    started_at: datetime
    ended_at: datetime | None
    cause: str | None
    business_seconds: int | None = Field(description="None while it lasts.")
    calendar_seconds: int | None


class SlaTargetOut(BaseModel):
    """One target of the record's SLA (the latest round).

    Times are UTC; seconds are business seconds on the target's calendar.
    """

    kind: SlaTargetKind
    round: int
    state: SlaState
    target_seconds: int
    used_seconds: int
    paused_seconds: int
    running_since: datetime | None
    paused_since: datetime | None
    due_at: datetime | None
    warning_at: datetime | None
    met_at: datetime | None
    met_how: SlaMetHow | None
    breached_at: datetime | None
    breach_seconds: int | None
    calendar_id: uuid.UUID | None
    calendar_name: str | None
    manual: SlaManualOut | None
    warned_at: datetime | None = Field(
        default=None, description="When it reached its warning point (REQ-SLA-019)."
    )
    levels: list[SlaLevelRunOut] = Field(default_factory=list)
    pauses: list[SlaPauseOut] = Field(
        default_factory=list, description="Each pause with its cause (REQ-SLA-018 AC2)."
    )
    paused_calendar_seconds: int = Field(
        default=0, description="Calendar time paused; `paused_seconds` is business time."
    )


class WorkItemSlaOut(BaseModel):
    """The record's SLA panel (REQ-SLA-038). No policy: the record has no SLA."""

    policy_id: uuid.UUID | None
    policy_name: str | None
    reason: SlaReason | None
    applied_at: datetime | None
    targets: list[SlaTargetOut]
    may_set_due_dates: bool
    chosen_by: SlaChosenBy | None = Field(
        default=None,
        description="Which source chose the policy: the catalog item, conditions or the default"
        " (REQ-SLA-008).",
    )
    policy_version: int | None = Field(
        default=None, description="The policy version the clocks run on (REQ-SLA-031 AC3)."
    )

    @classmethod
    def of(cls, panel: service.SlaPanel) -> "WorkItemSlaOut":
        """The panel as the API returns it."""
        view = panel.sla
        return cls(
            policy_id=view.policy_id,
            policy_name=view.policy_name,
            reason=cast("SlaReason | None", view.reason),
            applied_at=view.applied_at,
            chosen_by=cast("SlaChosenBy | None", view.chosen_by),
            policy_version=view.policy_version,
            may_set_due_dates=panel.may_set_due_dates,
            targets=[
                SlaTargetOut(
                    kind=cast("SlaTargetKind", t.kind),
                    round=t.round,
                    state=cast("SlaState", t.state),
                    target_seconds=t.target_seconds,
                    used_seconds=t.used_seconds,
                    paused_seconds=t.paused_seconds,
                    running_since=t.running_since,
                    paused_since=t.paused_since,
                    due_at=t.due_at,
                    warning_at=t.warning_at,
                    met_at=t.met_at,
                    met_how=cast("SlaMetHow | None", t.met_how),
                    breached_at=t.breached_at,
                    breach_seconds=t.breach_seconds,
                    calendar_id=t.calendar_id,
                    calendar_name=t.calendar_name,
                    manual=SlaManualOut(
                        due_at=t.manual_due_at,
                        by_id=t.manual_by,
                        by_name=panel.names.get(str(t.manual_by)) if t.manual_by else None,
                        reason=t.manual_reason,
                        at=t.manual_at,
                    )
                    if t.manual_due_at is not None
                    else None,
                    warned_at=t.warned_at,
                    levels=[
                        SlaLevelRunOut(
                            position=lv.position,
                            anchor=cast("SlaLevelAnchor", lv.anchor),
                            offset_seconds=lv.offset_seconds,
                            state=cast("SlaRunState", lv.state),
                            due_at=lv.due_at,
                            ran_at=lv.ran_at,
                            failed_actions=lv.failed_actions,
                        )
                        for lv in t.levels
                    ],
                    pauses=[
                        SlaPauseOut(
                            started_at=p.started_at,
                            ended_at=p.ended_at,
                            cause=p.cause,
                            business_seconds=p.business_seconds,
                            calendar_seconds=p.calendar_seconds,
                        )
                        for p in t.pauses
                    ],
                    paused_calendar_seconds=t.paused_calendar_seconds,
                )
                for t in view.targets
            ],
        )


class WorkItemTakeIn(BaseModel):
    """Which of your groups, when it has none and you are in several."""

    model_config = ConfigDict(extra="forbid")

    group_id: uuid.UUID | None = None


_people = people_out


# --- explain and test an assignment (REQ-ASG-015) ----------------------------------------------


class AssignmentTestIn(BaseModel):
    """Sample values a new record would have: the fields rules and routing read."""

    model_config = ConfigDict(extra="forbid")

    values: dict[str, Any] = Field(
        default_factory=dict,
        description="subject, requester_id, site_id, category_id, priority, group_id ... and "
        "custom.<key>; unknown names are refused.",
    )


class RuleCheckOut(BaseModel):
    """One routing rule looked at, in order."""

    rule_id: uuid.UUID
    outcome: Literal["matched", "no_match", "site_mismatch", "kept_group"]


class CandidateOut(BaseModel):
    """One group member and why they were or were not picked (IDs and counts only)."""

    user_id: uuid.UUID
    outcome: Literal["picked", "away", "at_cap", "not_this_turn", "higher_load"]
    load: int = Field(description="Weighted open load (P1 counts 4 ... P4 counts 1).")
    open_count: int


class AssignmentTestOut(BaseModel):
    """What creating a record with these values would route and assign. Nothing was saved."""

    rules_set: list[str] = Field(description="Fields the business rules would set.")
    routing_reason: str | None = Field(
        description="rule, entry, category, site or fallback; null: no group set by routing."
    )
    routing_rule_id: uuid.UUID | None
    routing_rule: str | None
    rules_checked: list[RuleCheckOut]
    group_id: uuid.UUID | None
    assignment_skipped: str | None = Field(
        description="Why auto-assignment would not run (assignment_off, not_for_type, ...)."
    )
    method: str | None
    assignment_reason: str | None = Field(
        description="assigned, nobody_available, all_at_cap or no_members."
    )
    technician_id: uuid.UUID | None
    load_cap: int | None
    candidates: list[CandidateOut]
    people: dict[str, PersonOut]


class WorkItemActionStateOut(BaseModel):
    """An action as you may use it now. Disabled ones carry a reason code (labelled)."""

    action: str
    allowed: bool
    reason: str | None = None
    reason_mode: ReasonMode = ReasonMode.NONE
    reason_list: ReasonList | None = None
    confirmation: dict[str, str] | None = Field(
        default=None, description="Asked before the move runs, per language (en, ar, ur)."
    )
    allowed_for: "AllowedForOut | None" = Field(
        default=None, description="Refused as not_for_you: who may run it (QA WP-029 C2)."
    )
    missing: list[str] = Field(
        default_factory=list,
        description="Resolve and close: record fields the closure rules still need (REQ-INC-094).",
    )


class RoleNameOut(BaseModel):
    """A role: system roles are labelled by key, other roles shown by name."""

    key: str
    name: str
    system: bool


class AllowedForOut(BaseModel):
    """Who a transition is limited to: roles, group names, people on the record (codes)."""

    roles: list[RoleNameOut]
    groups: list[str]
    relatives: list[str]


class AnalysisChangeOut(BaseModel):
    """The last change of one analysis field (REQ-PRB-030)."""

    field: str = Field(description="`root_cause` or `symptoms`.")
    changed_by: uuid.UUID | None = Field(description="Null when the system changed it.")
    changed_at: datetime


class AnswerNamesOut(BaseModel):
    """The records a request's lookup answers chose, by ID (WP-047b S2c)."""

    names: dict[str, str | None] = Field(
        description="Each chosen record's name; null: you may not see it (or it is gone)."
    )


class WorkItemOut(BaseModel):
    """A work item as staff see it."""

    id: uuid.UUID
    type: str
    display_id: str
    subject: str
    description: str | None
    requester_id: uuid.UUID
    on_behalf_of_id: uuid.UUID | None
    channel: Channel
    site_id: uuid.UUID | None
    department_id: uuid.UUID | None
    desk_id: uuid.UUID
    group_id: uuid.UUID | None
    technician_id: uuid.UUID | None
    category_id: uuid.UUID | None
    impact: Impact | None
    impact_details: str | None
    notify_emails: list[str] = Field(
        default_factory=list, description="People kept informed by e-mail (REQ-INC-066)."
    )
    urgency: Urgency | None
    priority: Priority
    priority_source: PrioritySource
    level: str | None = Field(description="A `level` list code (may be a retired one).")
    # Problems (WP-044a s2); null on other types.
    problem_type: str | None = None
    root_cause_category: str | None = None
    outage_started_at: datetime | None = None
    outage_ended_at: datetime | None = None
    root_cause: str | None = Field(
        default=None, description="Problems: null when root_cause_hidden (D-140 Q7)."
    )
    root_cause_hidden: bool = Field(
        default=False, description="Problems: you may not read the root cause."
    )
    symptoms: str | None = None
    workaround: str | None = None
    review_summary: str | None = None
    review_lessons: str | None = None
    review_actions: str | None = None
    review_required: bool = Field(
        default=False, description="Problems: closing needs the review summary (REQ-PRB-053)."
    )
    known_error_at: datetime | None = Field(
        default=None, description="Problems: when it was marked a known error."
    )
    accepted_at: datetime | None = Field(
        default=None, description="Problems: a known error accepted without a fix (approved)."
    )
    accept_review_at: datetime | None = Field(
        default=None, description="Problems: when the accepted known error is looked at again."
    )
    known_error_retired_at: datetime | None = Field(
        default=None, description="Problems: when the known error was retired (a permanent fix)."
    )
    analysis_changes: list[AnalysisChangeOut] = Field(
        default_factory=list,
        description="Problems: who last changed each analysis field you may read, and when.",
    )
    template_id: uuid.UUID | None = Field(description="The template it was created from.")
    lifecycle: str = Field(
        default=STANDARD_LIFECYCLE,
        description="The transition set it follows, from its template (WP-044a; REQ-PRB-025).",
    )
    status_before_pause: str | None = Field(
        default=None, description="On hold: the status it resumes to (problems, Appendix A)."
    )
    catalog_item_id: uuid.UUID | None = Field(
        default=None, description="Service requests: the item it was raised from."
    )
    answers: dict[str, Any] = Field(
        default_factory=dict, description="Service requests: the item form's answers."
    )
    approval_status: ApprovalStatus | None = Field(
        default=None, description="Service requests: not needed, pending, approved ..."
    )
    quantity: int | None = Field(
        default=None, description="Service requests: how many (null: one; REQ-SR-014)."
    )
    needed_by: datetime | None = Field(
        default=None, description="Service requests: when the requester needs it (REQ-SR-015)."
    )
    expected_delivery_at: datetime | None = Field(
        default=None,
        description="Service requests: when it should be delivered, from the item's SLA; "
        "worked out again when approval completes (REQ-SR-015).",
    )
    needed_earlier: bool = Field(
        default=False,
        description="Service requests: needed before the expected delivery (REQ-SR-015 AC2).",
    )
    # WP-047b S1: money in base currency (D-164), null when the reader may not see it (D-184).
    estimated_cost: Decimal | None = Field(
        default=None, description="Service requests: price x quantity, taken at submission."
    )
    estimate_period: str | None = Field(default=None, description="once, month or year.")
    approved_estimate: Decimal | None = Field(
        default=None,
        description="Service requests: the estimate as approved, what fulfilment charges (D-189).",
    )
    approved_estimate_period: str | None = Field(default=None, description="once, month or year.")
    charged_amount: Decimal | None = Field(
        default=None, description="Service requests: what fulfilment charged (view_costs)."
    )
    charge_department_id: uuid.UUID | None = None
    charge_department_name: str | None = Field(
        default=None,
        description=(
            "Service requests: the charged department's name, read live; withheld with the ID"
            " (view_costs). A removed department keeps its name; null only for an unknown ID."
            " No `departments.view` needed."
        ),
    )
    charge_cost_centre: str | None = None
    charged_at: datetime | None = None
    custom: dict[str, Any] = Field(description="Custom field values by key (WP-026).")
    stage: str | None = Field(
        default=None, description="Staged types (releases): the stage it is in (ADR-041)."
    )
    stage_path: str | None = Field(
        default=None, description="Staged types: the path of stages it follows."
    )
    status: str
    status_category: StatusCategory
    status_reason_code: str | None
    status_reason_text: str | None
    status_changed_at: datetime
    tags: list[str]
    first_assigned_at: datetime | None
    first_responded_at: datetime | None
    resolved_at: datetime | None
    closed_at: datetime | None
    last_reopened_at: datetime | None
    reopen_count: int
    resolution: str | None = Field(description="The fix, sanitised rich text (REQ-INC-090).")
    first_contact_resolution: bool | None = Field(
        default=None,
        description="Resolved at first contact (REQ-INC-102): suggested at resolve, confirmed or"
        " changed by the technician; null until resolved.",
    )
    major: bool = Field(default=False, description="Declared a major incident (REQ-INC-141).")
    major_declared_at: datetime | None = Field(default=None, description="When it was declared.")
    major_declared_by: uuid.UUID | None = Field(default=None, description="Who declared it.")
    major_reason: str | None = Field(
        default=None, description="Why it was declared major (staff who may see the record)."
    )
    closure_code: str | None = Field(description="A closure_code pick-list code (REQ-INC-093).")
    resolution_notified_at: datetime | None = Field(
        description="When the requester was told of the resolution; auto-close counts from it."
    )
    follows_id: uuid.UUID | None = Field(
        description="The earlier record a requester's late reply followed (REQ-INC-098)."
    )
    reassignment_count: int
    paused_seconds: int
    paused_since: datetime | None
    sla_policy_id: uuid.UUID | None = Field(description="Null: no SLA applies (REQ-INC-011).")
    first_response_due_at: datetime | None
    resolution_due_at: datetime | None
    first_response_sla_state: SlaShownState | None = Field(
        default=None, description="Where the response target stands (`warning`: past its point)."
    )
    resolution_sla_state: SlaShownState | None = None
    first_response_breached: bool = Field(default=False, description="Ever breached (stays).")
    resolution_breached: bool = False
    sla_paused_seconds: int = Field(
        default=0, description="Working time paused on the SLA (REQ-SLA-018); 0 without one."
    )
    # REQ-SLA-006: the update cadence's current window and whether any window was missed.
    update_due_at: datetime | None = None
    update_sla_state: SlaShownState | None = None
    update_breached: bool = Field(default=False, description="Any update window missed (stays).")
    last_public_update_at: datetime | None = Field(
        default=None, description="A staff member's last public reply or public note."
    )
    created_at: datetime
    created_by: uuid.UUID | None
    updated_at: datetime
    updated_by: uuid.UUID | None
    version: int = Field(description="Send it back as If-Match (the ETag) to change it.")
    actions: list[WorkItemActionStateOut] = Field(
        description="Status actions, always in the same order."
    )
    operations: list[WorkItemActionStateOut] = Field(
        description="edit, assign, take, change_priority, delete (problems: edit_analysis): "
        "whether you may, and why not."
    )
    history_count: int
    people: dict[str, PersonOut] = Field(description="The people on the record, by user ID.")
    visible: bool = Field(
        default=True, description="False right after you handed it away (D-053): no more access."
    )
    conversation_actions: list[WorkItemActionStateOut] = Field(
        description="add_note, reply, manage_followers: whether you may, and why not."
    )
    following: bool = Field(description="You follow this record.")
    conversation_count: int = Field(description="Replies and notes.")
    hidden_fields: list[str] = Field(
        default_factory=list,
        description="Fields not shown to you (null here); custom ones as custom.<key> (ADR-047).",
    )
    masked_fields: list[str] = Field(
        default_factory=list,
        description="Fields shown to you as masked (null here, shown as masked; ADR-047).",
    )
    read_only_fields: list[str] = Field(
        default_factory=list,
        description=(
            "Fields you may not change (ADR-047): every restricted field, hidden and masked"
            " ones included; custom ones as custom.<key>."
        ),
    )
    unreadable_fields: list[str] = Field(
        default_factory=list,
        description=(
            "Custom fields whose value is sealed at rest and did not open (WP-057, ADR-050):"
            " shown as unreadable, never as empty; as custom.<key>."
        ),
    )

    @classmethod
    def of(cls, view: service.WorkItemView) -> "WorkItemOut":
        """From the service view: withheld fields null, their custom values left out (ADR-047)."""
        r = view.record
        withheld = view.hidden | view.masked
        values: dict[str, Any] = {
            name: None if name in withheld else getattr(r, name) for name in _RECORD_FIELDS
        }
        # Opened and stripped by the service (custom_values.visible_custom, WP-057 S3b-2); a view
        # built without it shows no custom values rather than raw stored ones.
        values["custom"] = view.custom if view.custom is not None else {}
        # Not a column: the service read it live, and withholds it with the charge-back (D-184).
        named = not withheld & {"charge_department_id", "charge_department_name"}
        values["charge_department_name"] = view.charge_department_name if named else None
        values["needed_earlier"] = sr_rules.needed_earlier(
            values.get("needed_by"), values.get("expected_delivery_at")
        )
        return cls(
            **values,
            hidden_fields=sorted(view.hidden),
            masked_fields=sorted(view.masked),
            read_only_fields=sorted(view.read_only),
            unreadable_fields=sorted(f"custom.{k}" for k in view.unreadable),
            root_cause=None if "root_cause" in withheld else r.root_cause,
            root_cause_hidden="root_cause" in view.hidden,
            review_required=view.review_required,
            analysis_changes=[
                AnalysisChangeOut(
                    field=c.field,
                    changed_by=None if c.actor_id is None else uuid.UUID(c.actor_id),
                    changed_at=c.at,
                )
                for c in view.analysis_changes
            ],
            actions=[_state(a) for a in view.actions],
            operations=[_state(a) for a in view.operations],
            history_count=view.history_count,
            people=_people(view.names),
            visible=view.visible,
            conversation_actions=[_state(a) for a in view.conversation],
            following=view.following,
            conversation_count=view.conversation_count,
        )


_RECORD_FIELDS = (
    "first_contact_resolution",
    "major",  # WP-046b S4 (REQ-INC-141)
    "major_declared_at",
    "major_declared_by",
    "major_reason",
    "catalog_item_id",
    "answers",
    "approval_status",
    "quantity",  # WP-047a S1 (REQ-SR-014, -015)
    "needed_by",
    "expected_delivery_at",
    # WP-047b S1 (D-184, REQ-CAT-021): withheld by the service when the reader may not see money.
    "estimated_cost",
    "estimate_period",
    "approved_estimate",  # D-189
    "approved_estimate_period",
    "charged_amount",
    "charge_department_id",
    "charge_cost_centre",
    "charged_at",
    "id",
    "type",
    "display_id",
    "subject",
    "description",
    "requester_id",
    "on_behalf_of_id",
    "channel",
    "site_id",
    "department_id",
    "desk_id",
    "group_id",
    "technician_id",
    "category_id",
    "impact",
    "impact_details",
    "notify_emails",
    "urgency",
    "priority",
    "priority_source",
    "level",
    "problem_type",
    "root_cause_category",
    "outage_started_at",
    "outage_ended_at",
    "symptoms",
    "workaround",
    "review_summary",
    "review_lessons",
    "review_actions",
    "known_error_at",
    "known_error_retired_at",
    "accepted_at",
    "accept_review_at",
    "template_id",
    "lifecycle",
    "status_before_pause",
    "custom",
    "stage",
    "stage_path",
    "status",
    "status_category",
    "status_reason_code",
    "status_reason_text",
    "status_changed_at",
    "tags",
    "first_assigned_at",
    "first_responded_at",
    "resolved_at",
    "closed_at",
    "last_reopened_at",
    "reopen_count",
    "resolution",
    "closure_code",
    "resolution_notified_at",
    "follows_id",
    "reassignment_count",
    "paused_seconds",
    "paused_since",
    "sla_policy_id",
    "first_response_due_at",
    "resolution_due_at",
    "first_response_sla_state",
    "resolution_sla_state",
    "first_response_breached",
    "resolution_breached",
    "sla_paused_seconds",
    "update_due_at",
    "update_sla_state",
    "update_breached",
    "last_public_update_at",
    "created_at",
    "created_by",
    "updated_at",
    "updated_by",
    "version",
)


def _state(a: service.ActionState) -> WorkItemActionStateOut:
    return WorkItemActionStateOut(
        action=a.action,
        allowed=a.allowed,
        reason=a.reason,
        reason_mode=ReasonMode(a.reason_mode),
        reason_list=ReasonList(a.reason_list) if a.reason_list else None,
        confirmation=dict(a.confirmation) if a.confirmation else None,
        allowed_for=None
        if a.allowed_for is None
        else AllowedForOut(
            roles=[
                RoleNameOut(key=r.key, name=r.name, system=r.system) for r in a.allowed_for.roles
            ],
            groups=a.allowed_for.groups,
            relatives=a.allowed_for.relatives,
        ),
        missing=list(a.missing),
    )


class WorkItemListItem(BaseModel):
    """One row of a list."""

    id: uuid.UUID
    display_id: str
    subject: str
    catalog_item_id: uuid.UUID | None = Field(
        default=None, description="Service requests: the item it was raised from."
    )
    approval_status: ApprovalStatus | None = Field(
        default=None, description="Service requests: the approval (REQ-SR-009)."
    )
    requester_id: uuid.UUID
    technician_id: uuid.UUID | None
    group_id: uuid.UUID | None
    site_id: uuid.UUID | None
    category_id: uuid.UUID | None
    priority: Priority
    priority_source: PrioritySource
    level: str | None
    major: bool = Field(default=False, description="A major incident: the marker (REQ-INC-141).")
    stage: str | None = Field(default=None, description="Staged types: the current stage.")
    stage_path: str | None = Field(
        default=None, description="Staged types: the path (releases: `emergency` is the flag)."
    )
    status: str
    status_category: StatusCategory
    status_reason_code: str | None
    channel: Channel
    tags: list[str]
    sla_policy_id: uuid.UUID | None
    first_response_due_at: datetime | None
    resolution_due_at: datetime | None
    first_response_sla_state: SlaShownState | None = None
    resolution_sla_state: SlaShownState | None = None
    first_response_breached: bool = False
    resolution_breached: bool = False
    sla_paused_seconds: int = Field(
        default=0, description="Working time paused on the SLA (REQ-SLA-018); 0 without one."
    )
    # REQ-SLA-006: the update cadence's current window and whether any window was missed.
    update_due_at: datetime | None = None
    update_sla_state: SlaShownState | None = None
    update_breached: bool = Field(default=False, description="Any update window missed (stays).")
    last_public_update_at: datetime | None = Field(
        default=None, description="A staff member's last public reply or public note."
    )
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None
    version: int
    # More columns the list can show (WP-020d, REQ-INC-104), custom fields included.
    impact: Impact | None
    urgency: Urgency | None
    department_id: uuid.UUID | None
    closure_code: str | None
    reopen_count: int
    status_changed_at: datetime | None
    first_responded_at: datetime | None
    resolved_at: datetime | None
    closed_at: datetime | None
    custom: dict[str, Any] = Field(default_factory=dict, description="Custom values by key.")
    hidden_fields: list[str] = Field(
        default_factory=list, description="Fields not shown to you (ADR-047): custom.<key>."
    )
    masked_fields: list[str] = Field(
        default_factory=list, description="Fields shown to you as masked (ADR-047)."
    )
    unreadable_fields: list[str] = Field(
        default_factory=list,
        description="Sealed custom values that did not open (WP-057, ADR-050): custom.<key>.",
    )


class ListChangeFactsOut(BaseModel):
    """A change's type and risk for its list row (REQ-CHG-098)."""

    change_type: str | None
    risk: RiskLevel | None


class ListReleaseFactsOut(BaseModel):
    """A release's own columns for its list row (REQ-REL-055)."""

    release_type: str | None
    release_version: str | None
    scheduled_end: datetime | None
    release_manager_id: uuid.UUID | None
    release_engineer_id: uuid.UUID | None
    tasks_done: int
    tasks_total: int = Field(description="Its tasks, canceled ones not counted.")


class WorkItemPage(Page[WorkItemListItem]):
    """One page of a list, with the display names of the people on it."""

    people: dict[str, PersonOut] = Field(default_factory=dict)
    changes: dict[str, ListChangeFactsOut] = Field(
        default_factory=dict,
        description="Changes only: each row's type and risk (the effective one), by record ID.",
    )
    releases: dict[str, ListReleaseFactsOut] = Field(
        default_factory=dict,
        description="Releases only: each row's own columns, by record ID.",
    )
    unread: list[uuid.UUID] = Field(
        default_factory=list,
        description="The rows changed by someone else since you last opened them (REQ-INC-115).",
    )


class CausingProblemOut(BaseModel):
    """An incident's causing problem, narrowly (WP-044c D14; REQ-PRB-071, Q7)."""

    id: uuid.UUID
    display_id: str
    subject: str
    status: str = Field(description="The problem's status code (labelled by the UI).")
    known_error: bool
    workaround: str | None = Field(description="Rich text (sanitised), what to do meanwhile.")
    target_at: datetime | None = Field(description="When the problem should be solved by.")
    may_open: bool = Field(description="Whether you may open the problem itself.")

    @classmethod
    def of(cls, view: "problem_service.CausingView") -> "CausingProblemOut":
        """From the service's view."""
        return cls(
            id=view.id,
            display_id=view.display_id,
            subject=view.subject,
            status=view.status,
            known_error=view.known_error,
            workaround=view.workaround,
            target_at=view.target_at,
            may_open=view.may_open,
        )


class WorkItemSearchOut(BaseModel):
    """Search results, best first, with the people on them (name and email)."""

    items: list[WorkItemListItem]
    people: dict[str, PersonOut] = Field(default_factory=dict)


class DuplicatesQuery(BaseModel):
    """A draft incident, to look for possible duplicates of (REQ-INC-022)."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(max_length=250)
    description: str | None = Field(default=None, max_length=4000)
    requester_id: uuid.UUID | None = None
    exclude: uuid.UUID | None = None


class DuplicateOut(BaseModel):
    """An open incident that may be the same issue (REQ-INC-022)."""

    item: WorkItemListItem
    # 0 to about 1.2: similarity, plus a weight for the same requester within the hour.
    score: float
    reasons: list[Literal["similar_meaning", "similar_subject", "same_requester"]]


class DuplicatesOut(BaseModel):
    """Possible duplicates of a draft, best first, and how they were found (D-134)."""

    items: list[DuplicateOut]
    # "meaning": AI embeddings (AI on); "text": subject similarity, no model (AI off).
    method: Literal["meaning", "text"]
    people: dict[str, PersonOut] = Field(default_factory=dict)


class WorkItemViewCountOut(BaseModel):
    """A built-in view and how many records you see in it (capped)."""

    view: str
    count: int
    capped: bool = Field(description="True: more than `count`.")


class WorkItemAssigneeOut(BaseModel):
    """Someone who can be assigned, with their open load."""

    id: uuid.UUID
    display_name: str
    email: str = Field(description="Second line in pickers: two people may share a name.")
    open_count: int
    group_ids: list[uuid.UUID] = Field(
        default_factory=list,
        description="Their groups: someone outside the record's group is assigned by moving "
        "the record to one of these in the same request (D-154a).",
    )


class WorkItemStatusOut(BaseModel):
    """One status of the tenant's life cycle."""

    code: str
    category: StatusCategory
    colour: str
    labels: dict[str, str] | None = Field(description="Admin overrides; null: shipped labels.")
    system: bool
    disabled: bool
    resume_on_requester_reply: bool = Field(
        default=False,
        description="A requester reply moves a record in this paused status to in progress.",
    )


class WorkItemClosureOut(BaseModel):
    """Closing rules (WP-020f; REQ-INC-094..098)."""

    resolve_requires: list[str] = Field(description="Fields required before resolving.")
    close_requires: list[str] = Field(description="Fields required before closing.")
    open_work: dict[str, str] = Field(
        description="Open work kind -> warn or block (defaults for kinds not listed)."
    )
    complete_open_work: bool
    auto_close_days: int | None = Field(description="Business days; null: off.")
    reopen_window_days: int
    task_owner_access: bool = Field(
        description="A task's owner may work on it without access to the record (D-112)."
    )
    worklog_block_closed: bool = Field(
        default=False, description="No worklog on a closed record (REQ-INC-070)."
    )
    worklog_count_nonworking: bool = Field(
        default=True, description="Non-working hours count in worklogs and time (REQ-INC-070)."
    )
    timer_auto_start: bool = Field(
        default=False, description="Opening a record you own starts your timer, once."
    )
    task_dependency_mode: Literal["block", "warn"] = Field(
        default="block",
        description="An open predecessor refuses a task's start or completion, or only warns.",
    )
    checklist_item_max: int = Field(
        default=100, description="Checklist items per record, all its checklists (1 to 1000)."
    )
    copy_limit: int = Field(
        default=20, description="How many copies one request may make (1 to 100)."
    )
    # WP-046b S1 (0169): REQ-INC-101, -124, -102.
    closed_edit_locked: bool = Field(
        default=False,
        description="Closed records locked fully: no one edits their fields (PUT .../lock).",
    )
    edit_reason_fields: list[str] = Field(
        default_factory=list, description="Fields whose change needs a reason (REQ-INC-124)."
    )
    first_contact_minutes: int = Field(
        default=30,
        description="Resolved by its creator this soon, never reassigned: first contact (0-1440).",
    )
    requester_channels: list[str] = Field(
        description="Channels that reach this tenant's requesters now; auto-close needs one."
    )
    requester_channel_states: list["RequesterChannelOut"] = Field(
        description="Every channel that can tell requesters, and why one does not reach now."
    )


class RequesterChannelOut(BaseModel):
    """A channel that can tell requesters, for this tenant now."""

    channel: str
    reason: str | None = Field(description="Null: it reaches; else why not (a labelled code).")


class WorkItemBoardColumnOut(BaseModel):
    """One board column (REQ-INC-111): its key, and how many records you see in it."""

    key: str | None = Field(description="A status, priority, person or group ID; null: none.")
    count: int


class CancellationRequestOut(BaseModel):
    """A requester's waiting ask to cancel (WP-046b S5): the reason is theirs, for the decider."""

    id: uuid.UUID
    reason: str
    requested_by: uuid.UUID
    asked_at: datetime
    may_decide: bool
    # Who decides it now: assignee, group, managers, or none (nobody can yet; it stays open).
    deciders: CancellationDeciders


class CancellationDecisionIn(BaseModel):
    """Approve or decline a requester's ask to cancel (WP-046b S5; REQ-INC-148)."""

    model_config = ConfigDict(extra="forbid")

    approve: bool
    note: str | None = Field(
        default=None, max_length=2000, description="Required to decline: why, for the requester."
    )
    reason_code: str | None = Field(
        default=None, max_length=40, description="When the cancel's reason list asks for a code."
    )


class WorkItemTransitionOut(BaseModel):
    """One allowed move."""

    from_status: str
    action: WorkItemAction
    to_status: str | None = Field(description="Null: back to the status before canceling.")
    reason_mode: ReasonMode
    reason_list: ReasonList | None
    lifecycle: str = Field(
        default=STANDARD_LIFECYCLE,
        description="The transition set: `standard`, or one a template chooses (WP-044a).",
    )


class WorkItemScaleValueOut(BaseModel):
    """One impact, urgency or priority value."""

    scale: Scale
    code: str
    rank: int
    colour: str | None
    labels: dict[str, str] | None


class WorkItemReasonOut(BaseModel):
    """One reason of a pick list (retired ones included, marked: they still label records)."""

    list: ReasonList
    code: str
    labels: dict[str, str] | None
    sort_order: int = 0
    colour: str | None = None
    disabled: bool = False


class WorkItemListValueOut(BaseModel):
    """One value of a level or closure-code list (retired ones included, marked)."""

    code: str
    labels: dict[str, str] | None = Field(description="Null: labelled by the UI from the code.")
    sort_order: int
    colour: str | None
    disabled: bool
    attributes: dict[str, Any] | None = Field(
        default=None,
        description="A value's own settings (a release type's default template, risk).",
    )


class WorkItemMatrixCellOut(BaseModel):
    """impact x urgency → priority."""

    impact: Impact
    urgency: Urgency
    priority: Priority


# Pick lists every type has: the reason lists, levels and closure codes.
SHARED_LISTS = frozenset({*REASON_LISTS, PickList.LEVEL, PickList.CLOSURE_CODE})


def _value(v: ReasonInfo) -> WorkItemListValueOut:
    return WorkItemListValueOut(
        code=v.code,
        labels=v.labels,
        sort_order=v.sort_order,
        colour=v.colour,
        disabled=v.disabled,
        attributes=dict(v.attributes) if v.attributes else None,
    )


class ReapprovalPolicyIO(BaseModel):
    """What an edit to an approved change does, per watched value (REQ-CHG-053)."""

    model_config = ConfigDict(extra="forbid")

    on_change: dict[Watched, OnChange] = Field(
        default_factory=dict, description="window, risk, plans: restart, notify or ignore."
    )
    tolerance_minutes: int = Field(
        default=60, ge=0, le=10_080, description="A window moved by more than this restarts."
    )


class WorkItemCatalogueOut(BaseModel):
    """The tenant's configuration of this type (for forms, filters and labels)."""

    prefix: str
    default_priority: Priority
    default_impact: Impact | None = Field(description="What the create form starts with.")
    default_urgency: Urgency | None = Field(description="What the create form starts with.")
    auto_status_on_assign: bool
    keep_following_on_handover: bool = Field(
        description="Hand-over dialog: 'keep following' starts ticked (D-068)."
    )
    on_behalf_scope: OnBehalfScope = Field(
        default=OnBehalfScope.SAME_DEPARTMENT,
        description="Whom a requester may raise a record for (REQ-SR-011).",
    )
    approvals_hidden_from_requesters: bool = Field(
        default=False,
        description="Requesters see only 'awaiting approval', no names or comments (REQ-SR-024).",
    )
    approvals_require_sign_in: bool = Field(
        default=False,
        description="Deprecated, no longer read (D-244): every e-mailed approval link asks for "
        "sign-in, except on a catalogue item marked link-only. Kept for API compatibility.",
    )
    auto_approve_earlier: bool = Field(
        default=False,
        description="Requests: someone who approved an earlier stage is not asked again "
        "(REQ-SR-033; off; an item's own setting overrides it). Professional.",
    )
    approval_reminder_after_days: int = Field(
        default=2,
        description="Requests: a pending approver's first reminder after this many working "
        "days (REQ-SR-034; 1-30).",
    )
    approval_reminder_count: int = Field(
        default=3,
        description="Requests: reminders sent, one a working day; after the last the stage "
        "escalates (REQ-SR-034; 0-10).",
    )
    approval_reminder_minute: int = Field(
        default=600,
        description="Requests: the time of day reminders go out, in minutes after midnight in "
        "the approver's time zone (REQ-SR-034; 600 = 10:00).",
    )
    portal_show_due_time: bool = Field(
        default=False,
        deprecated=True,
        description="Deprecated (D-241): requesters always see the expected resolution time. "
        "Kept as saved; it no longer changes anything.",
    )
    requester_cancel: RequesterCancel = Field(
        default=RequesterCancel.OFF,
        description="Requesters cancel their own record: off, directly or by asking (INC-148).",
    )
    requester_edit_fields: list[str] = Field(
        default_factory=list,
        description="Fields a requester may still edit after submitting; none: read-only.",
    )
    first_task_starts_work: bool = Field(
        default=True,
        description="Requests: ticking the first fulfilment task moves a New or Assigned request "
        "to In progress, when ticked by its technician or group (D-154c).",
    )
    mail_commands: bool = Field(
        default=False,
        description="Incidents: commands at the top of a mail (priority = p1) are applied, as the"
        " sender, when the mailbox's trusted server vouched for them (REQ-INC-025). Off.",
    )
    mail_command_fields: list[CommandField] = Field(
        default_factory=list, description="Incidents: the fields a mail may set."
    )
    cc_from_first_mail: bool = Field(
        default=True,
        description="Incidents: the first mail's Cc join the people kept informed (REQ-INC-066).",
    )
    first_response_on: list[FirstResponseAction] = Field(
        description="Which actions stamp the first response (REQ-INC-065)."
    )
    review_required_priorities: list[Priority] = Field(
        default_factory=list,
        description="Problems: priorities that need a review before closing (major ones always).",
    )
    segregation_strict: bool = Field(
        default=False,
        description="Changes: implementing groups' members may not approve either (REQ-CHG-039).",
    )
    outside_maintenance_blocks: bool = Field(
        default=False,
        description="Changes: outside every maintenance window blocks instead of warns (D-156).",
    )
    open_stage_tasks_block: bool = Field(
        default=True,
        description="Releases: a stage with open tasks cannot be left (REQ-REL-048).",
    )
    cab_every_match: bool = Field(
        default=False,
        description="Changes: every board the mapping matches reviews, not only the first.",
    )
    reapproval: ReapprovalPolicyIO | None = Field(
        default=None,
        description="Changes: edits to an approved change (REQ-CHG-053); null: shipped.",
    )
    version: int
    statuses: list[WorkItemStatusOut]
    actions: list[WorkItemAction] = Field(description="User actions in their fixed order.")
    transitions: list[WorkItemTransitionOut]
    scales: list[WorkItemScaleValueOut]
    matrix: list[WorkItemMatrixCellOut]
    reasons: list[WorkItemReasonOut]
    levels: list[WorkItemListValueOut] = Field(description="Support levels (REQ-INC-007).")
    closure_codes: list[WorkItemListValueOut] = Field(description="REQ-INC-093.")
    problem_types: list[WorkItemListValueOut] = Field(
        default_factory=list, description="Problems: the problem type list (WP-044a)."
    )
    root_causes: list[WorkItemListValueOut] = Field(
        default_factory=list, description="Problems: the root cause category list (WP-044a)."
    )
    own_lists: dict[str, list[WorkItemListValueOut]] = Field(
        default_factory=dict,
        description="The type's own pick lists (releases: release_type, release_reason).",
    )
    closure: WorkItemClosureOut
    next_number: int = Field(description="The display number the next record gets.")

    @classmethod
    async def of(cls, session: AsyncSession, cat: Catalogue) -> "WorkItemCatalogueOut":
        """From the loaded catalogue and the tenant's requester channels (BUG-02)."""
        channels = await requester_channel_states(session)
        return cls(
            prefix=cat.prefix,
            default_priority=Priority(cat.default_priority),
            default_impact=None if cat.default_impact is None else Impact(cat.default_impact),
            default_urgency=None if cat.default_urgency is None else Urgency(cat.default_urgency),
            auto_status_on_assign=cat.auto_status_on_assign,
            keep_following_on_handover=cat.keep_following_on_handover,
            on_behalf_scope=OnBehalfScope(cat.on_behalf_scope),
            approvals_hidden_from_requesters=cat.approvals_hidden_from_requesters,
            approvals_require_sign_in=cat.approvals_require_sign_in,
            auto_approve_earlier=cat.auto_approve_earlier,
            approval_reminder_after_days=cat.approval_reminder_after_days,
            approval_reminder_count=cat.approval_reminder_count,
            approval_reminder_minute=cat.approval_reminder_minute,
            portal_show_due_time=cat.portal_show_due_time,
            requester_cancel=RequesterCancel(cat.requester_cancel),
            requester_edit_fields=sorted(cat.requester_edit_fields),
            first_task_starts_work=cat.first_task_starts_work,
            mail_commands=cat.mail_commands,
            mail_command_fields=[CommandField(f) for f in cat.mail_command_fields],
            cc_from_first_mail=cat.cc_from_first_mail,
            review_required_priorities=[Priority(p) for p in cat.review_required_priorities],
            segregation_strict=cat.segregation_strict,
            outside_maintenance_blocks=cat.outside_maintenance_blocks,
            open_stage_tasks_block=cat.open_stage_tasks_block,
            cab_every_match=cat.cab_every_match,
            reapproval=ReapprovalPolicyIO.model_validate(
                reapproval_rules.policy_json(reapproval_rules.policy_from(cat.reapproval))
            )
            if cat.reapproval is not None
            else None,
            first_response_on=[FirstResponseAction(c) for c in cat.first_response_on],
            version=cat.settings_version,
            statuses=[
                WorkItemStatusOut(
                    code=s.code,
                    category=StatusCategory(s.category),
                    colour=s.colour,
                    labels=s.labels,
                    system=s.system,
                    disabled=s.disabled,
                    resume_on_requester_reply=s.resume_on_requester_reply,
                )
                for s in cat.statuses
            ],
            # The actions of this type's life cycle (an incident never offers a problem's).
            actions=cat.used_actions(),
            transitions=[
                WorkItemTransitionOut(
                    from_status=t.from_status,
                    action=t.action,
                    to_status=t.to_status,
                    reason_mode=t.reason_mode,
                    reason_list=t.reason_list,
                    lifecycle=code,
                )
                # The standard set first; life-cycle order (QA BUG-04): by status, then the
                # fixed action order.
                for code, lifecycle in cat.lifecycles.items()
                for t in sorted(
                    lifecycle.transitions.values(),
                    key=lambda t: (
                        [st.code for st in cat.statuses].index(t.from_status),
                        USER_ACTIONS.index(t.action) if t.action in USER_ACTIONS else 99,
                    ),
                )
                if t.action in USER_ACTIONS
            ],
            scales=[
                WorkItemScaleValueOut(
                    scale=Scale(v.scale), code=v.code, rank=v.rank, colour=v.colour, labels=v.labels
                )
                for v in cat.scales
            ],
            matrix=[
                WorkItemMatrixCellOut(impact=Impact(i), urgency=Urgency(u), priority=Priority(p))
                for (i, u), p in sorted(cat.matrix.items())
            ],
            reasons=[
                WorkItemReasonOut(
                    list=ReasonList(r.list),
                    code=r.code,
                    labels=r.labels,
                    sort_order=r.sort_order,
                    colour=r.colour,
                    disabled=r.disabled,
                )
                for r in cat.reasons
                if r.list in REASON_LISTS
            ],
            levels=[_value(v) for v in cat.list_values(PickList.LEVEL)],
            closure_codes=[_value(v) for v in cat.list_values(PickList.CLOSURE_CODE)],
            problem_types=[_value(v) for v in cat.list_values(PickList.PROBLEM_TYPE)],
            root_causes=[_value(v) for v in cat.list_values(PickList.ROOT_CAUSE)],
            # The lists only this type has (any list beyond the shared ones it was seeded with).
            own_lists={
                name: [_value(v) for v in cat.list_values(PickList(name))]
                for name in sorted({r.list for r in cat.reasons} - SHARED_LISTS)
            },
            closure=WorkItemClosureOut(
                resolve_requires=list(cat.closure.resolve_requires),
                close_requires=list(cat.closure.close_requires),
                open_work=dict(cat.closure.open_work),
                complete_open_work=cat.closure.complete_open_work,
                auto_close_days=cat.closure.auto_close_days,
                reopen_window_days=cat.closure.reopen_window_days,
                task_owner_access=cat.closure.task_owner_access,
                worklog_block_closed=cat.closure.worklog_block_closed,
                worklog_count_nonworking=cat.closure.worklog_count_nonworking,
                timer_auto_start=cat.closure.timer_auto_start,
                task_dependency_mode=cast(
                    'Literal["block", "warn"]', cat.closure.task_dependency_mode
                ),
                checklist_item_max=cat.closure.checklist_item_max,
                copy_limit=cat.closure.copy_limit,
                closed_edit_locked=cat.closure.closed_edit_locked,
                edit_reason_fields=sorted(cat.closure.edit_reason_fields),
                first_contact_minutes=cat.closure.first_contact_minutes,
                requester_channels=sorted(n for n, reason in channels.items() if reason is None),
                requester_channel_states=[
                    RequesterChannelOut(channel=n, reason=reason) for n, reason in channels.items()
                ],
            ),
            next_number=cat.last_number + 1,
        )


class WorkItemClosurePatch(BaseModel):
    """Closing rules to change (only those sent). If-Match: the catalogue's `version`."""

    model_config = ConfigDict(extra="forbid")

    resolve_requires: list[str] | None = Field(default=None, max_length=30)
    close_requires: list[str] | None = Field(default=None, max_length=30)
    open_work: dict[str, str] | None = None
    complete_open_work: bool | None = None
    auto_close_days: int | None = Field(
        default=None, description="1 to 30 business days; null switches auto-close off."
    )
    reopen_window_days: int | None = None
    task_owner_access: bool | None = None
    # Strict: a JSON true or false only, never "yes" or 1 read as true.
    worklog_block_closed: StrictBool | None = None
    worklog_count_nonworking: StrictBool | None = None
    timer_auto_start: StrictBool | None = None
    task_dependency_mode: Literal["block", "warn"] | None = None
    checklist_item_max: int | None = Field(default=None, description="1 to 1000.")
    copy_limit: int | None = Field(default=None, description="1 to 100.")
    edit_reason_fields: list[str] | None = Field(default=None, max_length=50)
    first_contact_minutes: int | None = Field(default=None, description="0 to 1440.")


# Settings that may be cleared with null (the others ignore a null).
NULLABLE_SETTINGS = frozenset({"default_impact", "default_urgency"})


class WorkItemSettingsPatch(BaseModel):
    """Type settings to change (only those sent). If-Match: the catalogue's `version`."""

    model_config = ConfigDict(extra="forbid")

    prefix: str | None = Field(default=None, max_length=6, description="2-6 capital letters.")
    next_number: int | None = Field(
        default=None, ge=1, le=10**15, description="The number the next record gets (never lower)."
    )
    default_priority: Priority | None = None
    default_impact: Impact | None = Field(default=None, description="Null: no default.")
    default_urgency: Urgency | None = Field(default=None, description="Null: no default.")
    auto_status_on_assign: bool | None = None
    keep_following_on_handover: bool | None = None
    on_behalf_scope: OnBehalfScope | None = None
    approvals_hidden_from_requesters: bool | None = None
    approvals_require_sign_in: bool | None = Field(
        default=None, description="Deprecated, no longer read (D-244); accepted and ignored."
    )
    auto_approve_earlier: bool | None = Field(default=None, description="Requests only.")
    approval_reminder_after_days: int | None = Field(default=None, description="Requests only.")
    approval_reminder_count: int | None = Field(default=None, description="Requests only.")
    approval_reminder_minute: int | None = Field(default=None, description="Requests only.")
    # D-241: accepted and stored so a saved form never errors, but it changes nothing now.
    portal_show_due_time: bool | None = Field(
        default=None,
        deprecated=True,
        description="Deprecated (D-241): accepted, no longer changes anything.",
    )
    requester_cancel: RequesterCancel | None = None
    requester_edit_fields: list[str] | None = Field(default=None, max_length=40)
    first_task_starts_work: bool | None = None
    mail_commands: bool | None = Field(default=None, description="Incidents only.")
    mail_command_fields: list[CommandField] | None = Field(
        default=None, max_length=5, description="Incidents only."
    )
    cc_from_first_mail: bool | None = Field(default=None, description="Incidents only.")
    review_required_priorities: list[Priority] | None = Field(default=None, max_length=4)
    segregation_strict: bool | None = Field(default=None, description="Changes only.")
    outside_maintenance_blocks: bool | None = Field(default=None, description="Changes only.")
    open_stage_tasks_block: bool | None = Field(default=None, description="Releases only.")
    cab_every_match: bool | None = Field(default=None, description="Changes only.")
    reapproval: ReapprovalPolicyIO | None = Field(
        default=None, description="Changes only. Null: the shipped policy."
    )
    first_response_on: list[FirstResponseAction] | None = Field(default=None, max_length=3)


class WorkItemCategoryOut(BaseModel):
    """One node of the category tree."""

    id: uuid.UUID
    parent_id: uuid.UUID | None
    level: int
    code: str | None = Field(description="Seeded nodes: labelled by the UI from this code.")
    labels: dict[str, str] | None = Field(description="Admin nodes: their own translations.")
    sort_order: int
    default_group_id: uuid.UUID | None
    disabled: bool
    version: int

    @classmethod
    def of(cls, node: WorkItemCategory) -> "WorkItemCategoryOut":
        """From a row."""
        return cls(
            id=node.id,
            parent_id=node.parent_id,
            level=node.level,
            code=node.code,
            labels=node.labels,
            sort_order=node.sort_order,
            default_group_id=node.default_group_id,
            disabled=node.disabled_at is not None,
            version=node.version,
        )


class WorkItemCategoryIn(BaseModel):
    """A new node: under `parent_id`, or a new top-level category."""

    model_config = ConfigDict(extra="forbid")

    parent_id: uuid.UUID | None = None
    labels: dict[str, str] = Field(
        description='{"en": "...", "ar": "...", "ur": "..."}; en required.'
    )
    default_group_id: uuid.UUID | None = None


class WorkItemCategoryPatch(BaseModel):
    """Rename / translate, default group, disable."""

    model_config = ConfigDict(extra="forbid")

    labels: dict[str, str] | None = None
    default_group_id: uuid.UUID | None = None
    disabled: bool | None = None


class WorkItemFieldChangeOut(BaseModel):
    """One field of one save. Values are codes, IDs, text or ISO times; the UI labels them."""

    field: str
    old: Any = None
    new: Any = None
    # Additive and only where it applies (#398 CI): an ordinary line stays exactly {field, old,
    # new} for every reader that compares or stores it; only a masked line says hidden.
    hidden: bool = Field(
        default=False,
        exclude_if=lambda value: not value,
        description=(
            "Present (true) only when the values are not yours to see (a task's extra cost): "
            "only that it changed. Absent on every other line, which keeps its old shape."
        ),
    )

    @classmethod
    def of(cls, change: Any) -> "WorkItemFieldChangeOut":  # noqa: ANN401 - a history Change
        """One change, masked values as `hidden` with no old or new."""
        if change.old == service.MASKED and change.new == service.MASKED:
            return cls(field=change.field, hidden=True)
        if custom_values.is_sealed(change.old) or custom_values.is_sealed(change.new):
            return cls(field=change.field, hidden=True)  # never sx2: text (rule 5d; S3b-2)
        return cls(field=change.field, old=change.old, new=change.new)


class WorkItemHistoryEntryOut(BaseModel):
    """One save: who, when (microseconds), from where, what, why, and which automation."""

    change_id: uuid.UUID
    version: int
    kind: ChangeKind
    occurred_at: datetime
    actor_type: Literal["user", "system"]
    actor_id: str | None
    actor_name: str | None
    source: Source
    reason: str | None
    automation: dict[str, Any] | None = Field(
        description="Set when automation made the change, e.g. {kind: matrix}."
    )
    bulk_job_id: uuid.UUID | None = Field(
        default=None, description="The bulk job that made this change for its actor (WP-020d)."
    )
    changes: list[WorkItemFieldChangeOut]
    audit_entry_id: uuid.UUID | None = Field(
        default=None,
        description="The audit entry of this save; only for holders of audit.view (REQ-AUD-006).",
    )

    @classmethod
    def of(
        cls,
        entry: HistoryEntry,
        names: dict[str, str],
        audit: dict[uuid.UUID, uuid.UUID] | None = None,
        *,
        candidates: bool = False,
    ) -> "WorkItemHistoryEntryOut":
        """From a history entry plus resolved actor names (and audit links, if allowed).

        `candidates`: whether the reader may see who auto-assignment considered (REQ-ASG-015,
        the coordinator: automation admins only); otherwise those details are left out.
        """
        automation = entry.automation_ref if isinstance(entry.automation_ref, dict) else None
        if automation is not None:
            automation = shown_detail(automation, considered=candidates)
        return cls(
            change_id=entry.change_id,
            version=entry.version,
            kind=entry.kind,
            occurred_at=entry.occurred_at,
            actor_type="user" if entry.actor_type == "user" else "system",
            actor_id=entry.actor_id,
            actor_name=names.get(entry.actor_id or ""),
            source=entry.source,
            reason=entry.reason,
            automation=automation,
            bulk_job_id=entry.batch_id,
            changes=[WorkItemFieldChangeOut.of(c) for c in entry.changes],
            audit_entry_id=(audit or {}).get(entry.change_id),
        )


class WorkItemHistoryOut(BaseModel):
    """Saves of one record, newest first."""

    items: list[WorkItemHistoryEntryOut]
    next_cursor: str | None
    people: dict[str, PersonOut] = Field(
        default_factory=dict, description="People named in changed values, by user ID."
    )


def _item(
    row: WorkItem, unseen: field_rules.Unseen, shown: custom_values.Visible
) -> WorkItemListItem:
    """A list row with only the custom values this person may read, sealed ones opened.

    `shown` comes from `custom_values.visible_custom_many` (ADR-047 §4, WP-057 S3b-2): the raw
    stored values never leave in a row.
    """
    item = WorkItemListItem.model_validate(row, from_attributes=True)
    return item.model_copy(
        update={
            "custom": shown.values,
            "hidden_fields": sorted(unseen.hidden),
            "masked_fields": sorted(unseen.masked),
            "unreadable_fields": sorted(f"custom.{k}" for k in shown.unreadable),
        }
    )


async def _items(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, rows: Sequence[WorkItem]
) -> list[WorkItemListItem]:
    """A page of rows, their custom values opened once for the page."""
    unseen = _unseen(subject, wtype)
    shown = await custom_values.visible_custom_many(
        session, [(r.id, r.custom) for r in rows], unseen=unseen
    )
    return [_item(r, unseen, shown[r.id]) for r in rows]


def _unseen(subject: Subject, wtype: WorkItemType) -> field_rules.Unseen:
    """What the person may not read on any record of the type (role rules only).

    List rows carry no field behind a per-record permission gate, so the type's rules suffice.
    """
    return field_rules.unseen(subject.field_access, wtype.code.value)


def _cursor(value: str | None) -> tuple[datetime, uuid.UUID] | None:
    """`<microseconds since epoch>_<change id>` (URL-safe, exact to the microsecond)."""
    if not value:
        return None
    try:
        micros, change = value.split("_", 1)
        moment = datetime.fromtimestamp(0, UTC) + timedelta(microseconds=int(micros))
        return moment, uuid.UUID(change)
    except ValueError as error:
        raise BadRequest(code="invalid_cursor") from error


def _cursor_text(at: datetime, change_id: uuid.UUID) -> str:
    delta = at - datetime.fromtimestamp(0, UTC)
    micros = (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds
    return f"{micros}_{change_id}"


# --- the factory ----------------------------------------------------------------------------------


class AutomationRunOut(BaseModel):
    """One automation step on the record: names, codes and outcomes, never values."""

    id: uuid.UUID
    kind: str = Field(description="business_rule, routing, assignment, trigger or loop_guard")
    automation_name: str | None
    outcome: str
    detail: dict[str, Any]
    occurred_at: datetime


class ReleaseDetailsIn(BaseModel):
    """A release's own fields to change (send only those you change; null clears one)."""

    model_config = ConfigDict(extra="forbid")

    release_type: str | None = Field(
        default=None, max_length=40, description="A release type code."
    )
    risk: ReleaseRisk | None = None
    risk_reason: str | None = Field(
        default=None,
        max_length=REASON_TEXT_MAX,
        description="Why the risk changed (required then).",
    )
    release_version: str | None = Field(default=None, max_length=VERSION_MAX)
    build_ref: str | None = Field(default=None, max_length=BUILD_REF_MAX)
    release_reason: str | None = Field(default=None, max_length=40)
    release_notes: str | None = Field(
        default=None, max_length=RESOLUTION_MAX, description="Rich text, sanitised on save."
    )
    scheduled_start: datetime | None = None
    scheduled_end: datetime | None = None
    actual_start: datetime | None = None
    actual_end: datetime | None = None
    release_manager_id: uuid.UUID | None = None
    release_engineer_id: uuid.UUID | None = None


class ReleaseDetailsOut(BaseModel):
    """A release's own fields (REQ-REL-002..005), with the release's version for If-Match."""

    work_item_id: uuid.UUID
    version: int = Field(description="The release's version: send it back as If-Match.")
    release_type: str | None
    risk: ReleaseRisk | None
    release_version: str | None
    build_ref: str | None
    release_reason: str | None
    release_notes: str | None
    scheduled_start: datetime | None
    scheduled_end: datetime | None
    actual_start: datetime | None
    actual_end: datetime | None
    release_manager_id: uuid.UUID | None
    release_engineer_id: uuid.UUID | None

    @classmethod
    def of(cls, view: service.ReleaseDetailsView) -> "ReleaseDetailsOut":
        """From the service view (all empty before any field is set)."""
        row = view.details
        return cls(
            work_item_id=view.record.id,
            version=view.record.version,
            **{n: (getattr(row, n) if row is not None else None) for n in DETAIL_FIELDS},
        )


class ChangeCopyIn(BaseModel):
    """What a copy of a change brings besides its fields (REQ-CHG-003)."""

    model_config = ConfigDict(extra="forbid")

    parts: list[Literal["plans", "roles"]] = Field(default_factory=list, max_length=2)


class RecordCopiesIn(BaseModel):
    """How many copies, and what comes with their fields (REQ-INC-033)."""

    model_config = ConfigDict(extra="forbid")

    count: int = Field(default=1, ge=1, le=100, description="The type's limit applies (AC3).")
    parts: list[RecordCopyPart] = Field(default_factory=list, max_length=len(RecordCopyPart))


class FileLeftOutOut(BaseModel):
    """One of the original's files that did not come with the copies, and why (lane B)."""

    file_id: uuid.UUID
    reason: str = Field(
        description="The file's state (e.g. scanning, infected), too_large or blocked."
    )


class RecordCopiesOut(BaseModel):
    """The copies made, in order, and the original's files that did not come."""

    items: list[WorkItemOut]
    files_not_copied: list[FileLeftOutOut]


class ChangePrefillOut(BaseModel):
    """A new change's starting values from another record (REQ-CHG-002)."""

    subject: str
    description: str | None
    requester_id: uuid.UUID
    impact: str | None
    urgency: str | None
    site_id: uuid.UUID | None
    from_record_id: uuid.UUID = Field(description="Send back on create to link the two.")


class ChangeDetailsIn(BaseModel):
    """A change's own fields to change (send only those you change; null clears one)."""

    model_config = ConfigDict(extra="forbid")

    change_type: str | None = Field(default=None, max_length=40, description="A change type code.")
    change_reason: str | None = Field(
        default=None, max_length=40, description="A reason for change code."
    )
    risk_chosen: RiskLevel | None = Field(
        default=None,
        description="Override the calculated risk (REQ-CHG-060): needs risk_reason. Null: none.",
    )
    review_due_at: datetime | None = Field(
        default=None, description="The post-implementation review's date (REQ-CHG-091)."
    )
    risk_reason: str | None = Field(default=None, max_length=500)


class ChangeRiskAssessmentIn(BaseModel):
    """The questionnaire's answers, one per question (REQ-CHG-057)."""

    model_config = ConfigDict(extra="forbid")

    answers: dict[str, str] = Field(max_length=50)


class ChangeRiskAnswerOut(BaseModel):
    """One answer and its weight."""

    code: str
    score: int


class ChangeRiskQuestionOut(BaseModel):
    """One question with its weighted answers (labels: risk_question.<code> and its answers)."""

    code: str
    answers: list[ChangeRiskAnswerOut]


class ChangeRiskBandOut(BaseModel):
    """Scores from `low` map to `level`."""

    low: int
    level: RiskLevel


class ChangeRiskQuestionnaireOut(BaseModel):
    """The questionnaire this change is assessed with (its template's, else Appendix A's)."""

    version: int
    questions: list[ChangeRiskQuestionOut]
    bands: list[ChangeRiskBandOut]


def _plain(value: object) -> str | int | None:
    """A watched value as JSON: times as ISO text, levels by their code, versions as numbers."""
    if value is None or isinstance(value, int):
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


class ApprovalFieldChangeOut(BaseModel):
    """One watched value that changed since approval."""

    field: str = Field(description="window_start, window_end, risk or plans.<section>.")
    before: str | int | None
    after: str | int | None
    effect: OnChange


class StageChangesOut(BaseModel):
    """What changed since one stage of the change was approved (REQ-CHG-053 AC3)."""

    stage: str
    changes: list[ApprovalFieldChangeOut]

    @classmethod
    def of(cls, found: "reapproval_service.StageChanges") -> "StageChangesOut":
        """From the service's comparison."""
        return cls(
            stage=found.stage,
            changes=[
                ApprovalFieldChangeOut(
                    field=c.field, before=_plain(c.before), after=_plain(c.after), effect=c.effect
                )
                for c in found.changes
            ],
        )


class EmergencyOverrideIn(BaseModel):
    """Why the change must go on without its approval (D-144)."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=2000)


class ReapprovalPreviewIn(BaseModel):
    """What a person is about to save; leave out what stays."""

    model_config = ConfigDict(extra="forbid")

    window_start: datetime | None = None
    window_end: datetime | None = None
    risk: RiskLevel | None = None


class ChangeApprovalBarredOut(BaseModel):
    """Someone the level would name who may not approve, and why."""

    user_id: uuid.UUID
    reason: RouteReason


class ChangeApprovalPreviewOut(BaseModel):
    """The stage's first level as it would open now (REQ-CHG-039: never a silent skip)."""

    stage: str
    approver_ids: list[uuid.UUID]
    barred: list[ChangeApprovalBarredOut]
    fallback_reason: RouteReason | None = Field(
        description="Set: the approval administrators decide as well, for this reason."
    )
    people: dict[str, PersonOut] = Field(
        default_factory=dict, description="The approvers and the people left out, by user ID."
    )

    @classmethod
    def of(
        cls, found: "board_service.Preview", people: dict[str, PersonOut] | None = None
    ) -> "ChangeApprovalPreviewOut":
        """From the service's preview."""
        return cls(
            people=people or {},
            stage=found.stage,
            approver_ids=list(found.named),
            barred=[
                ChangeApprovalBarredOut(user_id=u, reason=RouteReason(r)) for u, r in found.barred
            ],
            fallback_reason=RouteReason(found.fallback_reason) if found.fallback_reason else None,
        )


class ChangeDetailsOut(BaseModel):
    """A change's own fields (REQ-CHG-005, -011), with the change's version for If-Match."""

    work_item_id: uuid.UUID
    version: int = Field(description="The change's version: send it back as If-Match.")
    change_type: str | None
    change_reason: str | None
    retrospective: bool = Field(description="Logged after the fact (REQ-CHG-004).")
    risk: RiskLevel | None = Field(default=None, description="Calculated (REQ-CHG-057).")
    risk_score: int | None = None
    risk_answers: dict[str, str] | None = None
    risk_version: int | None = None
    risk_chosen: RiskLevel | None = Field(default=None, description="The override, if any.")
    risk_reason: str | None = None
    review_due_at: datetime | None = Field(
        default=None, description="The post-implementation review's date (REQ-CHG-091)."
    )
    sent_back: bool = Field(
        default=False,
        description="Sent back for approval by a re-approval restart: an emergency override may "
        "keep it going (D-144).",
    )

    @classmethod
    def of(cls, view: service.DetailsView) -> "ChangeDetailsOut":
        """From the service view (all empty before any field is set)."""
        row = view.details
        return cls(
            work_item_id=view.record.id,
            version=view.record.version,
            **{n: (getattr(row, n) if row is not None else None) for n in CHANGE_DETAIL_FIELDS},
            retrospective=bool(getattr(row, "retrospective", False)),  # a change's row only
            **{n: getattr(row, n, None) for n in risk_rules.RISK_FIELDS},
            sent_back=getattr(row, "resume_stage", None) is not None,
            review_due_at=getattr(row, "review_due_at", None),
        )


class RoleHoldingOut(BaseModel):
    """One role of the record and who holds it."""

    code: str
    labels: dict[str, str] | None = Field(description="Null: labelled by the UI from the code.")
    single: bool = Field(description="Held by one person; otherwise people and groups.")
    system: bool
    disabled: bool
    user_ids: list[uuid.UUID]
    group_ids: list[uuid.UUID]
    from_record: bool = Field(
        default=False,
        description="Held by the record's own field (a change's requester or owner): set there.",
    )


class RolesOut(BaseModel):
    """A record's roles tab (REQ-REL-023), with the record's version for If-Match."""

    version: int
    roles: list[RoleHoldingOut]
    people: dict[str, str] = Field(description="Holders' display names, by user ID.")

    @classmethod
    def of(cls, view: service.RolesView) -> "RolesOut":
        """From the service view."""
        return cls(
            version=view.record.version,
            roles=[
                RoleHoldingOut(
                    code=r.definition.code,
                    labels=r.definition.labels,
                    single=r.definition.single,
                    system=r.definition.system,
                    disabled=r.definition.disabled_at is not None,
                    user_ids=list(r.user_ids),
                    group_ids=list(r.group_ids),
                    from_record=r.from_record,
                )
                for r in view.roles
            ],
            people=dict(view.names),
        )


class RoleHoldersIn(BaseModel):
    """Who holds the role now (replaces the holders; both empty clears it)."""

    model_config = ConfigDict(extra="forbid")

    user_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)
    group_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)


class PersonOptionOut(BaseModel):
    """A person a picker may offer."""

    id: uuid.UUID
    name: str


class PlanSectionOut(BaseModel):
    """One plan section (REQ-REL-025), with its own version for If-Match (0: not written)."""

    section: str
    content: str | None = Field(description="Sanitised rich text.")
    version: int
    updated_at: datetime | None
    updated_by: uuid.UUID | None


class PlanSectionIn(BaseModel):
    """A plan section's text (rich text, sanitised on save; empty clears it)."""

    model_config = ConfigDict(extra="forbid")

    content: str | None = Field(default=None, max_length=RESOLUTION_MAX)
    convert_to_normal: bool | None = Field(
        default=None,
        description=(
            "A standard change's plan is locked (409 standard_change_locked): true confirms "
            "making it a normal change, which goes through normal approval (REQ-CHG-006)."
        ),
    )


class StageScheduleOut(BaseModel):
    """A stage's dates and outcome on the record's path (REQ-REL-026, -028)."""

    stage: str
    scheduled_start: datetime | None
    scheduled_end: datetime | None
    actual_start: datetime | None
    actual_end: datetime | None
    outcome: StageOutcome | None
    outcome_notes: str | None
    issues: str | None
    version: int = Field(description="This stage row's version for If-Match (0: none yet).")
    overdue: bool = Field(
        default=False,
        description="Its scheduled end has passed and it has not ended (REQ-CHG-017).",
    )


class StageScheduleIn(BaseModel):
    """What to change (only what is sent). Correcting an actual date needs a reason."""

    model_config = ConfigDict(extra="forbid")

    scheduled_start: datetime | None = None
    scheduled_end: datetime | None = None
    actual_start: datetime | None = None
    actual_end: datetime | None = None
    outcome: StageOutcome | None = None
    outcome_notes: str | None = Field(default=None, max_length=10_000)
    issues: str | None = Field(default=None, max_length=10_000)
    reason: str | None = Field(default=None, max_length=REASON_TEXT_MAX)


class DowntimeOut(BaseModel):
    """A planned or actual downtime window (REQ-REL-027)."""

    id: uuid.UUID
    phase: DowntimePhase
    kind: str | None = Field(description="A downtime_kind list code.")
    starts_at: datetime
    ends_at: datetime
    description: str | None
    service_ids: list[uuid.UUID]
    ci_ids: list[uuid.UUID]
    source_work_item_id: uuid.UUID | None
    version: int

    @classmethod
    def of(cls, row: WorkItemDowntime) -> "DowntimeOut":
        """From a row."""
        return cls.model_validate(row, from_attributes=True)


class DowntimeIn(BaseModel):
    """A downtime window's fields (only what is sent, on a change)."""

    model_config = ConfigDict(extra="forbid")

    phase: DowntimePhase | None = None
    kind: str | None = Field(default=None, max_length=40)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    description: str | None = Field(default=None, max_length=10_000)
    service_ids: list[uuid.UUID] | None = Field(default=None, max_length=100)
    ci_ids: list[uuid.UUID] | None = Field(default=None, max_length=200)


class SubReleaseOut(BaseModel):
    """A sub-release as its parent lists it (REQ-REL-037); hidden ones show only that they exist."""

    id: uuid.UUID
    visible: bool
    display_id: str | None
    subject: str | None
    stage: str | None
    status: str | None


class ReleaseChangeOut(BaseModel):
    """A change in a release (REQ-REL-033); one you may not see shows only that it exists."""

    id: uuid.UUID
    visible: bool
    display_id: str | None
    subject: str | None
    stage: str | None
    status: str | None
    status_category: str | None


class ReleaseChangeIn(BaseModel):
    """The change to put in the release."""

    model_config = ConfigDict(extra="forbid")

    change_id: uuid.UUID


class ParentIn(BaseModel):
    """The release's parent (null: none)."""

    model_config = ConfigDict(extra="forbid")

    parent_id: uuid.UUID | None


class CloseLinkedChangesIn(BaseModel):
    """The closure code the release's changes close with (WP-058b S5a; REQ-REL-052)."""

    model_config = ConfigDict(extra="forbid")

    closure_code: str = Field(min_length=1, max_length=40)


class LinkedChangeClosedOut(BaseModel):
    """One linked change: closed, or skipped and why (a code the UI words).

    A change you may not see has no ID, number or title (`not_visible`).
    """

    id: uuid.UUID | None
    display_id: str | None
    closed: bool
    code: str | None = None
    params: dict[str, Any] | None = None
    field: str | None = Field(default=None, description="A field problem's field, if any.")


class ReleaseFollowUpIn(BaseModel):
    """What to make after a failed deployment (REQ-REL-053 AC2)."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["problem", "release"]
    subject: str = Field(min_length=1, max_length=200)


class ReleaseFollowUpOut(BaseModel):
    """A problem the release caused, or a release that follows it up."""

    id: uuid.UUID
    display_id: str
    subject: str
    type: str
    relation: Literal["caused_problem", "follow_up_release"]
    status_category: str


class ParentOut(BaseModel):
    """The release's parent now."""

    parent_id: uuid.UUID | None


class StageMoveIn(BaseModel):
    """A listed status move of a staged type (ADR-041): the target status and its reason."""

    model_config = ConfigDict(extra="forbid")

    to_status: str = Field(max_length=40, description="A status listed as a move from here.")
    reason_code: str | None = Field(default=None, max_length=40)
    reason_text: str | None = Field(default=None, max_length=REASON_TEXT_MAX)
    resolution: str | None = Field(
        default=None,
        max_length=RESOLUTION_MAX,
        description="Moving into a resolved status: the outcome, rich text (sanitised).",
    )
    closure_code: str | None = Field(
        default=None, max_length=40, description="Moving into a closed status: a closure code."
    )
    confirm_open_work: bool = Field(
        default=False, description="Closing with open tasks or approvals: you confirm."
    )
    fields: dict[str, Any] | None = Field(
        default=None,
        description="Values the move asks for (see `missing` on the stages panel), saved in the"
        " same request with the usual edit checks and history.",
    )


class StageEntryOut(BaseModel):
    """One time the record was in a stage."""

    entered_at: datetime
    left_at: datetime | None


class RailStageOut(BaseModel):
    """One stage on the rail, in path order."""

    stage: str
    state: RailState
    optional: bool
    entries: list[StageEntryOut]
    tasks_done: int = Field(default=0, description="This stage's tasks done (WP-058b S3).")
    tasks_total: int = Field(default=0, description="This stage's tasks, canceled ones left out.")


class MissingFieldOut(BaseModel):
    """A value a move still needs."""

    field: str
    code: str = Field(description="`required` (the move) or `required_to_leave_stage`.")


class StageMoveOut(BaseModel):
    """A move offered from the current status."""

    to_status: str
    to_stage: str
    reason_mode: ReasonMode
    reason_list: ReasonList | None
    required_fields: list[str]
    allowed: bool
    reason: str | None = Field(description="Why you may not (a code), when not allowed.")
    missing: list[MissingFieldOut] = Field(
        default_factory=list, description="Values the move asks for in its dialog (REQ-REL-018)."
    )
    lands_in: str = Field(
        description="The status it ends in, after any automatic advance from a completing one."
    )


class StagePanelOut(BaseModel):
    """A staged record's rail and its offered moves."""

    stage: str
    stage_path: str
    status: str
    version: int
    rail: list[RailStageOut]
    moves: list[StageMoveOut]

    @classmethod
    def of(cls, panel: service.StagePanel) -> "StagePanelOut":
        """From the service panel."""
        r = panel.record
        return cls(
            stage=str(r.stage),
            stage_path=str(r.stage_path),
            status=r.status,
            version=r.version,
            rail=[
                RailStageOut(
                    stage=s.stage,
                    state=s.state,
                    optional=s.optional,
                    entries=[
                        StageEntryOut(entered_at=e.entered_at, left_at=e.left_at) for e in s.entries
                    ],
                    tasks_done=panel.tasks.get(s.stage, (0, 0))[0],
                    tasks_total=panel.tasks.get(s.stage, (0, 0))[1],
                )
                for s in panel.rail
            ],
            moves=[
                StageMoveOut(
                    to_status=m.transition.to_status,
                    to_stage=m.to_stage,
                    reason_mode=m.transition.reason_mode,
                    reason_list=m.transition.reason_list,
                    required_fields=list(m.transition.required_fields),
                    allowed=m.allowed,
                    reason=m.reason,
                    missing=[MissingFieldOut(field=f, code=c) for f, c in m.missing],
                    lands_in=m.lands_in or m.transition.to_status,
                )
                for m in panel.moves
            ],
        )


async def _audit_reapproval(
    session: AsyncSession, request: Request, wtype: WorkItemType, record_id: uuid.UUID
) -> None:
    """A change sent back for approval by this save is audited (REQ-CHG-053, Haider)."""
    if wtype.code is not WorkItemTypeCode.CHANGE:
        return
    for entry in await reapproval_service.sent_back_in_this_save(session, record_id):
        await record_audit(
            session,
            action_code="change.sent_back_for_approval",
            facts=RequestFacts.of(request),
            object_type="change",
            object_id=record_id,
            details={"stage": entry.stage, "entry_id": str(entry.id)},
        )


async def _change_facts(
    session: AsyncSession, wtype: WorkItemType, ids: list[uuid.UUID]
) -> dict[str, ListChangeFactsOut]:
    """A change list's type and risk per row: one read for the page (REQ-CHG-098)."""
    if wtype.code is not WorkItemTypeCode.CHANGE or not ids:
        return {}
    facts = await service.change_list_facts(session, ids)
    return {
        str(i): ListChangeFactsOut(change_type=t, risk=RiskLevel(r) if r else None)
        for i, (t, r) in facts.items()
    }


async def _release_facts(
    session: AsyncSession, wtype: WorkItemType, ids: list[uuid.UUID]
) -> dict[str, ListReleaseFactsOut]:
    """A release list's own columns per row: a few reads for the page (REQ-REL-055)."""
    if wtype.code is not WorkItemTypeCode.RELEASE or not ids:
        return {}
    facts = await service.release_list_facts(session, ids)
    return {
        str(i): ListReleaseFactsOut(
            release_type=f.release_type,
            release_version=f.release_version,
            scheduled_end=f.scheduled_end,
            release_manager_id=f.release_manager_id,
            release_engineer_id=f.release_engineer_id,
            tasks_done=f.tasks_done,
            tasks_total=f.tasks_total,
        )
        for i, f in facts.items()
    }


FILES_STATE = "files"  # the system module keeps the API's FileServices on app.state


def _copy_files(request: Request) -> FileServices:
    """The API's file services, for copying a record's files (as knowledge's links do)."""
    found: FileServices | None = getattr(request.app.state, FILES_STATE, None)
    if found is None:
        found = FileServices.from_settings(request.app.state.settings)
        setattr(request.app.state, FILES_STATE, found)
    return found


CopyFiles = Annotated[FileServices, Depends(_copy_files)]


async def _request_facts(request: Request, session: TenantSession) -> None:
    """The request's audit facts on its session, for audits written in the service."""
    session.info[stage_approvals.REQUEST_FACTS] = RequestFacts.of(request)


def build_router(wtype: WorkItemType) -> APIRouter:  # noqa: C901, PLR0912, PLR0915 - one route per operation
    """Every route of one work item type."""
    router = APIRouter(
        prefix=f"/{wtype.path}",
        tags=[wtype.path],
        dependencies=[
            Depends(rate_limit("work_items")),
            # A staged record's role or owner change audits who joined an approval level, from
            # any route (set a role, take one, assign, take, a move): with this request's facts.
            *([Depends(_request_facts)] if wtype.stages is not None else []),
        ],
        responses=RESPONSES,
    )
    perm = wtype.permission
    View = Annotated[Subject, Depends(require_permission(perm("view")))]  # noqa: N806 - type alias
    Create = Annotated[Subject, Depends(require_permission(perm("create")))]  # noqa: N806 - type alias
    Edit = Annotated[Subject, Depends(require_permission(perm("edit")))]  # noqa: N806 - type alias
    Assign = Annotated[Subject, Depends(require_permission(perm("assign")))]  # noqa: N806 - type alias
    Take = Annotated[Subject, Depends(require_permission(perm("take")))]  # noqa: N806 - type alias
    DueDates = Annotated[Subject, Depends(require_permission(perm("edit_due_dates")))]  # noqa: N806 - type alias
    Delete = Annotated[Subject, Depends(require_permission(perm("delete")))]  # noqa: N806 - type alias
    Admin = Annotated[  # noqa: N806 - type alias
        Subject, Depends(require_permission("config.service_desk", "settings.manage"))
    ]
    Policy = Annotated[PolicyService, Depends(get_policy)]  # noqa: N806 - type alias
    # The record's own requester (no console permission): the service checks it is theirs.
    SignedIn = Annotated[Subject, Depends(require_signed_in())]  # noqa: N806 - type alias
    Query_ = Annotated[ListQuery, Depends(list_dependency(wtype))]  # noqa: N806 - type alias
    BodyQuery = Annotated[ListQuery, Depends(list_body_dependency(wtype))]  # noqa: N806 - alias
    location = f"/api/v1/{wtype.path}"
    name = wtype.code.replace("_", " ")
    audit = wtype.code.value  # audit codes: "incident.deleted", "service_request.deleted"

    async def _page(
        session: Any,  # noqa: ANN401 - TenantSession (an AsyncSession) from the route
        subject: Subject,
        page: PageResult[WorkItem],
    ) -> WorkItemPage:
        ids = [r.id for r in page.rows]
        releases = await _release_facts(session, wtype, ids)
        # A release's manager and engineer are named on its row too.
        named = {
            str(u)
            for f in releases.values()
            for u in (f.release_manager_id, f.release_engineer_id)
            if u is not None
        }
        people = sorted(
            {str(u) for r in page.rows for u in (r.requester_id, r.technician_id) if u is not None}
            | named
        )
        return WorkItemPage(
            items=await _items(session, subject, wtype, page.rows),
            next_cursor=page.next_cursor,
            has_more=page.has_more,
            estimated_total=page.estimated_total,
            people=_people(await user_contacts(session, people)),
            changes=await _change_facts(session, wtype, ids),
            releases=releases,
            unread=await reads.unread_ids(session, subject, page.rows),
        )

    @router.get("", summary=f"List {wtype.path}")
    async def list_items(  # noqa: PLR0913, PLR0917 - FastAPI dependencies and query options
        session: TenantSession,
        query: Query_,
        subject: View,
        request: Request,
        view: Annotated[str | None, Query(description="A built-in view (see /views).")] = None,
        tag: Annotated[str | None, Query(max_length=40)] = None,
    ) -> WorkItemPage:
        """Records you may see. Filter with the DSL or simple parameters, a view and a tag."""
        page = await service.list_page(
            session, subject, wtype, query, view=view, zone=request_zone(request), tag=tag
        )
        return await _page(session, subject, page)

    @router.post("/list", summary=f"List {wtype.path} (options in the body)")
    async def list_items_by_body(
        session: TenantSession,
        query: BodyQuery,
        subject: View,
        request: Request,
        response: Response,
    ) -> WorkItemPage:
        """The same page as the GET, with its options in a JSON body.

        A read, not a create (no Idempotency-Key). A filter on a sealed field comes this way, so
        its value is in no URL; the answer is not stored by caches.
        """
        sent = await request.json()
        params = sent.get("params", {}) if isinstance(sent, dict) else {}

        def first(name: str) -> str | None:
            values = params.get(name) if isinstance(params, dict) else None
            return str(values[0]) if isinstance(values, list) and values else None

        page = await service.list_page(
            session,
            subject,
            wtype,
            query,
            view=first("view"),
            zone=request_zone(request),
            tag=first("tag"),
        )
        response.headers["Cache-Control"] = "no-store"
        return await _page(session, subject, page)

    @router.post("/board", summary=f"Board column counts for {wtype.path}")
    async def board(
        session: TenantSession,
        query: BodyQuery,
        subject: View,
        request: Request,
        response: Response,
    ) -> list[WorkItemBoardColumnOut]:
        """Each column's count, by the list's own query (REQ-INC-111; WP-046b S3b).

        The same body as `POST /list` (filter, simple, `params.view`, `params.tag`), plus
        `params.group_by`: status (default), priority, technician or group. Only records you may
        see are counted (lane C). Columns keep a stable order, never by count: statuses in their
        workflow order and priorities by rank, every one even when empty; technicians and groups
        by ID, with "none" (key null) last. Each column's cards are `POST /list` with the
        column's own condition added.
        """
        sent = await request.json()
        params = sent.get("params", {}) if isinstance(sent, dict) else {}

        def first(name: str) -> str | None:
            values = params.get(name) if isinstance(params, dict) else None
            return str(values[0]) if isinstance(values, list) and values else None

        try:
            group_by = BoardGroupBy(first("group_by") or BoardGroupBy.STATUS)
        except ValueError:
            raise service.field_errors([("params.group_by", "invalid_choice")]) from None
        found = await service.board_counts(
            session,
            subject,
            wtype,
            query,
            group_by=group_by,
            view=first("view"),
            zone=request_zone(request),
            tag=first("tag"),
        )
        response.headers["Cache-Control"] = "no-store"
        return [WorkItemBoardColumnOut(key=k, count=n) for k, n in found]

    @router.post(
        "/{record_id}/read",
        summary="Mark as read",
        status_code=status.HTTP_204_NO_CONTENT,
    )
    async def mark_read(record_id: uuid.UUID, session: TenantSession, subject: View) -> Response:
        """The record page calls this on opening it (and when a change arrives while open)."""
        await reads.mark_read(session, subject, wtype, record_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.get("/views", summary=f"Built-in {name} views with counts")
    async def views(
        session: TenantSession, subject: View, request: Request
    ) -> list[WorkItemViewCountOut]:
        """Every built-in view in its fixed order, with how many records you see in it."""
        found = await service.view_counts(session, subject, wtype, zone=request_zone(request))
        return [WorkItemViewCountOut(view=v, count=c, capped=capped) for v, c, capped in found]

    @router.get("/trash", summary=f"{name.capitalize()}s in the trash")
    async def trash(
        session: TenantSession, query: Query_, subject: Delete, request: Request
    ) -> WorkItemPage:
        """Deleted records you may restore (needs the delete permission)."""
        page = await service.list_page(
            session, subject, wtype, query, view=None, zone=request_zone(request), trash=True
        )
        return await _page(session, subject, page)

    @router.get("/assignees", summary="People who can be assigned")
    async def assignees(  # noqa: PLR0913, PLR0917 - FastAPI dependencies and query options
        session: TenantSession,
        subject: View,
        policy: Policy,
        group_id: uuid.UUID | None = None,
        search: Annotated[str | None, Query(max_length=100)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
    ) -> list[WorkItemAssigneeOut]:
        """Members of `group_id` (or everyone) who can work on these records, with open load."""
        found = await service.assignees(
            session,
            subject,
            wtype,
            policy,
            group_id=group_id,
            search=strip_isolates(search or "").strip() or None,  # a pasted name may carry marks
            limit=limit,
        )
        return [
            WorkItemAssigneeOut(
                id=u, display_name=n, email=e, open_count=c, group_ids=sorted(g, key=str)
            )
            for u, n, e, c, g in found
        ]

    @router.get("/search", summary=f"Search {wtype.path}")
    async def search(  # noqa: PLR0913, PLR0917 - FastAPI dependencies and query options
        session: TenantSession,
        subject: View,
        q: Annotated[
            str | None,
            Query(
                max_length=200,
                description="Display ID, subject or description words, or the requester's name "
                "or email. Word forms (English, Arabic), Urdu word starts and typos match.",
            ),
        ] = None,
        status_category: Annotated[list[StatusCategory], Query()] = [],  # noqa: B006 - FastAPI copies query defaults
        requester_id: uuid.UUID | None = None,
        ids: Annotated[
            list[uuid.UUID] | None,
            Query(max_length=20, description="Only these records (e.g. recently viewed)."),
        ] = None,
        limit: Annotated[int, Query(ge=1, le=search_service.MAX_RESULTS)] = 20,
    ) -> WorkItemSearchOut:
        """Records you may see, exactly as in the lists (REQ-INC-085), best match first.

        Without `q`: the most recently updated (narrowed by the other parameters).
        """
        rows = await search_service.search(
            session,
            subject,
            wtype,
            strip_isolates(q or "").strip() or None,  # a pasted ID or name may carry marks
            status_categories={c.value for c in status_category},
            requester_id=requester_id,
            ids=ids,
            limit=limit,
        )
        people = sorted({str(u) for r in rows for u in (r.requester_id, r.technician_id) if u})
        return WorkItemSearchOut(
            items=await _items(session, subject, wtype, rows),
            people=_people(await user_contacts(session, people)),
        )

    if wtype is INCIDENT:

        @router.get(
            "/{record_id}/causing-problem",
            summary="The problem causing this incident, as incident technicians see it",
        )
        async def causing_problem(
            record_id: uuid.UUID, session: TenantSession, subject: View
        ) -> CausingProblemOut | None:
            """What anyone who may see the incident is told (WP-044c D14, REQ-PRB-071).

            The problem's title, status, known error marker, workaround and target date, never
            its root cause. Null when no problem causes it.
            """
            found = await problem_service.causing_view(session, subject, record_id)
            return None if found is None else CausingProblemOut.of(found)

        @router.post("/possible-duplicates", summary="Possible duplicates of a new incident")
        async def possible_duplicates(
            body: DuplicatesQuery,
            session: TenantSession,
            subject: Create,
            request: Request,
        ) -> DuplicatesOut:
            """Open incidents you may see that look like the one being written (REQ-INC-022).

            A POST: the draft's text travels in the body, never in a URL (proxy logs, history).
            With AI on: by meaning (logged as an AI call). With AI off: by subject, no model
            (D-134). The same requester's incidents from the last hour count extra.
            """
            gateway: Gateway = getattr(request.app.state, GATEWAY_STATE)
            found, method = await duplicates_service.possible_duplicates(
                session,
                subject,
                gateway,
                title=strip_isolates(body.title).strip(),
                description=body.description,
                requester_id=body.requester_id,
                exclude=body.exclude,
            )
            people = sorted(
                {
                    str(u)
                    for c in found
                    for u in (c.record.requester_id, c.record.technician_id)
                    if u
                }
            )
            shown = await _items(session, subject, wtype, [c.record for c in found])
            return DuplicatesOut(
                items=[
                    DuplicateOut(
                        item=item,
                        score=c.score,
                        reasons=list(c.reasons),
                    )
                    for c, item in zip(found, shown, strict=True)
                ],
                method=method,
                people=_people(await user_contacts(session, people)),
            )

    @router.get("/lookup/{value}", summary="Find by display ID")
    async def lookup(
        value: str, session: TenantSession, subject: View, response: Response
    ) -> WorkItemOut:
        """`INC-12`, `inc-12` or `12`. Old prefixes keep working after a rename."""
        found = await service.lookup(session, subject, wtype, value[:40])
        set_etag(response, found.record.version)
        return WorkItemOut.of(found)

    @router.get("/settings", summary=f"{name.capitalize()} configuration")
    async def get_settings(
        session: TenantSession, subject: View, response: Response
    ) -> WorkItemCatalogueOut:
        """Statuses, actions, transitions, scales, the matrix, reasons and the prefix."""
        del subject
        cat = await settings_service.get_catalogue(session, wtype)
        set_etag(response, cat.settings_version)
        return await WorkItemCatalogueOut.of(session, cat)

    @router.patch("/settings", summary=f"Change {name} settings", responses=CONFLICT)
    async def patch_settings(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
        body: WorkItemSettingsPatch,
        session: TenantSession,
        subject: Admin,
        version: ExpectedVersion,
        response: Response,
        request: Request,
        note: Annotated[
            AuditNote, audited(f"{audit}.settings_changed", object_type=f"{audit}_settings")
        ],
    ) -> WorkItemCatalogueOut:
        """Prefix, default priority and the automatic status moves on assignment."""
        note.details = {"changed_fields": sorted(body.model_fields_set)}
        cat = await settings_service.update_settings(
            session,
            wtype,
            expected_version=version,
            values={
                k: v
                for k, v in body.model_dump(include=body.model_fields_set).items()
                if v is not None or k in NULLABLE_SETTINGS
            },
            source=source_of(request),
            user_id=subject.user_id,
        )
        set_etag(response, cat.settings_version)
        return await WorkItemCatalogueOut.of(session, cat)

    @router.patch(
        "/settings/closure", summary=f"Change how {name}s resolve and close", responses=CONFLICT
    )
    async def patch_closure(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
        body: WorkItemClosurePatch,
        session: TenantSession,
        subject: Admin,
        version: ExpectedVersion,
        response: Response,
        request: Request,
        note: Annotated[
            AuditNote, audited(f"{audit}.settings_changed", object_type=f"{audit}_settings")
        ],
    ) -> WorkItemCatalogueOut:
        """Closure rules, open work, auto-close (needs a channel that tells requesters), reopen."""
        note.details = {"changed_fields": sorted(body.model_fields_set)}
        sent = body.model_dump(include=body.model_fields_set)
        cat = await settings_service.update_closure_settings(
            session,
            wtype,
            expected_version=version,
            values={k: v for k, v in sent.items() if v is not None or k == "auto_close_days"},
            source=source_of(request),
            user_id=subject.user_id,
        )
        set_etag(response, cat.settings_version)
        return await WorkItemCatalogueOut.of(session, cat)

    if wtype.code is WorkItemTypeCode.INCIDENT:

        class ClosedEditLockIn(BaseModel):
            """Lock closed incidents fully, or not (REQ-INC-101)."""

            model_config = ConfigDict(extra="forbid")

            locked: StrictBool

        @router.put(
            "/settings/closed-edit-lock",
            summary="Lock closed incidents fully",
            responses=CONFLICT,
            # Outranks a right, administrators' included: as sensitive as role changes (lane B).
            dependencies=[RecentAuth],
        )
        async def put_closed_edit_lock(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
            body: ClosedEditLockIn,
            session: TenantSession,
            subject: Admin,
            version: ExpectedVersion,
            response: Response,
            request: Request,
            note: Annotated[
                AuditNote,
                audited("incident.closed_edit_lock_changed", object_type="incident_settings"),
            ],
        ) -> WorkItemCatalogueOut:
            """While on, no one edits a closed incident's fields; notes and replies go on."""
            note.details = {"locked": body.locked}
            cat = await settings_service.update_closure_settings(
                session,
                wtype,
                expected_version=version,
                values={"closed_edit_locked": body.locked},
                source=source_of(request),
                user_id=subject.user_id,
            )
            set_etag(response, cat.settings_version)
            return await WorkItemCatalogueOut.of(session, cat)

    @router.get("/categories", summary="Category tree")
    async def categories(session: TenantSession, subject: View) -> list[WorkItemCategoryOut]:
        """Every node, parents first; disabled nodes are marked, not hidden."""
        del subject
        return [
            WorkItemCategoryOut.of(n)
            for n in await settings_service.list_categories(session, wtype)
        ]

    @router.post(
        "/categories",
        summary="Add a category",
        status_code=status.HTTP_201_CREATED,
        response_model=WorkItemCategoryOut,
    )
    async def create_category(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
        body: WorkItemCategoryIn,
        session: TenantSession,
        subject: Admin,
        request: Request,
        note: Annotated[
            AuditNote, audited(f"{audit}.category_created", object_type=f"{audit}_category")
        ],
        idempotency: Idempotency,
    ) -> Response:
        """A new node (at most three levels)."""
        del subject

        async def run() -> Created:
            node = await settings_service.create_category(
                session,
                wtype,
                parent_id=body.parent_id,
                labels=body.labels,
                default_group_id=body.default_group_id,
                source=source_of(request),
            )
            out = WorkItemCategoryOut.of(node)
            note.object_id = str(out.id)
            note.details = {"parent_id": body.parent_id}
            return Created(body=out)

        return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)

    @router.patch("/categories/{category_id}", summary="Change a category", responses=CONFLICT)
    async def patch_category(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
        category_id: uuid.UUID,
        body: WorkItemCategoryPatch,
        session: TenantSession,
        subject: Admin,
        version: ExpectedVersion,
        request: Request,
        note: Annotated[
            AuditNote,
            audited(
                f"{audit}.category_changed",
                object_type=f"{audit}_category",
                object_param="category_id",
            ),
        ],
    ) -> WorkItemCategoryOut:
        """Rename or translate, set its default group, disable or enable."""
        del subject
        note.details = {"changed_fields": sorted(body.model_fields_set)}
        node = await settings_service.update_category(
            session,
            wtype,
            category_id,
            expected_version=version,
            values=body.model_dump(include=body.model_fields_set),
            source=source_of(request),
        )
        return WorkItemCategoryOut.of(node)

    add_list_routes(router, wtype)
    if wtype.code is WorkItemTypeCode.SERVICE_REQUEST:
        add_approval_routes(router, wtype)  # WP-030 s2: before the /{record_id} routes
        add_approver_change_routes(router, wtype)  # WP-047a S2b (REQ-SR-042)
        add_clarification_routes(router, wtype)  # WP-047a S3a (REQ-SR-037)
        add_answer_routes(router, wtype)  # WP-047a S3b (REQ-SR-041)
    elif wtype.code in {
        WorkItemTypeCode.RELEASE,
        WorkItemTypeCode.PROBLEM,
        WorkItemTypeCode.CHANGE,
        WorkItemTypeCode.INCIDENT,
    }:
        # Release and change stage approvals (WP-058a s5, WP-045a) and problem and incident
        # approvals asked ad hoc (WP-044b s4, WP-046b S1): none has a requester's withdrawal (a
        # change is canceled instead).
        add_approval_routes(router, wtype, withdraw=False)
    if wtype.code is WorkItemTypeCode.INCIDENT:
        add_major_routes(router, wtype)  # WP-046b S4: before the /{record_id} routes (/majors)
        add_announce_routes(router, wtype)  # WP-046b S4 (REQ-INC-129)
    if wtype.code is WorkItemTypeCode.CHANGE:
        # WP-045a D6 (REQ-CHG-002): before the /{record_id} routes.

        @router.get("/prefill", summary="A new change's values from another record")
        async def change_prefill(
            record_id: uuid.UUID, session: TenantSession, subject: Create
        ) -> ChangePrefillOut:
            """From an incident, request, problem or release you see; every value is editable."""
            return ChangePrefillOut(**await change_links.prefill(session, subject, record_id))

    if wtype.code is WorkItemTypeCode.PROBLEM:
        # WP-044a s3: before the /{record_id} routes
        add_problem_routes(router, wtype, record_in=WorkItemIn, record_out=WorkItemOut)
    if wtype.code is WorkItemTypeCode.INCIDENT:  # WP-046b S1 (REQ-INC-083): asked ad hoc
        add_approval_request_route(router, wtype, WorkItemOut)
    if wtype.code is WorkItemTypeCode.SERVICE_REQUEST:  # WP-047a S2b (REQ-SR-042): as incidents
        add_approval_request_route(router, wtype, WorkItemOut, action="modify_approvers")
    add_parts_collection_routes(router, wtype)
    add_checklist_collection_routes(router, wtype)  # WP-046a S2: the checklist library
    add_collection_routes(router, wtype)
    add_settings_routes(router, wtype, WorkItemCatalogueOut)
    if wtype.stages is None:
        # ADR-049: life cycle versions of the action-based types; staged types version with
        # their stages (S4c, lane C), so changes and releases get none of these routes yet.
        add_lifecycle_routes(router, wtype)

    @router.post(
        "",
        summary=f"Create {'an' if name[0] in 'aeiou' else 'a'} {name}",
        status_code=status.HTTP_201_CREATED,
        response_model=WorkItemOut,
        responses=CONFLICT,
    )
    async def create(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
        body: WorkItemIn,
        session: TenantSession,
        subject: Create,
        idempotency: Idempotency,
        request: Request,
        policy: Policy,
    ) -> Response:
        """A new record. Send an Idempotency-Key: a retried request returns the same 201."""

        async def run() -> Created:
            values = body.model_dump(exclude_unset=True)
            from_record = values.pop("from_record_id", None)
            if from_record is not None and wtype.code is not WorkItemTypeCode.CHANGE:
                raise service.field_errors([("from_record_id", "not_allowed")])
            draft_form_key = values.pop("draft_form_key", None)
            asset_ids = values.pop("asset_ids", None) or []
            if asset_ids and wtype.code not in _WITH_ASSETS:
                raise service.field_errors([("asset_ids", "not_allowed")])
            ci_ids = values.pop("ci_ids", None) or []
            if ci_ids and not ci_links.links_cis(wtype):
                raise service.field_errors([("ci_ids", "not_allowed")])
            view = await service.create(
                session,
                subject,
                wtype,
                values,
                source=source_of(request),
                holders=policy,
            )
            if from_record is not None:  # REQ-CHG-002: linked to its source, on both records
                await change_links.link_new(
                    session, subject, view.record, from_record, source=source_of(request)
                )
            if asset_ids:  # REQ-AST-025: in the same transaction as the record
                await asset_links.link_new(
                    session, subject, view.record, asset_ids, source=source_of(request)
                )
            if ci_ids:  # WP-053 S5 (REQ-SR-019 AC1): attached even with no CI field shown
                await ci_links.link_new(
                    session, subject, view.record, ci_ids, source=source_of(request)
                )
            # WP-047b S2c (REQ-CAT-009 AC3): a request's chosen assets and CIs, linked.
            await form_links.link_form_records(
                session, subject, view.record, source=source_of(request)
            )
            # REQ-INC-019: the sender's own kept draft of the form goes with the save (lane B 8).
            await drafts.saved(session, subject.user_id, draft_form_key)
            out = WorkItemOut.of(view)
            return Created(
                body=out, headers={"Location": f"{location}/{out.id}", "ETag": f'"{out.version}"'}
            )

        return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)

    if wtype.code is WorkItemTypeCode.SERVICE_REQUEST:

        @router.get("/{record_id}/answer-names", summary="Names of the records the answers chose")
        async def answer_names_route(
            record_id: uuid.UUID, session: TenantSession, subject: View
        ) -> AnswerNamesOut:
            """WP-047b S2c (REQ-CAT-009): each chosen record's name, null when hidden from you."""
            found = await service.get(session, subject, wtype, record_id)
            names = await answer_names.answer_names(
                session, subject, found.record, dict(found.record.answers or {})
            )
            return AnswerNamesOut(names={str(k): v for k, v in names.items()})

    @router.get("/{record_id}", summary=f"Get {'an' if name[0] in 'aeiou' else 'a'} {name}")
    async def get(
        record_id: uuid.UUID, session: TenantSession, subject: View, response: Response
    ) -> WorkItemOut:
        """One record within your view scope (404 otherwise, even if it exists)."""
        found = await service.get(session, subject, wtype, record_id)
        set_etag(response, found.record.version)
        return WorkItemOut.of(found)

    @router.patch("/{record_id}", summary="Edit fields", responses=CONFLICT)
    async def edit(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
        record_id: uuid.UUID,
        body: WorkItemPatch,
        version: ExpectedVersion,
        session: TenantSession,
        subject: Edit,
        response: Response,
        request: Request,
    ) -> WorkItemOut:
        """Change the fields you send. Needs If-Match. Priority by hand needs a reason."""
        values = body.model_dump(include=body.model_fields_set)
        reason = values.pop("edit_reason", None)
        try:
            view = await service.update(
                session,
                subject,
                wtype,
                record_id,
                expected_version=version,
                values=values,
                source=source_of(request),
                reason=reason,
                facts=RequestFacts.of(request),
            )
        except Conflict as refused:  # D-192: a requested-for change in fulfilment; history says so
            await restarts.note_refused_in_own_session(
                request.app.state.db,
                request.state.tenant_context,
                record_id,
                refused,
                source=source_of(request),
            )
            raise
        set_etag(response, view.record.version)
        return WorkItemOut.of(view)

    @router.get(
        "/{record_id}/cancellation-request", summary="The requester's waiting ask to cancel"
    )
    async def cancellation_request(
        record_id: uuid.UUID, session: TenantSession, subject: View
    ) -> CancellationRequestOut:
        """What the requester asked and when, and whether you decide it; 404 when none waits."""
        found = await requester_requests.waiting_ask(session, subject, wtype, record_id)
        return CancellationRequestOut(
            id=found.ask.id,
            reason=found.ask.reason,
            requested_by=found.ask.requested_by,
            asked_at=found.ask.created_at,
            may_decide=found.may_decide,
            deciders=found.deciders,
        )

    @router.post(
        "/{record_id}/cancellation-request/decide",
        summary="Decide a requester's ask to cancel",
        status_code=status.HTTP_204_NO_CONTENT,
        responses=CONFLICT,
    )
    async def decide_cancellation(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
        record_id: uuid.UUID,
        body: CancellationDecisionIn,
        session: TenantSession,
        subject: View,
        request: Request,
        policy: Policy,
    ) -> Response:
        """Approve or decline a requester's ask to cancel (WP-046b S5, REQ-INC-148 AC1).

        Approving cancels the record as you, with the requester's reason; declining sends your
        note to the requester. The assignee decides; with none, whoever may edit it. 404 when
        nothing is waiting.
        """
        await requester_requests.decide(
            session,
            subject,
            wtype,
            record_id,
            approve=body.approve,
            note=body.note,
            reason_code=body.reason_code,
            source=source_of(request),
            policy=policy,
        )
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.post("/{record_id}/actions/{action}", summary="Run a status action", responses=CONFLICT)
    async def act(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
        record_id: uuid.UUID,
        action: WorkItemAction,
        version: ExpectedVersion,
        session: TenantSession,
        subject: View,
        response: Response,
        request: Request,
        policy: Policy,
        body: WorkItemTransitionIn | None = None,
    ) -> WorkItemOut:
        """Only the actions the life cycle allows from the current status; some need a reason.

        Start work on an unassigned record takes it for you first (`group_id` as with Take).
        """
        view = await service.transition(
            session,
            subject,
            wtype,
            record_id,
            action,
            expected_version=version,
            reason_code=body.reason_code if body else None,
            reason_text=body.reason_text if body else None,
            source=source_of(request),
            holders=policy,
            group_id=body.group_id if body else None,
            closing_input=MoveInput(
                resolution=body.resolution,
                closure_code=body.closure_code,
                confirm_open_work=body.confirm_open_work,
            )
            if body
            else None,
        )
        set_etag(response, view.record.version)
        return WorkItemOut.of(view)

    # Downtime windows: planned and actual on changes and releases (REQ-REL-027); WP-053 S5
    # (REQ-CMDB-020 AC3): an incident records the actual, unplanned downtime it caused.
    if wtype.stages is not None or wtype.code is WorkItemTypeCode.INCIDENT:

        @router.get("/{record_id}/downtimes", summary="Downtime windows")
        async def get_downtimes(
            record_id: uuid.UUID, session: TenantSession, subject: View
        ) -> list[DowntimeOut]:
            """Planned and actual windows, by start."""
            _record, rows = await service.downtimes(session, subject, wtype, record_id)
            return [DowntimeOut.of(r) for r in rows]

        @router.post(
            "/{record_id}/downtimes",
            summary="Add a downtime window",
            status_code=status.HTTP_201_CREATED,
            response_model=DowntimeOut,
        )
        async def add_downtime(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
            record_id: uuid.UUID,
            body: DowntimeIn,
            session: TenantSession,
            subject: Edit,
            idempotency: Idempotency,
            request: Request,
        ) -> Response:
            """Send an Idempotency-Key: a retry returns the same 201."""

            async def run() -> Created:
                row = await service.save_downtime(
                    session,
                    subject,
                    wtype,
                    record_id,
                    None,
                    values=body.model_dump(include=body.model_fields_set),
                    expected_version=0,
                    source=source_of(request),
                )
                out = DowntimeOut.of(row)
                return Created(body=out, headers={"ETag": f'"{out.version}"'})

            return await idempotency.run(body, run)

        @router.patch(
            "/{record_id}/downtimes/{downtime_id}",
            summary="Change a downtime window",
            responses=CONFLICT,
        )
        async def patch_downtime(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
            record_id: uuid.UUID,
            downtime_id: uuid.UUID,
            body: DowntimeIn,
            version: ExpectedVersion,
            session: TenantSession,
            subject: Edit,
            response: Response,
            request: Request,
        ) -> DowntimeOut:
            """If-Match: the window's version."""
            row = await service.save_downtime(
                session,
                subject,
                wtype,
                record_id,
                downtime_id,
                values=body.model_dump(include=body.model_fields_set),
                expected_version=version,
                source=source_of(request),
            )
            set_etag(response, row.version)
            return DowntimeOut.of(row)

        @router.delete(
            "/{record_id}/downtimes/{downtime_id}",
            summary="Remove a downtime window",
            status_code=status.HTTP_204_NO_CONTENT,
            responses=CONFLICT,
        )
        async def delete_downtime(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
            record_id: uuid.UUID,
            downtime_id: uuid.UUID,
            version: ExpectedVersion,
            session: TenantSession,
            subject: Edit,
            request: Request,
        ) -> Response:
            """If-Match: the window's version."""
            await service.remove_downtime(
                session,
                subject,
                wtype,
                record_id,
                downtime_id,
                expected_version=version,
                source=source_of(request),
            )
            return Response(status_code=status.HTTP_204_NO_CONTENT)

    if wtype.stages is not None:  # ADR-041: staged types move by listed status transitions

        @router.get(
            "/{record_id}/approvals/preview", summary="Who would approve the record's stage"
        )
        async def approvals_preview(
            record_id: uuid.UUID,
            session: TenantSession,
            subject: View,
            stage: Annotated[str | None, Query(max_length=40)] = None,
        ) -> ChangeApprovalPreviewOut | None:
            """Before a submit: who would approve, who is left out and why (REQ-CHG-039).

            Also whether the approval administrators decide too. Null: the stage needs no
            approval. Changes nothing.
            """
            # Every staged type (QA P5-08: a release moved into an approval nobody
            # could give, with no warning; changes warned).
            found = await board_service.preview(session, subject, record_id, stage, wtype=wtype)
            if found is None:
                return None
            ids = {*found.named, *(u for u, _ in found.barred)}
            people = people_out(await user_contacts(session, sorted(str(u) for u in ids)))
            return ChangeApprovalPreviewOut.of(found, people)

        @router.get("/{record_id}/stages", summary="The stage rail and the moves from here")
        async def stage_panel(
            record_id: uuid.UUID, session: TenantSession, subject: View, response: Response
        ) -> StagePanelOut:
            """Each stage on the record's path (done, current, skipped, future) and its moves."""
            panel = await service.stage_panel(session, subject, wtype, record_id)
            set_etag(response, panel.record.version)
            return StagePanelOut.of(panel)

        @router.get("/{record_id}/schedule", summary="Each stage's dates and outcome")
        async def get_schedule(
            record_id: uuid.UUID, session: TenantSession, subject: View
        ) -> list[StageScheduleOut]:
            """The stages on the record's path, in order; actual dates are set by the engine."""
            _record, rows = await service.stage_schedules(session, subject, wtype, record_id)
            return [
                StageScheduleOut(
                    stage=stage,
                    **{n: getattr(row, n) if row else None for n in service.SCHEDULE_FIELDS},
                    version=row.version if row else 0,
                    overdue=service.schedule_overdue(row),
                )
                for stage, row in rows
            ]

        @router.patch(
            "/{record_id}/schedule/{stage}",
            summary="Change a stage's dates or outcome",
            responses=CONFLICT,
        )
        async def patch_schedule(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
            record_id: uuid.UUID,
            stage: str,
            body: StageScheduleIn,
            version: ExpectedVersion,
            session: TenantSession,
            subject: Edit,
            response: Response,
            request: Request,
        ) -> StageScheduleOut:
            """If-Match: the stage row's version (0 before anything is set)."""
            sent = body.model_dump(include=body.model_fields_set - {"reason"})
            row = await service.update_stage_schedule(
                session,
                subject,
                wtype,
                record_id,
                stage,
                values=sent,
                expected_version=version,
                reason=body.reason,
                source=source_of(request),
            )
            await _audit_reapproval(session, request, wtype, record_id)
            corrected = sorted(set(sent) & {"actual_start", "actual_end"})
            if corrected and wtype.code is WorkItemTypeCode.CHANGE:
                # REQ-CHG-016 AC2: a corrected actual time is audited, with its reason.
                await record_audit(
                    session,
                    action_code="change.actual_time_corrected",
                    facts=RequestFacts.of(request),
                    object_type="change",
                    object_id=record_id,
                    details={"stage": stage, "fields": corrected, "reason": body.reason},
                )
            set_etag(response, row.version)
            return StageScheduleOut(
                stage=stage,
                **{n: getattr(row, n) for n in service.SCHEDULE_FIELDS},
                version=row.version,
            )

        @router.post("/{record_id}/moves", summary="Move to a listed status", responses=CONFLICT)
        async def move(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
            record_id: uuid.UUID,
            body: StageMoveIn,
            version: ExpectedVersion,
            session: TenantSession,
            subject: View,
            response: Response,
            request: Request,
        ) -> WorkItemOut:
            """Only moves listed from the current status on the record's path.

            A completing status moves on to the next stage in the same save. Needs If-Match.
            """
            view = await service.move_status(
                session,
                subject,
                wtype,
                record_id,
                target=body.to_status,
                expected_version=version,
                reason_code=body.reason_code,
                reason_text=body.reason_text,
                source=source_of(request),
                closing_input=MoveInput(
                    resolution=body.resolution,
                    closure_code=body.closure_code,
                    confirm_open_work=body.confirm_open_work,
                ),
                fields=body.fields,
            )
            if wtype.code is WorkItemTypeCode.CHANGE:  # REQ-CHG-039: a fallback is audited
                facts = RequestFacts.of(request)
                for row in await stage_approvals.rerouted_in_this_save(session, record_id):
                    await record_audit(
                        session,
                        action_code="change.approval_rerouted",
                        facts=facts,
                        object_type="change",
                        object_id=record_id,
                        details={
                            "approval_id": str(row.id),
                            "stage": row.record_stage,
                            "level": row.stage,
                            "reason": row.route_reason,
                            "to": "approval_administrators",
                            "board_id": str(row.board_id) if row.board_id else None,
                        },
                    )
            set_etag(response, view.record.version)
            return WorkItemOut.of(view)

    if wtype.plan_sections:  # REQ-REL-025: the plan's rich-text sections

        @router.get("/{record_id}/plan", summary="The plan's sections")
        async def get_plan(
            record_id: uuid.UUID, session: TenantSession, subject: View
        ) -> list[PlanSectionOut]:
            """Every section of the type, in order (version 0: not written yet)."""
            _record, rows = await service.plan_sections(session, subject, wtype, record_id)
            return [
                PlanSectionOut(
                    section=name,
                    content=row.content if row else None,
                    version=row.version if row else 0,
                    updated_at=row.updated_at if row else None,
                    updated_by=row.updated_by if row else None,
                )
                for name, row in rows
            ]

        @router.put(
            "/{record_id}/plan/{section}", summary="Write a plan section", responses=CONFLICT
        )
        async def put_plan(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
            record_id: uuid.UUID,
            section: str,
            body: PlanSectionIn,
            version: ExpectedVersion,
            session: TenantSession,
            subject: Edit,
            response: Response,
            request: Request,
        ) -> PlanSectionOut:
            """If-Match: this section's version (0 the first time); other sections never clash."""
            row = await service.put_plan_section(
                session,
                subject,
                wtype,
                record_id,
                section,
                content=body.content,
                expected_version=version,
                source=source_of(request),
                convert_to_normal=body.convert_to_normal is True,
            )
            await _audit_reapproval(session, request, wtype, record_id)
            set_etag(response, row.version)
            return PlanSectionOut(
                section=section,
                content=row.content,
                version=row.version,
                updated_at=row.updated_at,
                updated_by=row.updated_by,
            )

    if wtype.roles:  # REQ-REL-023, -024: named roles on the record

        @router.get("/roles/{role}/candidates", summary="People who may hold a role")
        async def role_candidates(  # noqa: PLR0913, PLR0917 - FastAPI dependencies and query
            role: str,
            session: TenantSession,
            subject: View,
            policy: Policy,
            search: Annotated[str | None, Query(max_length=200)] = None,
            limit: Annotated[int, Query(ge=1, le=50)] = 20,
        ) -> list[PersonOptionOut]:
            """Only people the role allows (REQ-REL-024): active, and eligible by its rule."""
            found = await service.role_candidates(
                session, subject, wtype, role, search=search, holders=policy, limit=limit
            )
            return [PersonOptionOut(id=i, name=n) for i, n in found]

        @router.get("/{record_id}/roles", summary="The record's roles and their holders")
        async def get_roles(
            record_id: uuid.UUID, session: TenantSession, subject: View, response: Response
        ) -> RolesOut:
            """Every role in order with its holders (people and groups)."""
            view = await service.roles_of(session, subject, wtype, record_id)
            set_etag(response, view.record.version)
            return RolesOut.of(view)

        @router.put("/{record_id}/roles/{role}", summary="Set who holds a role", responses=CONFLICT)
        async def put_role(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
            record_id: uuid.UUID,
            role: str,
            body: RoleHoldersIn,
            version: ExpectedVersion,
            session: TenantSession,
            subject: Edit,
            response: Response,
            request: Request,
            policy: Policy,
        ) -> RolesOut:
            """Needs If-Match (the record's version). Only eligible, active people (REQ-REL-024)."""
            view = await service.set_role(
                session,
                subject,
                wtype,
                record_id,
                role,
                user_ids=body.user_ids,
                group_ids=body.group_ids,
                expected_version=version,
                source=source_of(request),
                holders=policy,
            )
            set_etag(response, view.record.version)
            return RolesOut.of(view)

    if wtype.code is WorkItemTypeCode.RELEASE:  # REQ-REL-037: parent and sub-releases

        @router.get("/{record_id}/sub-releases", summary="The release's sub-releases")
        async def get_sub_releases(
            record_id: uuid.UUID, session: TenantSession, subject: View
        ) -> list[SubReleaseOut]:
            """With their stage and status, live; ones you may not see show only that they exist."""
            found = await release_links.sub_releases(session, subject, wtype, record_id)
            return [SubReleaseOut(**vars(s)) for s in found]

        @router.put("/{record_id}/parent", summary="Make it a sub-release of another release")
        async def put_parent(
            record_id: uuid.UUID,
            body: ParentIn,
            session: TenantSession,
            subject: Edit,
            request: Request,
        ) -> ParentOut:
            """One parent at most; loops are refused (REQ-REL-037 AC1). Null removes it."""
            parent = await release_links.set_parent(
                session, subject, wtype, record_id, body.parent_id, source=source_of(request)
            )
            return ParentOut(parent_id=parent)

        @router.post(
            "/{record_id}/changes/close",
            summary="Close the release's changes you may close",
            responses=CONFLICT,
        )
        async def close_release_changes(
            record_id: uuid.UUID,
            body: CloseLinkedChangesIn,
            session: TenantSession,
            subject: View,
            request: Request,
        ) -> list[LinkedChangeClosedOut]:
            """REQ-REL-052: each change not closed yet closes by its own close, with this code.

            As you: one you may not close (your right, its life cycle, its rules or open work) is
            skipped with why, never forced. Nothing on the release itself changes.
            """
            found = await release_links.close_linked_changes(
                session,
                subject,
                wtype,
                record_id,
                closure_code=body.closure_code,
                source=source_of(request),
            )
            return [LinkedChangeClosedOut(**vars(f)) for f in found]

        @router.get("/{record_id}/follow-ups", summary="What was made after the release failed")
        async def get_follow_ups(
            record_id: uuid.UUID, session: TenantSession, subject: View
        ) -> list[ReleaseFollowUpOut]:
            """The problems it caused and the releases that follow it up, those you may see."""
            found = await release_links.follow_ups(session, subject, record_id)
            return [ReleaseFollowUpOut(**vars(f)) for f in found]

        @router.post(
            "/{record_id}/follow-ups",
            summary="Make a problem or a follow-up release after a failed deployment",
            status_code=status.HTTP_201_CREATED,
            response_model=ReleaseFollowUpOut,
            responses=CONFLICT,
        )
        async def post_follow_up(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
            record_id: uuid.UUID,
            body: ReleaseFollowUpIn,
            session: TenantSession,
            subject: View,
            policy: Policy,
            idempotency: Idempotency,
            request: Request,
        ) -> Response:
            """Only on a failed or rolled-back release (409 release_not_failed, REQ-REL-053 AC2).

            Needs the new record's create permission. The problem is linked as caused by the
            release, the release as following it, and both records keep the link in history.
            """

            async def run() -> Created:
                made = await release_links.create_follow_up(
                    session,
                    subject,
                    record_id,
                    kind=body.kind,
                    title=body.subject.strip(),
                    holders=policy,
                    source=source_of(request),
                )
                return Created(
                    body=ReleaseFollowUpOut(
                        id=made.id,
                        display_id=made.display_id,
                        subject=made.subject,
                        type=made.type,
                        relation="caused_problem"
                        if body.kind == "problem"
                        else "follow_up_release",
                        status_category=made.status_category,
                    )
                )

            return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)

        # WP-058b S1 (REQ-REL-033): the changes in the release, live on both records.
        @router.get("/{record_id}/changes", summary="The changes in the release")
        async def get_release_changes(
            record_id: uuid.UUID, session: TenantSession, subject: View
        ) -> list[ReleaseChangeOut]:
            """With their stage and status; one you may not see shows only that it exists (AC3)."""
            found = await release_links.release_changes(session, subject, wtype, record_id)
            return [
                ReleaseChangeOut(
                    id=c.id,
                    visible=c.seen,
                    display_id=c.display_id,
                    subject=c.subject,
                    stage=c.stage,
                    status=c.status,
                    status_category=c.status_category,
                )
                for c in found
            ]

        @router.post(
            "/{record_id}/changes",
            summary="Put a change in the release",
            status_code=status.HTTP_204_NO_CONTENT,
        )
        async def post_release_change(
            record_id: uuid.UUID,
            body: ReleaseChangeIn,
            session: TenantSession,
            subject: Edit,
            request: Request,
        ) -> None:
            """A change is in one open release at most: another is refused, naming it (AC2)."""
            await release_links.add_change(
                session, subject, wtype, record_id, body.change_id, source=source_of(request)
            )

        @router.delete(
            "/{record_id}/changes/{change_id}",
            summary="Take a change out of the release",
            status_code=status.HTTP_204_NO_CONTENT,
        )
        async def delete_release_change(
            record_id: uuid.UUID,
            change_id: uuid.UUID,
            session: TenantSession,
            subject: Edit,
            request: Request,
        ) -> None:
            """History on both records."""
            await release_links.remove_change(
                session, subject, wtype, record_id, change_id, source=source_of(request)
            )

    if wtype.code is WorkItemTypeCode.RELEASE:  # REQ-REL-002..005: a release's own fields

        @router.get("/{record_id}/details", summary="The release's own fields")
        async def get_details(
            record_id: uuid.UUID, session: TenantSession, subject: View, response: Response
        ) -> ReleaseDetailsOut:
            """Type, risk, version, build, reason, notes, dates and the release's people."""
            found = await service.release_details(session, subject, wtype, record_id)
            set_etag(response, found.record.version)
            return ReleaseDetailsOut.of(found)

        @router.post(
            "/{record_id}/copy",
            summary="Copy the release into a new one",
            status_code=status.HTTP_201_CREATED,
            response_model=WorkItemOut,
        )
        async def copy_release(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
            record_id: uuid.UUID,
            session: TenantSession,
            subject: Create,
            idempotency: Idempotency,
            request: Request,
            policy: Policy,
        ) -> Response:
            """A new release from this one's fields (REQ-REL-009).

            Never stage progress, approvals, dates or worklogs. Send an Idempotency-Key: a retry
            returns the same 201.
            """

            async def run() -> Created:
                view = await service.copy_release(
                    session, subject, wtype, record_id, source=source_of(request), holders=policy
                )
                out = WorkItemOut.of(view)
                return Created(
                    body=out,
                    headers={"Location": f"{location}/{out.id}", "ETag": f'"{out.version}"'},
                )

            return await idempotency.run({"copy_of": str(record_id)}, run)

        @router.patch(
            "/{record_id}/details", summary="Change the release's own fields", responses=CONFLICT
        )
        async def patch_details(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
            record_id: uuid.UUID,
            body: ReleaseDetailsIn,
            version: ExpectedVersion,
            session: TenantSession,
            subject: Edit,
            response: Response,
            request: Request,
            policy: Policy,
        ) -> ReleaseDetailsOut:
            """Needs If-Match (the release's version). A risk change needs `risk_reason`.

            The manager and engineer are the release's roles too: only eligible people.
            """
            sent = body.model_dump(include=body.model_fields_set - {"risk_reason"})
            view = await service.update_release_details(
                session,
                subject,
                wtype,
                record_id,
                expected_version=version,
                values=sent,
                source=source_of(request),
                risk_reason=body.risk_reason,
                holders=policy,
            )
            set_etag(response, view.record.version)
            return ReleaseDetailsOut.of(view)

    if wtype.code is WorkItemTypeCode.CHANGE:  # REQ-CHG-005, -011: a change's own fields

        @router.post(
            "/{record_id}/copy",
            summary="Copy the change into a new one",
            status_code=status.HTTP_201_CREATED,
            response_model=WorkItemOut,
        )
        async def copy_change(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
            record_id: uuid.UUID,
            body: ChangeCopyIn,
            session: TenantSession,
            subject: Create,
            idempotency: Idempotency,
            request: Request,
            policy: Policy,
        ) -> Response:
            """A new change from this one's fields, and the plans or roles chosen (REQ-CHG-003).

            Never its approvals, history or schedule. Send an Idempotency-Key: a retry returns
            the same 201.
            """

            async def run() -> Created:
                made = await change_links.copy_change(
                    session,
                    subject,
                    record_id,
                    parts_chosen=frozenset(body.parts),
                    source=source_of(request),
                    holders=policy,
                )
                view = await service.get(session, subject, wtype, made.id)
                out = WorkItemOut.of(view)
                return Created(
                    body=out,
                    headers={"Location": f"{location}/{out.id}", "ETag": f'"{out.version}"'},
                )

            return await idempotency.run({"copy_of": str(record_id), **body.model_dump()}, run)

        @router.get("/{record_id}/details", summary="The change's own fields")
        async def get_change_details(
            record_id: uuid.UUID, session: TenantSession, subject: View, response: Response
        ) -> ChangeDetailsOut:
            """The change type and the reason for change."""
            found = await service.details(session, subject, wtype, record_id)
            set_etag(response, found.record.version)
            return ChangeDetailsOut.of(found)

        @router.get(
            "/{record_id}/approvals/changes-since",
            summary="What changed since the change's stages were approved",
        )
        async def approval_changes_since(
            record_id: uuid.UUID, session: TenantSession, subject: View
        ) -> list[StageChangesOut]:
            """Per approved stage, field by field, with what each change does (REQ-CHG-053)."""
            found = await reapproval_service.changes_since(session, subject, record_id)
            return [StageChangesOut.of(s) for s in found]

        @router.post(
            "/{record_id}/emergency-override",
            summary="Keep a change going that was sent back for approval",
            responses=CONFLICT,
        )
        async def emergency_override(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
            record_id: uuid.UUID,
            body: EmergencyOverrideIn,
            version: ExpectedVersion,
            session: TenantSession,
            subject: View,
            response: Response,
            request: Request,
            note: Annotated[
                AuditNote,
                # The dependency also logs a refused attempt (lane B's #327 review).
                audited(
                    "change.emergency_override", object_type="change", object_param="record_id"
                ),
            ],
        ) -> WorkItemOut:
            """Needs changes.emergency_override, a reason and If-Match (D-144).

            The re-approval is withdrawn, the change returns where it was, and its review
            becomes mandatory. Audited with the reason, refused attempts too.
            """
            note.reason = body.reason
            updated = await reapproval_service.emergency_override(
                session,
                subject,
                record_id,
                reason=body.reason,
                expected_version=version,
                source=source_of(request),
            )
            note.details = {"stage": updated.stage, "status": updated.status}
            view = await service.get(session, subject, wtype, record_id)
            set_etag(response, view.record.version)
            return WorkItemOut.of(view)

        @router.post(
            "/{record_id}/approvals/reapproval-preview",
            summary="Would this save send the change back for approval?",
        )
        async def reapproval_preview(
            record_id: uuid.UUID, body: ReapprovalPreviewIn, session: TenantSession, subject: View
        ) -> list[StageChangesOut]:
            """The approved stages the proposed window or risk would send the change back to.

            Empty: the save keeps every approval. Changes nothing (REQ-CHG-053, Haider).
            """
            found = await reapproval_service.preview(
                session,
                subject,
                record_id,
                reapproval_service.Proposed(body.window_start, body.window_end, body.risk),
            )
            return [StageChangesOut.of(s) for s in found]

        @router.get("/{record_id}/risk/questionnaire", summary="The change's risk questionnaire")
        async def risk_questionnaire(
            record_id: uuid.UUID, session: TenantSession, subject: View
        ) -> ChangeRiskQuestionnaireOut:
            """Its template's own, else Appendix A's (REQ-CHG-057)."""
            asked = await risk_service.questionnaire(session, subject, record_id)
            return ChangeRiskQuestionnaireOut.model_validate(risk_rules.questionnaire_json(asked))

        @router.put(
            "/{record_id}/risk/assessment",
            summary="Answer the risk questionnaire",
            responses=CONFLICT,
        )
        async def assess_risk(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
            record_id: uuid.UUID,
            body: ChangeRiskAssessmentIn,
            version: ExpectedVersion,
            session: TenantSession,
            subject: Edit,
            response: Response,
            request: Request,
        ) -> ChangeDetailsOut:
            """Scores the answers and sets the calculated risk (If-Match: the change's version)."""
            view = await risk_service.assess(
                session,
                subject,
                record_id,
                answers=body.answers,
                expected_version=version,
                source=source_of(request),
            )
            await _audit_reapproval(session, request, wtype, record_id)
            set_etag(response, view.record.version)
            return ChangeDetailsOut.of(view)

        @router.patch(
            "/{record_id}/details", summary="Change the change's own fields", responses=CONFLICT
        )
        async def patch_change_details(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
            record_id: uuid.UUID,
            body: ChangeDetailsIn,
            version: ExpectedVersion,
            session: TenantSession,
            subject: Edit,
            response: Response,
            request: Request,
        ) -> ChangeDetailsOut:
            """Needs If-Match (the change's version). Send only what you change; null clears."""
            view = await service.update_details(
                session,
                subject,
                wtype,
                record_id,
                expected_version=version,
                values=body.model_dump(include=body.model_fields_set),
                source=source_of(request),
            )
            await _audit_reapproval(session, request, wtype, record_id)
            set_etag(response, view.record.version)
            return ChangeDetailsOut.of(view)

    @router.post(
        "/{record_id}/resolution/confirm",
        summary="The requester confirms the resolution",
        responses=CONFLICT,
    )
    async def confirm_resolution(
        record_id: uuid.UUID, session: TenantSession, subject: SignedIn, request: Request
    ) -> ResolutionAnswerOut:
        """Closes it with the requester as actor (REQ-INC-096). 409 `not_resolved` otherwise."""
        answered = await resolution.confirm(
            session, subject, wtype, record_id, source=source_of(request)
        )
        return ResolutionAnswerOut.of(answered)

    @router.post(
        "/{record_id}/resolution/reject",
        summary="The requester says it is not fixed",
        responses=CONFLICT,
    )
    async def reject_resolution(
        record_id: uuid.UUID,
        body: ResolutionRejectIn,
        session: TenantSession,
        subject: SignedIn,
        request: Request,
    ) -> ResolutionAnswerOut:
        """Reopens it to in progress; the comment is a public reply by the requester."""
        answered = await resolution.reject(
            session, subject, wtype, record_id, comment=body.comment, source=source_of(request)
        )
        return ResolutionAnswerOut.of(answered)

    @router.post("/{record_id}/assign", summary="Assign or reassign", responses=CONFLICT)
    async def assign(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
        record_id: uuid.UUID,
        body: WorkItemAssignIn,
        version: ExpectedVersion,
        session: TenantSession,
        subject: Assign,
        response: Response,
        request: Request,
        policy: Policy,
    ) -> WorkItemOut:
        """Set group and technician. A move out of your reach needs `confirm_lose_access`."""
        view = await service.assign(
            session,
            subject,
            wtype,
            record_id,
            expected_version=version,
            group_id=body.group_id,
            technician_id=body.technician_id,
            reason_code=body.reason_code,
            reason_text=body.reason_text,
            confirm_lose_access=body.confirm_lose_access,
            keep_following=body.keep_following,
            source=source_of(request),
            holders=policy,
        )
        set_etag(response, view.record.version)
        return WorkItemOut.of(view)

    @router.post("/{record_id}/take", summary="Take it yourself", responses=CONFLICT)
    async def take(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
        record_id: uuid.UUID,
        version: ExpectedVersion,
        session: TenantSession,
        subject: Take,
        response: Response,
        request: Request,
        policy: Policy,
        body: WorkItemTakeIn | None = None,
    ) -> WorkItemOut:
        """You become the technician; with no group, your only group is set (or you choose)."""
        view = await service.take(
            session,
            subject,
            wtype,
            record_id,
            expected_version=version,
            group_id=body.group_id if body else None,
            source=source_of(request),
            holders=policy,
        )
        set_etag(response, view.record.version)
        return WorkItemOut.of(view)

    @router.put(
        "/{record_id}/due-dates/{kind}",
        summary="Set or clear a due date by hand",
        responses=CONFLICT,
        dependencies=[
            audited(f"{audit}.due_date_changed", object_type=audit, object_param="record_id")
        ],
    )
    async def set_due_date(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
        record_id: uuid.UUID,
        kind: SlaKind,
        body: WorkItemDueDateIn,
        version: ExpectedVersion,
        session: TenantSession,
        subject: DueDates,
        response: Response,
        request: Request,
    ) -> WorkItemOut:
        """REQ-SLA-028: the date stays through priority and policy changes until cleared."""
        view = await service.set_due_date(
            session,
            subject,
            wtype,
            record_id,
            kind=kind,
            due_at=body.due_at,
            reason=body.reason,
            expected_version=version,
            source=source_of(request),
        )
        set_etag(response, view.record.version)
        return WorkItemOut.of(view)

    @router.delete(
        "/{record_id}",
        summary="Move to the trash",
        status_code=status.HTTP_204_NO_CONTENT,
        responses=CONFLICT,
        dependencies=[audited(f"{audit}.deleted", object_type=audit, object_param="record_id")],
    )
    async def delete(
        record_id: uuid.UUID,
        version: ExpectedVersion,
        session: TenantSession,
        subject: Delete,
        request: Request,
    ) -> Response:
        """Soft delete: recoverable from the trash with POST …/restore."""
        await service.remove(
            session, subject, wtype, record_id, expected_version=version, source=source_of(request)
        )
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.post(
        "/{record_id}/restore",
        summary="Restore from the trash",
        responses=CONFLICT,
        dependencies=[audited(f"{audit}.restored", object_type=audit, object_param="record_id")],
    )
    async def restore(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
        record_id: uuid.UUID,
        version: ExpectedVersion,
        session: TenantSession,
        subject: Delete,
        response: Response,
        request: Request,
    ) -> WorkItemOut:
        """Take it out of the trash, as it was."""
        view = await service.restore(
            session, subject, wtype, record_id, expected_version=version, source=source_of(request)
        )
        set_etag(response, view.record.version)
        return WorkItemOut.of(view)

    @router.post(
        "/assignment/test",
        summary="Test routing and auto-assignment on sample values",
        responses=RESPONSES,
    )
    async def test_assignment(
        body: AssignmentTestIn, session: TenantSession, subject: View, policy: Policy
    ) -> AssignmentTestOut:
        """REQ-ASG-015 AC2: automation admins only. The same live steps as a save; no writes."""
        found = await service.test_assignment(session, subject, wtype, body.values, holders=policy)
        if found.refusal is not None:
            raise refusal_error(found.refusal)  # the save would be refused the same way
        routing = found.routing
        preview = found.assignment
        result = preview.result if preview is not None else None
        candidates = list(result.candidates) if result is not None else []
        names = await user_contacts(session, [c.user_id for c in candidates])
        return AssignmentTestOut(
            rules_set=sorted(found.values),
            routing_reason=routing.reason if routing else None,
            routing_rule_id=uuid.UUID(routing.rule_id) if routing and routing.rule_id else None,
            routing_rule=routing.rule if routing else None,
            rules_checked=[
                RuleCheckOut(rule_id=uuid.UUID(c.rule_id), outcome=c.outcome)
                for c in found.rules_checked
            ],
            group_id=uuid.UUID(found.group_id) if found.group_id else None,
            assignment_skipped=preview.skipped if preview is not None else None,
            method=result.choice.method.value if result else None,
            assignment_reason=result.choice.reason if result else None,
            technician_id=(
                uuid.UUID(result.choice.user_id) if result and result.choice.user_id else None
            ),
            load_cap=result.load_cap if result else None,
            candidates=[
                CandidateOut(
                    user_id=uuid.UUID(c.user_id),
                    outcome=c.outcome,  # type: ignore[arg-type]  # the domain's codes
                    load=c.load,
                    open_count=c.open_count,
                )
                for c in candidates
            ],
            people=_people(names),
        )

    @router.get("/{record_id}/automation", summary="Automation log of the record")
    async def automation_log(
        record_id: uuid.UUID, session: TenantSession, subject: View
    ) -> list[AutomationRunOut]:
        """Triggers' outcomes per action and loop stops, newest first (kept 30 days)."""
        rows = await service.automation_log(session, subject, wtype, record_id)
        considered = may_manage_automation(subject, wtype.code.value)
        found = [AutomationRunOut.model_validate(r, from_attributes=True) for r in rows]
        for run in found:  # REQ-ASG-015: who was considered, automation admins only
            run.detail = shown_detail(run.detail, considered=considered)
        return found

    @router.get("/{record_id}/sla", summary="SLA")
    async def sla_panel(
        record_id: uuid.UUID, session: TenantSession, subject: View
    ) -> WorkItemSlaOut:
        """The record's SLA: the policy, why it applies, each target and its due date."""
        return WorkItemSlaOut.of(await service.sla_panel(session, subject, wtype, record_id))

    @router.put(
        "/{record_id}/sla/breach-reason",
        summary="Say why the SLA was breached",
        status_code=status.HTTP_204_NO_CONTENT,
        dependencies=[
            audited("sla.breach_reason_given", object_type="work_item", object_param="record_id")
        ],
    )
    async def give_breach_reason(
        record_id: uuid.UUID,
        body: BreachReasonIn,
        session: TenantSession,
        subject: Edit,
    ) -> None:
        """REQ-SLA-021: an enabled reason from the tenant's list (who may edit the record)."""
        record = await service.visible_record(session, subject, wtype, record_id)
        await sla.give_breach_reason(
            session, subject, wtype.code.value, record.id, body.reason_id, now=datetime.now(UTC)
        )
        # Mirrored on the record for reports (an SLA stamp like the breach flags: no version).
        record.sla_breach_reason_id = body.reason_id

    @router.get("/{record_id}/history", summary="History")
    async def history(  # noqa: PLR0913, PLR0917 - FastAPI dependencies and query options
        record_id: uuid.UUID,
        session: TenantSession,
        subject: View,
        cursor: Annotated[
            str | None, Query(description="next_cursor of the previous page.")
        ] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
        actors: Annotated[Actors, Query(description="people, automation or all")] = "all",
    ) -> WorkItemHistoryOut:
        """Every save, newest first, in true order: who, when, from where, what, why."""
        entries, next_cursor, names, people = await service.history(
            session, subject, wtype, record_id, before=_cursor(cursor), limit=limit, actors=actors
        )
        audit = (
            await entries_for_changes(session, [e.change_id for e in entries])
            if subject.holds("audit.view")
            else {}
        )
        considered = may_manage_automation(subject, wtype.code.value)
        if considered:
            # REQ-ASG-015: the people auto-assignment considered, named for automation admins.
            ids = [
                str(c.get("user_id"))
                for e in entries
                if isinstance(e.automation_ref, dict)
                for c in (e.automation_ref.get("candidates") or [])
                if isinstance(c, dict) and str(c.get("user_id")) not in people
            ]
            if ids:
                people = {**people, **await user_contacts(session, ids)}
        return WorkItemHistoryOut(
            items=[
                WorkItemHistoryEntryOut.of(e, names, audit, candidates=considered) for e in entries
            ],
            next_cursor=None if next_cursor is None else _cursor_text(*next_cursor),
            people=_people(people),
        )

    if wtype.code is WorkItemTypeCode.INCIDENT:  # WP-046a S5c: copy N times (REQ-INC-033)

        @router.post(
            "/{record_id}/copies",
            summary=f"Copy the {name} one or more times",
            status_code=status.HTTP_201_CREATED,
            response_model=RecordCopiesOut,
        )
        async def copy_records(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
            record_id: uuid.UUID,
            body: RecordCopiesIn,
            session: TenantSession,
            subject: Create,
            idempotency: Idempotency,
            request: Request,
            policy: Policy,
            files: CopyFiles,
        ) -> Response:
            """New records from this one's fields, each naming it in its history.

            Never its conversation, worklogs, history or assignment to a person. Send an
            Idempotency-Key: a retry returns the same 201.
            """

            async def run() -> Created:
                made = await record_copies.copy_record(
                    session,
                    subject,
                    wtype,
                    record_id,
                    count=body.count,
                    parts_chosen=frozenset(body.parts),
                    source=source_of(request),
                    holders=policy,
                    files=files,
                    facts=RequestFacts.of(request),
                )
                views = [await service.get(session, subject, wtype, r.id) for r in made.records]
                return Created(
                    body=RecordCopiesOut(
                        items=[WorkItemOut.of(v) for v in views],
                        files_not_copied=[
                            FileLeftOutOut(file_id=n.file_id, reason=n.reason)
                            for n in made.not_copied
                        ],
                    )
                )

            return await idempotency.run({"copy_of": str(record_id), **body.model_dump()}, run)

    add_record_routes(router, wtype)
    add_parts_routes(router, wtype)
    add_checklist_routes(router, wtype)  # WP-046a S2: checklists and personal reminders
    if wtype.code in {WorkItemTypeCode.INCIDENT, WorkItemTypeCode.SERVICE_REQUEST}:
        add_convert_routes(router, wtype)  # WP-046b S2: into the other type, and old numbers
    if wtype.code is WorkItemTypeCode.INCIDENT:
        add_children_routes(router, wtype)  # WP-046b S2: parent and child incidents
        add_incident_merge_routes(router, wtype)  # WP-046b S2: merge with preview, and undo
    # REQ-AST-025: assets on incidents and requests (the forms and the e-mail ask for them).
    if wtype.code in _WITH_ASSETS:
        add_asset_routes(router, wtype)
    # WP-053 S5 (REQ-CMDB-019): CIs on incidents, requests, problems, changes and releases.
    if ci_links.links_cis(wtype):
        add_ci_routes(router, wtype)
    # REQ-NTF-025 (Release 1): a notification by hand from a problem or a change.
    if wtype.code in {WorkItemTypeCode.PROBLEM, WorkItemTypeCode.CHANGE}:
        add_notify_routes(router, wtype)
    return router
