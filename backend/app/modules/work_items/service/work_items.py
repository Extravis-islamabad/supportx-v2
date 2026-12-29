"""Work item use cases (WP-020; ADR-026): one engine, called per type by the routers.

Each write, in one transaction (docs/architecture/module-template.md §4):

1. the record must be visible to the caller (else 404), and the action's permission must reach
   it (else 403);
2. the input is validated (422 with field codes), references included;
3. the row is updated with optimistic concurrency (409 explains who changed what);
4. visibility is checked again: a write may not move a record out of the writer's reach
   unless it is an explicit hand-over the writer confirmed (D-053, `would_lose_access`); by
   default they keep following it with access (D-068, `keep_following`);
5. field history (with source, reason, and which automation did what);
6. the outbox event.

Status changes only through life-cycle actions (REQ-INC-046); assignment runs the automatic
status moves (REQ-INC-050); priority comes from the matrix unless set by hand with a reason
(REQ-INC-009/010).
"""

import uuid
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Any, Literal, Protocol, cast

from sqlalchemy import (
    ColumnElement,
    Select,
    and_,
    delete,
    exists,
    false,
    func,
    or_,
    select,
)
from sqlalchemy import update as sql_update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, FieldError, NotFound, PermissionDenied, ValidationFailed
from app.core.logging import get_logger
from app.modules import assets, cmdb, licensing, metadata, service_catalog, sla
from app.modules.audit import WORKER as AUDIT_WORKER
from app.modules.audit import AuditActorType, RequestFacts
from app.modules.audit import record as record_audit
from app.modules.automation import (
    TRANSITION_NOT_FOR_YOU as NOT_FOR_YOU,
)
from app.modules.automation import (
    People,
    Relative,
    RuleEvent,
    log_trace,
    record_runs,
    step_owner,
    transition_audience,
    transition_refusal,
    transition_settings,
)
from app.modules.automation import (
    may_manage as may_manage_automation,
)
from app.modules.identity_access import (
    AccessRule,
    Placement,
    RoleName,
    Subject,
    active_user_ids,
    authorize_stored,
    direct_reports,
    display_names,
    people_matching,
    person_placement,
    restricted_fields,
    role_names,
    scope_filter,
    user_contacts,
    user_names,
    worker_policy,
)
from app.modules.organization import (
    default_desk_id,
    department_names,
    existing_departments,
    existing_unit_ids,
    memberships,
    unit_heads,
    users_in_groups,
)
from app.modules.work_items.domain import change_risk as risk_rules
from app.modules.work_items.domain import change_windows as window_rules
from app.modules.work_items.domain import changes as change_rules
from app.modules.work_items.domain import closure as closure_rules
from app.modules.work_items.domain import field_access as field_rules
from app.modules.work_items.domain import kept_informed
from app.modules.work_items.domain import releases as release_rules
from app.modules.work_items.domain import service_requests as sr_rules
from app.modules.work_items.domain.answer_files import UNKNOWN as ANSWER_FILE_UNKNOWN
from app.modules.work_items.domain.answer_files import answer_files, every_file
from app.modules.work_items.domain.classification import (
    PRIORITY_REASON_MAX,
    Impact,
    Priority,
    PrioritySource,
    Urgency,
    compute_priority,
)
from app.modules.work_items.domain.closure import (
    MOVE_FIELDS,
    RELEASE_CONDITIONS,
    missing_fields,
    within_reopen_window,
)
from app.modules.work_items.domain.conversation import FollowReason
from app.modules.work_items.domain.lifecycle import (
    DONE_CATEGORIES,
    FINAL_CATEGORIES,
    DefaultStatus,
    PauseClock,
    ReasonList,
    ReasonMode,
    ServiceRequestStatus,
    StatusCategory,
    TransitionDef,
    WorkItemAction,
    after_assignment,
    move_pause_clock,
    reason_problems,
)
from app.modules.work_items.domain.lists import BoardGroupBy
from app.modules.work_items.domain.parts import TaskStatus
from app.modules.work_items.domain.service_requests import ApprovalStatus
from app.modules.work_items.domain.stages import (
    DEFAULT_PATH,
    Move,
    MoveRefused,
    RailStage,
    SetBy,
    StatusTransitionDef,
    plan_move,
    required_to_leave,
    stages_left,
)
from app.modules.work_items.domain.templates import (
    REJECTED_BY_APPROVAL,
    PickList,
    clean_impact_details,
    is_custom,
)
from app.modules.work_items.domain.types import (
    DESCRIPTION_MAX,
    SERVICE_REQUEST,
    STANDARD_LIFECYCLE,
    TYPES,
    Channel,
    WorkItemType,
    WorkItemTypeCode,
    channel_problems,
    clean_subject,
    clean_tags,
    parse_display_id,
)
from app.modules.work_items.events import (
    Audience,
    WorkItemAssigned,
    WorkItemAssigneeUnavailable,
    WorkItemCreated,
    WorkItemDeleted,
    WorkItemDowntimeChanged,
    WorkItemPartChangedV2,
    WorkItemRestored,
    WorkItemRolesChanged,
    WorkItemStageChanged,
    WorkItemStatusChanged,
    WorkItemUpdated,
)
from app.modules.work_items.infra.models import (
    WorkItem,
    WorkItemApproval,
    WorkItemCategory,
    WorkItemChangeDetails,
    WorkItemConversation,
    WorkItemDowntime,
    WorkItemFollower,
    WorkItemPlanSection,
    WorkItemReleaseDetails,
    WorkItemRoleDef,
    WorkItemRoleHolder,
    WorkItemStageSchedule,
    WorkItemTask,
    WorkItemTemplate,
)
from app.modules.work_items.service import (
    approval_stage,
    automation,
    change_conflicts,
    change_types,
    charge_back,
    closing,
    custom_values,
    followers,
    record_roles,
    request_limits,
    templates,
)
from app.modules.work_items.service import catalogue as config
from app.modules.work_items.service import sla as sla_glue
from app.modules.work_items.service import stages as stage_service
from app.modules.work_items.service.access import COST_TYPES, EDIT_CLOSED, RESOURCE, VIEW_COSTS
from app.modules.work_items.service.catalogue import Catalogue
from app.shared.api.listing import ListQuery, PageResult, paginate
from app.shared.db.display_ids import next_display_number
from app.shared.db.repository import Repository
from app.shared.domain import InvalidTransition
from app.shared.events import record_event
from app.shared.files.ports import OwnerType
from app.shared.files.service import uploads
from app.shared.files.service.core import rules as file_rules
from app.shared.history import (
    Actors,
    Change,
    FieldChange,
    HistoryCursor,
    HistoryEntry,
    Source,
    count_saves,
    current_automation,
    explain_conflict,
    history_entries,
    record_changes,
)
from app.shared.ids import new_id
from app.shared.reporting.names import names_resolver
from app.shared.richtext import is_blank, sanitize_html

# An unanswered required question (the catalogue's answer check; REQ-SR-017 lets mail wait).
REQUIRED = "required"

RECORD_TYPE = followers.RECORD_TYPE
OPEN_CATEGORIES = (StatusCategory.OPEN, StatusCategory.PAUSED)

# Why an action is disabled right now (the UI labels them as `action_reason.<code>`).
NOT_FROM_STATUS = "not_from_status"
NO_PERMISSION = "no_permission"
OUT_OF_SCOPE = "out_of_scope"
STAGE_ACCESS = "stage_access"  # the stage's access rule refuses (REQ-REL-019, the policy layer)
RECORD_CLOSED = "record_closed"
ALREADY_YOURS = "already_yours"
ASSIGNED_TO_OTHER = "assigned_to_other"
# Start work on an unassigned record takes it first (QA BUG-05); this user may not take it.
CANNOT_TAKE = "cannot_take"

# Which permission runs which status action.
ACTION_PERMISSION: Mapping[WorkItemAction, str] = {
    WorkItemAction.START_WORK: "edit",
    # problems (WP-044a): working the problem through its analysis
    WorkItemAction.INVESTIGATE: "edit",
    WorkItemAction.CONFIRM_ROOT_CAUSE: "edit",
    WorkItemAction.AWAIT_FIX: "edit",
    WorkItemAction.ANALYSE: "edit",
    WorkItemAction.START_REVIEW: "edit",
    WorkItemAction.HOLD: "edit",
    WorkItemAction.WAIT_REQUESTER: "edit",
    WorkItemAction.WAIT_THIRD_PARTY: "edit",
    WorkItemAction.RESUME: "edit",
    WorkItemAction.RESOLVE: "resolve",
    WorkItemAction.CLOSE: "close",
    WorkItemAction.REOPEN: "reopen",
    WorkItemAction.CANCEL: "cancel",
    WorkItemAction.UNDO_CANCEL: "cancel",
}
# Record operations besides status actions, in the order the UI shows them.
OPERATIONS = ("edit", "assign", "take", "change_priority", "delete")
# The conversation's actions (WP-020b); allowed on closed records too (a note after closing).
CONVERSATION_ACTIONS = ("add_note", "reply", "manage_followers")

log = get_logger(__name__)


class PermissionHolders(Protocol):
    """The part of the policy service a technician check needs (identity_access)."""

    async def user_holds(
        self, session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, permission: str
    ) -> bool:
        """Whether one user holds the permission."""
        ...

    async def holders(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        permission: str,
        *,
        search: str | None = ...,
        limit: int = ...,
    ) -> list[tuple[uuid.UUID, str]]:
        """Active users holding the permission: (id, display name)."""
        ...


class WorkItemRepository(Repository[WorkItem]):
    """Work items of the session's tenant."""

    model = WorkItem


# --- views ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ActionState:
    """One action as this user may use it now (disabled ones carry the reason)."""

    action: str
    allowed: bool
    reason: str | None = None
    reason_mode: str = ReasonMode.NONE
    reason_list: str | None = None
    # Asked before the move runs, per language (REQ-WF-003 "during").
    confirmation: Mapping[str, str] | None = None
    # Refused as "not for you": who may run it (QA WP-029 C2).
    allowed_for: "AllowedFor | None" = None
    # Resolve and close: record fields the closure rules still need (the move asks for its own
    # field, the resolution or the closure code); WP-020f, REQ-INC-094.
    missing: tuple[str, ...] = ()


@dataclass(frozen=True)
class AllowedFor:
    """Who may run a transition: roles, group names, people on the record (codes, labelled)."""

    roles: list[RoleName]
    groups: list[str]
    relatives: list[str]


@dataclass(frozen=True)
class WorkItemView:
    """Everything staff see about one work item."""

    record: WorkItem
    actions: list[ActionState]
    operations: list[ActionState]
    history_count: int
    # {user id: (display name, email)} of the people on the record.
    names: dict[str, tuple[str, str]] = field(default_factory=dict)
    # False right after the writer handed the record out of their own reach (D-053).
    visible: bool = True
    # add_note, reply, manage_followers: whether this user may, and why not (WP-020b).
    conversation: list[ActionState] = field(default_factory=list)
    following: bool = False
    conversation_count: int = 0
    # Fields this subject may not read: role rules (ADR-047) and the older permission gates (the
    # root cause without view_root_cause). Both come back null and are listed by name.
    hidden: frozenset[str] = frozenset()
    # Fields shown as masked (ADR-047): null too, listed apart so the page says "masked".
    masked: frozenset[str] = frozenset()
    # Fields this subject may not change (any rule; hidden and masked imply it, ADR-047 §1), so
    # the page disables them up front rather than meeting a 403 field_read_only.
    read_only: frozenset[str] = frozenset()
    # Problems: who last changed each analysis field, and when (REQ-PRB-030).
    analysis_changes: tuple["AnalysisChange", ...] = ()
    # Problems: closing needs the review summary (REQ-PRB-053, D-140 Q4).
    review_required: bool = False
    # The custom values this subject may read, sealed ones opened (WP-057 S3b-2): the only custom
    # values a route returns. None before `visible_custom` ran (a view that shows no values).
    custom: dict[str, Any] | None = None
    # Custom keys whose sealed value did not open (shown "unreadable", ADR-050), never empty.
    unreadable: frozenset[str] = frozenset()
    # Service requests: the charged department's name, read live (QA-BID-002 follow-up), so a
    # reader without `departments.view` sees it; None whenever the charge-back is withheld. A
    # removed department keeps its name; None only for an unknown ID.
    charge_department_name: str | None = None


def _now() -> datetime:
    return datetime.now(UTC)


# REQ-SR-014's quantity is Professional (D-133).
REQUEST_QUANTITY_FEATURE = "catalog"
REQUEST_STAGES_FEATURE = "catalog"  # WP-047a S2a: REQ-SR-029..032 are Professional


def _errors(problems: Sequence[tuple[str, str]], **params: Any) -> ValidationFailed:  # noqa: ANN401 - problem params
    return ValidationFailed(
        errors=[
            FieldError(
                field=f"body.{name}",
                code=code,
                message_key=f"errors.field.{code}",
                params=params.get(name, {}),
            )
            for name, code in problems
        ]
    )


def _not_found(wtype: WorkItemType) -> NotFound:
    del wtype  # one code for every type: the UI says "not found or not visible"
    return NotFound(code="work_item_not_found")


def _rows(wtype: WorkItemType, *, trash: bool = False) -> Select[Any]:
    deleted = WorkItem.deleted_at.is_not(None) if trash else WorkItem.deleted_at.is_(None)
    return select(WorkItem).where(WorkItem.type == wtype.code, deleted)


async def _may(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, action: str, record_id: uuid.UUID
) -> bool:
    return await _reason_for(session, subject, wtype, action, record_id) is None


async def may_edit(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record_id: uuid.UUID
) -> bool:
    """Whether `subject` may edit the record (its type's edit permission, in scope).

    For other modules that act on a record for a person: running, stopping or restarting a
    workflow on it (ADR-043 §10). A record in the trash (or gone) is never editable (lane A).
    """
    live = await session.scalar(
        _rows(wtype).where(WorkItem.id == record_id).with_only_columns(WorkItem.id)
    )
    if live is None:
        return False
    return await _may(session, subject, wtype, "edit", record_id)


async def may_assign(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record_id: uuid.UUID
) -> bool:
    """Whether `subject` may assign the record (its type's assign permission, in scope).

    Mail commands ask first, before looking up any group or person a mail names, so the answer
    never tells someone without the right whether that name exists (lane B's #485 review).
    """
    return await _may(session, subject, wtype, "assign", record_id)


async def labels_of(
    session: AsyncSession, wtype: WorkItemType, record_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, tuple[str, str]]:
    """Display IDs and subjects by record ID, of this type only, trash excluded.

    For another module that names records it has already checked the viewer may see (the
    workflow overview, WP-048b S5a): one bounded query over those IDs, in the tenant session.
    """
    if not record_ids:
        return {}
    rows = await session.execute(
        _rows(wtype)
        .where(WorkItem.id.in_(list(record_ids)))
        .with_only_columns(WorkItem.id, WorkItem.display_id, WorkItem.subject)
    )
    return {row.id: (row.display_id, row.subject) for row in rows}


async def may_view(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record_id: uuid.UUID
) -> bool:
    """Whether `subject` may see the record (its type's view permission, in scope).

    For other modules that show a record's values to a person: a workflow test run on it
    (REQ-WF-022). A record in the trash (or gone) is never shown.
    """
    live = await session.scalar(
        _rows(wtype).where(WorkItem.id == record_id).with_only_columns(WorkItem.id)
    )
    if live is None:
        return False
    return await _may(session, subject, wtype, "view", record_id)


async def _reason_for(  # noqa: PLR0913 - the check and its optional stage rule, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    action: str,
    record_id: uuid.UUID,
    *,
    rule: AccessRule | None = None,
) -> str | None:
    """None when allowed, else no_permission / out_of_scope / stage_access (one policy layer)."""
    permission = wtype.permission(action)
    if not subject.holds(permission):
        return NO_PERMISSION
    decision = await authorize_stored(
        session, subject, permission, RESOURCE, WorkItem.id, record_id, rule=rule
    )
    if decision:
        return None
    return STAGE_ACCESS if decision.reason == STAGE_ACCESS else OUT_OF_SCOPE


async def _relatives(
    session: AsyncSession, subject: Subject, record: WorkItem
) -> frozenset[Relative]:
    """Who the subject is to the record, for "who may run" (REQ-WF-004)."""
    me = subject.user_id
    found: set[Relative] = set()
    if me in {record.requester_id, record.on_behalf_of_id}:
        found.add(Relative.REQUESTER)
    if me == record.technician_id:
        found.add(Relative.ASSIGNEE)
    lead, head = await unit_heads(session, record.group_id, record.department_id)
    if me == lead:
        found.add(Relative.GROUP_HEAD)
    if me == head:
        found.add(Relative.DEPARTMENT_HEAD)
    if me == (await person_placement(session, record.requester_id)).manager_id:
        found.add(Relative.REQUESTER_MANAGER)
    return frozenset(found)


# A who-may-run refusal (WP-029's transition settings) on a move: 403 with only its kind
# (`not_offered` or `not_for_you`), never who it is limited to (ADR-049 §5, lane B).
CONDITION_NOT_MET = "transition_condition_not_met"


async def _move_refusal(
    subject: Subject,
    transitions: "_Transitions",
    action: WorkItemAction,
    step: TransitionDef | None,
) -> str | None:
    """ADR-049 §5 steps 3 and 4, for the offer and the move alike (one function, lane B).

    Steps 1 and 2 (the record in scope, the type's right for the action) come first, as
    before. Then the version's extra right, then who may run it and when it is offered; a
    condition never stands in for a missing right.
    """
    if step is not None and step.permission is not None and not subject.holds(step.permission):
        return NO_PERMISSION
    return await transitions.refusal(action.value)


class _Transitions:
    """A record's transition settings, checked for one subject (loaded once per view)."""

    def __init__(self, session: AsyncSession, subject: Subject, record: WorkItem) -> None:
        self.session, self.subject, self.record = session, subject, record
        self._rows: dict[str, Any] | None = None
        self._person: People | None = None

    async def _row(self, action: str) -> Any:  # noqa: ANN401 - automation's settings row
        if self._rows is None:
            rows = await transition_settings(self.session, self.record.type)
            self._rows = {row.action: row for row in rows}
        return self._rows.get(action)

    async def confirmation(self, action: str) -> Mapping[str, str] | None:
        row = await self._row(action)
        return None if row is None else row.confirmation

    async def refusal(self, action: str) -> str | None:
        row = await self._row(action)
        if row is None:
            return None
        if self._person is None:
            self._person = People(
                user_id=str(self.subject.user_id),
                role_keys=self.subject.role_keys,
                group_ids=frozenset(str(g) for g in self.subject.group_ids),
                relatives=await _relatives(self.session, self.subject, self.record),
            )
        facts = {
            **_snapshot(self.record),
            "status": self.record.status,
            "status_category": self.record.status_category,
            **await automation.requester_facts(self.session, self.record.requester_id),
        }
        return transition_refusal(row, self._person, facts)

    async def allowed_for(self, action: str) -> AllowedFor | None:
        """Who the action is limited to, named (QA WP-029 C2)."""
        row = await self._row(action)
        if row is None:
            return None
        limited = transition_audience(row)
        resolver = names_resolver("group")
        groups = (
            await resolver(self.session, limited.group_ids, "en", "group_id")
            if resolver is not None and limited.group_ids
            else {}
        )
        return AllowedFor(
            roles=await role_names(self.session, limited.roles),
            groups=[groups[g] for g in limited.group_ids if g in groups],
            relatives=limited.relatives,
        )


async def _view(  # noqa: C901, PLR0912 - one state per action and operation, flat
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record: WorkItem
) -> WorkItemView:
    cat = await config.load(session, wtype)
    lifecycle = cat.lifecycle_for(record)
    final = StatusCategory(record.status_category) in FINAL_CATEGORIES
    allowed_now = set(lifecycle.actions_from(record.status))
    reasons: dict[str, str | None] = {}

    # Editing a staged record also needs its stage's edit access (REQ-REL-019).
    edit_rule = await stage_service.access_rule(session, record, stage_service.EDIT)

    async def reason(permission_action: str) -> str | None:
        if permission_action not in reasons:
            reasons[permission_action] = await _reason_for(
                session,
                subject,
                wtype,
                permission_action,
                record.id,
                rule=edit_rule if permission_action == "edit" else None,
            )
        return reasons[permission_action]

    transitions = _Transitions(session, subject, record)
    actions: list[ActionState] = []
    for action in lifecycle.used_actions():
        transition = lifecycle.transitions.get((record.status, action))
        mode = transition.reason_mode if transition else ReasonMode.NONE
        reason_list = transition.reason_list if transition else None
        if action not in allowed_now:
            actions.append(ActionState(action, allowed=False, reason=NOT_FROM_STATUS))
            continue
        refused = await reason(ACTION_PERMISSION[action])
        if (
            refused is None
            and action == WorkItemAction.START_WORK
            and record.technician_id is None
            and await reason("take") is not None
        ):
            refused = CANNOT_TAKE
        if refused is None:
            # The version's extra right, then who may run it and when (REQ-WF-003, 004).
            refused = await _move_refusal(subject, transitions, action, transition)
        actions.append(
            ActionState(
                action,
                allowed=refused is None,
                reason=refused,
                reason_mode=mode,
                reason_list=reason_list,
                confirmation=await transitions.confirmation(action.value),
                allowed_for=(
                    await transitions.allowed_for(action.value) if refused == NOT_FOR_YOU else None
                ),
                missing=tuple(
                    dict.fromkeys(
                        name
                        for name in (
                            *await closing.missing_for(session, cat, record, action),
                            *(closing.move_missing(record, transition) if transition else ()),
                        )
                        if name not in MOVE_FIELDS
                    )
                ),
            )
        )
    operations: list[ActionState] = []
    closed_edit = final and await _closed_edit_open(session, subject, wtype, record)
    for op in OPERATIONS:
        refused = await reason(op)
        if refused is None and op == "edit" and closed_edit:
            # WP-046b S1 (REQ-INC-101): a closed incident's fields, with the right and a reason.
            operations.append(ActionState(op, allowed=True, reason_mode=ReasonMode.REQUIRED))
            continue
        if refused is None and final and op != "delete":
            refused = RECORD_CLOSED
        if refused is None and op == "take":
            if record.technician_id == subject.user_id:
                refused = ALREADY_YOURS
            elif record.technician_id is not None:
                refused = ASSIGNED_TO_OTHER
        operations.append(ActionState(op, allowed=refused is None, reason=refused))
    if wtype.code is WorkItemTypeCode.PROBLEM:  # the analysis and solution rights (WP-044b)
        for op in ("edit_analysis", "edit_solution", "mark_known_error"):
            refused = await reason(op)
            if refused is None and final:
                refused = RECORD_CLOSED
            operations.append(ActionState(op, allowed=refused is None, reason=refused))
    unseen = field_rules.unseen(
        subject.field_access,
        wtype.code.value,
        also_hidden=await hidden_fields(session, subject, wtype, record.id),
    )
    hidden = unseen.all  # the analysis trail names no withheld field either
    # The one place a record's custom values are read for this subject (WP-057 S3b-2).
    shown = await custom_values.visible_custom(session, record.id, record.custom, unseen=unseen)
    analysis = (
        await _analysis_changes(session, record.id, hidden)
        if wtype.code is WorkItemTypeCode.PROBLEM
        else ()
    )
    people = [
        str(u)
        for u in (
            record.requester_id,
            record.on_behalf_of_id,
            record.technician_id,
            record.created_by,
            record.updated_by,
        )
        if u is not None
    ] + [v for v in (record.custom or {}).values() if _is_uuid(v)]  # custom person fields
    people += [c.actor_id for c in analysis if c.actor_id is not None]
    conversation = [
        ActionState(name, allowed=(refused := await reason(name)) is None, reason=refused)
        for name in CONVERSATION_ACTIONS
    ]
    entries = await session.scalar(
        select(func.count())
        .select_from(WorkItemConversation)
        .where(
            WorkItemConversation.work_item_id == record.id,
            WorkItemConversation.deleted_at.is_(None),
        )
    )
    return WorkItemView(
        record=record,
        actions=actions,
        operations=operations,
        history_count=await count_saves(session, RECORD_TYPE, record.id),
        names=await user_contacts(session, people),
        conversation=conversation,
        following=await followers.current(session, record.id, subject.user_id) is not None,
        conversation_count=int(entries or 0),
        hidden=unseen.hidden,
        masked=unseen.masked,
        # Role rules (ADR-047) and the template's stage rules (REQ-CHG-015 AC2), so the UI
        # disables what the server would refuse.
        read_only=field_rules.read_only(subject.field_access, wtype.code.value)
        | await stage_service.read_only_fields(session, record),
        analysis_changes=analysis,
        review_required=closing.review_required(cat, record),
        custom=shown.values,
        unreadable=shown.unreadable,
        charge_department_name=await _charge_department_name(session, record, unseen.all),
    )


async def _charge_department_name(
    session: AsyncSession, record: WorkItem, withheld: frozenset[str]
) -> str | None:
    """The charged department's name, unless the charge-back or its ID is withheld (D-184).

    Read live through the organization's public names (rule 5e). A removed department keeps
    its name (the request was charged to it); None only for an unknown ID.
    """
    department = record.charge_department_id
    if department is None or withheld & {"charge_department_id", "charge_department_name"}:
        return None
    return (await department_names(session, [department])).get(department)


async def _handed_away(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record: WorkItem
) -> WorkItemView:
    """The record its writer just handed out of their own reach (D-053), still redacted.

    The response carries the record as saved, so the writer's field rules apply to it as to any
    read (ADR-047 §4): a value hidden from them never comes back because they lost access.
    """
    unseen = field_rules.unseen(
        subject.field_access,
        wtype.code.value,
        also_hidden=await hidden_fields(session, subject, wtype, record.id),
    )
    shown = await custom_values.visible_custom(session, record.id, record.custom, unseen=unseen)
    return WorkItemView(
        record=record,
        actions=[],
        operations=[],
        history_count=0,
        visible=False,
        hidden=unseen.hidden,
        masked=unseen.masked,
        read_only=field_rules.read_only(subject.field_access, wtype.code.value),
        custom=shown.values,
        unreadable=shown.unreadable,
    )


async def _visible(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record_id: uuid.UUID
) -> WorkItem:
    """The live record if the subject may view it, else 404 (never 403: no existence leak)."""
    record: WorkItem | None = await session.scalar(_rows(wtype).where(WorkItem.id == record_id))
    if record is None or not await _may(session, subject, wtype, "view", record_id):
        raise _not_found(wtype)
    return record


async def _for_action(  # noqa: PLR0913 - the check and its stage access, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    action: str,
    record_id: uuid.UUID,
    *,
    stage_access: str | None = None,
) -> WorkItem:
    """Visible (404) and the action's permission reaches it (403 with the reason).

    `stage_access`: also the record's current stage's access rule of that kind (REQ-REL-019).
    """
    record = await _visible(session, subject, wtype, record_id)
    rule = await stage_service.access_rule(session, record, stage_access) if stage_access else None
    refused = await _reason_for(session, subject, wtype, action, record_id, rule=rule)
    if refused is not None:
        raise PermissionDenied(params={"permission": wtype.permission(action), "reason": refused})
    return record


# --- reading --------------------------------------------------------------------------------------


async def get(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record_id: uuid.UUID
) -> WorkItemView:
    """One record within the subject's view scope (else 404)."""
    return await _view(session, subject, wtype, await _visible(session, subject, wtype, record_id))


async def lookup(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, value: str
) -> WorkItemView:
    """By display ID: `INC-12`, `inc-12` or `12` (old prefixes keep working, REQ-WI-002)."""
    cat = await config.load(session, wtype)
    prefix, number = parse_display_id(value, cat.prefix)
    if number is None:
        raise _not_found(wtype)
    record = await session.scalar(_rows(wtype).where(WorkItem.display_number == number))
    if record is None:
        raise _not_found(wtype)
    stored_prefix = record.display_id.rsplit("-", 1)[0]
    if prefix is not None and prefix not in {stored_prefix, cat.prefix}:
        raise _not_found(wtype)
    if not await _may(session, subject, wtype, "view", record.id):
        raise _not_found(wtype)
    return await _view(session, subject, wtype, record)


# Built-in views (REQ-INC-105). Each is a predicate over the subject; the scope filter applies on
# top, so a view never shows more than the subject may see.
def _open() -> ColumnElement[bool]:
    return WorkItem.status_category.in_(OPEN_CATEGORIES)


def _start_of_today(zone: tzinfo, now: datetime) -> datetime:
    local = now.astimezone(zone)
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)


async def views_for(
    session: AsyncSession, subject: Subject, *, zone: tzinfo
) -> dict[str, ColumnElement[bool]]:
    """`view_predicates` for the subject now, with the people the views need looked up."""
    reports = await direct_reports(session, subject.user_id)
    return view_predicates(subject, zone=zone, now=_now(), reports=reports)


def _release_views(subject: Subject) -> dict[str, ColumnElement[bool]]:
    """The release list's own views (REQ-REL-055), on its role holders and its own fields.

    A release's manager and engineer are kept in two places until they are one (PROGRESS): both
    are read, so a release is never missed from "My releases" or wrongly "Unassigned".
    """
    me = subject.user_id
    held = select(WorkItemRoleHolder.work_item_id).where(
        or_(
            WorkItemRoleHolder.user_id == me,
            WorkItemRoleHolder.group_id.in_(subject.group_ids) if subject.group_ids else false(),
        )
    )
    named = select(WorkItemReleaseDetails.work_item_id).where(
        or_(
            WorkItemReleaseDetails.release_manager_id == me,
            WorkItemReleaseDetails.release_engineer_id == me,
        )
    )
    staffed = select(WorkItemRoleHolder.work_item_id).where(
        WorkItemRoleHolder.role.in_(tuple(release_rules.PEOPLE_ROLES))
    )
    staffed_by_field = select(WorkItemReleaseDetails.work_item_id).where(
        or_(
            WorkItemReleaseDetails.release_manager_id.is_not(None),
            WorkItemReleaseDetails.release_engineer_id.is_not(None),
        )
    )
    scheduled = select(WorkItemReleaseDetails.work_item_id).where(
        WorkItemReleaseDetails.scheduled_start.is_not(None)
    )
    return {
        "my_releases": or_(WorkItem.id.in_(held), WorkItem.id.in_(named)),  # AC1
        "release_unassigned": and_(
            _open(), WorkItem.id.not_in(staffed), WorkItem.id.not_in(staffed_by_field)
        ),
        "scheduled": and_(_open(), WorkItem.id.in_(scheduled)),
        "unscheduled": and_(_open(), WorkItem.id.not_in(scheduled)),  # AC2
        "deployed": or_(
            WorkItem.status == "deployment_deployed",
            and_(
                WorkItem.status_category.not_in(
                    (StatusCategory.CLOSED.value, StatusCategory.CANCELED.value)
                ),
                WorkItem.stage.in_(RELEASE_DEPLOYED_STAGES),
            ),
        ),
    }


def view_predicates(
    subject: Subject,
    *,
    zone: tzinfo,
    now: datetime,
    reports: Sequence[uuid.UUID] = (),
) -> dict[str, ColumnElement[bool]]:
    """Code → predicate of every built-in view, in the order the UI lists them.

    `reports` are the subject's direct reports (people whose manager they are). Overdue and due
    today read the resolution due time the SLA module fills; "shared with me" is a follow that
    grants access (D-068), which only a hand-over (and later, sharing) gives.
    """
    groups = subject.group_ids
    today = _start_of_today(zone, now)
    tomorrow = today + timedelta(days=1)
    following = select(WorkItemFollower.work_item_id).where(
        WorkItemFollower.user_id == subject.user_id, WorkItemFollower.deleted_at.is_(None)
    )
    return {
        "open": _open(),
        "my_open": and_(_open(), WorkItem.technician_id == subject.user_id),
        "unassigned": and_(_open(), WorkItem.technician_id.is_(None)),
        "my_groups_open": and_(_open(), WorkItem.group_id.in_(groups))
        if groups
        else WorkItem.id.is_(None),
        "overdue": and_(_open(), WorkItem.resolution_due_at < now),
        "due_today": and_(
            _open(), WorkItem.resolution_due_at >= now, WorkItem.resolution_due_at < tomorrow
        ),
        "waiting": WorkItem.status_category == StatusCategory.PAUSED,
        "resolved": WorkItem.status_category == StatusCategory.RESOLVED,
        "created_today": and_(WorkItem.created_at >= today, WorkItem.created_at < tomorrow),
        "updated_by_me": WorkItem.updated_by == subject.user_id,
        "followed_by_me": WorkItem.id.in_(following),
        "shared_with_me": WorkItem.id.in_(
            following.where(WorkItemFollower.grants_access.is_(True))
        ),
        "from_my_reports": and_(_open(), WorkItem.requester_id.in_(reports))
        if reports
        else WorkItem.id.is_(None),
        "without_sla": and_(_open(), WorkItem.sla_policy_id.is_(None)),
        # REQ-SLA-019 AC2 and REQ-INC-011 AC3: exactly the records in warning, and the open
        # records with a breached target, both live (the waker stamps the record).
        "about_to_breach": and_(
            _open(),
            or_(
                WorkItem.first_response_sla_state == "warning",
                WorkItem.resolution_sla_state == "warning",
            ),
        ),
        "breached": and_(
            _open(), or_(WorkItem.first_response_breached, WorkItem.resolution_breached)
        ),
        "closed": WorkItem.status_category == StatusCategory.CLOSED,
        "canceled": WorkItem.status_category == StatusCategory.CANCELED,
        # Service requests (WP-030, REQ-SR-009): waiting for approval; approved (or needing
        # none) and still open, i.e. waiting to be fulfilled.
        # Changes wait at a stage's approval status instead (WP-045b; the change list's view).
        "pending_approval": or_(
            WorkItem.approval_status == ApprovalStatus.PENDING.value,
            WorkItem.status.in_(CHANGE_AWAITING),
        ),
        "awaiting_fulfilment": and_(
            _open(),
            WorkItem.approval_status.in_(
                [ApprovalStatus.APPROVED.value, ApprovalStatus.NOT_NEEDED.value]
            ),
        ),
        # Problems (WP-044c, Appendix A): live known errors, and accepted ones due for review.
        "known_errors": and_(
            WorkItem.known_error_at.is_not(None), WorkItem.known_error_retired_at.is_(None)
        ),
        "accepted_due_review": and_(
            WorkItem.accepted_at.is_not(None), WorkItem.accept_review_at <= now
        ),
        # Changes (WP-045d S2, REQ-CHG-098): at the CAB now, in implementation now, on the
        # emergency path (open), and closed past their review date with the review still open.
        # Releases (WP-058b S4, REQ-REL-053 AC3): a failed or rolled-back deployment.
        "failed": WorkItem.status.in_(RELEASE_FAILED),
        **_release_views(subject),
        "awaiting_cab": WorkItem.status == CHANGE_AT_CAB,
        "in_implementation": and_(_open(), WorkItem.stage == "implementation"),
        "emergency": and_(_open(), WorkItem.stage_path == "emergency"),
        "due_for_review": and_(
            _open(),
            WorkItem.stage == "review",
            WorkItem.id.in_(
                select(WorkItemChangeDetails.work_item_id).where(
                    WorkItemChangeDetails.review_due_at <= now
                )
            ),
        ),
        "all": WorkItem.id.is_not(None),
        **_personal(subject, now=now, today_end=tomorrow),
    }


# The filter DSL equivalent of each view (WP-020d), for what takes a filter and not a view: the
# list's export through reports. NOT_EXPRESSIBLE: the view needs something the DSL cannot say.
NOT_EXPRESSIBLE = "not_expressible"
_LIST_MAX = 100  # the DSL's longest `in` list


def _cond(field: str, op: str, value: Any = None) -> dict[str, Any]:  # noqa: ANN401 - JSON value
    return (
        {"field": field, "op": op} if value is None else {"field": field, "op": op, "value": value}
    )


def _all(*nodes: dict[str, Any]) -> dict[str, Any]:
    return {"and": list(nodes)}


async def view_filters(
    session: AsyncSession, subject: Subject
) -> dict[str, dict[str, Any] | str | None]:
    """Code → the view as a DSL filter (None: no condition), or NOT_EXPRESSIBLE.

    Each equivalent returns exactly the view's rows; a test holds them together. Relative dates
    ("today", "before now") are computed in the requester's time zone, as the views are.
    """
    me = str(subject.user_id)
    open_ = _cond("status_category", "in", [c.value for c in OPEN_CATEGORIES])
    nothing = _cond("id", op="is_null")
    mine = _cond("technician_id", "eq", me)
    groups = sorted(str(g) for g in subject.group_ids)
    in_groups: dict[str, Any] | str = (
        _cond("group_id", "in", groups) if len(groups) <= _LIST_MAX else NOT_EXPRESSIBLE
    )

    def listed(values: Sequence[uuid.UUID], field: str = "id") -> dict[str, Any] | str:
        if not values:
            return nothing
        if len(values) > _LIST_MAX:
            return NOT_EXPRESSIBLE
        return _cond(field, "in", sorted(str(v) for v in values))

    def both(left: dict[str, Any], right: dict[str, Any] | str) -> dict[str, Any] | str:
        return right if isinstance(right, str) else _all(left, right)

    following = select(WorkItemFollower.work_item_id).where(
        WorkItemFollower.user_id == subject.user_id, WorkItemFollower.deleted_at.is_(None)
    )
    followed = list(await session.scalars(following.limit(_LIST_MAX + 1)))
    shared = list(
        await session.scalars(
            following.where(WorkItemFollower.grants_access.is_(True)).limit(_LIST_MAX + 1)
        )
    )
    reports = await direct_reports(session, subject.user_id)
    due_today = _all(
        open_, _cond("resolution_due_at", op="after_now"), _cond("resolution_due_at", op="today")
    )
    return {
        "open": open_,
        "my_open": _all(open_, mine),
        "unassigned": _all(open_, _cond("technician_id", op="is_null")),
        "my_groups_open": both(open_, in_groups) if groups else nothing,
        "overdue": _all(open_, _cond("resolution_due_at", op="before_now")),
        "due_today": due_today,
        "waiting": _cond("status_category", "eq", StatusCategory.PAUSED.value),
        "resolved": _cond("status_category", "eq", StatusCategory.RESOLVED.value),
        "created_today": _cond("created_at", op="today"),
        "updated_by_me": _cond("updated_by", "eq", me),
        "followed_by_me": listed(followed),
        "shared_with_me": listed(shared),
        "from_my_reports": both(open_, listed(reports, "requester_id")) if reports else nothing,
        "without_sla": _all(open_, _cond("sla_policy_id", op="is_null")),
        "about_to_breach": _all(
            open_,
            {
                "or": [
                    _cond("first_response_sla_state", "eq", "warning"),
                    _cond("resolution_sla_state", "eq", "warning"),
                ]
            },
        ),
        "breached": _all(
            open_,
            {
                "or": [
                    _cond("first_response_breached", "eq", value=True),
                    _cond("resolution_breached", "eq", value=True),
                ]
            },
        ),
        "closed": _cond("status_category", "eq", StatusCategory.CLOSED.value),
        "canceled": _cond("status_category", "eq", StatusCategory.CANCELED.value),
        "pending_approval": {
            "or": [
                _cond("approval_status", "eq", ApprovalStatus.PENDING.value),
                _cond("status", "in", list(CHANGE_AWAITING)),
            ]
        },
        "awaiting_fulfilment": _all(
            open_,
            {
                "field": "approval_status",
                "op": "in",
                "value": [ApprovalStatus.APPROVED.value, ApprovalStatus.NOT_NEEDED.value],
            },
        ),
        "failed": _cond("status", "in", list(RELEASE_FAILED)),
        # Releases (WP-058b S5a): their people and schedule are the release's own tables.
        **dict.fromkeys(RELEASE_VIEW_CODES[1:], NOT_EXPRESSIBLE),
        "awaiting_cab": _cond("status", "eq", CHANGE_AT_CAB),
        "in_implementation": NOT_EXPRESSIBLE,  # the stage fields are not in the DSL yet
        "emergency": NOT_EXPRESSIBLE,
        "due_for_review": NOT_EXPRESSIBLE,  # the review date is a change detail
        "known_errors": NOT_EXPRESSIBLE,  # the known error fields are not in the DSL yet
        "accepted_due_review": NOT_EXPRESSIBLE,
        "all": None,
        "my_overdue": _all(mine, open_, _cond("resolution_due_at", op="before_now")),
        "my_due_today": _all(mine, due_today),
        "waiting_on_me": _all(mine, _cond("status_category", "eq", StatusCategory.OPEN.value)),
        # WP-045d S4a: approvals and the schedule are not in the DSL.
        "pending_my_approval": NOT_EXPRESSIBLE,
        "my_starting_today": NOT_EXPRESSIBLE,
        "updated_by_others": NOT_EXPRESSIBLE,  # "changed or written by someone else" needs SQL
        "unassigned_in_my_groups": both(
            _all(open_, _cond("technician_id", op="is_null")), in_groups
        )
        if groups
        else nothing,
    }


# Personal counters (REQ-INC-128): each is also a view of the same code (not listed in /views).
COUNTERS = (
    "my_overdue",
    "my_due_today",
    "waiting_on_me",
    "updated_by_others",
    "unassigned_in_my_groups",
)
# REQ-CHG-117 (WP-045d S4a): a change's own counters, beside the ones every type has; "my overdue
# changes" is `my_overdue` (the change's SLA due time).
CHANGE_COUNTERS = (
    "pending_my_approval",
    "my_starting_today",
)


def counter_codes(wtype: WorkItemType) -> tuple[str, ...]:
    """The type's personal counters, in their fixed order."""
    return (*COUNTERS, *CHANGE_COUNTERS) if wtype.code is WorkItemTypeCode.CHANGE else COUNTERS


RECENT = timedelta(hours=24)


def _personal(
    subject: Subject, *, now: datetime, today_end: datetime
) -> dict[str, ColumnElement[bool]]:
    """The personal counters' predicates.

    Overdue and due today read the resolution due time, which the SLA module fills (WP-025);
    "pending my approval" comes with approvals (WP-030). "Updated by others" counts field
    changes and conversation entries by someone else in the last 24 hours on records the user
    is assigned to or follows.
    """
    mine = WorkItem.technician_id == subject.user_id
    active = _open()
    followed = WorkItem.id.in_(
        select(WorkItemFollower.work_item_id).where(
            WorkItemFollower.user_id == subject.user_id, WorkItemFollower.deleted_at.is_(None)
        )
    )
    since = now - RECENT
    others_wrote = exists(
        select(WorkItemConversation.id).where(
            WorkItemConversation.work_item_id == WorkItem.id,
            WorkItemConversation.created_at >= since,
            WorkItemConversation.created_by != subject.user_id,
        )
    )
    others_changed = and_(WorkItem.updated_at >= since, WorkItem.updated_by != subject.user_id)
    groups = subject.group_ids
    return {
        "my_overdue": and_(mine, active, WorkItem.resolution_due_at < now),
        "my_due_today": and_(
            mine, active, WorkItem.resolution_due_at >= now, WorkItem.resolution_due_at < today_end
        ),
        "waiting_on_me": and_(mine, WorkItem.status_category == StatusCategory.OPEN),
        "updated_by_others": and_(or_(mine, followed), or_(others_changed, others_wrote)),
        "unassigned_in_my_groups": and_(
            active, WorkItem.technician_id.is_(None), WorkItem.group_id.in_(groups)
        )
        if groups
        else WorkItem.id.is_(None),
        # REQ-CHG-117: an approval waiting for this person (theirs, still pending), and their
        # changes whose implementation window starts today (in the zone of the request).
        "pending_my_approval": WorkItem.id.in_(
            select(WorkItemApproval.work_item_id).where(
                WorkItemApproval.approver_id == subject.user_id,
                WorkItemApproval.state == "pending",
                WorkItemApproval.deleted_at.is_(None),
            )
        ),
        "my_starting_today": and_(
            mine,
            active,
            WorkItem.id.in_(
                select(WorkItemStageSchedule.work_item_id).where(
                    WorkItemStageSchedule.stage == change_rules.IMPLEMENTATION,
                    WorkItemStageSchedule.scheduled_start >= today_end - timedelta(days=1),
                    WorkItemStageSchedule.scheduled_start < today_end,
                )
            ),
        ),
    }


# The statuses a change waits in for a stage's approval (its stages' `raised_by`).
CHANGE_AWAITING = tuple(sorted(str(s["raised_by"]) for s in change_rules.STAGE_APPROVALS.values()))
CHANGE_AT_CAB = str(change_rules.STAGE_APPROVALS["cab_review"]["raised_by"])
VIEW_CODES = (
    "open",
    "my_open",
    "unassigned",
    "my_groups_open",
    "overdue",
    "due_today",
    "waiting",
    "resolved",
    "created_today",
    "updated_by_me",
    "followed_by_me",
    "shared_with_me",
    "from_my_reports",
    "without_sla",
    "closed",
    "canceled",
    "all",
)
# Service requests add their approval views (WP-030, REQ-SR-009); incidents never show them.
SR_VIEW_CODES = ("pending_approval", "awaiting_fulfilment")
PROBLEM_VIEW_CODES = ("known_errors", "accepted_due_review", "pending_approval")
# Changes: waiting for a stage's approval (acceptance, the plan, the CAB), the change screens.
# WP-045d S2 adds the CAB's own view and the change states people look for (REQ-CHG-098).
# Releases: their failed and rolled-back deployments (REQ-REL-053 AC3), reportable.
RELEASE_FAILED = ("deployment_failed", "deployment_rolled_back")
# WP-058b S5a (REQ-REL-055): mine (any release role), nobody to run it, (un)scheduled, deployed.
RELEASE_VIEW_CODES = (
    "failed",
    "my_releases",
    "release_unassigned",
    "scheduled",
    "unscheduled",
    "deployed",
)
# Deployed and not closed yet: the deployment done, training and review to come or under way.
RELEASE_DEPLOYED_STAGES = ("training", "review")
CHANGE_VIEW_CODES = (
    "pending_approval",
    "awaiting_cab",
    "in_implementation",
    "emergency",
    "due_for_review",
)
COUNT_CAP = 1000


def view_codes(wtype: WorkItemType) -> tuple[str, ...]:
    """The built-in views of one type, in the menu's order."""
    if wtype.code is WorkItemTypeCode.SERVICE_REQUEST:
        return (*VIEW_CODES[:-1], *SR_VIEW_CODES, VIEW_CODES[-1])
    if wtype.code is WorkItemTypeCode.PROBLEM:
        return (*VIEW_CODES[:-1], *PROBLEM_VIEW_CODES, VIEW_CODES[-1])
    if wtype.code is WorkItemTypeCode.CHANGE:
        return (*VIEW_CODES[:-1], *CHANGE_VIEW_CODES, VIEW_CODES[-1])
    if wtype.code is WorkItemTypeCode.RELEASE:
        return (*VIEW_CODES[:-1], *RELEASE_VIEW_CODES, VIEW_CODES[-1])
    return VIEW_CODES


def staff_rows(
    subject: Subject, wtype: WorkItemType, *, trash: bool = False, permission: str = "view"
) -> Select[Any]:
    """Records the subject may see (scope-filtered)."""
    return _rows(wtype, trash=trash).where(
        scope_filter(subject, wtype.permission(permission), RESOURCE)
    )


async def list_page(  # noqa: PLR0913 - the list's filters, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    query: ListQuery,
    *,
    view: str | None,
    zone: tzinfo,
    tag: str | None = None,
    trash: bool = False,
) -> PageResult[WorkItem]:
    """One page of a built-in view (or everything) with the request's filter and sort."""
    if trash:
        statement = staff_rows(subject, wtype, trash=True, permission="delete")
    else:
        await config.ensure_seeded(session, wtype)
        statement = staff_rows(subject, wtype)
    statement = await narrowed(session, subject, statement, view=view, zone=zone, tag=tag)
    return await paginate(session, statement, query)


async def narrowed(  # noqa: PLR0913 - the list's own narrowing, explicit
    session: AsyncSession,
    subject: Subject,
    statement: Select[Any],
    *,
    view: str | None,
    zone: tzinfo,
    tag: str | None,
) -> Select[Any]:
    """`statement` narrowed to a built-in view and a tag, exactly as the list narrows it."""
    if view is not None:
        predicates = await views_for(session, subject, zone=zone)
        if view not in predicates:
            raise _errors([("view", "invalid_choice")])
        statement = statement.where(predicates[view])
    if tag:
        statement = statement.where(WorkItem.tags.contains([tag]))
    return statement


async def view_counts(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, *, zone: tzinfo
) -> list[tuple[str, int, bool]]:
    """(view code, count up to COUNT_CAP, capped) for every built-in view."""
    predicates = await views_for(session, subject, zone=zone)
    base = staff_rows(subject, wtype)
    found: list[tuple[str, int, bool]] = []
    for code in view_codes(wtype):
        limited = base.where(predicates[code]).with_only_columns(WorkItem.id).limit(COUNT_CAP + 1)
        total = int(await session.scalar(select(func.count()).select_from(limited.subquery())) or 0)
        found.append((code, min(total, COUNT_CAP), total > COUNT_CAP))
    return found


# A board's columns by what they group on (REQ-INC-111): the record's own column.
BOARD_COLUMNS: dict[BoardGroupBy, Any] = {
    BoardGroupBy.STATUS: WorkItem.status,
    BoardGroupBy.PRIORITY: WorkItem.priority,
    BoardGroupBy.TECHNICIAN: WorkItem.technician_id,
    BoardGroupBy.GROUP: WorkItem.group_id,
}


async def board_counts(  # noqa: PLR0913 - the list's own narrowing, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    query: ListQuery,
    *,
    group_by: BoardGroupBy,
    view: str | None,
    zone: tzinfo,
    tag: str | None = None,
) -> list[tuple[str | None, int]]:
    """(column key, count) for a board: the list's own query, counted per column.

    Lane C's condition 1: the count is of the same statement the list pages (scope, view, tag
    and filter), so it only ever counts records the reader may see. Column order is stable,
    never by count, so cards don't jump about (the coordinator): statuses in their workflow
    order and priorities by rank, every one shown even when empty; technicians and groups by
    key, with the unassigned column (None) last.
    """
    await config.ensure_seeded(session, wtype)
    statement = await narrowed(
        session, subject, staff_rows(subject, wtype), view=view, zone=zone, tag=tag
    )
    column = BOARD_COLUMNS[group_by]
    filtered = statement.where(query.where).with_only_columns(column.label("key"), WorkItem.id)
    counted = filtered.subquery()
    rows = (
        await session.execute(select(counted.c.key, func.count()).group_by(counted.c.key))
    ).all()
    found: dict[str | None, int] = {(None if key is None else str(key)): int(n) for key, n in rows}
    if group_by in {BoardGroupBy.STATUS, BoardGroupBy.PRIORITY}:
        cat = await config.load(session, wtype)
        if group_by is BoardGroupBy.STATUS:
            fixed = [s.code for s in cat.statuses if not s.disabled or s.code in found]
        else:
            ranked = sorted((v for v in cat.scales if v.scale == "priority"), key=lambda v: v.rank)
            fixed = [v.code for v in ranked]
        extra = sorted(k for k in found if k is not None and k not in fixed)
        return [(k, found.get(k, 0)) for k in (*fixed, *extra)]
    keyed = sorted(k for k in found if k is not None)
    return [(k, found[k]) for k in keyed] + ([(None, found[None])] if None in found else [])


# Fields whose history values are user IDs: the page names them (QA BUG-03).
PERSON_FIELDS = frozenset(
    {
        "requester_id",
        "on_behalf_of_id",
        "technician_id",
        "follower",
        "follower_access",
        "task.owner_id",  # WP-020e
    }
)


# History fields that are money: their values only for those who may see the record's costs
# (D-164: `<type>.view_costs`); others see them as MASKED.
MONEY_FIELDS = frozenset({"task.extra_cost"})
MASKED: dict[str, bool] = {"masked": True}


async def history(  # noqa: PLR0913 - paging options, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    *,
    before: HistoryCursor | None,
    limit: int,
    actors: Actors,
) -> tuple[list[HistoryEntry], HistoryCursor | None, dict[str, str], dict[str, tuple[str, str]]]:
    """Saves of a record the subject may see, newest first.

    Plus the actors' names and the people named in changed values (name, email): the History
    tab shows "Technician: (empty) → Tariq", never an ID or a bare "changed".
    """
    await _visible(session, subject, wtype, record_id)
    entries, cursor = await history_entries(
        session, RECORD_TYPE, record_id, before=before, limit=limit, actors=actors
    )
    # Withheld fields stay out of the history too: hidden ones (role rules, ADR-047, and the root
    # cause without view_root_cause, D-140 Q7) are left out; masked ones keep the line (that it
    # changed, when, by whom) but never the values, as money does below.
    unseen = field_rules.unseen(
        subject.field_access,
        wtype.code.value,
        also_hidden=await hidden_fields(session, subject, wtype, record_id),
    )
    if unseen.all:
        entries = [
            replace(
                e,
                changes=[
                    Change(c.field, MASKED, MASKED) if c.field in unseen.masked else c
                    for c in e.changes
                    if c.field not in unseen.hidden
                ],
            )
            for e in entries
        ]
    # Sealed custom values open for their own cell, only those the strip above left (WP-057
    # S3b-2, lane B's #520 review); a value that does not open becomes the hidden line.
    entries = await custom_values.open_history(session, RECORD_TYPE, record_id, entries)
    # A task's extra cost is money (D-164): only with the type's cost right, as the task API
    # shows it (lane B's #442 review). Others keep the line (that it changed, when, by whom) but
    # never the amounts. A type without the right keeps S1's rule, those who may edit.
    money_right = VIEW_COSTS if wtype.code in COST_TYPES else "edit"
    if any(c.field in MONEY_FIELDS for e in entries for c in e.changes) and not await _may(
        session, subject, wtype, money_right, record_id
    ):
        entries = [
            replace(
                e,
                changes=[
                    Change(c.field, MASKED, MASKED) if c.field in MONEY_FIELDS else c
                    for c in e.changes
                ],
            )
            for e in entries
        ]
    entries = await _unseen_links_hidden(session, subject, entries)
    entries = await _ci_lines_named(session, subject, entries)
    names = await user_names(session, sorted({e.actor_id for e in entries if e.actor_id}))
    named = {
        value
        for e in entries
        for c in e.changes
        if c.field in PERSON_FIELDS or is_custom(c.field)
        for value in (c.old, c.new)
        if isinstance(value, str) and (c.field in PERSON_FIELDS or _is_uuid(value))
    }
    # A worklog's value names its owner (WP-020e).
    named |= {
        str(value["owner_id"])
        for e in entries
        for c in e.changes
        if c.field == "worklog"
        for value in (c.old, c.new)
        if isinstance(value, dict) and value.get("owner_id")
    }
    return entries, cursor, names, await user_contacts(session, sorted(named))


CI_FIELD = "ci"  # WP-053 S5: a linked CI's history line holds its ID (service/ci_links.py)


async def _ci_lines_named(
    session: AsyncSession, subject: Subject, entries: list[HistoryEntry]
) -> list[HistoryEntry]:
    """A CI line names the CI as the reader may see it now (lane B's condition, WP-053 S5).

    The line stores the CI's ID only, so a restricted CI's name never lands in a record's
    history; here it reads "CI-12 Core switch" for someone who may see it, else masked.
    """
    ids = {
        value
        for e in entries
        for c in e.changes
        if c.field == CI_FIELD
        for value in (c.old, c.new)
        if isinstance(value, str) and _is_uuid(value)
    }
    if not ids:
        return entries
    refs = await cmdb.ci_refs(session, subject, [uuid.UUID(i) for i in sorted(ids)])

    def named(value: object) -> object:
        if not isinstance(value, str) or not _is_uuid(value):
            return value
        ref = refs.get(uuid.UUID(value))
        if ref is None or ref.hidden or ref.gone or ref.display_id is None:
            return MASKED
        return f"{ref.display_id} {ref.name}" if ref.name else ref.display_id

    return [
        replace(
            e,
            changes=[
                Change(c.field, named(c.old), named(c.new)) if c.field == CI_FIELD else c
                for c in e.changes
            ],
        )
        for e in entries
    ]


def _link_target(value: object) -> uuid.UUID | None:
    if isinstance(value, dict) and value.get("id"):
        try:
            return uuid.UUID(str(value["id"]))
        except ValueError:
            return None
    return None


async def _unseen_links_hidden(
    session: AsyncSession, subject: Subject, entries: list[HistoryEntry]
) -> list[HistoryEntry]:
    """A link's other record shows in history only if the reader may see it.

    A link change holds the other record's ID and number; the links list already hides a side
    the reader may not see, and history must too: the line stays (a link was added or removed,
    of which kind), the other record becomes "a record you can't open" (`hidden`), never its
    number or ID. Each other record is checked by its own type's view right (lane C).
    """
    targets = {
        target
        for e in entries
        for c in e.changes
        if c.field == "link"
        for target in (_link_target(c.old), _link_target(c.new))
        if target is not None
    }
    if not targets:
        return entries
    seen: set[uuid.UUID] = set()
    for target in targets:
        kind = await session.scalar(select(WorkItem.type).where(WorkItem.id == target))
        other = TYPES.get(WorkItemTypeCode(kind)) if kind is not None else None
        if other is not None and await _may(session, subject, other, "view", target):
            seen.add(target)
    if targets <= seen:
        return entries

    def shown(value: Any) -> Any:  # noqa: ANN401 - a stored history value
        target = _link_target(value)
        if target is None or target in seen:
            return value
        return {"kind": value.get("kind"), "id": None, "display_id": None, "hidden": True}

    return [
        replace(
            e,
            changes=[
                Change(c.field, shown(c.old), shown(c.new)) if c.field == "link" else c
                for c in e.changes
            ],
        )
        for e in entries
    ]


async def assignees(  # noqa: PLR0913 - search options, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    holders: PermissionHolders,
    *,
    group_id: uuid.UUID | None,
    search: str | None,
    limit: int,
) -> list[tuple[uuid.UUID, str, str, int, frozenset[uuid.UUID]]]:
    """Who may be assigned: members of `group_id` (or anyone) who can work on the type.

    Each with their number of open records of the type (REQ-INC-053 AC2) and their groups: a
    person of another group is assigned by moving the record to one of them (D-154a).
    """
    if not subject.holds(wtype.permission("assign")) and not subject.holds(
        wtype.permission("take")
    ):
        raise PermissionDenied(
            params={"permission": wtype.permission("assign"), "reason": NO_PERMISSION}
        )
    found = await holders.holders(
        session, subject.tenant_id, wtype.permission("edit"), search=search, limit=200
    )
    if group_id is not None:
        members = set(await session.scalars(users_in_groups(frozenset({group_id}))))
        found = [(u, n) for u, n in found if u in members]
    found = found[:limit]
    ids = [u for u, _ in found]
    loads: dict[uuid.UUID, int] = {}
    if ids:
        rows = await session.execute(
            select(WorkItem.technician_id, func.count())
            .where(
                WorkItem.type == wtype.code,
                WorkItem.deleted_at.is_(None),
                WorkItem.technician_id.in_(ids),
                _open(),
            )
            .group_by(WorkItem.technician_id)
        )
        loads = {row[0]: int(row[1]) for row in rows if row[0] is not None}
    contacts = await user_contacts(session, [str(u) for u in ids])
    groups = {u: (await memberships(session, u)).group_ids for u in ids}  # at most `limit`
    return [(u, n, contacts.get(str(u), (n, ""))[1], loads.get(u, 0), groups[u]) for u, n in found]


# --- validation -----------------------------------------------------------------------------------


@dataclass
class Draft:
    """Checked values of a create or an edit (only those sent, for edits)."""

    values: dict[str, Any]
    priority_reason: str | None = None


async def _check_people(session: AsyncSession, values: Mapping[str, Any]) -> list[tuple[str, str]]:
    wanted = {
        name: values[name]
        for name in ("requester_id", "on_behalf_of_id")
        if values.get(name) is not None
    }
    if not wanted:
        return []
    found = await user_names(session, [str(v) for v in wanted.values()])
    return [(name, "user_not_found") for name, value in wanted.items() if str(value) not in found]


async def _check_category(
    session: AsyncSession,
    wtype: WorkItemType,
    category_id: uuid.UUID | None,
    *,
    current: uuid.UUID | None,
) -> list[tuple[str, str]]:
    if category_id is None or category_id == current:
        return []
    node = await session.scalar(
        select(WorkItemCategory).where(
            WorkItemCategory.id == category_id,
            WorkItemCategory.type == wtype.code,
            WorkItemCategory.deleted_at.is_(None),
        )
    )
    if node is None:
        return [("category_id", "category_not_found")]
    if node.disabled_at is not None:
        return [("category_id", "category_disabled")]
    return []


async def _check_units(session: AsyncSession, values: Mapping[str, Any]) -> list[tuple[str, str]]:
    problems: list[tuple[str, str]] = []
    kinds: tuple[tuple[str, Literal["site", "group"]], ...] = (
        ("site_id", "site"),
        ("group_id", "group"),
    )
    for name, kind in kinds:
        value = values.get(name)
        if value is not None and value not in await existing_unit_ids(session, kind, [value]):
            problems.append((name, f"{name.removesuffix('_id')}_not_found"))
    department = values.get("department_id")
    if department is not None and department not in await existing_departments(
        session, [department]
    ):
        problems.append(("department_id", "department_not_found"))
    return problems


def _check_fields(  # noqa: C901, PLR0912, PLR0915 - one rule per field, flat
    values: Mapping[str, Any], *, creating: bool
) -> tuple[dict[str, Any], list[tuple[str, str]]]:
    """Pure field rules; returns the cleaned values and (field, code) problems."""
    cleaned: dict[str, Any] = {}
    problems: list[tuple[str, str]] = []
    if creating or "subject" in values:
        subject, codes = clean_subject(str(values.get("subject") or ""))
        problems += [("subject", c) for c in codes]
        cleaned["subject"] = subject
    if "description" in values:
        raw = values["description"]
        if raw is None or is_blank(str(raw)):
            cleaned["description"] = None
        else:
            html = sanitize_html(str(raw))
            if len(html) > DESCRIPTION_MAX:
                problems.append(("description", "value_too_long"))
            cleaned["description"] = None if is_blank(html) else html
    for name in ANALYSIS_FIELDS:  # problems' analysis (WP-044b): rich text like the description
        if name in values:
            raw = values[name]
            html = "" if raw is None or is_blank(str(raw)) else sanitize_html(str(raw))
            if len(html) > DESCRIPTION_MAX:
                problems.append((name, "value_too_long"))
            cleaned[name] = None if is_blank(html) else html
    if creating and values.get("requester_id") is None:
        problems.append(("requester_id", "required"))
    for name in ("requester_id", "on_behalf_of_id", "site_id", "department_id", "category_id"):
        if name in values:
            if name == "requester_id" and values[name] is None:
                problems.append(("requester_id", "required"))
            cleaned[name] = values[name]
    for name, enum in (("impact", Impact), ("urgency", Urgency)):
        if name in values:
            value = values[name]
            if value is not None and value not in set(enum):
                problems.append((name, "invalid_choice"))
            cleaned[name] = value
    if "first_contact_resolution" in values:  # REQ-INC-102: the technician's word on it
        flag = values["first_contact_resolution"]
        if flag is not None and not isinstance(flag, bool):
            problems.append(("first_contact_resolution", "invalid_choice"))
        cleaned["first_contact_resolution"] = flag
    if "impact_details" in values:
        details, codes = clean_impact_details(values["impact_details"])
        problems += [("impact_details", c) for c in codes]
        cleaned["impact_details"] = details
    if "notify_emails" in values:  # WP-046a S6 (REQ-INC-066): people kept informed by e-mail
        kept, found = kept_informed.problems(list(values["notify_emails"] or []))
        problems += found
        cleaned["notify_emails"] = kept
    if "level" in values:
        cleaned["level"] = values["level"] or None
    for name in PROBLEM_FIELDS:
        if name in values:
            cleaned[name] = values[name] or None
    if "tags" in values:
        tags, codes = clean_tags(list(values["tags"] or []))
        problems += [("tags", c) for c in codes]
        cleaned["tags"] = tags
    if "channel" in values:
        problems += [("channel", c) for c in channel_problems(values["channel"])]
        cleaned["channel"] = values["channel"]
    return cleaned, problems


def _priority_input(
    values: Mapping[str, Any],
) -> tuple[str | None, str | None, list[tuple[str, str]]]:
    """(manual priority or None, reason, problems) when `priority` was sent."""
    priority = values.get("priority")
    reason = (values.get("priority_reason") or "").strip() or None
    problems: list[tuple[str, str]] = []
    if priority is not None and priority not in set(Priority):
        problems.append(("priority", "invalid_choice"))
    if priority is not None and reason is None:
        problems.append(("priority_reason", "required"))
    if reason is not None and len(reason) > PRIORITY_REASON_MAX:
        problems.append(("priority_reason", "value_too_long"))
    return priority, reason, problems


async def _check_assignment(  # noqa: PLR0913 - the assignment and who makes it, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    holders: PermissionHolders,
    *,
    group_id: uuid.UUID | None,
    technician_id: uuid.UUID | None,
) -> list[tuple[str, str]]:
    problems = await _check_units(session, {"group_id": group_id})
    if problems or technician_id is None:
        return problems
    if not await holders.user_holds(
        session, subject.tenant_id, technician_id, wtype.permission("edit")
    ):
        return [("technician_id", "technician_not_allowed")]
    # D-154a (Haider, 2026-11-10), for everyone and all work-item types: the technician is in
    # the record's group. Someone of another group is assigned by moving the record to their
    # group in the same request, never past it (no role may skip this any more).
    if group_id is not None:
        members = set(await session.scalars(users_in_groups(frozenset({group_id}))))
        if technician_id not in members:
            return [("technician_id", "technician_not_in_group")]
    return []


async def _default_owner(  # noqa: PLR0913 - the assignment check's inputs, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    holders: PermissionHolders,
    *,
    values: Mapping[str, Any],
    group_id: uuid.UUID | None,
) -> uuid.UUID | None:
    """The technician a new record starts with: the one given, else none.

    QA6-PRB-03: whoever opens a problem owns it until someone else takes it, when they could be
    given it (they may edit problems, and are in its group or may work outside it).
    """
    given: uuid.UUID | None = values.get("technician_id")
    if "technician_id" in values or wtype.code is not WorkItemTypeCode.PROBLEM:
        return given
    refused = await _check_assignment(
        session, subject, wtype, holders, group_id=group_id, technician_id=subject.user_id
    )
    return None if refused else subject.user_id


# --- writing helpers ------------------------------------------------------------------------------


def _json(value: Any) -> Any:  # noqa: ANN401 - field values of several types
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, list):
        return [str(v) for v in value]
    return value


# A problem's own fields (WP-044a s2, REQ-PRB-005, -006): codes from its pick lists, the outage.
PROBLEM_FIELDS = ("problem_type", "root_cause_category", "outage_started_at", "outage_ended_at")
# The analysis (WP-044b, REQ-PRB-030): changing it needs problems.edit_analysis; the root cause
# is read only with problems.view_root_cause (D-140 Q7).
# A list, not a pair: the field-problem scanner reads two-string tuples as (field, code).
# The workaround (s3, REQ-PRB-034) is the solution: its own right, and seen by everyone who
# sees the problem (D-140 Q7), so it is never hidden.
# The review (s4, REQ-PRB-053) is edited with the analysis right.
ANALYSIS_FIELDS = [
    "root_cause",
    "symptoms",
    "workaround",
    "review_summary",
    "review_lessons",
    "review_actions",
]
HIDDEN_WITHOUT = {"root_cause": "view_root_cause"}
EDITED_WITH = {"workaround": "edit_solution"}  # otherwise edit_analysis
_PROBLEM_LISTS = {"problem_type": PickList.PROBLEM_TYPE, "root_cause_category": PickList.ROOT_CAUSE}


def _analysis_rights(names: Sequence[str]) -> set[str]:
    """The rights changing these fields needs: its edit right, and reading it when hidden."""
    rights = {EDITED_WITH.get(n, "edit_analysis") for n in names}
    return rights | {HIDDEN_WITHOUT[n] for n in names if n in HIDDEN_WITHOUT}


async def _may_change_analysis(
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record: WorkItem,
    names: Sequence[str],
) -> None:
    """Changing the analysis needs edit_analysis; the root cause also needs to be readable."""
    changing = [n for n in names if wtype.code is WorkItemTypeCode.PROBLEM]
    if not changing:
        return
    actions = _analysis_rights(changing)
    for action in sorted(actions):
        if not await _may(session, subject, wtype, action, record.id):
            raise PermissionDenied(
                params={"permission": wtype.permission(action), "reason": NO_PERMISSION}
            )


def _may_give_analysis(subject: Subject, wtype: WorkItemType, cleaned: dict[str, Any]) -> None:
    """On the create form (REQ-PRB-018 AC1): the same rights as changing it later."""
    given = [n for n in ANALYSIS_FIELDS if cleaned.get(n) is not None]
    if not given or wtype.code is not WorkItemTypeCode.PROBLEM:
        return
    actions = _analysis_rights(given)
    for action in sorted(actions):
        if not subject.holds(wtype.permission(action)):
            raise PermissionDenied(
                params={"permission": wtype.permission(action), "reason": NO_PERMISSION}
            )


@dataclass(frozen=True)
class AnalysisChange:
    """The last change of one analysis field."""

    field: str
    actor_id: str | None  # a user ID, or None for the system
    at: datetime


async def _analysis_changes(
    session: AsyncSession, record_id: uuid.UUID, hidden: frozenset[str]
) -> tuple[AnalysisChange, ...]:
    """The latest change per analysis field the subject may read (one query, DISTINCT ON)."""
    shown = [n for n in ANALYSIS_FIELDS if n not in hidden]
    if not shown:
        return ()
    rows = await session.execute(
        select(
            FieldChange.field, FieldChange.actor_type, FieldChange.actor_id, FieldChange.occurred_at
        )
        .where(
            FieldChange.record_type == RECORD_TYPE,
            FieldChange.record_id == record_id,
            FieldChange.field.in_(shown),
        )
        .order_by(FieldChange.field, FieldChange.occurred_at.desc())
        .ext(distinct_on(FieldChange.field))
    )
    return tuple(
        AnalysisChange(
            field=name,
            actor_id=actor if actor_type == "user" and actor and _is_uuid(actor) else None,
            at=at,
        )
        for name, actor_type, actor, at in rows
    )


def _given(values: Mapping[str, Any], defaults: Mapping[str, Any]) -> list[str]:
    """The fields a create's input fills in (`custom.<key>` for custom ones).

    Not an empty one, and not one holding the chosen template's own default: the form sends the
    template's values back as it shows them, and that is the template's choice, not the
    person's (lane B's #503 review; the same rule as a locked field's).
    """

    def filled(name: str, value: Any) -> bool:  # noqa: ANN401 - any JSON value
        return value not in (None, "", [], {}) and _json(value) != _json(defaults.get(name))

    return [n for n, v in values.items() if n != "custom" and filled(n, v)] + [
        f"custom.{k}" for k, v in (values.get("custom") or {}).items() if filled(f"custom.{k}", v)
    ]


def require_writable(subject: Subject, wtype: WorkItemType, changed: Sequence[str]) -> None:
    """403 `field_read_only` when a person changes a field their roles may only read (ADR-047 §8).

    `changed` names really changed fields (`custom.<key>` for custom ones), so a form sending a
    read-only value back unchanged passes. A service identity's writes (a workflow's, a
    connector's) are system writes and pass; what they read is still restricted.
    """
    if not subject.person:
        return
    locked = field_rules.refused(
        changed, field_rules.read_only(subject.field_access, wtype.code.value)
    )
    if locked:
        raise PermissionDenied(code="field_read_only", params={"field": locked[0]})


# D-189: the approved estimate shows exactly as the estimate does (the coordinator's condition 2).
ESTIMATE_FIELDS = frozenset(
    {"estimated_cost", "estimate_period", "approved_estimate", "approved_estimate_period"}
)
CHARGE_FIELDS = frozenset(
    {
        "charged_amount",
        "charge_department_id",
        "charge_department_name",  # output only, withheld with the ID (lane B, 30 Dec)
        "charge_cost_centre",
        "charged_at",
    }
)


async def _hidden_money(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record_id: uuid.UUID
) -> frozenset[str]:
    """A request's money withheld from this subject (WP-047b S1; D-184).

    The estimate shows to `view_costs` and the request's approvers; the frozen charge-back to
    `view_costs` only. Anyone else reads them as withheld.
    """
    if await _may(session, subject, wtype, "view_costs", record_id):
        return frozenset()
    approver = await session.scalar(
        select(WorkItemApproval.id)
        .where(
            WorkItemApproval.work_item_id == record_id,
            WorkItemApproval.deleted_at.is_(None),
            or_(
                WorkItemApproval.approver_id == subject.user_id,
                WorkItemApproval.on_behalf_of_id == subject.user_id,
            ),
        )
        .limit(1)
    )
    return CHARGE_FIELDS if approver is not None else CHARGE_FIELDS | ESTIMATE_FIELDS


async def hidden_fields(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record_id: uuid.UUID
) -> frozenset[str]:
    """Fields of the record the subject may not read (the root cause, D-140 Q7; money, D-184)."""
    if wtype.code is WorkItemTypeCode.SERVICE_REQUEST:
        return await _hidden_money(session, subject, wtype, record_id)
    if wtype.code is not WorkItemTypeCode.PROBLEM:
        return frozenset()
    hidden: set[str] = set()
    for name, action in HIDDEN_WITHOUT.items():
        if not await _may(session, subject, wtype, action, record_id):
            hidden.add(name)
    return frozenset(hidden)


def _check_problem_fields(
    wtype: WorkItemType,
    cat: Catalogue,
    cleaned: Mapping[str, Any],
    record: WorkItem | None,
) -> list[tuple[str, str]]:
    """The problem fields' problems, by field.

    Only on problems; codes offered (a record's retired one may stay); the outage ends at or after
    it begins.
    """
    given = [name for name in (*PROBLEM_FIELDS, *ANALYSIS_FIELDS) if name in cleaned]
    if wtype.code is not WorkItemTypeCode.PROBLEM:
        return [(name, "not_allowed") for name in given if cleaned[name] is not None]
    found: list[tuple[str, str]] = []
    for name, pick in _PROBLEM_LISTS.items():
        value = cleaned.get(name)
        current = getattr(record, name) if record is not None else None
        if (
            name in cleaned
            and value is not None
            and value != current
            and value not in cat.reason_codes(pick)
        ):
            found.append((name, "invalid_choice"))
    start = cleaned.get("outage_started_at", record.outage_started_at if record else None)
    end = cleaned.get("outage_ended_at", record.outage_ended_at if record else None)
    if start is not None and end is not None and end < start:
        found.append(("outage_ended_at", "before_start"))
    return found


def _check_level(
    cat: Catalogue, level: str | None, *, current: str | None
) -> list[tuple[str, str]]:
    """A level offered for new input; the record's own (perhaps retired) level may stay."""
    if level is None or level == current or level in cat.reason_codes(PickList.LEVEL):
        return []
    return [("level", "invalid_choice")]


PROBLEM_FIELDS_SNAPSHOT = (
    "problem_type",
    "root_cause_category",
    "outage_started_at",
    "outage_ended_at",
    *ANALYSIS_FIELDS,
)
SNAPSHOT_FIELDS = (
    "subject",
    "description",
    "requester_id",
    "on_behalf_of_id",
    "channel",
    "site_id",
    "department_id",
    "group_id",
    "technician_id",
    "category_id",
    "impact",
    "impact_details",
    "first_contact_resolution",  # WP-046b S1 (REQ-INC-102 AC3)
    "notify_emails",
    "urgency",
    "priority",
    "priority_source",
    "level",
    *PROBLEM_FIELDS_SNAPSHOT,
    "tags",
    "status",
    "template_id",
)


def _snapshot(record: WorkItem, names: Sequence[str] = SNAPSHOT_FIELDS) -> dict[str, Any]:
    snapshot = {name: _json(getattr(record, name)) for name in names}
    if names is SNAPSHOT_FIELDS:
        # Custom fields as `custom.<key>`: history and events name each one (WP-026).
        snapshot |= {f"custom.{key}": value for key, value in (record.custom or {}).items()}
    return snapshot


async def _custom_text(
    session: AsyncSession,
    wtype: WorkItemType,
    custom: Mapping[str, Any],
    record_id: uuid.UUID | None = None,
) -> str | None:
    """Free text kept on the record for search (WP-026, WP-027).

    Custom values, and a release's version and build reference (REQ-REL-005 AC1). Not a custom
    field any role restricts (ADR-047 §6): nobody finds a record by a value someone may not see.
    """
    from app.modules.work_items.service.search_rebuild import withheld_keys  # noqa: PLC0415 - a cycle

    if custom:
        withheld = await withheld_keys(session, wtype.code.value)
        custom = {k: v for k, v in custom.items() if k not in withheld}
    parts = [await metadata.text_for_search(session, wtype.code.value, custom) if custom else None]
    if record_id is not None and wtype.code is WorkItemTypeCode.RELEASE:
        details = await session.get(WorkItemReleaseDetails, (config.tenant_of(session), record_id))
        if details is not None:
            parts.append(
                release_rules.search_terms(
                    _detail_values(details, DETAILS[WorkItemTypeCode.RELEASE])
                )
            )
    text = " ".join(p for p in parts if p)
    return text or None


custom_text_for = _custom_text  # the search text rebuild (service/search_rebuild.py)


async def _custom_columns(
    session: AsyncSession, wtype: WorkItemType, custom: Mapping[str, Any], record_id: uuid.UUID
) -> dict[str, Any]:
    """A saved record's `custom` (sensitive values sealed) and `custom_text`, index kept in step.

    Every writer of an existing record's custom values goes through it (WP-057 S3b-2).
    """
    sealed = await custom_values.seal_custom(
        session,
        record_id,
        custom,
        sealed_keys=await custom_values.sealing_keys(session, wtype.code.value),
    )
    await custom_values.write_index(session, record_id, sealed.index)
    return {
        "custom": sealed.stored,
        "custom_text": await _custom_text(session, wtype, sealed.stored, record_id),
    }


def _is_uuid(value: Any) -> bool:  # noqa: ANN401 - a JSON value
    """A custom value naming a person (only person fields hold UUIDs)."""
    if not isinstance(value, str):
        return False
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def _flat(custom: Mapping[str, Any]) -> dict[str, Any]:
    return {f"custom.{key}": value for key, value in custom.items()}


async def _custom_in(
    session: AsyncSession,
    wtype: WorkItemType,
    values: Mapping[str, Any],
    *,
    current: Mapping[str, Any] | None,
    creating: bool,
) -> tuple[dict[str, Any] | None, list[tuple[str, str]]]:
    """The record's custom values after this write (None: unchanged), and problems (WP-026)."""
    if "custom" not in values and not creating:
        return None, []
    sent = values.get("custom") or {}
    if not isinstance(sent, Mapping):
        return None, [("custom", "invalid_value")]
    if wtype.code.value not in set(metadata.CustomFieldEntity):
        return (None, [("custom", "not_allowed")]) if sent else (None, [])
    cleaned, problems = await metadata.clean(
        session, wtype.code.value, sent, current=current, creating=creating, defaults=creating
    )
    merged = {**(current or {}), **cleaned}
    return {k: v for k, v in merged.items() if v is not None}, problems


async def _value_errors(
    session: AsyncSession, wtype: WorkItemType, problems: Sequence[tuple[str, str]]
) -> ValidationFailed:
    """The 422, with the limit each custom value problem names ("Maximum is 1000.5")."""
    custom = [p for p in problems if is_custom(p[0])]
    params = (
        await metadata.problem_params(session, wtype.code.value, custom)
        if custom and wtype.code.value in set(metadata.CustomFieldEntity)
        else {}
    )
    return _errors(problems, **params)


def _audience(record: WorkItem) -> Audience:
    return Audience(
        group_id=record.group_id,
        site_id=record.site_id,
        technician_id=record.technician_id,
        unassigned=record.group_id is None and record.technician_id is None,
    )


async def _conflict(session: AsyncSession, error: Conflict, record_id: uuid.UUID) -> Conflict:
    """The 409 with what changed since, restricted fields named only "restricted".

    ADR-047 §7: a field's name alone says a value changed that someone may not see.
    """
    explained = await explain_conflict(
        session,
        error,
        record_type=RECORD_TYPE,
        record_id=record_id,
        names=lambda ids: display_names(session, ids),
    )
    named = str(explained.params.get("changed_fields") or "")
    record_type = await session.scalar(select(WorkItem.type).where(WorkItem.id == record_id))
    restricted = (
        await restricted_fields(session, str(record_type)) if named and record_type else frozenset()
    )
    if not restricted:
        return explained
    fields = dict.fromkeys("restricted" if f in restricted else f for f in named.split(","))
    params = {**explained.params, "changed_fields": ",".join(fields)}
    return Conflict(code=explained.instance_code, params=params, headers=explained.headers)


async def _update(
    session: AsyncSession, record: WorkItem, expected_version: int, changes: Mapping[str, Any]
) -> WorkItem:
    """Every versioned save of a work item; the SLA clock runs in the same save (WP-025)."""
    if record.version != expected_version:
        raise await _conflict(session, _stale(record, expected_version), record.id)
    before = {k: getattr(record, k) for k in sla_glue.STAMP_COLUMNS}
    stamped = await sla_glue.sla_columns(session, record, changes, now=_now())
    try:
        updated = await WorkItemRepository(session).update(
            record.id, expected_version=expected_version, changes={**changes, **stamped}
        )
    except Conflict as error:
        raise await _conflict(session, error, record.id) from error
    await sla_glue.record_sla_history(session, updated, before, stamped)
    return updated


async def stale_record(session: AsyncSession, record: WorkItem, expected_version: int) -> Conflict:
    """The 409 for a save at an old version, saying who changed what since (§5g)."""
    return await _conflict(session, _stale(record, expected_version), record.id)


def _stale(record: WorkItem, expected_version: int) -> Conflict:
    return Conflict(
        code="version_conflict",
        params={"expected_version": expected_version, "current_version": record.version},
    )


# What a write did to the writer's own reach (D-053, D-068).
KEPT = "kept"  # they still see it through their scope
FOLLOWING = "following"  # it left their scope; they keep following it with access
LOST = "lost"  # it left their scope and they chose not to follow it


async def _keep_in_reach(  # noqa: PLR0913 - the record, the writer and their two choices, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record: WorkItem,
    *,
    confirmed: bool,
    keep_following: bool | None,
) -> str:
    """After a write: check the record is still visible to the writer (D-053, D-068).

    Not visible and not confirmed: 409 `would_lose_access` with the tenant's "keep following"
    default (the transaction rolls back; the UI asks and resends with `confirm_lose_access` and
    `keep_following`). Confirmed: FOLLOWING when they keep following (the default, D-068; the
    caller adds the follower after its own history), else LOST.
    """
    if await _may(session, subject, wtype, "view", record.id):
        return KEPT
    cat = await config.load(session, wtype)
    if not confirmed:
        raise Conflict(
            code="would_lose_access",
            params={
                "display_id": record.display_id,
                "keep_following": cat.keep_following_on_handover,
            },
        )
    keep = cat.keep_following_on_handover if keep_following is None else keep_following
    return FOLLOWING if keep else LOST


async def _follow_after_handover(
    session: AsyncSession, subject: Subject, record: WorkItem, reach: str, source: Source
) -> None:
    if reach == FOLLOWING:
        await followers.follow(
            session,
            record,
            subject.user_id,
            reason=FollowReason.HANDED_OVER,
            grants_access=True,
            source=source,
        )


async def _status_change(  # noqa: PLR0913 - the record, the move and its context, explicit
    session: AsyncSession,
    wtype: WorkItemType,
    record: WorkItem,
    action: WorkItemAction,
    *,
    target: str,
    reason_code: str | None,
    reason_text: str | None,
    actor: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Column changes of a status move: category, reason, pause clock and time stamps.

    `actor` (a person's move) is who resolves, for the first-contact suggestion (REQ-INC-102).
    """
    cat = await config.load(session, wtype)
    old = StatusCategory(record.status_category)
    new = cat.lifecycle.category(target)
    now = _now()
    clock = move_pause_clock(
        PauseClock(record.paused_since, record.paused_seconds), old=old, new=new, now=now
    )
    changes: dict[str, Any] = {
        "status": target,
        "status_category": new,
        "status_changed_at": now,
        "status_reason_code": reason_code,
        "status_reason_text": reason_text,
        "paused_since": clock.paused_since,
        "paused_seconds": clock.paused_seconds,
    }
    if action == WorkItemAction.CANCEL:
        changes["status_before_cancel"] = record.status
    if action == WorkItemAction.UNDO_CANCEL:
        changes["status_before_cancel"] = None
    # Appendix A (problems): on hold returns to where it was put on hold (WP-044a).
    if action == WorkItemAction.HOLD:
        changes["status_before_pause"] = record.status
    if action == WorkItemAction.RESUME:
        changes["status_before_pause"] = None
    if new == StatusCategory.RESOLVED:
        changes["resolved_at"] = now
    if new == StatusCategory.CLOSED:
        changes["closed_at"] = now
        if record.resolved_at is None:
            changes["resolved_at"] = now
    if action == WorkItemAction.REOPEN:
        changes |= {
            "reopen_count": record.reopen_count + 1,
            "last_reopened_at": now,
            "resolved_at": None,
            "closed_at": None,
            "first_contact_resolution": None,  # the next resolution decides it again
        }
    elif (
        wtype.code is WorkItemTypeCode.INCIDENT
        and "resolved_at" in changes
        and record.first_contact_resolution is None
    ):  # REQ-INC-102: suggested at the first resolution; the technician confirms or changes it
        changes["first_contact_resolution"] = closure_rules.first_contact(
            created_by=record.created_by,
            created_at=record.created_at,
            reassignments=record.reassignment_count,
            resolved_by=actor,
            resolved_at=now,
            minutes=cat.closure.first_contact_minutes,
        )
    return changes


STAMP_FIELDS = (
    "status",
    "status_reason_code",
    "resolved_at",
    "closed_at",
    "reopen_count",
    "last_reopened_at",
    # WP-020f: the fix and the closure code; history keeps them after a reopen (REQ-INC-097).
    "resolution",
    "closure_code",
    "first_contact_resolution",  # WP-046b S1 (REQ-INC-102 AC3): the suggestion, recorded
)


async def _record_status(  # noqa: PLR0913 - the move, its reason and its source, explicit
    session: AsyncSession,
    before: Mapping[str, Any],
    record: WorkItem,
    action: WorkItemAction,
    *,
    source: Source,
    reason: str | None,
    automatic: bool,
    extra: Sequence[Change] = (),
    rule: str = "assignment",
) -> None:
    # WP-047b S1 (REQ-CAT-021 AC1): a request fulfilled for the first time freezes its charge.
    await charge_back.freeze_on_fulfilment(session, record)
    after = _snapshot(record, STAMP_FIELDS)
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=record.id,
        version=record.version,
        kind="status",
        changes=[Change(n, before[n], v) for n, v in after.items() if before[n] != v] + list(extra),
        source=source,
        reason=reason,
        automation_ref={"kind": "auto_move", "rule": rule, "action": action} if automatic else None,
    )
    await record_event(
        session,
        WorkItemStatusChanged(
            work_item_id=record.id,
            type=record.type,
            display_id=record.display_id,
            status=record.status,
            status_category=record.status_category,
            action=action,
            from_status=str(before["status"]),
            to_status=record.status,
            # A workflow's move counts as automatic too (lane A's review of WP-048b): notifications
            # and requester rules treat it like a rule's, never like a person's.
            automatic=automatic or current_automation(session) is not None,
        ),
        aggregate_id=record.id,
        aggregate_version=record.version,
    )
    await _end_timers(session, record)


async def _end_timers(session: AsyncSession, record: WorkItem) -> None:
    """Resolved, closed or canceled: running timers become their owners' drafts (REQ-INC-069)."""
    if StatusCategory(record.status_category) not in DONE_CATEGORIES:
        return
    # Imported here: the timer service builds on this module (WP-046a S3).
    from app.modules.work_items.service import timers  # noqa: PLC0415 - see above

    await timers.save_drafts(session, record)


def _closed(record: WorkItem) -> bool:
    return StatusCategory(record.status_category) in FINAL_CATEGORIES


def _change_locked(wtype: WorkItemType, record: WorkItem) -> None:
    """A closed or canceled change is read-only (REQ-CHG-097): its schedule and downtime too."""
    if wtype.code is WorkItemTypeCode.CHANGE and _closed(record):
        raise Conflict(code=RECORD_CLOSED, params={"status": record.status})


# --- create ---------------------------------------------------------------------------------------

# What business rules see of a new record's input (with group, technician, priority and custom
# fields added by the caller), and which of those are IDs.
RULE_INPUTS = (
    "subject",
    "description",
    "requester_id",
    "on_behalf_of_id",
    "site_id",
    "department_id",
    "category_id",
    "impact",
    "urgency",
    "level",
    "tags",
)
_REFERENCE_INPUTS = frozenset(
    {"requester_id", "on_behalf_of_id", "site_id", "department_id", "category_id"}
)


def _first_priority(
    cat: Catalogue, cleaned: Mapping[str, Any], manual: str | None, rules: Mapping[str, Any]
) -> tuple[str, PrioritySource]:
    """A rule's priority, else the person's (with a reason), else the matrix (REQ-RUL-006)."""
    if "priority" in rules:
        return rules["priority"], PrioritySource.RULE
    if manual is not None:
        return manual, PrioritySource.MANUAL
    computed = compute_priority(
        cleaned.get("impact"), cleaned.get("urgency"), cat.matrix, cat.default_priority
    )
    return computed.priority, computed.source


def _apply_automated(
    values: Mapping[str, Any],
    cleaned: dict[str, Any],
    custom: dict[str, Any] | None,
    group_id: uuid.UUID | None,
    technician_id: uuid.UUID | None,
) -> tuple[dict[str, Any] | None, uuid.UUID | None, uuid.UUID | None]:
    """Automated snapshot values back into a new record's typed inputs (priority aside)."""
    for name, value in values.items():
        if name.startswith("custom."):
            custom = {**(custom or {}), name.removeprefix("custom."): value}
        elif name == "group_id":
            group_id = uuid.UUID(value) if value else None
        elif name == "technician_id":
            technician_id = uuid.UUID(value) if value else None
        elif name in _REFERENCE_INPUTS:
            cleaned[name] = uuid.UUID(value) if value else None
        elif name != "priority":
            cleaned[name] = value
    return custom, group_id, technician_id


async def _rules_on_edit(
    session: AsyncSession,
    wtype: WorkItemType,
    record: WorkItem,
    columns: dict[str, Any],
    eligible: "automation.EligibleProvider | None" = None,
) -> "automation.Automated":
    """Run the rules on an edit and fold their values into `columns` (typed, custom merged).

    With `eligible`, a move to another group without a technician is auto-assigned inside
    that group afterwards (REQ-ASG-001 "on move"), never outside it.
    """
    facts = await automation.requester_facts(session, record.requester_id)
    # Rules read values, never ciphertext: sealed ones opened for the system (lane A, S3b-2).
    plain_custom = (
        await custom_values.visible_custom(
            session, record.id, record.custom, unseen=field_rules.Unseen()
        )
    ).values
    before = {**_snapshot(record), **automation.flat_custom(plain_custom), **facts}
    edited = {
        name: _json(value)
        for name, value in columns.items()
        if name not in {"custom", "custom_text"}
    }
    if "custom" in columns:
        current_custom = automation.flat_custom(plain_custom)
        edited |= dict.fromkeys(current_custom)
        edited |= automation.flat_custom(
            (
                await custom_values.visible_custom(
                    session, record.id, columns["custom"], unseen=field_rules.Unseen()
                )
            ).values
        )
    automated = await automation.automate(
        session,
        wtype,
        event=RuleEvent.UPDATE,
        record_id=record.id,
        before=before,
        after={**before, **edited},
        eligible=eligible,
        route=False,
        assign_moment="move" if eligible is not None else None,
    )
    custom_changes: dict[str, Any] = {}
    for name, value in automated.values.items():
        if name.startswith("custom."):
            custom_changes[name.removeprefix("custom.")] = value
        elif name in _REFERENCE_INPUTS or name in {"group_id", "technician_id"}:
            columns[name] = uuid.UUID(value) if value else None
        else:
            columns[name] = value
    if "priority" in automated.values:
        columns["priority_source"] = PrioritySource.RULE
    if custom_changes:
        merged = {**(columns.get("custom", record.custom) or {}), **custom_changes}
        kept = {k: v for k, v in merged.items() if v is not None}
        columns.update(await _custom_columns(session, wtype, kept, record.id))
    return automated


async def _eligible(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, holders: PermissionHolders
) -> list[uuid.UUID]:
    """Who may work the type (auto-assignment then keeps the group's members only)."""
    found = await holders.holders(session, subject.tenant_id, wtype.permission("edit"), limit=500)
    return [user_id for user_id, _name in found]


async def _record_automation(
    session: AsyncSession, record: WorkItem, automated: automation.Automated
) -> None:
    """One history entry per rule, routing and assignment step, and the run log (REQ-WI-004)."""
    sealed = await custom_values.sealing_keys(session, record.type) if automated.entries else None
    for ref, changes in automated.entries:
        # A rule that set a sensitive field: its values reach history sealed (WP-057 S3b-2).
        entry = await custom_values.seal_history(
            session,
            RECORD_TYPE,
            record.id,
            record.version,
            [Change(name, old, new) for name, old, new in changes],
            sealed_keys=sealed or frozenset(),
        )
        await record_changes(
            session,
            record_type=RECORD_TYPE,
            record_id=record.id,
            version=record.version,
            kind="updated",
            changes=entry,
            source="rule",
            automation_ref=ref,
        )
        await tell_unavailable(session, record, ref)
    await log_trace(session, record.type, record.id, automated.trace)


async def tell_unavailable(session: AsyncSession, record: WorkItem, ref: Mapping[str, Any]) -> None:
    """A step that left its person out (D-154 "rules") tells its owner: one event per save."""
    reason = ref.get("unavailable")
    if not reason or not ref.get("person_id"):
        return
    await record_event(
        session,
        WorkItemAssigneeUnavailable(
            work_item_id=record.id,
            type=record.type,
            display_id=record.display_id,
            status=record.status,
            status_category=record.status_category,
            person_id=uuid.UUID(str(ref["person_id"])),
            reason=str(reason),
            step=str(ref.get("kind") or ""),
            owner_id=await step_owner(session, ref),
        ),
        aggregate_id=record.id,
        aggregate_version=record.version,
    )


async def _place(session: AsyncSession, cleaned: dict[str, Any]) -> None:
    """Site and department from the requester unless sent (REQ-INC-016 AC1, WP-021).

    Their profile first, then (site) the one site they belong to.
    """
    placement = await person_placement(session, cleaned["requester_id"])
    if "site_id" not in cleaned and placement.site_id is not None:
        cleaned["site_id"] = placement.site_id
    if "department_id" not in cleaned and placement.department_id is not None:
        cleaned["department_id"] = placement.department_id
    if cleaned.get("site_id") is None:
        sites = (await memberships(session, cleaned["requester_id"])).site_ids
        if len(sites) == 1:
            cleaned["site_id"] = next(iter(sites))


async def _request_item(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, values: Mapping[str, Any]
) -> service_catalog.RequestItem | None:
    """The catalog item of a new service request (refused without one); None for other types."""
    given = values.get("catalog_item_id")
    if wtype.code is not WorkItemTypeCode.SERVICE_REQUEST:
        if given is not None or values.get("answers"):
            raise ValidationFailed(
                errors=[
                    FieldError(
                        field="body.catalog_item_id",
                        code="not_allowed",
                        message_key="errors.field.not_allowed",
                    )
                ]
            )
        return None
    if not given:
        raise ValidationFailed(
            errors=[
                FieldError(
                    field="body.catalog_item_id",
                    code="required",
                    message_key="errors.field.required",
                )
            ]
        )
    try:
        # REQ-CAT-015 AC2: the item must be open to whoever the request is for (on behalf of
        # someone, or raised by staff as someone), judged now, at submit.
        for_whom = values.get("on_behalf_of_id") or values.get("requester_id")
        item = await service_catalog.request_item(
            session,
            subject,
            uuid.UUID(str(given)),
            values.get("answers") or {},
            quantity=_quantity(values),
            for_person=uuid.UUID(str(for_whom)) if for_whom else None,
        )
    except NotFound as error:
        raise ValidationFailed(
            errors=[
                FieldError(
                    field="body.catalog_item_id",
                    code="catalog_item_not_found",
                    message_key="errors.field.catalog_item_not_found",
                )
            ]
        ) from error
    # REQ-CAT-022: how often the person it is for may request it (refused, or an extra stage).
    meant = values.get("on_behalf_of_id") or values.get("requester_id") or subject.user_id
    return await request_limits.apply(session, subject, item, uuid.UUID(str(meant)))


def _started(item: service_catalog.RequestItem | None, cat: Catalogue) -> sr_rules.Start | None:
    """How a service request starts from its item (None for other types)."""
    if item is None:
        return None
    return sr_rules.start(
        sr_rules.ItemDecides(
            needs_approval=item.needs_approval,
            default_priority=item.default_priority,
            group_id=item.group_id,
            technician_id=item.technician_id,
            technician_after_approval=item.technician_after_approval,
        ),
        tenant_default_priority=cat.default_priority,
    )


def _from_item(
    started: sr_rules.Start | None,
    initial: str,
    group_id: uuid.UUID | None,
    technician_id: uuid.UUID | None,
) -> tuple[str, uuid.UUID | None, uuid.UUID | None]:
    """The first status and assignment: the item's, where the person set none."""
    if started is None:
        return initial, group_id, technician_id
    return started.status, group_id or started.group_id, technician_id or started.technician_id


def _item_priority(
    started: sr_rules.Start | None, priority: str, source: PrioritySource
) -> tuple[str, PrioritySource]:
    """A rule's or the person's priority stays; else the item's default (REQ-SR-005)."""
    if started is None or not started.priority_from_item:
        return priority, source
    if source in {PrioritySource.RULE, PrioritySource.MANUAL}:
        return priority, source
    return started.priority, PrioritySource.CATALOG_ITEM


def _answers_waiting(
    item: service_catalog.RequestItem | None, *, answers_later: bool
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """The item's answer problems to refuse, and the required ones left to the requester.

    Only mail sets `answers_later` (REQ-SR-017): an unanswered required question then waits;
    every other problem (a wrong value, an unknown question) is still refused.
    """
    found = [] if item is None else list(item.answer_problems)
    missing = [p for p in found if p[1] == REQUIRED] if answers_later else []
    return [p for p in found if p not in missing], missing


def _quantity(values: Mapping[str, Any]) -> int | None:
    """The quantity as the item's form rules read it (a malformed one is refused elsewhere)."""
    quantity = values.get("quantity")
    return quantity if isinstance(quantity, int) and not isinstance(quantity, bool) else None


def ruled_answers(
    item: service_catalog.RequestItem | None, answers: Mapping[str, Any] | None
) -> dict[str, Any]:
    """The answers as stored: those given, plus what the item's form rules fill in when empty.

    WP-047b S2a (REQ-CAT-011): the browser shows a rule's value in the empty field; the server
    fills the same one, so an API or mail request is stored as the portal's would be.
    """
    return {**dict(answers or {}), **(dict(item.set_answers) if item is not None else {})}


def _item_columns(
    item: service_catalog.RequestItem | None, values: Mapping[str, Any]
) -> dict[str, Any]:
    """A service request's own columns (incidents keep their defaults)."""
    if item is None:
        return {}
    status = (
        sr_rules.ApprovalStatus.PENDING
        if item.needs_approval
        else sr_rules.ApprovalStatus.NOT_NEEDED
    )
    # D-189: with no approval to wait for, the estimate is approved as it is submitted.
    approved: dict[str, Any] = {}
    if not item.needs_approval:
        estimate = estimate_columns(item, values.get("answers") or {}, values.get("quantity"))
        approved = {
            "approved_estimate": estimate["estimated_cost"],
            "approved_estimate_period": estimate["estimate_period"],
        }
    return {
        "catalog_item_id": item.item_id,
        # WP-047b S4a (REQ-CAT-025 AC1): the item's version it is raised on, kept for good.
        "catalog_item_version": item.version,
        "answers": ruled_answers(item, values.get("answers")),
        "approval_status": status.value,
        "sla_counts_approval": item.needs_approval and item.count_approval_time,
        "item_sla_policy_id": item.sla_policy_id,
        **approved,
    }


async def _subject_from_item(
    session: AsyncSession, wtype: WorkItemType, values: Mapping[str, Any]
) -> Mapping[str, Any]:
    """A service request sent with no subject takes its item's template (WP-031 leftover).

    Only when the subject is missing or blank: a subject the person typed is theirs. With no
    template either, the subject stays missing and is refused as required, as before.
    """
    item_id = values.get("catalog_item_id")
    if (
        wtype.code is not WorkItemTypeCode.SERVICE_REQUEST
        or not item_id
        or str(values.get("subject") or "").strip()
    ):
        return values
    person = values.get("on_behalf_of_id") or values.get("requester_id")
    names = await user_names(session, [str(person)]) if person else {}
    filled = await service_catalog.templated_subject(
        session,
        uuid.UUID(str(item_id)),
        values.get("answers") or {},
        person=names.get(str(person), ""),
    )
    return values if filled is None else {**values, "subject": filled}


NOT_VISIBLE = "not_visible"  # a lookup names a record the person may not see (REQ-CAT-009)


async def lookup_answer_problems(
    session: AsyncSession,
    subject: Subject,
    item: service_catalog.RequestItem | None,
    values: Mapping[str, Any],
) -> list[tuple[str, str]]:
    """Each record a lookup answer names is one the person filling the form may see (REQ-CAT-009).

    AC2: the server checks it, whatever the browser offered, through the owning modules' own
    visibility (assets, cmdb) and organization's live sites and departments. An asset question
    scoped to "mine" names only the requested-for person's own assets, and only those the
    submitter may see (the coordinator's condition 1: nobody browses a colleague's assets by
    naming them requested-for). Refused as `not_visible`, never saying whether the record exists.
    """
    if item is None or not item.lookups:
        return []
    answers = values.get("answers") or {}
    person = values.get("on_behalf_of_id") or values.get("requester_id") or subject.user_id
    found: list[tuple[str, str]] = []
    for key, kind, scope in item.lookups:
        value = answers.get(key)
        given = value if isinstance(value, list) else [value]
        try:
            ids = [uuid.UUID(str(v)) for v in given if v not in (None, "")]
        except ValueError:
            continue  # the shape was refused by the form's own check
        if ids and not await _lookups_visible(
            session, subject, kind, scope=scope, ids=ids, person=person
        ):
            found.append((f"answers.{key}", NOT_VISIBLE))
    return found


async def _mine_offered(
    session: AsyncSession, subject: Subject, person: uuid.UUID
) -> set[uuid.UUID]:
    """The assets a "mine" question offers (the coordinator's condition 1).

    The requested-for person's own that the submitter may see; when the submitter may see none
    of them (a requester naming a colleague), the submitter's own instead, never an empty choice.
    """
    held = [ref.id for ref in await assets.assets_of(session, person)]
    seen = {a for a in held if await assets.can_see(session, subject, a)}
    if person == subject.user_id or seen:
        return seen
    return {ref.id for ref in await assets.assets_of(session, subject.user_id)}


async def _lookups_visible(  # noqa: PLR0913 - the lookup and who fills it, explicit
    session: AsyncSession,
    subject: Subject,
    kind: str,
    *,
    scope: str | None,
    ids: Sequence[uuid.UUID],
    person: object,
) -> bool:
    if kind == "asset":
        if not all([await assets.can_see(session, subject, a) for a in ids]):
            return False
        if scope == "mine":
            return set(ids) <= await _mine_offered(session, subject, uuid.UUID(str(person)))
        return True
    if kind == "ci":
        # can_link: can_see plus the tenant's "no end-of-life CIs in pickers" rule (lane B's
        # #659 review), so the answer itself is refused, never the link after it.
        return all([await cmdb.can_link(session, subject, c) for c in ids])
    if kind == "site":
        return set(ids) <= await existing_unit_ids(session, "site", list(ids))
    return set(ids) <= await existing_departments(session, list(ids))


async def _person_answer_problems(
    session: AsyncSession, item: service_catalog.RequestItem | None, values: Mapping[str, Any]
) -> list[tuple[str, str]]:
    """A "person" answer names a live, active person of this tenant (the coordinator's #582 rule).

    The form only checks the shape of an ID; an ID nobody holds here (a random one, or another
    tenant's user, which RLS hides) is the answer's field problem `user_not_found`, never a
    server error, and the error never repeats the ID.
    """
    if item is None or not item.person_questions:
        return []
    answers = values.get("answers") or {}
    named: dict[str, uuid.UUID] = {}
    for key in item.person_questions:
        try:
            named[key] = uuid.UUID(str(answers[key]))
        except (KeyError, ValueError):
            continue  # unanswered, or not an ID: the form's own check says so
    if not named:
        return []
    known = await active_user_ids(session, sorted(set(named.values()), key=str))
    return [
        (f"answers.{key}", "user_not_found") for key, person in named.items() if person not in known
    ]


async def _file_answer_check(
    session: AsyncSession,
    subject: Subject,
    item: service_catalog.RequestItem | None,
    values: Mapping[str, Any],
    *,
    on_record: uuid.UUID | None = None,
) -> tuple[list[uuid.UUID], list[tuple[str, str]]]:
    """The files a request form's answers name, checked before the record is written (D-237).

    Lane B's rules: each must be the person's own live draft (`uploads.own_drafts`, locked until
    the transaction ends), else the answer's field problem `unknown_value`, worded like not found
    (never "someone else's"); one file in one place; all of them together within the tenant's
    files-per-upload limit. Creating is the only path that claims today, besides the missing
    answers of a request waiting for them (`answers_completed`, `on_record`): there a file
    already on that same record is accepted too, and nothing else.
    """
    if item is None or not (item.attachment_questions or item.attachment_columns):
        return [], []
    found, problems = answer_files(
        values.get("answers") or {}, item.attachment_questions, item.attachment_columns
    )
    wanted = every_file(found)
    if not wanted:
        return [], problems
    limit = (await file_rules(session)).max_batch
    if len(wanted) > limit:
        raise ValidationFailed(code="too_many_files", params={"max": limit})
    attached = (
        frozenset()
        if on_record is None
        else await uploads.attached_to(
            session, uploads.Target(OwnerType.WORK_ITEM, on_record), wanted
        )
    )
    usable = await uploads.own_drafts(session, subject, wanted) | attached
    problems += [(a.field, ANSWER_FILE_UNKNOWN) for a in found if not set(a.ids) <= usable]
    return [f for f in wanted if f not in attached], problems  # the drafts to claim


class AnswerFilesNotClaimed(RuntimeError):
    """A checked, locked draft was not moved: never expected; the whole save rolls back."""


async def _claim_answer_files(
    session: AsyncSession, subject: Subject, record_id: uuid.UUID, files: list[uuid.UUID]
) -> None:
    """Move the answers' drafts onto the record, in its own transaction (lane B's rule 2)."""
    if not files:
        return
    links = await uploads.attach_drafts(
        session, subject, files, uploads.Target(OwnerType.WORK_ITEM, record_id)
    )
    if {link.file_id for link in links} != set(files):
        # Checked and locked above, so a mismatch is a bug: refuse the whole request. Counts
        # only, never the IDs or names (lane B: enough to diagnose a real occurrence).
        log.error(
            "answer_files_not_claimed",
            record_type=RECORD_TYPE,
            wanted=len(set(files)),
            moved=len(links),
        )
        msg = "answer files changed between the check and the claim"
        raise AnswerFilesNotClaimed(msg)


async def _check_request_details(
    subject: Subject, item: service_catalog.RequestItem | None, values: Mapping[str, Any]
) -> None:
    """A quantity and a needed-by date, only where the item asks (WP-047a S1).

    REQ-SR-014: the quantity is Professional (`catalog`, D-133, checked here on the server),
    and above the item's maximum it is the same field error as the form's. REQ-SR-015: a
    needed-by date only when the item asks for one. Other types take neither.
    """
    quantity = values.get("quantity")
    needed_by = values.get("needed_by")
    if item is None:
        given = [n for n, v in (("quantity", quantity), ("needed_by", needed_by)) if v is not None]
        if given:
            raise _errors([(name, "not_allowed") for name in given])
        return
    if quantity is not None:
        await licensing.require_feature(subject.tenant_id, REQUEST_QUANTITY_FEATURE)
        if item.max_quantity is None:
            raise _errors([("quantity", "not_allowed")])
        if quantity > item.max_quantity:
            raise _errors([("quantity", "quantity_over_max")], quantity={"max": item.max_quantity})
    if needed_by is not None and not item.asks_needed_by:
        raise _errors([("needed_by", "not_allowed")])
    # WP-047a S2a, a downgrade from Professional (the coordinator's case): a new request on an
    # item still using stages is refused with the labelled entitlement reason, never run on
    # stage 1 alone (dropping the later stages would skip approvals the item asks for). The
    # admin reduces the item to one stage, which every edition may save; requests already in
    # flight finish on their snapshot, which no licence check touches.
    # Imported here: the stages service reaches the assets and CMDB ports.
    from app.modules.work_items.service import request_stages  # noqa: PLC0415 - see above

    if request_stages.staged(item):
        await licensing.require_feature(subject.tenant_id, REQUEST_STAGES_FEATURE)


def estimate_columns(
    item: service_catalog.RequestItem, answers: Mapping[str, Any], quantity: int | None
) -> dict[str, Any]:
    """The request's estimate from its item, snapshotted now (WP-047b S1; D-184, REQ-SR-014).

    (The price + the chosen options' prices) times the quantity, in base currency (D-164).
    Taken at submission and when the answers or quantity change, never on later item edits.
    """
    amount = service_catalog.estimate_cost(item.price, item.option_prices, answers, quantity)
    return {
        "estimated_cost": amount,
        "estimate_period": item.price_period if amount is not None else None,
    }


async def _delivery_columns(  # noqa: PLR0913 - the request, its moment and its placement
    session: AsyncSession,
    item: service_catalog.RequestItem | None,
    values: Mapping[str, Any],
    now: datetime,
    *,
    priority: str,
    site_id: uuid.UUID | None,
    group_id: uuid.UUID | None,
) -> dict[str, Any]:
    """A request's quantity, needed-by and expected delivery (REQ-SR-014, -015).

    The expected date is the item's SLA counted on its calendar from now; worked out again
    when approval completes (`refresh_expected_delivery`). None when no SLA applies.
    """
    if item is None:
        return {}
    return {
        "quantity": values.get("quantity"),
        "needed_by": values.get("needed_by"),
        **estimate_columns(
            item, ruled_answers(item, values.get("answers")), values.get("quantity")
        ),
        "expected_delivery_at": await sla.delivery_at(
            session,
            WorkItemTypeCode.SERVICE_REQUEST.value,
            item.sla_policy_id,
            priority,
            now,
            site_id=site_id,
            group_id=group_id,
        ),
    }


def _person_facts(user_id: uuid.UUID, placement: Placement) -> sr_rules.PersonFacts:
    return sr_rules.PersonFacts(
        user_id=user_id,
        department_id=placement.department_id,
        site_id=placement.site_id,
        is_requester=placement.user_type == "requester",
        manager_id=placement.manager_id,
        active=placement.active,
        can_sign_in=placement.can_sign_in,
        is_service=placement.user_type == "service",
    )


async def may_raise_for_people(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, candidates: Sequence[uuid.UUID]
) -> list[uuid.UUID]:
    """Of `candidates`, those the subject may raise a record for (REQ-SR-011), in order.

    The same rule as creation: the tenant's on-behalf scope, their own direct reports always,
    never a deactivated person or a service identity; never the subject themselves (the portal
    form offers "myself" on its own).
    """
    cat = await config.load(session, wtype)
    scope = sr_rules.OnBehalfScope(cat.on_behalf_scope)
    me = _person_facts(subject.user_id, await person_placement(session, subject.user_id))
    found: list[uuid.UUID] = []
    for person in candidates:
        if person == subject.user_id:
            continue
        theirs = _person_facts(person, await person_placement(session, person))
        if sr_rules.may_raise_for(scope, me, theirs):
            found.append(person)
    return found


async def _on_behalf_problems(
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    cat: Catalogue,
    cleaned: Mapping[str, Any],
) -> None:
    """A requester raising a record for someone else stays within the tenant's scope (REQ-SR-011).

    Staff (who may assign records) raise for anyone; a requester for themselves, their direct
    reports, and the people the scope allows; anyone else is refused with 403 (AC1).
    """
    target = cleaned.get("on_behalf_of_id")
    if target is None or subject.holds(wtype.permission("assign")):
        return
    if cleaned.get("requester_id") != subject.user_id:
        return  # raising as someone else needs staff rights, checked with the requester
    mine, theirs = (
        await person_placement(session, subject.user_id),
        await person_placement(session, target),
    )
    if not sr_rules.may_raise_for(
        sr_rules.OnBehalfScope(cat.on_behalf_scope),
        _person_facts(subject.user_id, mine),
        _person_facts(target, theirs),
    ):
        raise PermissionDenied(code="on_behalf_out_of_scope")


async def _first_stage(
    session: AsyncSession, wtype: WorkItemType, template: WorkItemTemplate, path: str | None
) -> dict[str, Any]:
    """Stage columns and first status of a new staged record ({} for other types).

    The template decides the path (REQ-REL-007: no separate workflow picker), or a change's
    type does (`path`, REQ-CHG-005; change_types.prepare says which).
    """
    if wtype.stages is None:
        return {}
    model = await stage_service.load_model(session, wtype)
    return stage_service.first_columns(model, path or template.stage_path or DEFAULT_PATH)


async def _read_only_problems(
    session: AsyncSession, record: WorkItem, sent: Iterable[str]
) -> list[tuple[str, str]]:
    """Fields sent that the template makes read-only in the record's stage (REQ-REL-013 AC1)."""
    locked = await stage_service.read_only_fields(session, record)
    return [(name, "read_only_in_stage") for name in sorted(set(sent) & locked)]


def _initial(cat: Catalogue, stage_columns: dict[str, Any]) -> str:
    """The first status: a staged type's first stage's, else the first status a person can set."""
    staged_first = stage_columns.pop("status", None)
    if staged_first is not None:
        return str(staged_first)
    return next(s.code for s in cat.statuses if not s.system and not s.disabled)


async def create(  # noqa: C901, PLR0913, PLR0915 - the new record's inputs and checks, one branch per entry point, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    values: Mapping[str, Any],
    *,
    source: Source,
    holders: PermissionHolders,
    channel: Channel | None = None,
    entry_group_id: uuid.UUID | None = None,
    answers_later: bool = False,
) -> WorkItemView:
    """A new record in the life cycle's first status (or `assigned` when a technician is set).

    `answers_later` (WP-047a S4, REQ-SR-017 AC2/AC3; mail only): a service request whose required
    answers are missing is still made, waiting for the requester with its approval not started
    (`awaiting_answers`); every other answer problem is refused as usual.

    `channel` and `entry_group_id` are for entry points (e-mail WP-024, the portal WP-028),
    never a client: the channel the record came in by (e-mail is otherwise reserved), and that
    entry point's group, which routing applies after its rules and before the category's
    group (history: "routed to the group of the way it came in").
    """
    cat = await config.load(session, wtype)
    values = await _subject_from_item(session, wtype, values)
    template = await templates.for_create(session, wtype, values.get("template_id"), subject)
    # The template's form rules first (REQ-INC-037): what they set or clear is then checked
    # like any other input, and what they refuse is reported with the other field errors.
    # What the person filled in themselves (before the form rules): a read-only field they may
    # not set (ADR-047 §8); values a rule sets are the server's, not theirs.
    require_writable(subject, wtype, _given(values, template.defaults or {}))
    ruled = await templates.apply_form_rules(session, wtype, template, values, before=None)
    values = ruled.values
    cleaned, problems = _check_fields(values, creating=True)
    problems += ruled.problems
    manual, priority_reason, priority_problems = _priority_input(values)
    problems += priority_problems
    if manual is not None and not subject.holds(wtype.permission("change_priority")):
        raise PermissionDenied(
            params={"permission": wtype.permission("change_priority"), "reason": NO_PERMISSION}
        )
    group_id = values.get("group_id")
    technician_id = values.get("technician_id")
    if (group_id or technician_id) and not subject.holds(wtype.permission("assign")):
        raise PermissionDenied(
            params={"permission": wtype.permission("assign"), "reason": NO_PERMISSION}
        )
    custom, custom_problems = await _custom_in(session, wtype, values, current=None, creating=True)
    problems += custom_problems
    # A service request comes from its catalog item (REQ-SR-001 AC2), which decides its first
    # status, priority and assignment (REQ-SR-005, -008, -021); the person's own choices of
    # group and technician were checked above, the item's were checked when it was saved.
    # Who may be raised for comes first (REQ-SR-011, 403): only then whether the item is open to
    # that person (REQ-CAT-015, 422), so an out-of-scope person is never judged by the catalog.
    await _on_behalf_problems(session, subject, wtype, cat, cleaned)
    item = await _request_item(session, subject, wtype, values)
    await _check_request_details(subject, item, values)
    started = _started(item, cat)
    item_problems, missing = _answers_waiting(item, answers_later=answers_later)
    problems += item_problems
    problems += await _person_answer_problems(session, item, values)
    # Before the row: an answer's file that is not the person's own draft is its field error.
    claimed, file_problems = await _file_answer_check(session, subject, item, values)
    problems += file_problems
    problems += await lookup_answer_problems(session, subject, item, values)
    problems += [
        p
        for p in await templates.required_problems(
            session, wtype, template, {**values, **cleaned, **_flat(custom or {})}
        )
        if p not in problems  # a rule's "required" already said it
    ]
    new_change, change_problems = change_types.prepare(wtype, cat, values, template)
    problems += change_problems + change_types.problems_for(wtype, values)
    problems += _check_level(cat, cleaned.get("level"), current=None)
    problems += _check_problem_fields(wtype, cat, cleaned, None)
    if problems:
        raise await _value_errors(session, wtype, problems)
    _may_give_analysis(subject, wtype, cleaned)
    problems += await _check_people(session, cleaned)
    problems += await _check_units(
        session,
        {"site_id": cleaned.get("site_id"), "department_id": cleaned.get("department_id")},
    )
    problems += await _check_category(session, wtype, cleaned.get("category_id"), current=None)
    problems += await _check_assignment(
        session, subject, wtype, holders, group_id=group_id, technician_id=technician_id
    )
    if problems:
        raise await _value_errors(session, wtype, problems)
    technician_id = await _default_owner(
        session, subject, wtype, holders, values=values, group_id=group_id
    )
    await _place(session, cleaned)
    # A staged type starts in its path's first stage and that stage's first status (ADR-041).
    stage_columns = await _first_stage(
        session, wtype, template, new_change.path if new_change is not None else None
    )
    chosen_lifecycle = (
        template.lifecycle if template.lifecycle in cat.lifecycles else STANDARD_LIFECYCLE
    )
    await change_types.retrospective_start(session, wtype, new_change, stage_columns)
    initial, group_id, technician_id = _from_item(
        started,
        _initial(cat, stage_columns),
        group_id,
        technician_id,
    )
    # REQ-SR-017 AC2: a request from mail missing required answers waits for the requester.
    initial = DefaultStatus.AWAITING_REQUESTER.value if missing else initial
    channel_given = channel
    # Raised in the portal reads as the portal, never "API" (QA10-P4-40).
    by_source = {"ui": Channel.PHONE, "portal": Channel.PORTAL}
    channel = channel or cleaned.get("channel") or by_source.get(source, Channel.API)
    # Automation in the documented order (REQ-RUL-006): business rules, the matrix, routing and
    # auto-assignment. What the person entered stays their history; each automated change is
    # its own entry naming the rule, the routing reason or the assignment method.
    record_id = new_id()
    entered = {
        **{name: _json(cleaned.get(name)) for name in RULE_INPUTS},
        "group_id": _json(group_id),
        "technician_id": _json(technician_id),
        "priority": manual,
        "channel": channel,
        "status": initial,
        "status_category": cat.lifecycle.category(initial),
        "template_id": str(template.id),
        **automation.flat_custom(custom),
        **await automation.requester_facts(session, cleaned["requester_id"]),
    }
    automated = await automation.automate(
        session,
        wtype,
        event=RuleEvent.CREATE,
        record_id=record_id,
        before=None,
        after=entered,
        eligible=lambda: _eligible(session, subject, wtype, holders),
        route=True,
        assign_moment="create",
        entry_group_id=entry_group_id,
    )
    custom, group_id, technician_id = _apply_automated(
        automated.values, cleaned, custom, group_id, technician_id
    )
    priority, priority_source = _item_priority(
        started, *_first_priority(cat, cleaned, manual, automated.values)
    )
    now = _now()
    delivery = await _delivery_columns(
        session,
        item,
        values,
        now,
        priority=priority,
        site_id=cleaned.get("site_id"),
        group_id=group_id,
    )
    number = await next_display_number(session, wtype.counter_key)
    # Sensitive values sealed under the new record's ID before it is written (WP-057 S3b-2).
    new_custom = await custom_values.seal_custom(
        session,
        record_id,
        custom or {},
        sealed_keys=await custom_values.sealing_keys(session, wtype.code.value),
    )
    record = WorkItem(
        id=record_id,
        type=wtype.code,
        display_number=number,
        display_id=f"{cat.prefix}-{number}",
        subject=cleaned["subject"],
        description=cleaned.get("description"),
        requester_id=cleaned["requester_id"],
        on_behalf_of_id=cleaned.get("on_behalf_of_id"),
        channel=channel,
        site_id=cleaned.get("site_id"),
        department_id=cleaned.get("department_id"),
        desk_id=await default_desk_id(session),
        group_id=group_id,
        technician_id=technician_id,
        category_id=cleaned.get("category_id"),
        impact=cleaned.get("impact"),
        impact_details=cleaned.get("impact_details"),
        notify_emails=cleaned.get("notify_emails") or [],
        urgency=cleaned.get("urgency"),
        priority=priority,
        priority_source=priority_source,
        level=cleaned.get("level"),
        **{name: cleaned.get(name) for name in (*PROBLEM_FIELDS, *ANALYSIS_FIELDS)},
        template_id=template.id,
        # The template's transition set, if the type has it (WP-044a s4, REQ-PRB-025), at its
        # latest published version: the record keeps that version (ADR-049 §3). A staged type's
        # version comes with its stage columns.
        lifecycle=chosen_lifecycle,
        **(
            {}
            if "lifecycle_version" in stage_columns
            else {"lifecycle_version": cat.latest_version(chosen_lifecycle)}
        ),
        # REQ-SR-017: a request waiting for answers says so, over the item's own status.
        **{
            **_item_columns(item, values),
            **({"approval_status": ApprovalStatus.AWAITING_ANSWERS.value} if missing else {}),
        },
        **delivery,
        custom=new_custom.stored,
        custom_text=await _custom_text(session, wtype, new_custom.stored),
        status=initial,
        status_category=cat.lifecycle.category(initial),
        status_changed_at=now,
        tags=cleaned.get("tags", []),
        first_assigned_at=now if technician_id else None,
        paused_seconds=0,
        reopen_count=0,
        reassignment_count=0,
        **stage_columns,
    )
    await WorkItemRepository(session).add(record)
    stamped = await sla_glue.sla_columns(session, record, None, now=now)
    for name, value in stamped.items():  # the same insert: the record is still at version 1
        setattr(record, name, value)
    await session.flush()
    await _claim_answer_files(session, subject, record.id, claimed)
    await custom_values.write_index(session, record_id, new_custom.index)
    await stage_service.start(session, record, now=now)
    if custom:
        await metadata.mark_used(session, wtype.code.value, list(custom))
    # An entry point (e-mail, the portal) creates as the requester, who never had console
    # access to lose and sees their own record as its requester: no hand-over question.
    entry_point = channel_given is not None
    reach = await _keep_in_reach(
        session,
        subject,
        wtype,
        record,
        confirmed=entry_point or bool(values.get("confirm_lose_access")),
        keep_following=False if entry_point else values.get("keep_following"),
    )
    handed_over = reach == LOST
    after = _snapshot(record)
    # The person's entry holds what they entered; automated values are named in their own entries.
    by_person = {
        name: (entered.get(name) if name in automated.values else value)
        for name, value in after.items()
    }
    own = await change_types.store(session, record, new_change)  # a change's type and reason
    roles_filled = await change_types.fill_line_manager(session, record)
    # Sealed custom values reach history sealed for their own cell (WP-057 S3b-2).
    created = await custom_values.seal_history(
        session,
        RECORD_TYPE,
        record.id,
        record.version,
        [
            *(
                Change(name, None, value)
                for name, value in {**by_person, **own}.items()
                if value not in (None, [])
            ),
            *roles_filled,
        ],
        sealed_keys=await custom_values.sealing_keys(session, wtype.code.value),
    )
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=record.id,
        version=record.version,
        kind="created",
        changes=created,
        source=source,
        reason=priority_reason,
    )
    await _record_automation(session, record, automated)
    await record_event(
        session,
        WorkItemCreated(
            work_item_id=record.id,
            type=record.type,
            display_id=record.display_id,
            status=record.status,
            status_category=record.status_category,
            technician_id=record.technician_id,
        ),
        aggregate_id=record.id,
        aggregate_version=record.version,
    )
    await approval_stage.after_submission(  # REQ-SR-021
        session,
        record,
        item,
        source=source,
        holders=holders,
        wtype=wtype,
        waiting=bool(missing),  # REQ-SR-017 AC3: approval starts once the answers are complete
    )
    if template.tasks:  # REQ-INC-040: the template's tasks whose condition the record matches
        # Imported here: the task service builds on this module (WP-046a S1).
        from app.modules.work_items.service import task_templates  # noqa: PLC0415 - see above

        await task_templates.add_template_tasks(
            session, subject, wtype, record, template.tasks, source=source
        )
    if template.checklists:  # REQ-INC-040: the template's checklists whose condition matches
        # Imported here: the checklist service builds on this module (WP-046a S2).
        from app.modules.work_items.service import checklists  # noqa: PLC0415 - see above

        await checklists.add_template_checklists(
            session, wtype, record, template.checklists, source=source
        )
    if change_types.pre_approved(new_change):  # REQ-CHG-006: a standard change, approved now
        record = await _stage_move(
            session,
            wtype,
            record,
            target=change_rules.PRE_APPROVED,
            expected_version=record.version,
            reason_code=None,
            reason_text=None,
            source=source,
            subject=None,
            extra=[Change("pre_approved", None, own["change_type"])],
        )
    if technician_id is not None and cat.auto_status_on_assign:
        move = after_assignment(
            cat.lifecycle_for(record),
            record.status,
            had_technician=False,
            has_technician=True,
        )
        if move is not None:
            before = _snapshot(record, STAMP_FIELDS)
            target = cat.lifecycle_for(record).target(record.status, move, before_cancel=None)
            changes = await _status_change(
                session, wtype, record, move, target=target, reason_code=None, reason_text=None
            )
            record = await _update(session, record, record.version, changes)
            await _record_status(
                session, before, record, move, source=source, reason=None, automatic=True
            )
    await _follow_after_handover(session, subject, record, reach, source)
    if handed_over:
        return await _handed_away(session, subject, wtype, record)
    return await _view(session, subject, wtype, record)


# --- edit -----------------------------------------------------------------------------------------


CLOSED_EDITED = "incident.closed_edited"
EDIT_REASON_MAX = 500  # as every other reason in history


def _closed_not_merged(record: WorkItem) -> bool:
    """Whether REQ-INC-101's closed-edit may open this record.

    A closed incident only: never a canceled one (REQ-INC-100 AC2), nor one the system closed by
    a merge (its own move, undo, is the way back).
    """
    return (
        StatusCategory(record.status_category) is StatusCategory.CLOSED
        and record.status != DefaultStatus.MERGED.value
    )


async def _may_edit_closed(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record: WorkItem, cat: Catalogue
) -> None:
    """A closed record's fields: an incident's, with `incidents.edit_closed`, unless locked.

    The tenant's full lock outranks the right, tenant administrators included (lane B); other
    types stay read-only once closed. Reopening is a move of its own, never this.
    """
    if (
        wtype.code is not WorkItemTypeCode.INCIDENT
        or not _closed_not_merged(record)
        or cat.closure.closed_edit_locked
    ):
        raise Conflict(
            code=RECORD_CLOSED,
            params={"status": record.status, "locked": cat.closure.closed_edit_locked},
        )
    if not await _may(session, subject, wtype, EDIT_CLOSED, record.id):
        # Without the right the record is simply closed to them (the answer it always gave).
        raise Conflict(code=RECORD_CLOSED, params={"status": record.status, "locked": False})


async def _closed_edit_open(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record: WorkItem
) -> bool:
    """Whether the subject may edit this closed record's fields now (what the page offers)."""
    if wtype.code is not WorkItemTypeCode.INCIDENT or not _closed_not_merged(record):
        return False
    cat = await config.load(session, wtype)
    if cat.closure.closed_edit_locked:
        return False
    return await _may(session, subject, wtype, EDIT_CLOSED, record.id)


def _edit_reason(
    cat: Catalogue, columns: Mapping[str, Any], reason: str | None, *, closed: bool
) -> str | None:
    """The edit's reason, checked: required on a closed record and for the tenant's fields."""
    why = (reason or "").strip() or None
    if why is not None and len(why) > EDIT_REASON_MAX:
        raise _errors([("reason", "value_too_long")], reason={"max": str(EDIT_REASON_MAX)})
    named = {n for n in columns if n != "custom"} | {
        f"custom.{key}" for key in (columns.get("custom") or {})
    }
    if why is None and (closed or named & cat.closure.edit_reason_fields):
        raise _errors([("reason", "required")])
    return why


async def update(  # noqa: PLR0913, C901, PLR0912, PLR0915 - one record, one version, one change set
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    *,
    expected_version: int,
    values: Mapping[str, Any],
    source: Source,
    reason: str | None = None,
    facts: RequestFacts | None = None,
) -> WorkItemView:
    """Edit fields (never status or assignment). Unchanged input: no new version, no event.

    `reason` (REQ-INC-124) goes into history; it is required to edit a closed incident (with
    `incidents.edit_closed`, REQ-INC-101) and for the fields the tenant names. `facts` are the
    request's, for the audit entry of a closed incident's edit (a worker's without them).
    """
    record = await _for_action(
        session, subject, wtype, "edit", record_id, stage_access=stage_service.EDIT
    )
    cat = await config.load(session, wtype)
    closed = _closed(record)
    if closed:
        await _may_edit_closed(session, subject, wtype, record, cat)
    # The record's custom values as they read, sealed ones opened for the system (WP-057 S3b-2):
    # form rules, validation and change detection compare values, never ciphertext.
    plain_custom = (
        await custom_values.visible_custom(
            session, record.id, record.custom, unseen=field_rules.Unseen()
        )
    ).values
    # The record's template's form rules (REQ-INC-037), on the record as this edit leaves it.
    ruled = await templates.apply_form_rules(
        session,
        wtype,
        await templates.of_record(session, record.template_id),
        values,
        before={name: getattr(record, name) for name in templates.FORM_FIELDS},
        before_custom=plain_custom,
    )
    values = ruled.values
    cleaned, problems = _check_fields(values, creating=False)
    problems += ruled.problems
    priority_sent = "priority" in values
    manual, priority_reason, priority_problems = (
        _priority_input(values) if priority_sent else (None, None, [])
    )
    problems += priority_problems
    if priority_sent and not await _may(session, subject, wtype, "change_priority", record.id):
        raise PermissionDenied(
            params={"permission": wtype.permission("change_priority"), "reason": NO_PERMISSION}
        )
    if "channel" in cleaned and record.channel not in {Channel.PHONE, Channel.WALK_UP}:
        problems.append(("channel", "channel_reserved"))
    await _may_change_analysis(
        session, subject, wtype, record, [n for n in ANALYSIS_FIELDS if n in cleaned]
    )
    # Only a changed value counts: a form may send back a read-only field unchanged.
    custom_now = plain_custom
    sent = [
        n
        for n, v in values.items()
        if n != "custom" and _json(getattr(record, n, None)) != _json(v)
    ] + [f"custom.{k}" for k, v in (values.get("custom") or {}).items() if custom_now.get(k) != v]
    require_writable(subject, wtype, sent)
    problems += await _read_only_problems(session, record, sent)
    if problems:
        raise _errors(problems)
    problems += await _check_people(session, cleaned)
    if "site_id" in cleaned and cleaned["site_id"] != record.site_id:
        problems += await _check_units(session, {"site_id": cleaned["site_id"]})
    if "department_id" in cleaned and cleaned["department_id"] != record.department_id:
        problems += await _check_units(session, {"department_id": cleaned["department_id"]})
    if "category_id" in cleaned:
        problems += await _check_category(
            session, wtype, cleaned["category_id"], current=record.category_id
        )
    if "level" in cleaned:
        problems += _check_level(cat, cleaned["level"], current=record.level)
    problems += _check_problem_fields(wtype, cat, cleaned, record)
    custom, custom_problems = await _custom_in(
        session, wtype, values, current=plain_custom, creating=False
    )
    problems += custom_problems
    emptied = {f"custom.{k}": None for k in plain_custom if custom is not None and k not in custom}
    problems += await templates.emptied_required(
        session,
        record.template_id,
        {
            **{name: getattr(record, name) for name in cleaned},
            **_flat(plain_custom),
        },
        {**cleaned, **(_flat(custom) if custom is not None else {}), **emptied},
    )
    if problems:
        raise await _value_errors(session, wtype, problems)
    columns = {name: value for name, value in cleaned.items() if getattr(record, name) != value}
    if custom is not None:
        # A sealed value sent back unchanged stays the stored ciphertext (no change, no history).
        custom = await custom_values.unchanged_sealed(session, record.id, record.custom, custom)
    if custom is not None and custom != (record.custom or {}):
        columns.update(await _custom_columns(session, wtype, custom, record.id))
    automated = automation.Automated()
    if columns:
        # Business rules on the edit (REQ-RUL-001, 006), before the priority matrix.
        automated = await _rules_on_edit(session, wtype, record, columns)
    impact = columns.get("impact", record.impact)
    urgency = columns.get("urgency", record.urgency)
    recomputed = False
    if priority_sent and manual is not None:
        if manual != record.priority or record.priority_source != PrioritySource.MANUAL:
            columns |= {"priority": manual, "priority_source": PrioritySource.MANUAL}
    elif "priority" in automated.values:
        pass  # a rule set it (REQ-RUL-006: rules before the matrix)
    elif priority_sent or (
        record.priority_source != PrioritySource.MANUAL and ({"impact", "urgency"} & set(columns))
    ):
        computed = compute_priority(impact, urgency, cat.matrix, cat.default_priority)
        if (computed.priority, computed.source) != (record.priority, record.priority_source):
            columns |= {"priority": computed.priority, "priority_source": computed.source}
            recomputed = True
    if not columns:
        if record.version != expected_version:
            raise await _conflict(session, _stale(record, expected_version), record.id)
        return await _view(session, subject, wtype, record)
    why = _edit_reason(cat, columns, reason, closed=closed)
    before = _snapshot(record)
    audience_before = _audience(record)
    updated = await _update(session, record, expected_version, columns)
    if "custom" in columns:
        await metadata.mark_used(session, wtype.code.value, list(columns["custom"]))
    reach = await _keep_in_reach(
        session,
        subject,
        wtype,
        updated,
        confirmed=bool(values.get("confirm_lose_access")),
        keep_following=values.get("keep_following"),
    )
    handed_over = reach == LOST
    after = _snapshot(updated)
    # A custom value removed is in `before` only: name it with an empty new value.
    after |= {name: None for name in before if name not in after}
    before |= {name: None for name in after if name not in before}
    automatic = {"priority", "priority_source"} if recomputed else set()
    by_rules = set(automated.values) | (
        {"priority_source"} if "priority" in automated.values else set()
    )
    people = [
        Change(n, before[n], v)
        for n, v in after.items()
        if before[n] != v and n not in automatic and n not in by_rules
    ]
    # Sealed custom values reach history sealed for their own cell (WP-057 S3b-2).
    people = await custom_values.seal_history(
        session,
        RECORD_TYPE,
        updated.id,
        updated.version,
        people,
        sealed_keys=await custom_values.sealing_keys(session, wtype.code.value),
    )
    if people:
        await record_changes(
            session,
            record_type=RECORD_TYPE,
            record_id=updated.id,
            version=updated.version,
            kind="updated",
            changes=people,
            source=source,
            reason=why or priority_reason,
        )
    if closed and people:  # REQ-INC-101 AC2: each edit of a closed incident is audited
        await record_audit(
            session,
            action_code=CLOSED_EDITED,
            facts=facts or AUDIT_WORKER,
            actor=(AuditActorType.PERSON, subject.user_id),
            object_type=wtype.code.value,
            object_id=str(updated.id),
            # The field names, never their values (lane B; the record's history has those).
            details={"fields": sorted(c.field for c in people)},
            reason=why,
        )
    if recomputed:
        await record_changes(
            session,
            record_type=RECORD_TYPE,
            record_id=updated.id,
            version=updated.version,
            kind="updated",
            changes=[
                Change(n, before[n], after[n]) for n in sorted(automatic) if before[n] != after[n]
            ],
            source=source,
            automation_ref={"kind": "matrix"},
        )
    await _record_automation(session, updated, automated)
    if before["requester_id"] != after["requester_id"]:  # REQ-CHG-036: the new requester's manager
        refilled = await change_types.fill_line_manager(
            session, updated, was_requester=uuid.UUID(str(before["requester_id"]))
        )
        if refilled:
            await record_changes(
                session,
                record_type=RECORD_TYPE,
                record_id=updated.id,
                version=updated.version,
                kind="updated",
                changes=refilled,
                source=source,
            )
    await record_event(
        session,
        WorkItemUpdated(
            work_item_id=updated.id,
            type=updated.type,
            display_id=updated.display_id,
            status=updated.status,
            status_category=updated.status_category,
            changed_fields=[n for n in after if before[n] != after[n]],
            audience_before=audience_before,
        ),
        aggregate_id=updated.id,
        aggregate_version=updated.version,
    )
    if wtype.code is WorkItemTypeCode.SERVICE_REQUEST and before.get(
        "on_behalf_of_id"
    ) != after.get("on_behalf_of_id"):
        # WP-047a S3b (REQ-SR-041): a new requested-for person may restart the approval.
        from app.modules.work_items.service import restarts  # noqa: PLC0415 - it imports this

        was = before.get("on_behalf_of_id")
        await restarts.check(
            session,
            wtype,
            updated,
            before_answers=updated.answers or {},
            before_quantity=updated.quantity,
            before_for=None if was is None else uuid.UUID(str(was)),
            source=source,
            facts=facts or AUDIT_WORKER,
        )
    await _follow_after_handover(session, subject, updated, reach, source)
    if handed_over:
        return await _handed_away(session, subject, wtype, updated)
    return await _view(session, subject, wtype, updated)


# --- status actions -------------------------------------------------------------------------------


async def transition(  # noqa: PLR0913 - the action and its context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    action: WorkItemAction,
    *,
    expected_version: int,
    reason_code: str | None,
    reason_text: str | None,
    source: Source,
    holders: PermissionHolders,
    group_id: uuid.UUID | None = None,
    closing_input: closing.MoveInput | None = None,
) -> WorkItemView:
    """Run a life-cycle action (REQ-INC-046/047). System actions cannot be called.

    Resolve asks for the resolution, close for the closure code; both follow the closure
    rules and the open-work checks (WP-020f), on every path that runs a move.

    Start work on an unassigned record first assigns it to the user (as Take does, with the
    same group rules), then starts it, in one transaction; both steps are in history (QA BUG-05).
    """
    if action not in ACTION_PERMISSION:
        raise Conflict(code="invalid_transition", params={"action": action})
    # ADR-049 §5 steps 1-2: in scope (404 otherwise) and the type's right for the action.
    record = await _for_action(session, subject, wtype, ACTION_PERMISSION[action], record_id)
    cat = await config.load(session, wtype)
    try:
        step = cat.lifecycle_for(record).transition(record.status, action)
    except InvalidTransition as error:
        raise Conflict(
            code="invalid_transition", params={"from": record.status, "action": action}
        ) from error
    text = (reason_text or "").strip() or None
    problems = reason_problems(
        step, code=reason_code, text=text, allowed_codes=cat.reason_codes(step.reason_list)
    )
    if problems:
        raise _errors(problems, reason_text={"max_length": 500})
    if record.version != expected_version:
        raise await _conflict(session, _stale(record, expected_version), record.id)
    # Steps 3-4, with the facts read now, after the If-Match check and in this transaction
    # (the group, the requester or a manager may have changed since the buttons were shown).
    refused = await _move_refusal(subject, _Transitions(session, subject, record), action, step)
    if refused == NO_PERMISSION:
        raise PermissionDenied(params={"permission": step.permission, "reason": NO_PERMISSION})
    if refused is not None:
        raise PermissionDenied(code=CONDITION_NOT_MET, params={"kind": refused})
    closing.check_move_fields(record, step)
    if action == WorkItemAction.START_WORK and record.technician_id is None:
        if await _reason_for(session, subject, wtype, "take", record.id) is not None:
            raise PermissionDenied(
                params={"permission": wtype.permission("take"), "reason": CANNOT_TAKE}
            )
        taken = await _assign(
            session,
            subject,
            wtype,
            record,
            expected_version=expected_version,
            group_id=_take_group(subject, record, group_id),
            technician_id=subject.user_id,
            reason_code=None,
            reason_text=None,
            confirm_lose_access=False,
            source=source,
            holders=holders,
        )
        record = taken.record
        expected_version = record.version
    try:
        step = cat.lifecycle_for(record).transition(record.status, action)
        target = cat.lifecycle_for(record).target(
            record.status,
            action,
            before_cancel=record.status_before_cancel,
            before_pause=record.status_before_pause,
        )
    except InvalidTransition as error:  # pragma: no cover - start work is allowed from assigned
        raise Conflict(
            code="invalid_transition", params={"from": record.status, "action": action}
        ) from error
    closing_step = await closing.before_move(
        session, cat, record, action, closing_input or closing.MoveInput()
    )
    before = _snapshot(record, STAMP_FIELDS)
    changes = await _status_change(
        session,
        wtype,
        record,
        action,
        target=target,
        reason_code=reason_code,
        reason_text=text,
        actor=subject.user_id,
    )
    changes.update(closing_step.changes)
    # Rules see a status move as an edit ("status changed to Resolved", REQ-RUL-001); they
    # cannot set the status themselves, so the life cycle stays in charge.
    automated = await _rules_on_edit(session, wtype, record, changes)
    updated = await _update(session, record, expected_version, changes)
    await _record_status(
        session,
        before,
        updated,
        action,
        source=source,
        reason=text,
        automatic=False,
        extra=closing_step.history,
    )
    await _record_automation(session, updated, automated)
    return await _view(session, subject, wtype, updated)


# --- stage moves (ADR-041) -----------------------------------------------------------------------

# The `action` of a status event for a listed move of a staged type (no named action ran).
STAGE_MOVE = "stage_move"


async def move_status(  # noqa: PLR0913 - the move and its context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    *,
    target: str,
    expected_version: int,
    reason_code: str | None,
    reason_text: str | None,
    source: Source,
    closing_input: closing.MoveInput | None = None,
    fields: Mapping[str, Any] | None = None,
) -> WorkItemView:
    """A person's listed status move on a staged type (ADR-041 §8); never a system status.

    `fields` fill what the move asks for in the same save (lane A): they go through the normal
    edit (and release details) checks and history first, then the move runs on the new version.

    Checks in order: the move is listed for the record's path and version, the target is not
    system-only, the edit permission and the move's own (cancel, reopen), the reason, the type's
    guard, then the version.
    """
    if wtype.stages is None:
        raise Conflict(code="stage_move_not_allowed", params={"to": target})
    if fields:
        expected_version = await _fill_for_move(
            session,
            subject,
            wtype,
            record_id,
            fields=fields,
            expected_version=expected_version,
            source=source,
        )
    record = await _for_action(session, subject, wtype, "edit", record_id)
    moved = await _stage_move(
        session,
        wtype,
        record,
        target=target,
        expected_version=expected_version,
        reason_code=reason_code,
        reason_text=reason_text,
        source=source,
        subject=subject,
        given=closing_input or closing.MoveInput(),
    )
    return await _view(session, subject, wtype, moved)


async def _fill_for_move(  # noqa: PLR0913 - the values and their context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    *,
    fields: Mapping[str, Any],
    expected_version: int,
    source: Source,
) -> int:
    """Save the values a move brings (standard and custom, then release details); new version."""
    own = {n: v for n, v in fields.items() if n in wtype.own_fields}
    standard = {n: v for n, v in fields.items() if n not in wtype.own_fields}
    if standard:
        view = await update(
            session,
            subject,
            wtype,
            record_id,
            expected_version=expected_version,
            values=standard,
            source=source,
        )
        expected_version = view.record.version
    if own:
        details = await update_release_details(
            session,
            subject,
            wtype,
            record_id,
            expected_version=expected_version,
            values=own,
            source=source,
        )
        expected_version = details.record.version
    return expected_version


@dataclass(frozen=True)
class StageOffer:
    """A move offered from the current status: whether you may, and why not."""

    transition: StatusTransitionDef
    to_stage: str
    allowed: bool
    reason: str | None
    # What the move still needs (field, problem code), so the dialog asks for exactly these.
    missing: tuple[tuple[str, str], ...] = ()
    # Where it lands after any automatic advance (a completing status moves on): the dialog
    # asks for the closure code when that is the closed status, not only on a direct move.
    lands_in: str | None = None


@dataclass(frozen=True)
class StagePanel:
    """A staged record's rail and the moves offered from where it is (ADR-041 §7)."""

    record: WorkItem
    rail: list[RailStage]
    moves: list[StageOffer]
    # WP-058b S3 (REQ-REL-048 AC2): each stage's tasks, done and all (canceled ones not counted).
    tasks: Mapping[str, tuple[int, int]] = field(default_factory=dict)


async def stage_panel(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record_id: uuid.UUID
) -> StagePanel:
    """The rail and the listed moves a person may be offered (system statuses never are)."""
    if wtype.stages is None:
        raise _not_found(wtype)
    record = await _visible(session, subject, wtype, record_id)
    model = await stage_service.load_model(session, wtype, record.lifecycle_version)
    may_edit = await _reason_for(session, subject, wtype, "edit", record.id)
    cat = await config.load(session, wtype)
    moves: list[StageOffer] = []
    for t in model.moves_from(record.status, str(record.stage_path)):
        target = model.status(t.to_status)
        if target.set_by == SetBy.SYSTEM:
            continue
        refused = may_edit
        if refused is None and t.permission is not None:
            refused = await _reason_for(session, subject, wtype, t.permission, record.id)
        planned = plan_move(
            model, current=record.status, target=t.to_status, path=str(record.stage_path)
        )
        if refused is None and await _stage_access_refused(
            session, subject, wtype, record, planned
        ):
            refused = STAGE_ACCESS
        own = await _move_missing(session, record, planned)
        missing = (
            *own,
            *await _closing_missing(
                session, cat, record, planned, listed=frozenset(n for n, _ in own)
            ),
        )
        # Missing values do not disable the move: the dialog asks for them (REQ-REL-018 AC1).
        moves.append(
            StageOffer(t, target.stage, refused is None, refused, missing, planned.landed.code)
        )
    counted = await session.execute(
        select(
            WorkItemTask.stage,
            func.count().filter(WorkItemTask.status == TaskStatus.DONE.value),
            func.count(),
        )
        .where(
            WorkItemTask.work_item_id == record.id,
            WorkItemTask.deleted_at.is_(None),
            WorkItemTask.status != TaskStatus.CANCELED.value,
            WorkItemTask.stage.is_not(None),
        )
        .group_by(WorkItemTask.stage)
    )
    tasks = {str(stage): (int(done), int(total)) for stage, done, total in counted}
    return StagePanel(record, await stage_service.rail_of(session, wtype, record), moves, tasks)


async def system_stage_move(  # noqa: PLR0913 - the move and its context, explicit
    session: AsyncSession,
    wtype: WorkItemType,
    record: WorkItem,
    *,
    target: str,
    source: Source,
    reason_text: str | None = None,
    given: closing.MoveInput | None = None,
) -> WorkItem:
    """The approvals code's entry point: the only one that may set a system status (§2).

    `given`: what the move closes with; an approval rejection brings its own closure code.
    """
    return await _stage_move(
        session,
        wtype,
        record,
        target=target,
        expected_version=record.version,
        reason_code=None,
        reason_text=reason_text,
        source=source,
        subject=None,
        given=given or closing.MoveInput(),
    )


async def _stage_move(  # noqa: PLR0913 - the move and its context, explicit
    session: AsyncSession,
    wtype: WorkItemType,
    record: WorkItem,
    *,
    target: str,
    expected_version: int,
    reason_code: str | None,
    reason_text: str | None,
    source: Source,
    subject: Subject | None,
    given: closing.MoveInput = closing.MoveInput(),  # noqa: B008 - a frozen, empty default
    extra: Sequence[Change] = (),
) -> WorkItem:
    model = await stage_service.load_model(session, wtype, record.lifecycle_version)
    try:
        move = plan_move(
            model,
            current=record.status,
            target=target,
            path=str(record.stage_path),
            system=subject is None,
        )
    except MoveRefused as error:
        raise Conflict(code=error.code, params={"from": record.status, "to": target}) from error
    if subject is not None and move.transition.permission is not None:
        await _for_action(session, subject, wtype, move.transition.permission, record.id)
    if subject is not None:
        refused = await _stage_access_refused(session, subject, wtype, record, move)
        if refused is not None:
            raise PermissionDenied(
                params={
                    "permission": wtype.permission("edit"),
                    "reason": STAGE_ACCESS,
                    "stage": refused,
                }
            )
    cat = await config.load(session, wtype)
    text = (reason_text or "").strip() or None
    problems = reason_problems(
        move.transition,
        code=reason_code,
        text=text,
        allowed_codes=cat.reason_codes(move.transition.reason_list),
    )
    if problems:
        raise _errors(problems, reason_text={"max_length": 500})
    missing = await _move_missing(session, record, move)
    if missing:
        raise _errors(missing)
    guard = stage_service.guard_of(record.type)
    refusals = [] if guard is None else await guard.check(session, record, move)
    if refusals:
        # A guard knows no person: each refusal is worded for this one, so it never names a
        # record they may not see (the sub-releases behind, lane C).
        from app.modules.work_items.service import release_links  # noqa: PLC0415 - cycle

        refusals = [await release_links.named_for(session, subject, r) for r in refusals]
        # The full list (lane A), the first one also on its own for simple screens.
        raise Conflict(
            code="stage_move_refused",
            params={
                # The first refusal's own params too (which freezes, D-156), never over these.
                **{
                    k: v
                    for k, v in (refusals[0].params or {}).items()
                    if k not in {"reason", "reasons", "count"}
                },
                "reason": refusals[0].code,
                "reasons": ",".join(r.code for r in refusals),
                "count": len(refusals),
            },
        )
    if record.version != expected_version:
        raise await _conflict(session, _stale(record, expected_version), record.id)
    # The closing rules by category (WP-020f): entering resolved runs resolve's, closed close's,
    # leaving a final status clears the resolution as a reopen does.
    closing_step = await closing.before_move(
        session,
        cat,
        record,
        _closing_action(record, move),
        replace(given, passes_through=move.target.code),
    )
    before = _snapshot(record, (*STAMP_FIELDS, "stage"))
    from_stage = str(record.stage)
    now = _now()
    changes = _staged_changes(record, move, reason_code, text, now) | closing_step.changes
    automated = await _rules_on_edit(session, wtype, record, changes)
    updated = await _update(session, record, expected_version, changes)
    entries = await stage_service.enter(
        session,
        updated,
        move.entered,
        now=now,
        left=from_stage,
        reason_code=reason_code,
        reason_text=text,
    )
    # REQ-CHG-016 AC1: within a stage, leaving its waiting status starts the work.
    await stage_service.stamp_work_start(session, updated, from_status=before["status"], now=now)
    await _record_stage_move(
        session,
        before,
        updated,
        move=move,
        from_stage=from_stage,
        entries=entries,
        source=source,
        reason=text,
        extra=[*closing_step.history, *extra],
    )
    await _record_automation(session, updated, automated)
    # A guard may act after the move (ADR-041 §5): releases open a stage's approvals here.
    on_moved = getattr(stage_service.guard_of(updated.type), "on_moved", None)
    if on_moved is not None:
        await on_moved(session, updated, move)
        # The guard may have moved the record on by itself (a stage with no approvers left):
        # answer with where it is now.
        await session.refresh(updated)
    return updated


def _closing_action(record: WorkItem, move: Move) -> WorkItemAction:
    """Which closing rules a stage move runs, from the categories it moves between."""
    old = StatusCategory(record.status_category)
    new = move.landed.category
    if old in FINAL_CATEGORIES and new not in FINAL_CATEGORIES:
        return WorkItemAction.REOPEN
    if new == StatusCategory.CLOSED and old != StatusCategory.CLOSED:
        return WorkItemAction.CLOSE
    if new == StatusCategory.RESOLVED and old != StatusCategory.RESOLVED:
        return WorkItemAction.RESOLVE
    return WorkItemAction.START_WORK  # no closing rules


async def _closing_missing(
    session: AsyncSession,
    cat: Catalogue,
    record: WorkItem,
    move: Move,
    *,
    listed: frozenset[str],
) -> list[tuple[str, str]]:
    """The closure-rule fields a move into a resolved or closed status still lacks.

    The same rules the move enforces (closing.before_move), so the offer never says "nothing
    missing" for a move that is then refused: a release's "Training completed" lands in a
    resolved status, and resolving asks for the resolution by default (QA 2026-12-02). The
    resolution and the closure code are the move's own fields (`required`); the others are the
    record's. A release's review condition is not a field, so it is never listed.
    """
    action = _closing_action(record, move)
    if action not in closing.DONE_MOVES:
        return []
    code = "required_to_resolve" if action == WorkItemAction.RESOLVE else "required_to_close"
    return [
        (name, "required" if name in MOVE_FIELDS else code)
        for name in dict.fromkeys(await closing.missing_for(session, cat, record, action))
        if name not in listed and name not in RELEASE_CONDITIONS
    ]


async def _stage_access_refused(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record: WorkItem, move: Move
) -> str | None:
    """The stage whose access a person lacks for this move, or None (REQ-REL-019).

    Leaving a stage needs its move-out access (each stage the move leaves); a move inside the
    stage needs its edit access.
    """
    left = stages_left(move, str(record.stage))
    checks = (
        [(stage_service.MOVE_OUT, s) for s in left]
        if left
        else [(stage_service.EDIT, record.stage)]
    )
    for kind, stage in checks:
        rule = await stage_service.access_rule(session, record, kind, stage)
        if await _reason_for(session, subject, wtype, "edit", record.id, rule=rule) == STAGE_ACCESS:
            return str(stage)
    return None


async def _stages_closing(session: AsyncSession, record: WorkItem, move: Move) -> list[str]:
    """The stages whose "required to leave" fields this move must find filled in.

    The stages the move leaves, and (REQ-CHG-015 AC1) the current stage when the move asks for
    its approval: the approval's outcome leaves the stage by itself, decided by an approver who
    cannot fill the fields, so they are asked for when the record is sent for approval.
    """
    # Imported here: stage_approvals imports change_boards, which imports this module.
    from app.modules.work_items.service import stage_approvals  # noqa: PLC0415 - see above

    current = str(record.stage)
    closing = stages_left(move, current)
    if not move.entered and current not in closing:
        wtype = TYPES[WorkItemTypeCode(record.type)]
        settings = await stage_approvals.settings_of(session, wtype, record, current)
        if settings is not None and move.target.code == settings.raised_by:
            closing.append(current)
    return closing


async def _move_missing(
    session: AsyncSession, record: WorkItem, move: Move
) -> list[tuple[str, str]]:
    """Every field the move needs that has no value, as (field, problem code) pairs.

    The transition's own fields (ADR-041 §4, REQ-CHG-026) and the fields the template requires
    before leaving each stage the move leaves (REQ-REL-018), on every path. The full list, so a
    dialog asks for exactly these.
    """
    rules = await stage_service.template_rules(session, record)
    leaving = required_to_leave(rules, await _stages_closing(session, record, move))
    asked = [
        *move.transition.required_fields,
        *(n for n in leaving if n not in move.transition.required_fields),
    ]
    if not asked:
        return []
    values = await _field_values(session, record, asked)
    missing = missing_fields(asked, values, record.custom or {})
    return [
        (name, "required" if name in move.transition.required_fields else "required_to_leave_stage")
        for name in missing
    ]


async def _field_values(
    session: AsyncSession, record: WorkItem, names: Sequence[str]
) -> dict[str, Any]:
    """The record's values of `names`, its type's own fields (release or change details) too."""
    values = {
        n: getattr(record, n, None)
        for n in names
        if not n.startswith("custom.") and not n.startswith("plan.")
    }
    sections = [n.removeprefix("plan.") for n in names if n.startswith("plan.")]
    if sections:  # a plan section required to leave a stage (REQ-CHG-013, WP-045a D7)
        written = {
            r.section: r.content
            for r in await session.scalars(
                select(WorkItemPlanSection).where(
                    WorkItemPlanSection.work_item_id == record.id,
                    WorkItemPlanSection.section.in_(sections),
                )
            )
        }
        values |= {f"plan.{s}": written.get(s) for s in sections}
    spec = DETAILS.get(WorkItemTypeCode(record.type))
    own = [n for n in names if spec is not None and n in spec.fields]
    if spec is not None and own:
        row = await session.get(spec.model, (config.tenant_of(session), record.id))
        values.update({n: getattr(row, n) if row is not None else None for n in own})
    return values


def _staged_changes(
    record: WorkItem,
    move: Move,
    reason_code: str | None,
    reason_text: str | None,
    now: datetime,
) -> dict[str, Any]:
    """Columns of a stage-engine move: where it landed, the clock and the time stamps."""
    old = StatusCategory(record.status_category)
    new = move.landed.category
    clock = move_pause_clock(
        PauseClock(record.paused_since, record.paused_seconds), old=old, new=new, now=now
    )
    changes: dict[str, Any] = {
        "status": move.landed.code,
        "status_category": new,
        "stage": move.landed.stage,
        "status_changed_at": now,
        "status_reason_code": reason_code,
        "status_reason_text": reason_text,
        "paused_since": clock.paused_since,
        "paused_seconds": clock.paused_seconds,
    }
    if new == StatusCategory.RESOLVED and record.resolved_at is None:
        changes["resolved_at"] = now
    if new == StatusCategory.CLOSED:
        changes["closed_at"] = now
        changes["resolved_at"] = record.resolved_at or now
    if old in FINAL_CATEGORIES and new not in FINAL_CATEGORIES:  # a reopen (a listed move)
        changes |= {
            "reopen_count": record.reopen_count + 1,
            "last_reopened_at": now,
            "resolved_at": None,
            "closed_at": None,
        }
    return changes


async def _record_stage_move(  # noqa: PLR0913 - the move, what it did and its source, explicit
    session: AsyncSession,
    before: Mapping[str, Any],
    record: WorkItem,
    *,
    move: Move,
    from_stage: str,
    entries: Sequence[Any],
    source: Source,
    reason: str | None,
    extra: Sequence[Change] = (),
) -> None:
    after = _snapshot(record, (*STAMP_FIELDS, "stage"))
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=record.id,
        version=record.version,
        kind="status",
        changes=[Change(n, before[n], v) for n, v in after.items() if before[n] != v] + list(extra),
        source=source,
        reason=reason,
    )
    await record_event(
        session,
        WorkItemStatusChanged(
            work_item_id=record.id,
            type=record.type,
            display_id=record.display_id,
            status=record.status,
            status_category=record.status_category,
            action=STAGE_MOVE,
            from_status=str(before["status"]),
            to_status=record.status,
            automatic=move.target.set_by == SetBy.SYSTEM,
        ),
        aggregate_id=record.id,
        aggregate_version=record.version,
    )
    await _end_timers(session, record)
    if entries:
        await record_event(
            session,
            WorkItemStageChanged(
                work_item_id=record.id,
                type=record.type,
                display_id=record.display_id,
                status=record.status,
                status_category=record.status_category,
                from_stage=from_stage,
                to_stage=str(record.stage),
                stages_entered=list(move.entered),
                entry_id=entries[-1].id,
                path=str(record.stage_path),
                automatic=move.target.set_by == SetBy.SYSTEM,
            ),
            aggregate_id=record.id,
            aggregate_version=record.version,
        )


# --- a type's own fields: releases (WP-058a; REQ-REL-002..005), changes (WP-045a) ---------------

DetailsRow = WorkItemReleaseDetails | WorkItemChangeDetails


@dataclass(frozen=True)
class DetailsSpec:
    """What a staged type keeps in its own details table, and how its values are checked.

    One code path for every type with own fields (releases first, changes next): the model,
    its fields, the pick lists they take codes of, the person fields, rich text, the type's own
    rules, and whether a type's default risk applies (releases, REQ-REL-003).
    """

    model: type[DetailsRow]
    fields: tuple[str, ...]
    pick_lists: tuple[tuple[str, PickList], ...]
    people: tuple[str, ...] = ()
    rich_text: frozenset[str] = frozenset()
    problems: Callable[[Mapping[str, Any]], list[tuple[str, str]]] = lambda _merged: []
    risk_from_type: bool = False


DETAILS: Mapping[WorkItemTypeCode, DetailsSpec] = {
    WorkItemTypeCode.RELEASE: DetailsSpec(
        model=WorkItemReleaseDetails,
        fields=release_rules.DETAIL_FIELDS,
        pick_lists=(
            ("release_type", PickList.RELEASE_TYPE),
            ("release_reason", PickList.RELEASE_REASON),
        ),
        people=("release_manager_id", "release_engineer_id"),
        rich_text=frozenset({"release_notes"}),
        problems=release_rules.detail_problems,
        risk_from_type=True,
    ),
    WorkItemTypeCode.CHANGE: DetailsSpec(
        model=WorkItemChangeDetails,
        # The type and reason, and the risk: assessed and overridden (WP-045b S1, 0116).
        # And the review's date (WP-045d S1, REQ-CHG-091; 0133).
        fields=(*change_rules.DETAIL_FIELDS, *risk_rules.RISK_FIELDS, "review_due_at"),
        pick_lists=(
            ("change_type", PickList.CHANGE_TYPE),
            ("change_reason", PickList.CHANGE_REASON),
        ),
        problems=risk_rules.details_problems,
    ),
}


@dataclass(frozen=True)
class DetailsView:
    """A record and its type's own fields (None before any is set)."""

    record: WorkItem
    details: DetailsRow | None


ReleaseDetailsView = DetailsView  # the release routes' name (WP-058a)


def _spec(wtype: WorkItemType) -> DetailsSpec:
    """The type's own fields; a type without them has no such route (404)."""
    found = DETAILS.get(wtype.code)
    if found is None:
        raise _not_found(wtype)
    return found


async def _details_row(
    session: AsyncSession, spec: DetailsSpec, record_id: uuid.UUID
) -> DetailsRow | None:
    found = await session.get(spec.model, (config.tenant_of(session), record_id))
    return cast("DetailsRow | None", found)  # spec.model is one of DetailsRow's classes


def _detail_values(row: DetailsRow | None, spec: DetailsSpec) -> dict[str, Any]:
    return {n: (getattr(row, n) if row is not None else None) for n in spec.fields}


def _release_only(wtype: WorkItemType) -> None:
    if wtype.code is not WorkItemTypeCode.RELEASE:
        raise _not_found(wtype)


async def details(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record_id: uuid.UUID
) -> DetailsView:
    """A record's own fields, within your view scope (404 otherwise)."""
    spec = _spec(wtype)
    record = await _visible(session, subject, wtype, record_id)
    return DetailsView(record, await _details_row(session, spec, record.id))


release_details = details  # the release routes' name (WP-058a)


def _clean_detail(name: str, value: Any, spec: DetailsSpec | None = None) -> Any:  # noqa: ANN401 - values of several types
    """Trimmed text (blank: none), sanitised rich text; other values as given."""
    if isinstance(value, str):
        if spec is not None and name in spec.rich_text:
            cleaned = sanitize_html(value)
            return None if is_blank(cleaned) else cleaned
        return " ".join(value.split()) or None
    return value


async def _detail_problems(  # noqa: PLR0913, PLR0917 - the change and its context, explicit
    session: AsyncSession,
    wtype: WorkItemType,
    spec: DetailsSpec,
    current: Mapping[str, Any],
    given: Mapping[str, Any],
    risk_reason: str | None,
) -> list[tuple[str, str]]:
    problems = spec.problems({**current, **given})
    cat = await config.load(session, wtype)
    for name, pick in spec.pick_lists:
        # A retired value is never newly chosen; a record that has it keeps it (REQ-REL-003).
        value = given.get(name)
        if value is not None and value != current[name] and value not in cat.reason_codes(pick):
            problems.append((name, "invalid_choice"))
    people = {n: given[n] for n in spec.people if given.get(n) is not None}
    if people:
        found = await user_names(session, [str(v) for v in people.values()])
        problems += [(n, "user_not_found") for n, v in people.items() if str(v) not in found]
    # REQ-REL-004 AC3: a release's risk set by hand says why, in history. A change's own risk
    # is assessed (the questionnaire) or overridden with its own reason (risk_reason, REQ-CHG-060).
    if (
        spec.risk_from_type
        and "risk" in given
        and given["risk"] != current.get("risk")
        # VMQA-59: the first risk (from none) is a setting, not a change: no reason asked.
        and current.get("risk") is not None
        and not risk_reason
    ):
        problems.append(("risk_reason", "reason_required"))
    return problems


async def _risk_from_type(
    session: AsyncSession,
    wtype: WorkItemType,
    current: Mapping[str, Any],
    given: Mapping[str, Any],
) -> str | None:
    """A release type's default risk, when the type is set now and no risk is (REQ-REL-003)."""
    chosen = given.get("release_type")
    if chosen is None or "risk" in given or current["risk"] is not None:
        return None
    cat = await config.load(session, wtype)
    for value in cat.list_values(PickList.RELEASE_TYPE):
        if value.code == chosen and value.attributes:
            risk = value.attributes.get("default_risk")
            return str(risk) if risk else None
    return None


# What a copy of a release takes (REQ-REL-009): fields, never stage progress, approvals, dates
# or worklogs; it starts in its template's first stage and status.
COPIED_FIELDS = (
    "subject",
    "description",
    "requester_id",
    "on_behalf_of_id",
    "site_id",
    "department_id",
    "category_id",
    "impact",
    "urgency",
    "tags",
    "template_id",
)
COPIED_DETAILS = tuple(n for n in release_rules.DETAIL_FIELDS if n not in release_rules.DATE_FIELDS)


async def copy_release(  # noqa: PLR0913 - the copy and its context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    *,
    source: Source,
    holders: PermissionHolders,
) -> WorkItemView:
    """A new release from this one's fields (REQ-REL-009 AC1: first stage, no dates)."""
    _release_only(wtype)
    original = await _visible(session, subject, wtype, record_id)
    values: dict[str, Any] = {n: getattr(original, n) for n in COPIED_FIELDS}
    # Sealed values are bound to the original: opened here, sealed again under the copy's ID.
    values["custom"] = (
        await custom_values.visible_custom(
            session, original.id, original.custom, unseen=field_rules.Unseen()
        )
    ).values
    made = await create(session, subject, wtype, values, source=source, holders=holders)
    row = await session.get(WorkItemReleaseDetails, (config.tenant_of(session), original.id))
    copied = (
        {n: getattr(row, n) for n in COPIED_DETAILS} if row is not None else {}
    )  # releases only
    copied = {n: v for n, v in copied.items() if v is not None}
    if copied:
        await update_release_details(
            session,
            subject,
            wtype,
            made.record.id,
            expected_version=made.record.version,
            values=copied,
            source=source,
            copying=True,
        )
    return await _view(
        session, subject, wtype, await _visible(session, subject, wtype, made.record.id)
    )


async def update_details(  # noqa: PLR0913 - the change and its context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    *,
    expected_version: int,
    values: Mapping[str, Any],
    source: Source,
    risk_reason: str | None = None,
    copying: bool = False,
    holders: PermissionHolders | None = None,
) -> ReleaseDetailsView:
    """Change the fields you send (If-Match on the record). Unchanged input: no new version.

    `copying`: a copy takes the original's risk, which was set (with its reason) there.
    """
    spec = _spec(wtype)
    record = await _for_action(
        session, subject, wtype, "edit", record_id, stage_access=stage_service.EDIT
    )
    if _closed(record):
        raise Conflict(code="record_closed", params={"status": record.status})
    if record.version != expected_version:
        raise await _conflict(session, _stale(record, expected_version), record.id)
    tenant = config.tenant_of(session)
    row = await _details_row(session, spec, record.id)
    current = _detail_values(row, spec)
    given = {n: _clean_detail(n, v, spec) for n, v in values.items() if n in spec.fields}
    reason = (risk_reason or "").strip() or None
    by_type = await _risk_from_type(session, wtype, current, given) if spec.risk_from_type else None
    if by_type is not None:  # the type's default risk, not set by hand: no reason asked
        given["risk"] = by_type
    problems = await _detail_problems(
        session, wtype, spec, current, given, reason if by_type is None and not copying else "given"
    )
    problems += await _read_only_problems(
        session, record, [n for n, v in given.items() if v != current[n]]
    )
    if problems:
        raise _errors(problems)
    changed = {n: v for n, v in given.items() if v != current[n]}
    if not changed:
        return DetailsView(record, row)
    if row is None:
        row = spec.model(tenant_id=tenant, work_item_id=record.id)
        session.add(row)
    # A release's manager and engineer are its roles too: checked as roles, both written.
    role_problems, role_params, role_changes = await _mirror_details_to_roles(
        # Every path checks as the API does (a move's fields have no request's policy).
        session,
        wtype,
        record.id,
        changed,
        None if copying else (holders or worker_policy()),
    )
    if role_problems:
        raise _errors(role_problems, **role_params)
    for name, value in changed.items():
        setattr(row, name, value)
    await session.flush()
    audience = _audience(record)
    updated = await _update(
        session,
        record,
        expected_version,
        {"custom_text": await _custom_text(session, wtype, record.custom or {}, record.id)},
    )
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=updated.id,
        version=updated.version,
        kind="updated",
        changes=[
            *(Change(n, _json(current[n]), _json(v)) for n, v in changed.items()),
            *role_changes,
        ],
        source=source,
        reason=reason,
    )
    await record_event(
        session,
        WorkItemUpdated(
            work_item_id=updated.id,
            type=updated.type,
            display_id=updated.display_id,
            status=updated.status,
            status_category=updated.status_category,
            changed_fields=sorted(changed),
            audience_before=audience,
        ),
        aggregate_id=updated.id,
        aggregate_version=updated.version,
    )
    updated = await _reapproval(session, updated, source)
    return DetailsView(updated, row)


update_release_details = update_details  # the release routes' name (WP-058a)


# --- named roles (WP-058a s4; REQ-REL-023, -024; ADR-041) ----------------------------------------


@dataclass(frozen=True)
class RoleHolding:
    """One role of a record and who holds it (people and groups)."""

    definition: WorkItemRoleDef
    user_ids: tuple[uuid.UUID, ...]
    group_ids: tuple[uuid.UUID, ...]
    from_record: bool = False  # the record's own field holds it (F-02): changed there


@dataclass(frozen=True)
class RolesView:
    """A record's roles, in the type's order, with the holders' names."""

    record: WorkItem
    roles: list[RoleHolding]
    names: Mapping[str, str]


async def _role_defs(session: AsyncSession, wtype: WorkItemType) -> list[WorkItemRoleDef]:
    await config.ensure_seeded(session, wtype)
    return list(
        await session.scalars(
            select(WorkItemRoleDef)
            .where(WorkItemRoleDef.type == wtype.code)
            .order_by(WorkItemRoleDef.sort_order, WorkItemRoleDef.code)
        )
    )


async def _holders_of(
    session: AsyncSession, record_id: uuid.UUID
) -> dict[str, tuple[list[uuid.UUID], list[uuid.UUID]]]:
    rows = await session.scalars(
        select(WorkItemRoleHolder)
        .where(WorkItemRoleHolder.work_item_id == record_id)
        .order_by(WorkItemRoleHolder.created_at, WorkItemRoleHolder.id)
    )
    held: dict[str, tuple[list[uuid.UUID], list[uuid.UUID]]] = {}
    for row in rows:
        users, groups = held.setdefault(row.role, ([], []))
        if row.user_id is not None:
            users.append(row.user_id)
        if row.group_id is not None:
            groups.append(row.group_id)
    return held


async def roles_of(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record_id: uuid.UUID
) -> RolesView:
    """A record's roles and holders (REQ-REL-023: the roles tab), within your view scope."""
    if not wtype.roles:
        raise _not_found(wtype)
    record = await _visible(session, subject, wtype, record_id)
    held = await record_roles.role_holders(session, record)
    roles = [
        RoleHolding(
            d,
            tuple(held.get(d.code, ([], []))[0]),
            tuple(held.get(d.code, ([], []))[1]),
            from_record=d.code in wtype.record_roles,
        )
        for d in await _role_defs(session, wtype)
        if d.disabled_at is None or d.code in held
    ]
    people = [str(u) for r in roles for u in r.user_ids]
    return RolesView(record, roles, await user_names(session, people))


def _rule_sets(
    definition: WorkItemRoleDef,
) -> tuple[set[uuid.UUID], set[uuid.UUID], list[str]]:
    """A role's eligibility: (groups, named people, permissions); all empty: anyone."""
    rule = definition.eligibility or {}
    return (
        {uuid.UUID(str(g)) for g in rule.get("group_ids") or ()},
        {uuid.UUID(str(u)) for u in rule.get("user_ids") or ()},
        [str(p) for p in rule.get("permissions") or ()],
    )


async def _group_holder_problems(
    session: AsyncSession, definition: WorkItemRoleDef, group_ids: Sequence[uuid.UUID]
) -> list[tuple[str, str]]:
    """A group may hold a role of several holders, if the rule names it (or names nobody)."""
    if not group_ids:
        return []
    if definition.single:
        return [("group_ids", "not_allowed")]
    if set(group_ids) - await existing_unit_ids(session, "group", list(group_ids)):
        return [("group_ids", "group_not_found")]
    groups, named, permissions = _rule_sets(definition)
    if (groups or named or permissions) and set(group_ids) - groups:
        return [("group_ids", "not_eligible")]
    return []


async def _person_holder_problems(
    session: AsyncSession,
    holders: PermissionHolders,
    definition: WorkItemRoleDef,
    user_ids: Sequence[uuid.UUID],
) -> tuple[list[tuple[str, str]], dict[str, Any]]:
    """Each person is active and named, in an eligible group, or holds an eligible permission."""
    if not user_ids:
        return [], {}
    # Deactivated people and connectors' identities never hold a role (lane B's review).
    if set(user_ids) - await active_user_ids(session, list(user_ids)):
        return [("user_ids", "user_not_found")], {}
    groups, named, permissions = _rule_sets(definition)
    if not (groups or named or permissions):
        return [], {}
    tenant = config.tenant_of(session)
    for user in user_ids:
        if user in named:
            continue
        if groups and (await memberships(session, user)).group_ids & groups:
            continue
        if any([await holders.user_holds(session, tenant, user, p) for p in permissions]):
            continue
        missing = permissions[0] if permissions else ""
        return [("user_ids", "not_eligible")], {"user_ids": {"permission": missing}}
    return [], {}


async def _holder_problems(
    session: AsyncSession,
    holders: PermissionHolders,
    definition: WorkItemRoleDef,
    user_ids: Sequence[uuid.UUID],
    group_ids: Sequence[uuid.UUID],
) -> tuple[list[tuple[str, str]], dict[str, Any]]:
    """Problems with the proposed holders, and the error params (the missing permission)."""
    problems: list[tuple[str, str]] = []
    if definition.single and len(user_ids) + len(group_ids) > 1:
        problems.append(("user_ids", "too_many_items"))
    problems += await _group_holder_problems(session, definition, group_ids)
    people, params = await _person_holder_problems(session, holders, definition, user_ids)
    return problems + people, params


async def taken_role(session: AsyncSession, wtype: WorkItemType) -> str:
    """The role Take makes you: the one marked, else the type's default (a release's engineer)."""
    definitions = await _role_defs(session, wtype)
    marked = next((d.code for d in definitions if d.taken_by_take), None)
    return marked or "release_engineer"


async def take_role(  # noqa: PLR0913 - the record and its context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
    holders: PermissionHolders,
) -> RolesView:
    """Take a release: you become its Take role, when nobody holds it (REQ-REL-057 AC2).

    The take right and the stage's access, then the role's own rules (eligibility), as the Roles
    tab applies them; the manager and engineer fields follow (both written).
    """
    record = await _for_action(
        session, subject, wtype, "take", record_id, stage_access=stage_service.EDIT
    )
    if record.version != expected_version:
        raise await _conflict(session, _stale(record, expected_version), record.id)
    role = await taken_role(session, wtype)
    users, groups = (await _holders_of(session, record.id)).get(role, ([], []))
    if users == [subject.user_id] and not groups:
        raise Conflict(code="already_yours")
    if users or groups:
        names = await user_names(session, [str(u) for u in users])
        taken_by = names.get(str(users[0]), "") if users else ""
        raise Conflict(code="already_taken", params={"taken_by": taken_by})
    return await _write_role(
        session,
        subject,
        wtype,
        record,
        role,
        user_ids=[subject.user_id],
        group_ids=[],
        expected_version=expected_version,
        source=source,
        holders=holders,
    )


async def _replace_holders(  # noqa: PLR0913, PLR0917 - the record's role and its holders
    session: AsyncSession,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    role: str,
    users: Sequence[uuid.UUID],
    groups: Sequence[uuid.UUID],
) -> None:
    """`role` is held by exactly these people and groups now (no checks: the callers make them)."""
    await session.execute(
        delete(WorkItemRoleHolder).where(
            WorkItemRoleHolder.work_item_id == record_id, WorkItemRoleHolder.role == role
        )
    )
    tenant = config.tenant_of(session)
    session.add_all(
        [
            WorkItemRoleHolder(
                tenant_id=tenant, work_item_id=record_id, type=wtype.code, role=role, user_id=u
            )
            for u in users
        ]
        + [
            WorkItemRoleHolder(
                tenant_id=tenant, work_item_id=record_id, type=wtype.code, role=role, group_id=g
            )
            for g in groups
        ]
    )
    await session.flush()


async def _mirror_role_to_details(
    session: AsyncSession,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    role: str,
    users: Sequence[uuid.UUID],
) -> list[Change]:
    """A release's manager or engineer role written to its own field too (same transaction).

    The field holds one person: the role's person, or none when a group (or nobody) holds it.
    Returns the field's change for the same history entry.
    """
    name = release_rules.PEOPLE_ROLES.get(role)
    if wtype.code is not WorkItemTypeCode.RELEASE or name is None:
        return []
    spec = _spec(wtype)
    row = await _details_row(session, spec, record_id)
    old = getattr(row, name) if row is not None else None
    new = users[0] if len(users) == 1 else None
    if old == new:
        return []
    if row is None:
        row = spec.model(tenant_id=config.tenant_of(session), work_item_id=record_id)
        session.add(row)
    setattr(row, name, new)
    await session.flush()
    return [Change(name, _json(old), _json(new))]


async def _mirror_details_to_roles(
    session: AsyncSession,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    changed: Mapping[str, Any],
    holders: PermissionHolders | None,
) -> tuple[list[tuple[str, str]], dict[str, Any], list[Change]]:
    """A release's manager or engineer field written to its role too, with the role's own checks.

    Returns the problems (on the field), their params, and the roles' changes for history.
    `holders` None: a copy of another release's people, already held there, not checked again.
    """
    if wtype.code is not WorkItemTypeCode.RELEASE:
        return [], {}, []
    by_field = {f: r for r, f in release_rules.PEOPLE_ROLES.items() if f in changed}
    if not by_field:
        return [], {}, []
    definitions = {d.code: d for d in await _role_defs(session, wtype)}
    held = await _holders_of(session, record_id)
    problems: list[tuple[str, str]] = []
    params: dict[str, Any] = {}
    changes: list[Change] = []
    wanted = {
        role: [changed[name]] if changed[name] is not None else []
        for name, role in by_field.items()
    }
    # Check every role first, then write (lane A's #438 review): nothing half written.
    for name, role in by_field.items():
        definition = definitions.get(role)
        if definition is not None and holders is not None and wanted[role]:
            found, found_params = await _person_holder_problems(
                session, holders, definition, wanted[role]
            )
            problems += [(name, code) for _field, code in found]
            params |= found_params
    if problems:
        return problems, params, []
    for role, users in wanted.items():
        before = held.get(role, ([], []))
        await _replace_holders(session, wtype, record_id, role, users, [])
        changes.append(
            Change(
                f"role.{role}",
                {"users": [str(u) for u in before[0]], "groups": [str(g) for g in before[1]]},
                {"users": [str(u) for u in users], "groups": []},
            )
        )
    return problems, params, changes


async def set_role(  # noqa: PLR0913 - the change and its context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    role: str,
    *,
    user_ids: Sequence[uuid.UUID],
    group_ids: Sequence[uuid.UUID],
    expected_version: int,
    source: Source,
    holders: PermissionHolders,
) -> RolesView:
    """Who holds `role` now (replacing the holders); If-Match on the record (REQ-REL-023)."""
    if not wtype.roles:
        raise _not_found(wtype)
    record = await _for_action(
        session, subject, wtype, "edit", record_id, stage_access=stage_service.EDIT
    )
    return await _write_role(
        session,
        subject,
        wtype,
        record,
        role,
        user_ids=user_ids,
        group_ids=group_ids,
        expected_version=expected_version,
        source=source,
        holders=holders,
    )


async def _write_role(  # noqa: PLR0913 - the change and its context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record: WorkItem,
    role: str,
    *,
    user_ids: Sequence[uuid.UUID],
    group_ids: Sequence[uuid.UUID],
    expected_version: int,
    source: Source,
    holders: PermissionHolders,
) -> RolesView:
    """`role`'s new holders on a record the caller may change (its right already checked)."""
    if _closed(record):
        raise Conflict(code="record_closed", params={"status": record.status})
    definition = next((d for d in await _role_defs(session, wtype) if d.code == role), None)
    if definition is None:
        raise NotFound(code="role_not_found")
    if role in wtype.record_roles:  # the record's own field: changed where that field is
        raise _errors([("role", "role_held_by_record")])
    users, groups = list(dict.fromkeys(user_ids)), list(dict.fromkeys(group_ids))
    held = (await _holders_of(session, record.id)).get(role, ([], []))
    if definition.disabled_at is not None and (users or groups) and (users, groups) != held:
        raise _errors([("role", "role_disabled")])
    problems, params = await _holder_problems(session, holders, definition, users, groups)
    if problems:
        raise _errors(problems, **params)
    if (set(users), set(groups)) == (set(held[0]), set(held[1])):
        return await roles_of(session, subject, wtype, record.id)
    await _replace_holders(session, wtype, record.id, role, users, groups)
    # A release's manager and engineer are its own fields too: both change together.
    mirrored = await _mirror_role_to_details(session, wtype, record.id, role, users)
    updated = await _update(session, record, expected_version, {})
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=updated.id,
        version=updated.version,
        kind="updated",
        changes=[  # REQ-REL-023 AC3: old and new holder
            Change(
                f"role.{role}",
                {"users": [str(u) for u in held[0]], "groups": [str(g) for g in held[1]]},
                {"users": [str(u) for u in users], "groups": [str(g) for g in groups]},
            ),
            *mirrored,
        ],
        source=source,
    )
    await record_event(
        session,
        WorkItemRolesChanged(
            work_item_id=updated.id,
            type=updated.type,
            display_id=updated.display_id,
            status=updated.status,
            status_category=updated.status_category,
            role=role,
            users_before=list(held[0]),
            users_after=users,
            groups_before=list(held[1]),
            groups_after=groups,
        ),
        aggregate_id=updated.id,
        aggregate_version=updated.version,
    )
    # New holders join a level still waiting on its roles (QA P5-05). Imported here: see above.
    from app.modules.work_items.service import stage_approvals  # noqa: PLC0415 - import cycle

    await stage_approvals.join_new_holders(
        session,
        wtype,
        updated,
        source="role_change",
        newly_named=[u for u in users if u not in held[0]],  # D-216: refusals audited once
    )
    return await roles_of(session, subject, wtype, updated.id)


async def role_candidates(  # noqa: PLR0913 - the role and the search, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    role: str,
    *,
    search: str | None,
    holders: PermissionHolders,
    limit: int = 20,
) -> list[tuple[uuid.UUID, str]]:
    """People who may hold `role` (REQ-REL-024 AC1): the picker never offers anyone else.

    The union of who holds each eligible permission, the named people and the eligible groups'
    members (lane B's review), all active; with no rule, whoever may see the type's records.
    """
    if not wtype.roles or not subject.holds(wtype.permission("view")):
        raise _not_found(wtype)
    definition = next((d for d in await _role_defs(session, wtype) if d.code == role), None)
    if definition is None:
        raise NotFound(code="role_not_found")
    rule = definition.eligibility or {}
    tenant = config.tenant_of(session)
    permissions = [str(p) for p in rule.get("permissions") or ()]
    named = [uuid.UUID(str(u)) for u in rule.get("user_ids") or ()]
    groups = frozenset(uuid.UUID(str(g)) for g in rule.get("group_ids") or ())
    if not (permissions or named or groups):
        permissions = [wtype.permission("view")]
    found: dict[uuid.UUID, str] = {}
    for permission in permissions:
        for user, name in await holders.holders(
            session, tenant, permission, search=search, limit=limit
        ):
            found.setdefault(user, name)
    others = named + (list(await session.scalars(users_in_groups(groups))) if groups else [])
    if others:
        if search:
            matching = set(await people_matching(session, search))
            others = [u for u in others if u in matching]
        active = await active_user_ids(session, others)
        names = await user_names(session, [str(u) for u in active])
        for user in others:
            if user in active:
                found.setdefault(user, names.get(str(user), ""))
    return sorted(found.items(), key=lambda kv: (kv[1].casefold(), str(kv[0])))[:limit]


# --- plan sections, stage schedules, downtimes (WP-058a s4; REQ-REL-025..028) --------------------


def _part_id(record_id: uuid.UUID, name: str) -> uuid.UUID:
    """A stable ID for a part keyed by name (a plan section, a stage's schedule)."""
    return uuid.uuid5(record_id, name)


async def _part_event(
    session: AsyncSession, record: WorkItem, part: str, part_id: uuid.UUID, change: str
) -> None:
    await record_event(
        session,
        WorkItemPartChangedV2(
            work_item_id=record.id,
            part=part,  # type: ignore[arg-type]  # one of the part literals, checked by pydantic
            part_id=part_id,
            change=change,  # type: ignore[arg-type]  # added / changed / removed
        ),
        aggregate_id=record.id,
        aggregate_version=record.version,
    )


async def _part_history(
    session: AsyncSession,
    record: WorkItem,
    changes: Sequence[Change],
    *,
    source: Source,
    reason: str | None = None,
) -> None:
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=record.id,
        version=record.version,
        kind="updated",
        changes=list(changes),
        source=source,
        reason=reason,
    )


def _stale_part(current: int, expected: int) -> Conflict:
    return Conflict(
        code="version_conflict",
        params={"expected_version": expected, "current_version": current},
    )


async def plan_sections(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record_id: uuid.UUID
) -> tuple[WorkItem, list[tuple[str, WorkItemPlanSection | None]]]:
    """Every plan section of the type, in order, with what is written (REQ-REL-025)."""
    if not wtype.plan_sections:
        raise _not_found(wtype)
    record = await _visible(session, subject, wtype, record_id)
    rows = {
        r.section: r
        for r in await session.scalars(
            select(WorkItemPlanSection).where(WorkItemPlanSection.work_item_id == record.id)
        )
    }
    return record, [(name, rows.get(name)) for name in wtype.plan_sections]


async def put_plan_section(  # noqa: PLR0913 - the section and its context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    section: str,
    *,
    content: str | None,
    expected_version: int,
    source: Source,
    convert_to_normal: bool = False,
    copying: bool = False,
) -> WorkItemPlanSection:
    """One section's text, with that section's own If-Match (0: not written yet).

    Two people editing different sections both keep their work; the same section conflicts
    (REQ-REL-025 AC2). Its history names the section, the editor and the time (AC1). A standard
    change's plan is locked: the edit is refused with a warning unless `convert_to_normal`,
    which makes it a normal change first (REQ-CHG-006 AC2).
    """
    if section not in wtype.plan_sections:
        raise NotFound(code="plan_section_not_found")
    record = await _for_action(
        session, subject, wtype, "edit", record_id, stage_access=stage_service.EDIT
    )
    if _closed(record):
        raise Conflict(code="record_closed", params={"status": record.status})
    tenant = config.tenant_of(session)
    row = await session.get(WorkItemPlanSection, (tenant, record.id, section))
    if (row.version if row else 0) != expected_version:
        raise _stale_part(row.version if row else 0, expected_version)
    text = sanitize_html(content) if content else None
    text = None if text is None or is_blank(text) else text
    before = row.content if row else None
    if row is not None and before == text:
        return row
    if text is not None and len(text) > DESCRIPTION_MAX:
        raise _errors([("content", "value_too_long")])
    if not copying:  # a copy's plan is its own from the start, never an edit of a locked one
        record = await _unlock_standard(
            session,
            wtype,
            record,
            field=f"plan.{section}",
            confirmed=convert_to_normal,
            source=source,
        )
    if row is None:
        row = WorkItemPlanSection(tenant_id=tenant, work_item_id=record.id, section=section)
        session.add(row)
        row.version = 1
    else:
        row.version += 1
    row.content = text
    await session.flush()
    await _part_history(session, record, [Change(f"plan.{section}", before, text)], source=source)
    await _part_event(session, record, "plan_section", _part_id(record.id, section), "changed")
    await _reapproval(session, record, source)
    return row


async def _unlock_standard(  # noqa: PLR0913 - the record, the field and the person's choice
    session: AsyncSession,
    wtype: WorkItemType,
    record: WorkItem,
    *,
    field: str,
    confirmed: bool,
    source: Source,
) -> WorkItem:
    """A standard change's locked field: refused with a warning, or the change made normal.

    REQ-CHG-006 AC2: confirming converts the change to normal and resets its approval to not
    submitted, so it goes through normal approval. In this transaction: the type becomes
    normal, the record restarts on the normal path in submission (a new round; the earlier
    ones stay), with history and the status and stage events. Other records pass unchanged.
    """
    if wtype.code is not WorkItemTypeCode.CHANGE:
        return record
    row = await session.get(WorkItemChangeDetails, (config.tenant_of(session), record.id))
    if row is None or row.change_type is None:
        return record
    cat = await config.load(session, wtype)
    attributes = next(
        (v.attributes for v in cat.list_values(PickList.CHANGE_TYPE) if v.code == row.change_type),
        None,
    )
    if change_rules.model_of(row.change_type, attributes) is not change_rules.ChangeModel.STANDARD:
        return record
    if not confirmed:
        raise Conflict(code="standard_change_locked", params={"field": field})
    now = _now()
    before = _snapshot(record, (*STAMP_FIELDS, "stage", "stage_path"))
    was_type = row.change_type
    normal = change_rules.ChangeModel.NORMAL.value
    row.change_type = normal
    from_stage = str(record.stage)
    columns = await stage_service.restart(
        session,
        wtype,
        record,
        path=change_rules.path_of(normal, change_rules.ChangeModel.NORMAL),
        now=now,
        reason_code="standard_converted",
    )
    return await _save_system_entry(
        session,
        record,
        columns,
        now=now,
        before=before,
        from_stage=from_stage,
        extra=[
            Change("change_type", was_type, normal),
            Change("standard_converted", None, field),
        ],
        source=source,
    )


async def _save_system_entry(  # noqa: PLR0913 - the entry, its context and its history
    session: AsyncSession,
    record: WorkItem,
    columns: Mapping[str, Any],
    *,
    now: datetime,
    before: Mapping[str, Any],
    from_stage: str,
    extra: Sequence[Change],
    source: Source,
) -> WorkItem:
    """Save a stage entry the system made (a restart or a send-back), with history and events."""
    clock = move_pause_clock(
        PauseClock(record.paused_since, record.paused_seconds),
        old=StatusCategory(record.status_category),
        new=StatusCategory(columns["status_category"]),
        now=now,
    )
    updated = await _update(
        session,
        record,
        record.version,
        {
            **columns,
            "status_changed_at": now,
            "status_reason_code": None,
            "status_reason_text": None,
            "paused_since": clock.paused_since,
            "paused_seconds": clock.paused_seconds,
        },
    )
    after = _snapshot(updated, (*STAMP_FIELDS, "stage", "stage_path"))
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=updated.id,
        version=updated.version,
        kind="status",
        changes=[
            *(Change(n, before[n], v) for n, v in after.items() if before[n] != v),
            *extra,
        ],
        source=source,
    )
    await record_event(
        session,
        WorkItemStatusChanged(
            work_item_id=updated.id,
            type=updated.type,
            display_id=updated.display_id,
            status=updated.status,
            status_category=updated.status_category,
            action=STAGE_MOVE,
            from_status=str(before["status"]),
            to_status=updated.status,
            automatic=True,
        ),
        aggregate_id=updated.id,
        aggregate_version=updated.version,
    )
    entries = await stage_service.entries_of(session, updated)
    await record_event(
        session,
        WorkItemStageChanged(
            work_item_id=updated.id,
            type=updated.type,
            display_id=updated.display_id,
            status=updated.status,
            status_category=updated.status_category,
            from_stage=from_stage,
            to_stage=str(updated.stage),
            stages_entered=[str(updated.stage)],
            entry_id=entries[-1].id,
            path=str(updated.stage_path),
            automatic=True,
        ),
        aggregate_id=updated.id,
        aggregate_version=updated.version,
    )
    return updated


save_system_entry = _save_system_entry  # re-approval's send-back (WP-045b S4)
snapshot_of = _snapshot


async def _reapproval(session: AsyncSession, record: WorkItem, source: Source) -> WorkItem:
    """A change's approved stage whose window, risk or plan changed may need approval again."""
    if record.type != WorkItemTypeCode.CHANGE:
        return record
    # Imported here: re-approval builds on this module.
    from app.modules.work_items.service import reapproval  # noqa: PLC0415 - see above

    return await reapproval.after_save(session, record, source=source)


def schedule_overdue(row: WorkItemStageSchedule | None, now: datetime | None = None) -> bool:
    """A stage past its scheduled end that has not ended (REQ-CHG-017).

    A change's implementation running over its window shows it; any staged type's stage alike.
    """
    if row is None or row.scheduled_end is None or row.actual_end is not None:
        return False
    return row.scheduled_end < (now or _now())


async def stage_schedules(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record_id: uuid.UUID
) -> tuple[WorkItem, list[tuple[str, WorkItemStageSchedule | None]]]:
    """Each stage on the record's path with its dates and outcome (REQ-REL-026, -028)."""
    if wtype.stages is None:
        raise _not_found(wtype)
    record = await _visible(session, subject, wtype, record_id)
    model = await stage_service.load_model(session, wtype, record.lifecycle_version)
    rows = {
        r.stage: r
        for r in await session.scalars(
            select(WorkItemStageSchedule).where(WorkItemStageSchedule.work_item_id == record.id)
        )
    }
    return record, [(s, rows.get(s)) for s in model.path(str(record.stage_path)).stages]


SCHEDULE_FIELDS = (
    "scheduled_start",
    "scheduled_end",
    "actual_start",
    "actual_end",
    "outcome",
    "outcome_notes",
    "issues",
)
_ACTUAL = ("actual_start", "actual_end")


async def update_stage_schedule(  # noqa: PLR0913 - the change and its context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    stage: str,
    *,
    values: Mapping[str, Any],
    expected_version: int,
    reason: str | None,
    source: Source,
) -> WorkItemStageSchedule:
    """A stage's dates and outcome, with the stage row's own If-Match (0: none yet).

    The engine sets the actual dates; correcting one needs a reason (REQ-REL-026). A failed
    outcome needs its issues (REQ-REL-028 AC1).
    """
    if wtype.stages is None:
        raise _not_found(wtype)
    record = await _for_action(
        session, subject, wtype, "edit", record_id, stage_access=stage_service.EDIT
    )
    _change_locked(wtype, record)
    model = await stage_service.load_model(session, wtype, record.lifecycle_version)
    if stage not in model.path(str(record.stage_path)).stages:
        raise NotFound(code="stage_not_found")
    tenant = config.tenant_of(session)
    row = await session.get(WorkItemStageSchedule, (tenant, record.id, stage))
    if (row.version if row else 0) != expected_version:
        raise _stale_part(row.version if row else 0, expected_version)
    current = {n: getattr(row, n) if row else None for n in SCHEDULE_FIELDS}
    given = {n: _clean_detail(n, v) for n, v in values.items() if n in SCHEDULE_FIELDS}
    text = (reason or "").strip() or None
    changed = {n: v for n, v in given.items() if v != current[n]}
    problems = _schedule_problems(wtype, stage, {**current, **given}, changed, text)
    if problems:
        raise _errors(list(dict.fromkeys(problems)))
    if not changed:
        if row is None:
            raise _errors([("values", "required")])
        return row
    await _window_guard(
        session, wtype, record, stage=stage, merged={**current, **given}, changed=changed
    )
    if row is None:
        row = WorkItemStageSchedule(tenant_id=tenant, work_item_id=record.id, stage=stage)
        session.add(row)
        row.version = 1
    else:
        row.version += 1
    for name, value in changed.items():
        setattr(row, name, value)
    await session.flush()
    await _part_history(
        session,
        record,
        [Change(f"schedule.{stage}.{n}", _json(current[n]), _json(v)) for n, v in changed.items()],
        source=source,
        reason=text,
    )
    await _part_event(session, record, "stage_schedule", _part_id(record.id, stage), "changed")
    await _reapproval(session, record, source)
    return row


async def _window_guard(  # noqa: PLR0913 - the save and its values, explicit
    session: AsyncSession,
    wtype: WorkItemType,
    record: WorkItem,
    *,
    stage: str,
    merged: Mapping[str, Any],
    changed: Mapping[str, Any],
) -> None:
    """A change's or release's planned window moved: a blocking freeze refuses it.

    The change's implementation (WP-045c, ADR-042), the release's deployment (WP-058b S2,
    addendum A).
    """
    if stage != window_rules.PLANNED_STAGE.get(wtype.code.value):
        return
    if not {"scheduled_start", "scheduled_end"} & set(changed):
        return
    start, end = merged.get("scheduled_start"), merged.get("scheduled_end")
    if start is not None and end is not None:
        await change_conflicts.guard(session, record, [(start, end)])


def _schedule_problems(
    wtype: WorkItemType,
    stage: str,
    merged: Mapping[str, Any],
    changed: Mapping[str, Any],
    reason: str | None,
) -> list[tuple[str, str]]:
    problems = release_rules.outcome_problems(stage, merged, wtype.stage_outcomes.get(stage))
    if stage not in wtype.outcome_stages and any(
        n in changed for n in ("outcome", "outcome_notes", "issues")
    ):
        problems.append(("outcome", "not_allowed"))
    if any(n in changed for n in _ACTUAL) and not reason:
        problems.append(("reason", "reason_required"))
    return problems


DOWNTIME_FIELDS = ("phase", "kind", "starts_at", "ends_at", "description", "service_ids", "ci_ids")


async def downtimes(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record_id: uuid.UUID
) -> tuple[WorkItem, list[WorkItemDowntime]]:
    """A record's downtime windows, planned and actual, by start (REQ-REL-027)."""
    if not _has_downtimes(wtype):
        raise _not_found(wtype)
    record = await _visible(session, subject, wtype, record_id)
    rows = await session.scalars(
        select(WorkItemDowntime)
        .where(WorkItemDowntime.work_item_id == record.id, WorkItemDowntime.deleted_at.is_(None))
        .order_by(WorkItemDowntime.starts_at, WorkItemDowntime.id)
    )
    return record, list(rows)


async def _downtime_problems(
    session: AsyncSession, wtype: WorkItemType, merged: Mapping[str, Any]
) -> list[tuple[str, str]]:
    problems = [(n, "required") for n in ("starts_at", "ends_at") if merged.get(n) is None]
    if (
        merged.get("starts_at")
        and merged.get("ends_at")
        and merged["ends_at"] < merged["starts_at"]
    ):
        problems.append(("ends_at", "end_before_start"))
    if merged.get("phase") not in {"planned", "actual"}:
        problems.append(("phase", "invalid_choice"))
    elif wtype.code is WorkItemTypeCode.INCIDENT and merged["phase"] != "actual":
        problems.append(("phase", "incident_actual_only"))  # WP-053 S5: what it caused
    kind = merged.get("kind")
    if kind is not None:
        if wtype.code is WorkItemTypeCode.INCIDENT:  # no list of its own: the shared codes
            kinds: Collection[str] = release_rules.DOWNTIME_KINDS
        else:
            kinds = (await config.load(session, wtype)).reason_codes(PickList.DOWNTIME_KIND)
        if kind not in kinds:
            problems.append(("kind", "invalid_choice"))
    return problems


def _new_downtime(
    session: AsyncSession, wtype: WorkItemType, record: WorkItem, phase: str
) -> WorkItemDowntime:
    """A new window at version 1; an incident's names the incident (WP-053 S5)."""
    row = WorkItemDowntime(id=new_id(), tenant_id=config.tenant_of(session), work_item_id=record.id)
    session.add(row)
    row.version = 1
    row.phase, row.service_ids, row.ci_ids = phase, [], []
    if wtype.code is WorkItemTypeCode.INCIDENT:
        row.source_work_item_id = record.id  # the incident that caused it
    return row


def _has_downtimes(wtype: WorkItemType) -> bool:
    """Changes and releases plan and record downtime; an incident records what it caused.

    WP-053 S5 (REQ-CMDB-020 AC3): an incident's actual, unplanned downtime goes through this
    same save, history and `work_items.downtime.changed` event, so the CMDB counts it on its CIs.
    """
    return wtype.stages is not None or wtype.code is WorkItemTypeCode.INCIDENT


def _downtime_locked(wtype: WorkItemType, record: WorkItem) -> None:
    """A closed change, or a closed or canceled incident, keeps its downtime as it was."""
    _change_locked(wtype, record)
    if wtype.code is WorkItemTypeCode.INCIDENT and _closed(record):
        raise Conflict(code=RECORD_CLOSED, params={"status": record.status})


async def _downtime_link_problems(
    session: AsyncSession,
    subject: Subject,
    current: Mapping[str, Any],
    merged: Mapping[str, Any],
) -> list[tuple[str, str]]:
    """The CIs and business services a save newly names must be ones the person may link.

    WP-053 S5 (lane B's #607 review): business services are CIs too, and the CMDB mirrors the
    downtime onto each, so a hidden service is refused as a hidden CI is (ADR-053).
    """
    found: list[tuple[str, str]] = []
    for name in ("ci_ids", "service_ids"):
        added = [c for c in merged.get(name) or [] if c not in (current.get(name) or [])]
        found += await _unlinkable_cis(session, subject, added, field=name)
    return found


async def _unlinkable_cis(
    session: AsyncSession, subject: Subject, ci_ids: Sequence[uuid.UUID], *, field: str
) -> list[tuple[str, str]]:
    """CIs (or business services) newly named on a downtime must be ones the person may link."""
    for ci_id in ci_ids:
        if not await cmdb.can_link(session, subject, ci_id):
            return [(field, "ci_not_linkable")]
    return []


async def save_downtime(  # noqa: PLR0913 - the window and its context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    downtime_id: uuid.UUID | None,
    *,
    values: Mapping[str, Any],
    expected_version: int,
    source: Source,
) -> WorkItemDowntime:
    """Add (no ID, version 0) or change a downtime window (its own If-Match)."""
    if not _has_downtimes(wtype):
        raise _not_found(wtype)
    record = await _for_action(
        session,
        subject,
        wtype,
        "edit",
        record_id,
        stage_access=stage_service.EDIT if wtype.stages is not None else None,
    )
    _downtime_locked(wtype, record)
    row = None
    if downtime_id is not None:
        row = await session.scalar(
            select(WorkItemDowntime).where(
                WorkItemDowntime.id == downtime_id,
                WorkItemDowntime.work_item_id == record.id,
                WorkItemDowntime.deleted_at.is_(None),
            )
        )
        if row is None:
            raise NotFound(code="downtime_not_found")
    if (row.version if row else 0) != expected_version:
        raise _stale_part(row.version if row else 0, expected_version)
    current = {n: getattr(row, n) if row else None for n in DOWNTIME_FIELDS}
    if row is None:
        first_phase = "actual" if wtype.code is WorkItemTypeCode.INCIDENT else "planned"
        current |= {"phase": first_phase, "service_ids": [], "ci_ids": []}
    given = {n: _clean_detail(n, v) for n, v in values.items() if n in DOWNTIME_FIELDS}
    merged = {**current, **given}
    problems = await _downtime_problems(session, wtype, merged)
    problems += await _downtime_link_problems(session, subject, current, merged)
    if problems:
        raise _errors(problems)
    changed = {n: v for n, v in given.items() if v != current[n]}
    if row is not None and not changed:
        return row
    await _downtime_guard(session, wtype, record, merged, adding=row is None, changed=changed)
    if row is None:
        row = _new_downtime(session, wtype, record, str(current["phase"]))
        changed = {n: merged[n] for n in DOWNTIME_FIELDS if merged[n] not in (None, [])}
    else:
        row.version += 1
    for name, value in changed.items():
        setattr(row, name, value)
    await session.flush()
    await _part_history(
        session,
        record,
        [Change(f"downtime.{row.id}.{n}", _json(current[n]), _json(v)) for n, v in changed.items()],
        source=source,
    )
    await _part_event(
        session, record, "downtime", row.id, "added" if downtime_id is None else "changed"
    )
    await _downtime_event(session, record, row)
    return row


async def _downtime_guard(  # noqa: PLR0913 - the save and its values, explicit
    session: AsyncSession,
    wtype: WorkItemType,
    record: WorkItem,
    merged: Mapping[str, Any],
    *,
    adding: bool,
    changed: Mapping[str, Any],
) -> None:
    """A change's or release's planned downtime is its planned time too: a freeze refuses it."""
    if wtype.code.value not in window_rules.PLANNED_STAGE or merged["phase"] != "planned":
        return
    if adding or {"starts_at", "ends_at", "phase"} & set(changed):
        await change_conflicts.guard(session, record, [(merged["starts_at"], merged["ends_at"])])


async def remove_downtime(  # noqa: PLR0913 - the window and its context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    downtime_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> None:
    """Remove a window (kept, marked removed: soft delete)."""
    if not _has_downtimes(wtype):
        raise _not_found(wtype)
    record = await _for_action(
        session,
        subject,
        wtype,
        "edit",
        record_id,
        stage_access=stage_service.EDIT if wtype.stages is not None else None,
    )
    _downtime_locked(wtype, record)
    row = await session.scalar(
        select(WorkItemDowntime).where(
            WorkItemDowntime.id == downtime_id,
            WorkItemDowntime.work_item_id == record.id,
            WorkItemDowntime.deleted_at.is_(None),
        )
    )
    if row is None:
        raise NotFound(code="downtime_not_found")
    if row.version != expected_version:
        raise _stale_part(row.version, expected_version)
    row.deleted_at, row.version = _now(), row.version + 1
    await session.flush()
    await _part_history(
        session, record, [Change(f"downtime.{row.id}", "present", None)], source=source
    )
    await _part_event(session, record, "downtime", row.id, "removed")
    await _downtime_event(session, record, row)


async def _downtime_event(session: AsyncSession, record: WorkItem, row: WorkItemDowntime) -> None:
    """`work_items.downtime.changed` v1 (WP-053 S5, lane B's shape): one row, IDs and times only.

    No state (the CMDB derives scheduled, active and completed from the times) and no free text
    (the description stays here).
    """
    await record_event(
        session,
        WorkItemDowntimeChanged(
            work_item_id=record.id,
            type=record.type,
            downtime_id=row.id,
            version=row.version,
            phase=row.phase,
            kind=row.kind,
            starts_at=row.starts_at,
            ends_at=row.ends_at,
            ci_ids=list(row.ci_ids),
            service_ids=list(row.service_ids),
            source_work_item_id=row.source_work_item_id,
            deleted=row.deleted_at is not None,
        ),
        aggregate_id=record.id,
        aggregate_version=record.version,
    )


# --- the requester replies (WP-020f) --------------------------------------------------------------

REQUESTER_REPLY = "requester_reply"
# The requester cancelled their own record from the portal (WP-046b S5; REQ-INC-148).
REQUESTER_CANCELED = "requester_canceled"


async def system_move(  # noqa: PLR0913 - the move and its context, explicit
    session: AsyncSession,
    wtype: WorkItemType,
    cat: Catalogue,
    record: WorkItem,
    action: WorkItemAction,
    *,
    source: Source,
    rule: str = REQUESTER_REPLY,
    given: closing.MoveInput | None = None,
    by_requester: bool = True,
    reason_text: str | None = None,
) -> WorkItem:
    """A move made for the requester's act (a reply, a confirmation) or by the system.

    `reason_text`: the requester's own words when the move asks for one (a cancel; S5).

    The requester's own acts (reply, confirm, reject) are theirs, never automation (WP-020f
    BUG-03): history keeps them as the person, from their channel, with `requester_action`
    saying what they did. Only the system's own moves (auto-close) are automatic.
    """
    target = cat.lifecycle_for(record).target(
        record.status,
        action,
        before_cancel=record.status_before_cancel,
        before_pause=record.status_before_pause,
    )
    step = await closing.before_move(session, cat, record, action, given or closing.MoveInput())
    before = _snapshot(record, STAMP_FIELDS)
    changes = await _status_change(
        session, wtype, record, action, target=target, reason_code=None, reason_text=reason_text
    )
    changes.update(step.changes)
    updated = await _update(session, record, record.version, changes)
    await _record_status(
        session,
        before,
        updated,
        action,
        source=source,
        reason=reason_text,
        automatic=not by_requester,
        rule=rule,
        extra=[Change("requester_action", None, requester_action(rule, action))]
        if by_requester
        else (),
    )
    return updated


async def refresh_expected_delivery(
    session: AsyncSession, record: WorkItem, *, source: Source
) -> None:
    """A request's expected delivery, worked out again once approval completes (REQ-SR-015 AC3).

    From now, on the item's SLA and calendar, as at create; saved through `set_fields`, so the
    change is in history and its event patches every open screen live (the portal included).
    """
    if record.catalog_item_id is None:
        return
    item = await service_catalog.item_decides(
        session, record.catalog_item_id, record.catalog_item_version
    )
    expected = (
        None
        if item is None
        else await sla.delivery_at(
            session,
            WorkItemTypeCode.SERVICE_REQUEST.value,
            item.sla_policy_id,
            record.priority,
            _now(),
            site_id=record.site_id,
            group_id=record.group_id,
        )
    )
    if expected != record.expected_delivery_at:
        await set_fields(
            session,
            record,
            {"expected_delivery_at": expected},
            expected_version=record.version,
            source=source,
        )


async def set_fields(  # noqa: PLR0913 - the record, its version, the change and its reason
    session: AsyncSession,
    record: WorkItem,
    columns: Mapping[str, Any],
    *,
    expected_version: int,
    source: Source,
    reason: str | None = None,
    unrecorded: frozenset[str] = frozenset(),
) -> WorkItem:
    """Columns a service sets after its own checks (a known error marked; WP-044b).

    If-Match, field history with the reason, and the usual update event. `unrecorded` columns
    are named in history without their values: free text that may be personal data, kept on the
    record and in the audit entry only (a major incident's reason, lane B).
    """
    audience_before = _audience(record)
    before = {name: getattr(record, name) for name in columns}
    updated = await _update(session, record, expected_version, columns)
    changes = [
        Change(n, None, None) if n in unrecorded else Change(n, _json(before[n]), _json(v))
        for n, v in columns.items()
        if before[n] != v
    ]
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=updated.id,
        version=updated.version,
        kind="updated",
        changes=changes,
        source=source,
        reason=reason,
    )
    await record_event(
        session,
        WorkItemUpdated(
            work_item_id=updated.id,
            type=updated.type,
            display_id=updated.display_id,
            status=updated.status,
            status_category=updated.status_category,
            changed_fields=sorted(columns),
            audience_before=audience_before,
        ),
        aggregate_id=updated.id,
        aggregate_version=updated.version,
    )
    return updated


async def redact_fields(
    session: AsyncSession,
    record: WorkItem,
    columns: Mapping[str, Any],
    *,
    fields: Sequence[str],
    reason: str,
) -> WorkItem:
    """Text a person's erasure redacts (ADR-052 S2): new values, never the old ones in history.

    The history row names the fields only (old and new None): the old text is what is being
    removed, and the registry blanks the older history itself. Custom values recompute the
    record's search text (the search vector is generated), and the usual update event follows,
    so lists, search and the AI re-embedding all see the redacted text.
    """
    changes = dict(columns)
    if "custom" in changes:
        wtype = TYPES[WorkItemTypeCode(record.type)]
        changes.update(await _custom_columns(session, wtype, changes["custom"], record.id))
    audience_before = _audience(record)
    # Its own versioned save, not `_update`: a trashed record's text is redacted too (lane B's
    # #514 review), and text alone moves no SLA clock.
    version = record.version
    saved = await session.execute(
        sql_update(WorkItem)
        .where(WorkItem.id == record.id, WorkItem.version == version)
        .values(**changes, version=version + 1, updated_at=_now())
    )
    if not getattr(saved, "rowcount", 0):
        raise await stale_record(session, record, version)
    await session.refresh(record)
    updated = record
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=updated.id,
        version=updated.version,
        kind="updated",
        changes=[Change(name, None, None) for name in fields],
        source="system",
        reason=reason,
    )
    await record_event(
        session,
        WorkItemUpdated(
            work_item_id=updated.id,
            type=updated.type,
            display_id=updated.display_id,
            status=updated.status,
            status_category=updated.status_category,
            changed_fields=sorted(fields),
            audience_before=audience_before,
        ),
        aggregate_id=updated.id,
        aggregate_version=updated.version,
    )
    return updated


async def set_status(  # noqa: PLR0913 - the move, its version and its record, explicit
    session: AsyncSession,
    wtype: WorkItemType,
    record: WorkItem,
    action: WorkItemAction,
    *,
    target: str,
    expected_version: int,
    source: Source,
    extra: Sequence[Change] = (),
) -> WorkItem:
    """A system status a person's act sets (a problem merged, or its undo; WP-044b).

    Not a transition: the caller checked who may do it. History keeps it as the person, with
    `extra` saying what else happened; the usual status event follows.
    """
    before = _snapshot(record, STAMP_FIELDS)
    changes = await _status_change(
        session, wtype, record, action, target=target, reason_code=None, reason_text=None
    )
    updated = await _update(session, record, expected_version, changes)
    await _record_status(
        session, before, updated, action, source=source, reason=None, automatic=False, extra=extra
    )
    return updated


async def save_request_answers(  # noqa: PLR0913 - the request, its new values and context, explicit
    session: AsyncSession,
    record: WorkItem,
    *,
    expected_version: int,
    answers: Mapping[str, Any],
    quantity: int | None,
    source: Source,
    item: service_catalog.RequestItem | None = None,
) -> WorkItem:
    """Save a request's changed answers and quantity (WP-047a S3b; REQ-SR-041), the caller checked.

    One versioned save (5g, If-Match), a history line per changed answer key and the quantity,
    and the record's update event (screens refresh live).
    """
    before = dict(record.answers or {})
    changes: dict[str, Any] = {}
    if dict(answers) != before:
        changes["answers"] = dict(answers)
    if quantity is not None and quantity != record.quantity:
        changes["quantity"] = quantity
    if changes and item is not None:  # WP-047b S1 (D-184): the estimate follows, no history line
        fresh = estimate_columns(item, answers, changes.get("quantity", record.quantity))
        changes |= {k: v for k, v in fresh.items() if getattr(record, k) != v}
    if not changes:
        if record.version != expected_version:
            raise await _conflict(session, _stale(record, expected_version), record.id)
        return record
    old_quantity = record.quantity
    updated = await _update(session, record, expected_version, changes)
    lines = [
        Change(f"answers.{key}", _json(before.get(key)), _json(answers.get(key)))
        for key in sorted(set(before) | set(answers))
        if before.get(key) != answers.get(key)
    ]
    if "quantity" in changes:
        lines.append(Change("quantity", old_quantity, quantity))
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=updated.id,
        version=updated.version,
        kind="updated",
        changes=lines,
        source=source,
    )
    await record_event(
        session,
        WorkItemUpdated(
            work_item_id=updated.id,
            type=updated.type,
            display_id=updated.display_id,
            status=updated.status,
            status_category=updated.status_category,
            changed_fields=sorted(changes),
            audience_before=_audience(updated),
        ),
        aggregate_id=updated.id,
        aggregate_version=updated.version,
    )
    return updated


async def back_to_approval(
    session: AsyncSession,
    wtype: WorkItemType,
    record: WorkItem,
    *,
    approval_round: int,
    source: Source,
) -> WorkItem:
    """A request's approval restarts (WP-047a S3b; REQ-SR-041 AC1): back to awaiting approval.

    A system move: "awaiting approval" is entered only by the system, and no person's action
    leads there, so the status and its clock change as for any move, with the approval status
    back to pending, under the record's version (5g).
    """
    target = ServiceRequestStatus.AWAITING_APPROVAL.value
    old_approval = record.approval_status
    changes: dict[str, Any] = {
        "approval_status": ApprovalStatus.PENDING.value,
        "approval_round": approval_round,  # the next round: the rows it opens count there
    }
    if record.status != target:
        changes |= await _status_change(
            session,
            wtype,
            record,
            WorkItemAction.RESTART_APPROVAL,
            target=target,
            reason_code=None,
            reason_text=None,
        )
    before = _snapshot(record, STAMP_FIELDS)
    updated = await _update(session, record, record.version, changes)
    await _record_status(
        session,
        before,
        updated,
        WorkItemAction.RESTART_APPROVAL,
        source=source,
        reason=None,
        automatic=True,
        extra=[Change("approval_status", old_approval, ApprovalStatus.PENDING.value)],
        rule="approval_restart",
    )
    return updated


async def decided_move(  # noqa: PLR0913 - the move and what the approval decided, explicit
    session: AsyncSession,
    wtype: WorkItemType,
    cat: Catalogue,
    record: WorkItem,
    action: WorkItemAction,
    *,
    approval_status: str,
    technician_id: uuid.UUID | None,
    source: Source,
    reason_code: str | None = None,
) -> WorkItem:
    """The approval engine's move (WP-030 s2): approve, reject, or a withdrawal's cancel.

    The decider's own act, never automation: history keeps them as the person, from their
    channel, with the record's new approval status. On approval the item's technician (after
    approval, REQ-SR-008 AC2) is set in the same save, then the usual move to "assigned".
    """
    target = cat.lifecycle_for(record).target(
        record.status,
        action,
        before_cancel=record.status_before_cancel,
        before_pause=record.status_before_pause,
    )
    old_approval, old_technician = record.approval_status, record.technician_id
    audience = _audience(record)
    assigning = technician_id != old_technician
    before = _snapshot(record, STAMP_FIELDS)
    changes = await _status_change(
        session, wtype, record, action, target=target, reason_code=reason_code, reason_text=None
    )
    changes["approval_status"] = approval_status
    if assigning:
        changes["technician_id"] = technician_id
    closes = (
        action == WorkItemAction.REJECT
        and cat.lifecycle_for(record).category(target) == StatusCategory.CLOSED
    )
    if closes:  # every closed record says why it closed (the coordinator, 2026-12-11)
        changes["closure_code"] = REJECTED_BY_APPROVAL
    old_code = record.closure_code
    updated = await _update(session, record, record.version, changes)
    extra = [Change("approval_status", old_approval, approval_status)]
    if closes:
        extra.append(Change("closure_code", old_code, REJECTED_BY_APPROVAL))
    if assigning:
        extra.append(
            Change(
                "technician_id",
                None if old_technician is None else str(old_technician),
                None if technician_id is None else str(technician_id),
            )
        )
    await _record_status(
        session, before, updated, action, source=source, reason=None, automatic=False, extra=extra
    )
    if not assigning:
        return updated
    await record_event(
        session,
        WorkItemAssigned(
            work_item_id=updated.id,
            type=updated.type,
            display_id=updated.display_id,
            status=updated.status,
            status_category=updated.status_category,
            group_id=updated.group_id,
            technician_id=updated.technician_id,
            audience_before=audience,
        ),
        aggregate_id=updated.id,
        aggregate_version=updated.version,
    )
    move = (
        after_assignment(
            cat.lifecycle_for(updated),
            updated.status,
            had_technician=False,
            has_technician=True,
        )
        if cat.auto_status_on_assign
        else None
    )
    if move is None:
        return updated
    before = _snapshot(updated, STAMP_FIELDS)
    moved = await _status_change(
        session,
        wtype,
        updated,
        move,
        target=cat.lifecycle_for(updated).target(updated.status, move, before_cancel=None),
        reason_code=None,
        reason_text=None,
    )
    updated = await _update(session, updated, updated.version, moved)
    await _record_status(session, before, updated, move, source=source, reason=None, automatic=True)
    return updated


def requester_action(rule: str, action: WorkItemAction) -> str:
    """What the requester did, as history words it: a reply that reopened or resumed."""
    if rule == REQUESTER_REPLY:
        return f"{rule}_reopened" if action == WorkItemAction.REOPEN else f"{rule}_resumed"
    return rule


async def on_requester_reply(  # noqa: PLR0913 - the reply and its context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record: WorkItem,
    *,
    body: str,
    source: Source,
    holders: PermissionHolders,
) -> WorkItem | None:
    """What a requester's public reply does to the record (REQ-INC-051, REQ-INC-098).

    Waiting on them: back to in progress where the status says so. Resolved or closed: within
    the reopen window it reopens; after it a new record follows this one, which is returned so
    the requester can be told its ID.
    """
    cat = await config.load(session, wtype)
    category = StatusCategory(record.status_category)
    allowed = set(cat.lifecycle_for(record).actions_from(record.status))
    if category == StatusCategory.PAUSED:
        status = next((s for s in cat.statuses if s.code == record.status), None)
        resumes = status is not None and status.resume_on_requester_reply
        if resumes and WorkItemAction.RESUME in allowed:
            await system_move(session, wtype, cat, record, WorkItemAction.RESUME, source=source)
        return None
    if category not in {StatusCategory.RESOLVED, StatusCategory.CLOSED}:
        return None
    done_at = record.closed_at if category == StatusCategory.CLOSED else record.resolved_at
    if within_reopen_window(done_at, datetime.now(UTC), cat.closure.reopen_window_days):
        if WorkItemAction.REOPEN in allowed:
            await system_move(session, wtype, cat, record, WorkItemAction.REOPEN, source=source)
        return None
    return await _follow_up(
        session, subject, wtype, record, body=body, source=source, holders=holders
    )


async def _follow_up(  # noqa: PLR0913 - the reply and its context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record: WorkItem,
    *,
    body: str,
    source: Source,
    holders: PermissionHolders,
) -> WorkItem | None:
    """A new record from a late reply, following the old one (REQ-INC-098 AC2).

    It keeps the old record's requester, subject, site, department and category; the reply is
    its description. When the new record cannot be created (a template that requires more),
    the reply stays on the closed record and its history says so.
    """
    values = {
        "subject": record.subject,
        "description": body,
        "requester_id": record.requester_id,
        "on_behalf_of_id": record.on_behalf_of_id,
        "site_id": record.site_id,
        "department_id": record.department_id,
        "category_id": record.category_id,
    }
    try:
        async with session.begin_nested():
            created = await create(session, subject, wtype, values, source=source, holders=holders)
            follow = await _update(
                session, created.record, created.record.version, {"follows_id": record.id}
            )
            # WP-020e: the follow-up is also a `follows` link, shown on both records. Imported
            # here because the parts service builds on this one.
            from app.modules.work_items.service import parts  # noqa: PLC0415

            await parts.add_follows(session, follow, record, source=source)
    except (ValidationFailed, PermissionDenied, Conflict):
        await record_changes(
            session,
            record_type=RECORD_TYPE,
            record_id=record.id,
            version=record.version,
            kind="child_changed",
            changes=[Change("follow_up_not_created", None, new=True)],
            source=source,
        )
        return None
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=record.id,
        version=record.version,
        kind="child_added",
        changes=[Change("followed_by", None, follow.display_id)],
        source=source,
    )
    return follow


# --- assignment -----------------------------------------------------------------------------------


async def _assign(  # noqa: PLR0913, C901, PLR0912, PLR0915 - one assignment, every rule in order
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record: WorkItem,
    *,
    expected_version: int,
    group_id: uuid.UUID | None,
    technician_id: uuid.UUID | None,
    reason_code: str | None,
    reason_text: str | None,
    confirm_lose_access: bool,
    keep_following: bool | None = None,
    source: Source,
    holders: PermissionHolders,
) -> WorkItemView:
    if _closed(record):
        raise Conflict(code="record_closed", params={"status": record.status})
    cat = await config.load(session, wtype)
    text = (reason_text or "").strip() or None
    problems = await _check_assignment(
        session, subject, wtype, holders, group_id=group_id, technician_id=technician_id
    )
    moving_groups = record.group_id is not None and group_id != record.group_id
    if moving_groups:
        codes = cat.reason_codes(ReasonList.REASSIGN)
        if reason_code is None:
            problems.append(("reason_code", "required"))
        elif reason_code not in codes:
            problems.append(("reason_code", "invalid_choice"))
        elif reason_code == "other" and text is None:
            problems.append(("reason_text", "required"))
    elif reason_code is not None and reason_code not in cat.reason_codes(ReasonList.REASSIGN):
        problems.append(("reason_code", "invalid_choice"))
    if text is not None and len(text) > PRIORITY_REASON_MAX:
        problems.append(("reason_text", "value_too_long"))
    problems += await templates.emptied_required(
        session,
        record.template_id,
        {"group_id": record.group_id, "technician_id": record.technician_id},
        {"group_id": group_id, "technician_id": technician_id},
    )
    if problems:
        raise _errors(problems)
    if (group_id, technician_id) == (record.group_id, record.technician_id):
        if record.version != expected_version:
            raise await _conflict(session, _stale(record, expected_version), record.id)
        return await _view(session, subject, wtype, record)
    owner_before = record.technician_id
    had_technician = record.technician_id is not None
    was_assigned = record.group_id is not None or had_technician
    columns: dict[str, Any] = {"group_id": group_id, "technician_id": technician_id}
    # Rules see the assignment as an edit; a move to a new group with nobody named may then
    # be auto-assigned inside that group (REQ-RUL-001, REQ-ASG-001).
    moved_to = group_id if group_id is not None and group_id != record.group_id else None
    automated = await _rules_on_edit(
        session,
        wtype,
        record,
        columns,
        eligible=(lambda: _eligible(session, subject, wtype, holders))
        if moved_to is not None and technician_id is None
        else None,
    )
    technician_id = columns["technician_id"]
    if technician_id is not None and record.first_assigned_at is None:
        columns["first_assigned_at"] = _now()
    if was_assigned:
        columns["reassignment_count"] = record.reassignment_count + 1
    before = _snapshot(record, ("group_id", "technician_id", "reassignment_count"))
    audience_before = _audience(record)
    updated = await _update(session, record, expected_version, columns)
    reach = await _keep_in_reach(
        session,
        subject,
        wtype,
        updated,
        confirmed=confirm_lose_access,
        keep_following=keep_following,
    )
    handed_over = reach == LOST
    after = _snapshot(updated, ("group_id", "technician_id", "reassignment_count"))
    # What the rules or auto-assignment set has its own entries, with the rule named.
    chosen = {n: v for n, v in after.items() if n not in automated.values}
    changes = [Change(n, before[n], v) for n, v in chosen.items() if before[n] != v]
    if reason_code is not None:
        changes.append(Change("assignment_reason", None, reason_code))
    if handed_over:
        changes.append(Change("handed_over_out_of_reach", None, new=True))
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=updated.id,
        version=updated.version,
        kind="updated",
        changes=changes,
        source=source,
        reason=text,
    )
    await _record_automation(session, updated, automated)
    await record_event(
        session,
        WorkItemAssigned(
            work_item_id=updated.id,
            type=updated.type,
            display_id=updated.display_id,
            status=updated.status,
            status_category=updated.status_category,
            group_id=updated.group_id,
            technician_id=updated.technician_id,
            audience_before=audience_before,
        ),
        aggregate_id=updated.id,
        aggregate_version=updated.version,
    )
    if cat.auto_status_on_assign:
        move = after_assignment(
            cat.lifecycle_for(updated),
            updated.status,
            had_technician=had_technician,
            has_technician=technician_id is not None,
        )
        if move is not None:
            stamps = _snapshot(updated, STAMP_FIELDS)
            target = cat.lifecycle_for(updated).target(updated.status, move, before_cancel=None)
            status_columns = await _status_change(
                session, wtype, updated, move, target=target, reason_code=None, reason_text=None
            )
            updated = await _update(session, updated, updated.version, status_columns)
            await _record_status(
                session, stamps, updated, move, source=source, reason=None, automatic=True
            )
    await _follow_after_handover(session, subject, updated, reach, source)
    if wtype.record_roles and updated.technician_id != owner_before:
        # The owner role is the record's technician (a change's): a new owner joins a level
        # still waiting on that role, as any role's new holder does (QA P5-05).
        from app.modules.work_items.service import stage_approvals  # noqa: PLC0415 - import cycle

        await stage_approvals.join_new_holders(session, wtype, updated, source="owner_change")
    if handed_over:
        return await _handed_away(session, subject, wtype, updated)
    return await _view(session, subject, wtype, updated)


async def assign(  # noqa: PLR0913 - the assignment and its context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    *,
    expected_version: int,
    group_id: uuid.UUID | None,
    technician_id: uuid.UUID | None,
    reason_code: str | None,
    reason_text: str | None,
    confirm_lose_access: bool,
    keep_following: bool | None = None,
    source: Source,
    holders: PermissionHolders,
) -> WorkItemView:
    """Set group and technician (REQ-INC-053/055); a hand-over needs confirmation (D-053, D-068)."""
    record = await _for_action(session, subject, wtype, "assign", record_id)
    return await _assign(
        session,
        subject,
        wtype,
        record,
        expected_version=expected_version,
        group_id=group_id,
        technician_id=technician_id,
        reason_code=reason_code,
        reason_text=reason_text,
        confirm_lose_access=confirm_lose_access,
        keep_following=keep_following,
        source=source,
        holders=holders,
    )


def _take_group(subject: Subject, record: WorkItem, group_id: uuid.UUID | None) -> uuid.UUID | None:
    """The group a take lands in: the record's, else the chosen one, else the user's only one."""
    if record.group_id is not None:
        return record.group_id
    mine = subject.group_ids
    if group_id is not None:
        if group_id not in mine:
            raise _errors([("group_id", "group_not_yours")])
        return group_id
    if len(mine) == 1:
        return next(iter(mine))
    if len(mine) > 1:
        raise _errors([("group_id", "group_required")])
    return None


async def take(  # noqa: PLR0913 - the record and its context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    *,
    expected_version: int,
    group_id: uuid.UUID | None,
    source: Source,
    holders: PermissionHolders,
) -> WorkItemView:
    """Become the technician (REQ-INC-054); sets the group when only one of yours can apply.

    A release has no technician to become: Take makes you its Take role (REQ-REL-057 AC2).
    """
    if wtype.code is WorkItemTypeCode.RELEASE:
        await take_role(
            session,
            subject,
            wtype,
            record_id,
            expected_version=expected_version,
            source=source,
            holders=holders,
        )
        return await get(session, subject, wtype, record_id)
    record = await _for_action(session, subject, wtype, "take", record_id)
    if record.version != expected_version:
        raise await _conflict(session, _stale(record, expected_version), record.id)
    if record.technician_id == subject.user_id:
        raise Conflict(code="already_yours")
    if record.technician_id is not None:
        names = await user_names(session, [str(record.technician_id)])
        raise Conflict(
            code="already_taken", params={"taken_by": names.get(str(record.technician_id), "")}
        )
    return await _assign(
        session,
        subject,
        wtype,
        record,
        expected_version=expected_version,
        group_id=_take_group(subject, record, group_id),
        technician_id=subject.user_id,
        reason_code=None,
        reason_text=None,
        confirm_lose_access=False,
        source=source,
        holders=holders,
    )


# --- due dates set by hand (REQ-SLA-028, REQ-INC-012, D-115 D11) -------------------------------


async def set_due_date(  # noqa: PLR0913 - the record, the change and its context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    *,
    kind: str,
    due_at: datetime | None,
    reason: str,
    expected_version: int,
    source: Source,
) -> WorkItemView:
    """Set a target's due date by hand, or clear it (`due_at` None); always with a reason.

    The date then stays through priority and policy changes until cleared; clearing
    recalculates it from the record's SLA (REQ-SLA-028 AC1, AC2).
    """
    record = await _for_action(session, subject, wtype, "edit_due_dates", record_id)
    if record.version != expected_version:
        raise await _conflict(session, _stale(record, expected_version), record.id)
    if not sla_glue.has_sla(record) or kind not in sla_glue.DUE_COLUMNS:
        raise NotFound(code="sla_target_not_found", params={"kind": kind})
    now = _now()
    problems: list[tuple[str, str]] = []
    if not reason.strip():
        problems.append(("reason", "required"))
    if due_at is not None and due_at <= now:
        problems.append(("due_at", "due_in_past"))
    if problems:
        raise _errors(problems)
    updated = await apply_due_date(
        session,
        record,
        kind=kind,
        due_at=due_at,
        reason=reason.strip(),
        actor=subject.user_id,
        expected_version=expected_version,
        source=source,
    )
    return await _view(session, subject, wtype, updated)


async def apply_due_date(  # noqa: PLR0913 - the record, the change and its context, explicit
    session: AsyncSession,
    record: WorkItem,
    *,
    kind: str,
    due_at: datetime | None,
    reason: str,
    actor: uuid.UUID,
    expected_version: int,
    source: Source,
    extra: Sequence[Change] = (),
) -> WorkItem:
    """Set a due date in sla and on the record, with its history line and event.

    The caller has checked who may (a person's edit, REQ-SLA-028) or why (a merge taking the
    strictest date, REQ-SLA-030 AC2); `reason` is the history's reason.
    """
    now = _now()
    audience_before = _audience(record)
    columns = await sla_glue.set_due(
        session, record, kind, due_at, reason=reason, now=now, actor=actor
    )
    change = sla_glue.due_change(record, kind, columns)
    changed = {k: v for k, v in columns.items() if getattr(record, k) != v}
    try:
        updated = await WorkItemRepository(session).update(
            record.id, expected_version=expected_version, changes=changed
        )
    except Conflict as error:
        raise await _conflict(session, error, record.id) from error
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=updated.id,
        version=updated.version,
        kind="updated",
        changes=[change, *extra],
        source=source,
        reason=reason,
    )
    await record_event(
        session,
        WorkItemUpdated(
            work_item_id=updated.id,
            type=updated.type,
            display_id=updated.display_id,
            status=updated.status,
            status_category=updated.status_category,
            changed_fields=sorted({change.field, *changed}),
            audience_before=audience_before,
        ),
        aggregate_id=updated.id,
        aggregate_version=updated.version,
    )
    return updated


async def reapply_sla(
    session: AsyncSession, record_id: uuid.UUID, *, actor: uuid.UUID, now: datetime
) -> bool:
    """Re-apply the record's policy at its current version (sla's `ReapplyHook`, REQ-SLA-031).

    The record row first, then its clocks (one lock order). Closed, trashed or gone: False,
    counted as skipped by the job. Otherwise one history entry from source "sla": the version
    moved to and whatever due dates and states moved with it.
    """
    await sla_glue.lock_record(session, record_id)
    record = await session.scalar(select(WorkItem).where(WorkItem.id == record_id))
    if (
        record is None
        or record.deleted_at is not None
        or not sla_glue.has_sla(record)
        or StatusCategory(record.status_category) in FINAL_CATEGORIES
    ):
        return False
    old = (await sla_glue.record_view(session, record)).policy_version
    seen = sla_glue.snapshot(record)
    stamp = await sla.on_change(
        session, record.type, record.id, seen, seen, now=now, actor=actor, reapply=True
    )
    new = (await sla_glue.record_view(session, record)).policy_version
    changed = {k: v for k, v in stamp.columns().items() if getattr(record, k) != v}
    lines = [
        Change(k, sla_glue.plain(getattr(record, k)), sla_glue.plain(v)) for k, v in changed.items()
    ]
    lines.append(Change(POLICY_VERSION_FIELD, old, new))
    audience_before = _audience(record)
    updated = (
        await WorkItemRepository(session).update(
            record.id, expected_version=record.version, changes=changed
        )
        if changed
        else record
    )
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=updated.id,
        version=updated.version,
        kind="updated",
        changes=lines,
        source="sla",
    )
    await record_event(
        session,
        WorkItemUpdated(
            work_item_id=updated.id,
            type=updated.type,
            display_id=updated.display_id,
            status=updated.status,
            status_category=updated.status_category,
            changed_fields=sorted({line.field for line in lines}),
            audience_before=audience_before,
        ),
        aggregate_id=updated.id,
        aggregate_version=updated.version,
    )
    return True


POLICY_VERSION_FIELD = "sla_policy_version"  # REQ-SLA-031: the history line of a re-apply


async def sla_fired(
    session: AsyncSession,
    record_id: uuid.UUID,
    columns: Mapping[str, Any],
    fired: Sequence[Any],
    *,
    now: datetime,
) -> None:
    """The SLA waker fired on this record: stamp it, with history from source "sla".

    A warning or breach changes the record's SLA state columns; each escalation level that ran
    is a history line of its own (REQ-SLA-022 AC1). The change event turns every open list and
    record live (REQ-SLA-019 AC1). The record row is already locked (sla's `LockHook`).
    """
    del now
    record = await session.scalar(select(WorkItem).where(WorkItem.id == record_id))
    if record is None or record.deleted_at is not None:
        return  # gone or in the trash: sla's `record_state` normally keeps it from here
    changed = {k: v for k, v in columns.items() if getattr(record, k) != v}
    lines = sla_glue.fired_changes(record, changed, list(fired))
    if not lines:
        return
    audience_before = _audience(record)
    updated = await WorkItemRepository(session).update(
        record.id, expected_version=record.version, changes=changed
    )
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=updated.id,
        version=updated.version,
        kind="updated",
        changes=lines,
        source="sla",
    )
    await record_event(
        session,
        WorkItemUpdated(
            work_item_id=updated.id,
            type=updated.type,
            display_id=updated.display_id,
            status=updated.status,
            status_category=updated.status_category,
            changed_fields=sorted({line.field for line in lines}),
            audience_before=audience_before,
        ),
        aggregate_id=updated.id,
        aggregate_version=updated.version,
    )


@dataclass(frozen=True, slots=True)
class SlaPanel:
    """The record's SLA panel (REQ-SLA-038).

    sla's view, the names it shows, and whether the reader may set due dates by hand.
    """

    sla: sla_glue.SlaRecordView
    names: Mapping[str, str]
    may_set_due_dates: bool


async def sla_panel(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record_id: uuid.UUID
) -> SlaPanel:
    """The SLA of one record the subject may see (else 404)."""
    record = await _visible(session, subject, wtype, record_id)
    view = await sla_glue.record_view(session, record)
    people = sorted({str(t.manual_by) for t in view.targets if t.manual_by})
    refused = await _reason_for(session, subject, wtype, "edit_due_dates", record.id)
    return SlaPanel(
        sla=view,
        names=await user_names(session, people) if people else {},
        may_set_due_dates=refused is None and sla_glue.has_sla(record) and not _closed(record),
    )


# --- trash ----------------------------------------------------------------------------------------


async def remove(  # noqa: PLR0913 - the record, its version and the source, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> None:
    """Move to the trash (REQ-WI-020)."""
    record = await _for_action(session, subject, wtype, "delete", record_id)
    try:
        deleted = await WorkItemRepository(session).soft_delete(
            record.id, expected_version=expected_version
        )
    except Conflict as error:
        raise await _conflict(session, error, record.id) from error
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=record.id,
        version=deleted.version,
        kind="deleted",
        changes=[],
        source=source,
    )
    await record_event(
        session,
        WorkItemDeleted(
            work_item_id=record.id,
            type=record.type,
            display_id=record.display_id,
            status=record.status,
            status_category=record.status_category,
        ),
        aggregate_id=record.id,
        aggregate_version=deleted.version,
    )


async def restore(  # noqa: PLR0913 - the record, its version and the source, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> WorkItemView:
    """Take out of the trash, exactly as it was."""
    if not subject.holds(wtype.permission("delete")):
        raise _not_found(wtype)
    record = await session.scalar(
        staff_rows(subject, wtype, trash=True, permission="delete").where(WorkItem.id == record_id)
    )
    if record is None:
        raise _not_found(wtype)
    if record.version != expected_version:
        raise await _conflict(session, _stale(record, expected_version), record.id)
    now = _now()
    record.deleted_at = None
    record.restored_at = now  # the latest restore; the history keeps each (Haider, 2026-11-10)
    record.version += 1
    record.updated_at = now
    record.updated_by = subject.user_id
    await session.flush()
    # The clock kept running in the trash: the restore says where each target stands, and
    # whatever fell due meanwhile fires now rather than at the next sweep.
    standing = await sla.open_clocks(session, record.id, now=now)
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=record.id,
        version=record.version,
        kind="restored",
        changes=[
            Change("sla_on_restore", None, f"{c.kind}:{c.state}:{c.seconds}") for c in standing
        ],
        source=source,
    )
    await record_event(
        session,
        WorkItemRestored(
            work_item_id=record.id,
            type=record.type,
            display_id=record.display_id,
            status=record.status,
            status_category=record.status_category,
        ),
        aggregate_id=record.id,
        aggregate_version=record.version,
    )
    if any(c.state == "overdue" for c in standing):
        await sla.fire(session, record.id, now=now)
        await session.refresh(record)
    return await _view(session, subject, wtype, record)


# --- for the conversation service (service/conversations.py) -----------------------------------

visible_record = _visible
record_for_action = _for_action
action_refused = _reason_for  # None when allowed, else why (WP-047a S2b: REQ-SR-042 AC2)
holders_of = _holders_of


async def record_copied_from(
    session: AsyncSession, record: WorkItem, original: WorkItem, *, source: Source
) -> None:
    """A copy's history names its source (REQ-CHG-003 AC2)."""
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=record.id,
        version=record.version,
        kind="updated",
        changes=[Change("copied_from", None, original.display_id)],
        source=source,
    )


async def save_detail_change(  # noqa: PLR0913 - the save and its history, explicit
    session: AsyncSession,
    record: WorkItem,
    expected_version: int,
    changes: Sequence[Change],
    *,
    source: Source,
    reason: str | None = None,
) -> WorkItem:
    """A change to a type's own fields made by another service (the freeze override, WP-045c).

    A new version of the record (If-Match), its history line and the update event, as a
    details save makes them, so open screens update live (rule 5c).
    """
    audience = _audience(record)
    updated = await _update(session, record, expected_version, {})
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=updated.id,
        version=updated.version,
        kind="updated",
        changes=list(changes),
        source=source,
        reason=reason,
    )
    await record_event(
        session,
        WorkItemUpdated(
            work_item_id=updated.id,
            type=updated.type,
            display_id=updated.display_id,
            status=updated.status,
            status_category=updated.status_category,
            changed_fields=sorted({c.field for c in changes}),
            audience_before=audience,
        ),
        aggregate_id=updated.id,
        aggregate_version=updated.version,
    )
    return updated


async def change_list_facts(
    session: AsyncSession, ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, tuple[str | None, str | None]]:
    """Each listed change's type and its effective risk (chosen, else assessed)."""
    rows = await session.execute(
        select(
            WorkItemChangeDetails.work_item_id,
            WorkItemChangeDetails.change_type,
            WorkItemChangeDetails.risk_chosen,
            WorkItemChangeDetails.risk,
        ).where(WorkItemChangeDetails.work_item_id.in_(list(ids)))
    )
    return {r.work_item_id: (r.change_type, r.risk_chosen or r.risk) for r in rows}


@dataclass(frozen=True)
class ReleaseListFacts:
    """A listed release's own columns (REQ-REL-055): type, version, schedule, people, tasks."""

    release_type: str | None
    release_version: str | None
    scheduled_end: datetime | None
    release_manager_id: uuid.UUID | None
    release_engineer_id: uuid.UUID | None
    tasks_done: int
    tasks_total: int


async def release_list_facts(
    session: AsyncSession, ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, ReleaseListFacts]:
    """Each listed release's columns, in three reads for the page (never one per row).

    Its manager and engineer are its role holders when one person holds them, else its fields
    (both are kept equal; read both until they are one).
    """
    if not ids:
        return {}
    wanted = list(ids)
    details = {
        r.work_item_id: r
        for r in await session.scalars(
            select(WorkItemReleaseDetails).where(WorkItemReleaseDetails.work_item_id.in_(wanted))
        )
    }
    holders: dict[tuple[uuid.UUID, str], list[uuid.UUID]] = {}
    for holder in await session.scalars(
        select(WorkItemRoleHolder).where(
            WorkItemRoleHolder.work_item_id.in_(wanted),
            WorkItemRoleHolder.role.in_(tuple(release_rules.PEOPLE_ROLES)),
            WorkItemRoleHolder.user_id.is_not(None),
        )
    ):
        if holder.user_id is not None:  # a group holder names nobody on the row
            holders.setdefault((holder.work_item_id, holder.role), []).append(holder.user_id)
    counted = {
        item: (int(done), int(total))
        for item, done, total in await session.execute(
            select(
                WorkItemTask.work_item_id,
                func.count().filter(WorkItemTask.status == TaskStatus.DONE.value),
                func.count(),
            )
            .where(
                WorkItemTask.work_item_id.in_(wanted),
                WorkItemTask.deleted_at.is_(None),
                WorkItemTask.status != TaskStatus.CANCELED.value,
            )
            .group_by(WorkItemTask.work_item_id)
        )
    }

    def person(item: uuid.UUID, role: str, field_value: uuid.UUID | None) -> uuid.UUID | None:
        held = holders.get((item, role), [])
        return held[0] if len(held) == 1 else field_value

    found: dict[uuid.UUID, ReleaseListFacts] = {}
    for item in wanted:
        row = details.get(item)
        done, total = counted.get(item, (0, 0))
        found[item] = ReleaseListFacts(
            release_type=row.release_type if row else None,
            release_version=row.release_version if row else None,
            scheduled_end=row.scheduled_end if row else None,
            release_manager_id=person(
                item, "release_manager", row.release_manager_id if row else None
            ),
            release_engineer_id=person(
                item, "release_engineer", row.release_engineer_id if row else None
            ),
            tasks_done=done,
            tasks_total=total,
        )
    return found


may = _may
is_closed = _closed
audience_of = _audience
now = _now
field_errors = _errors
not_found = _not_found


async def update_columns(
    session: AsyncSession, record: WorkItem, expected_version: int, changes: Mapping[str, Any]
) -> WorkItem:
    """Versioned update of a work item's columns (409 explains who changed what)."""
    return await _update(session, record, expected_version, changes)


def stale(current_version: int, expected_version: int) -> Conflict:
    """409 version_conflict for a child record (a conversation entry)."""
    return Conflict(
        code="version_conflict",
        params={"expected_version": expected_version, "current_version": current_version},
    )


# --- automated changes (triggers, a move's "after" actions; WP-029 part 2) ------------------------


async def automated_update(  # noqa: PLR0913 - the record, the values and who makes them, explicit
    session: AsyncSession,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    ref: Mapping[str, Any],
    cause_id: uuid.UUID,
    source: Source = "rule",
) -> list[str]:
    """Set fields as a trigger, through the same save path (REQ-RUL-009, 010).

    Business rules run again and the matrix follows impact and urgency; history names the
    trigger (source `rule`; an SLA escalation level passes `sla`), and the event carries the
    trigger's run as its cause so the loop guard sees the chain. Returns the fields that changed
    (empty: nothing to change).
    """
    record = await session.scalar(_rows(wtype).where(WorkItem.id == record_id).with_for_update())
    if record is None:
        raise _not_found(wtype)
    if _closed(record):
        raise Conflict(code="record_closed", params={"status": record.status})
    columns = await _automated_columns(session, wtype, record, values)
    if not columns:
        return []
    automated = await _rules_on_edit(session, wtype, record, columns)
    if "priority" in columns:
        columns["priority_source"] = PrioritySource.RULE
    elif {"impact", "urgency"} & set(columns) and record.priority_source != PrioritySource.MANUAL:
        cat = await config.load(session, wtype)
        computed = compute_priority(
            columns.get("impact", record.impact),
            columns.get("urgency", record.urgency),
            cat.matrix,
            cat.default_priority,
        )
        columns |= {"priority": computed.priority, "priority_source": computed.source}
    before = _snapshot(record)
    audience_before = _audience(record)
    updated = await _update(session, record, record.version, columns)
    after = _snapshot(updated)
    after |= {name: None for name in before if name not in after}
    before |= {name: None for name in after if name not in before}
    changed = [n for n in after if before[n] != after[n]]
    # What the business rules then set has its own entries naming each rule.
    mine = [Change(n, before[n], after[n]) for n in changed if n not in automated.values]
    if mine:
        await record_changes(
            session,
            record_type=RECORD_TYPE,
            record_id=updated.id,
            version=updated.version,
            kind="updated",
            changes=mine,
            source=source,
            automation_ref=dict(ref),
        )
        await tell_unavailable(session, updated, ref)
    await _record_automation(session, updated, automated)
    await record_event(
        session,
        WorkItemUpdated(
            work_item_id=updated.id,
            type=updated.type,
            display_id=updated.display_id,
            status=updated.status,
            status_category=updated.status_category,
            changed_fields=changed,
            audience_before=audience_before,
        ),
        aggregate_id=updated.id,
        aggregate_version=updated.version,
        causation_id=cause_id,
    )
    return changed


async def _automated_columns(
    session: AsyncSession, wtype: WorkItemType, record: WorkItem, values: Mapping[str, Any]
) -> dict[str, Any]:
    """A trigger's values as typed columns, only those that differ from the record."""
    columns: dict[str, Any] = {}
    custom = dict(record.custom or {})
    for name, value in values.items():
        if name.startswith("custom."):
            custom[name.removeprefix("custom.")] = value
        elif name in _REFERENCE_INPUTS or name in {"group_id", "technician_id"}:
            columns[name] = uuid.UUID(str(value)) if value else None
        else:
            columns[name] = value
    columns = {n: v for n, v in columns.items() if getattr(record, n) != v}
    cleaned_custom = {k: v for k, v in custom.items() if v is not None}
    if cleaned_custom != (record.custom or {}):
        columns.update(await _custom_columns(session, wtype, cleaned_custom, record.id))
    return columns


async def automation_record(
    session: AsyncSession, wtype: WorkItemType, record_id: uuid.UUID
) -> WorkItem:
    """The record an automation acts on (not in the trash), or 404."""
    record: WorkItem | None = await session.scalar(_rows(wtype).where(WorkItem.id == record_id))
    if record is None:
        raise _not_found(wtype)
    return record


async def automation_facts(
    session: AsyncSession, wtype: WorkItemType, record_id: uuid.UUID
) -> dict[str, Any] | None:
    """A record's current values as triggers see them (None: gone or in the trash)."""
    record = await session.scalar(_rows(wtype).where(WorkItem.id == record_id))
    if record is None:
        return None
    return {
        **_snapshot(record),
        "status": record.status,
        "status_category": record.status_category,
        "stage": record.stage,  # WP-058b S3: a staged record's stage (stage_entered triggers)
        **await automation.requester_facts(session, record.requester_id),
    }


async def automation_log(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record_id: uuid.UUID
) -> list[Any]:
    """What automation did on a record (triggers' outcomes, loop stops), for whoever may see it."""
    await _visible(session, subject, wtype, record_id)
    return list(await record_runs(session, record_id))


async def apply_sla_from_creation(
    session: AsyncSession,
    record_id: uuid.UUID,
    *,
    now: datetime,
    created_by: uuid.UUID | None = None,
) -> bool:
    """Give a record that never had an SLA its SLA from its creation; False when it had one.

    Idempotent: a record with any SLA (applied, even a policy with no target for it) is left
    as it is, so the same SLA is never applied twice. The record's columns change through the
    repository with field history (source `api`), the change event and an audit entry, like
    every save; nothing else of the record changes. The caller audits it, as routes do
    (`<type>.sla_applied_from_creation`). See `sla_glue.replay_from_creation`.
    """
    record = await session.scalar(
        select(WorkItem)
        .where(WorkItem.id == record_id, WorkItem.deleted_at.is_(None))
        .with_for_update()
    )
    if record is None or not sla_glue.has_sla(record):
        return False
    if created_by is not None and record.created_by != created_by:
        return False  # only the caller's own records (the seed's, never a person's)
    shown = await sla_glue.record_view(session, record)
    if shown.policy_id is not None or shown.applied_at is not None or shown.targets:
        return False
    columns = await sla_glue.replay_from_creation(session, record, now=now)
    changed = {k: v for k, v in columns.items() if getattr(record, k) != v}
    if not changed:
        return False
    audience_before = _audience(record)
    lines = [
        Change(k, sla_glue.plain(getattr(record, k)), sla_glue.plain(v)) for k, v in changed.items()
    ]
    updated = await WorkItemRepository(session).update(
        record.id, expected_version=record.version, changes=changed
    )
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=updated.id,
        version=updated.version,
        kind="updated",
        changes=lines,
        source="api",
    )
    await record_event(
        session,
        WorkItemUpdated(
            work_item_id=updated.id,
            type=updated.type,
            display_id=updated.display_id,
            status=updated.status,
            status_category=updated.status_category,
            changed_fields=sorted(changed),
            audience_before=audience_before,
        ),
        aggregate_id=updated.id,
        aggregate_version=updated.version,
    )
    return True


async def answers_completed(  # noqa: PLR0913 - the request, its answers and their context, explicit
    session: AsyncSession,
    subject: Subject,
    record: WorkItem,
    answers: Mapping[str, Any],
    *,
    expected_version: int,
    source: Source,
    holders: PermissionHolders,
) -> WorkItem:
    """The missing answers of a request made from mail; then it is submitted (WP-047a S4).

    REQ-SR-017 AC2/AC3: only a request waiting for answers (`awaiting_answers`), only by its
    requester or the person it is for. The answers are checked as the requester's (every required
    one now, as on the portal form). Then the request is submitted as any other: its approval
    status and first status from the item, and its approval stage or fulfilment plan
    (`approval_stage.after_submission`). One versioned save for the answers, then the move.
    """
    if record.approval_status != ApprovalStatus.AWAITING_ANSWERS.value:
        raise Conflict(code="request_not_awaiting_answers")
    if subject.user_id not in {record.requester_id, record.on_behalf_of_id}:
        raise PermissionDenied(params={"permission": "requests.create", "reason": "not_requester"})
    if record.catalog_item_id is None:  # pragma: no cover - awaiting answers implies an item
        raise Conflict(code="request_not_awaiting_answers")
    merged = {**dict(record.answers or {}), **dict(answers)}
    values = {
        "catalog_item_id": str(record.catalog_item_id),
        "answers": merged,
        "quantity": record.quantity,  # the item's form rules may read it (REQ-CAT-011)
    }
    item = await _request_item(session, subject, SERVICE_REQUEST, values)
    problems = [] if item is None else list(item.answer_problems)
    problems += await _person_answer_problems(session, item, values)
    # The requester's own drafts, or files already on this same request (lane B's rule 1).
    claimed, file_problems = await _file_answer_check(
        session, subject, item, values, on_record=record.id
    )
    problems += file_problems
    problems += await lookup_answer_problems(session, subject, item, values)
    if problems:
        raise await _value_errors(session, SERVICE_REQUEST, problems)
    await _claim_answer_files(session, subject, record.id, claimed)
    cat = await config.load(session, SERVICE_REQUEST)
    started = _started(item, cat)
    columns = {k: v for k, v in _item_columns(item, values).items() if k == "approval_status"}
    updated = await _update(
        session, record, expected_version, {"answers": ruled_answers(item, merged), **columns}
    )
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=updated.id,
        version=updated.version,
        kind="updated",
        changes=[
            *(
                Change(f"answers.{key}", None, _json(merged[key]))
                for key in sorted(set(merged) - set(record.answers or {}))
            ),
            Change(
                "approval_status",
                ApprovalStatus.AWAITING_ANSWERS.value,
                columns.get("approval_status"),
            ),
        ],
        source=source,
    )
    if started is not None and started.status != updated.status:
        updated = await set_status(
            session,
            SERVICE_REQUEST,
            updated,
            WorkItemAction.RESUME,
            target=started.status,
            expected_version=updated.version,
            source=source,
        )
    await approval_stage.after_submission(
        session, updated, item, source=source, holders=holders, wtype=SERVICE_REQUEST
    )
    return updated


# --- explain and test an assignment (REQ-ASG-015) ----------------------------------------------

TEST_INPUTS = frozenset({*RULE_INPUTS, "priority", "group_id", "technician_id"})


async def test_assignment(
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    values: Mapping[str, Any],
    *,
    holders: PermissionHolders,
) -> automation.AutomationTest:
    """What creating a record with these values would route and assign (AC2); nothing saved.

    For automation admins (`automation.manage` or the type's area right). The sample's fields
    are the ones rules and routing read; the same `automate` steps run through the live
    functions, with no record, history, turn, event or log row written.
    """
    if not may_manage_automation(subject, wtype.code.value):
        raise PermissionDenied(code="permission_denied", params={})
    unknown = [n for n in values if n not in TEST_INPUTS and not n.startswith("custom.")]
    if unknown:
        raise field_errors([(f"values.{n}", "assignment_test_field_unknown") for n in unknown])
    cat = await config.load(session, wtype)
    initial = _initial(cat, {})
    requester = values.get("requester_id")
    entered = {
        **{name: _json(values.get(name)) for name in RULE_INPUTS},
        **{n: v for n, v in values.items() if n.startswith("custom.")},
        "group_id": _json(values.get("group_id")),
        "technician_id": _json(values.get("technician_id")),
        "priority": values.get("priority"),
        "status": initial,
        "status_category": cat.lifecycle.category(initial),
        **(
            await automation.requester_facts(session, uuid.UUID(str(requester)))
            if requester
            else {}
        ),
    }
    return await automation.test_automation(
        session, wtype, entered, eligible=lambda: _eligible(session, subject, wtype, holders)
    )
