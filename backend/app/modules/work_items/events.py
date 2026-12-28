"""Event contracts published by the work_items module (WP-020; docs/architecture/events.md).

Payloads carry IDs, codes and changed field *names* only, never subjects or descriptions
(architecture.md §8.2). `audience_before` lists where the record was visible before the change
(group, site, technician, unassigned site queue), so live lists can drop a row that moved away
from a viewer's audience as well as add it where it arrived.
"""

import uuid
from datetime import datetime
from typing import ClassVar, Literal

from pydantic import BaseModel, Field

from app.shared.events import DomainEvent


class Audience(BaseModel):
    """Where a record was visible: its group, site, people and whether it was unassigned."""

    group_id: uuid.UUID | None = None
    site_id: uuid.UUID | None = None
    technician_id: uuid.UUID | None = None
    unassigned: bool = False


class _WorkItemEvent(DomainEvent):
    aggregate_type: ClassVar[str] = "work_item"

    work_item_id: uuid.UUID
    type: str
    display_id: str
    status: str
    status_category: str


class WorkItemCreated(_WorkItemEvent):
    """A new work item was saved."""

    event_type: ClassVar[str] = "work_items.work_item.created"
    schema_version: ClassVar[int] = 1

    # Who it was assigned to on creation (notifications tell them; WP-023). Additive: older
    # events have none.
    technician_id: uuid.UUID | None = None


class WorkItemUpdated(_WorkItemEvent):
    """Fields changed (names only)."""

    event_type: ClassVar[str] = "work_items.work_item.updated"
    schema_version: ClassVar[int] = 1

    changed_fields: list[str]
    audience_before: Audience


class WorkItemStatusChanged(_WorkItemEvent):
    """A status action ran (by a person, or automatically after an assignment)."""

    event_type: ClassVar[str] = "work_items.work_item.status_changed"
    schema_version: ClassVar[int] = 1

    action: str
    from_status: str
    to_status: str
    automatic: bool = False


class ServiceRequestReadyToFulfil(_WorkItemEvent):
    """A request's last required task is done and nobody is on it (D-154, "E1 follows d").

    It is not fulfilled by itself; its group is told once, in the app, to assign someone.
    """

    event_type: ClassVar[str] = "work_items.service_request.ready_to_fulfil"
    schema_version: ClassVar[int] = 1

    group_id: uuid.UUID | None


class ServiceRequestWorkflowWaiting(DomainEvent):
    """A request's workflow began waiting at one node (WP-047a S5 follow-up; REQ-SR-053 AC1).

    One per started wait, each with its own event ID, so the notification engine's per-event
    idempotency tells the technician (or the group) once per wait (lane B's design). IDs and
    codes only: the node's ID never reaches a person, its wait kind is labelled.
    """

    event_type: ClassVar[str] = "work_items.service_request.workflow_waiting"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item"

    work_item_id: uuid.UUID
    instance_id: uuid.UUID
    node_id: str
    wait_kind: str  # field, date, task, approval or event (automation's WaitKind codes)


class WorkItemStageChanged(_WorkItemEvent):
    """A staged record entered another stage (ADR-041 §6), with the status move that did it.

    `stages_entered` lists every stage entered in order (an automatic advance from a completing
    status can pass through more than one); `entry_id` is the entry of the stage it is in now.
    """

    event_type: ClassVar[str] = "work_items.work_item.stage_changed"
    schema_version: ClassVar[int] = 1

    from_stage: str
    to_stage: str
    stages_entered: list[str]
    entry_id: uuid.UUID
    path: str
    automatic: bool = False


class WorkItemRolesChanged(_WorkItemEvent):
    """Who holds a named role on the record changed (WP-058a s4; REQ-REL-023).

    The holders before and after, as IDs, so the lists of both the old and the new holders
    refresh (lane B's review).
    """

    event_type: ClassVar[str] = "work_items.work_item.roles_changed"
    schema_version: ClassVar[int] = 1

    role: str
    users_before: list[uuid.UUID]
    users_after: list[uuid.UUID]
    groups_before: list[uuid.UUID]
    groups_after: list[uuid.UUID]


class WorkItemAssigned(_WorkItemEvent):
    """The group or technician changed (assign, reassign, take, unassign)."""

    event_type: ClassVar[str] = "work_items.work_item.assigned"
    schema_version: ClassVar[int] = 1

    group_id: uuid.UUID | None
    technician_id: uuid.UUID | None
    audience_before: Audience


class WorkItemDeleted(_WorkItemEvent):
    """Moved to the trash (soft delete)."""

    event_type: ClassVar[str] = "work_items.work_item.deleted"
    schema_version: ClassVar[int] = 1


class WorkItemRestored(_WorkItemEvent):
    """Taken back out of the trash."""

    event_type: ClassVar[str] = "work_items.work_item.restored"
    schema_version: ClassVar[int] = 1


class WorkItemSettingsChanged(DomainEvent):
    """A type's configuration changed (prefix, default priority, categories ...)."""

    event_type: ClassVar[str] = "work_items.settings.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item_settings"

    type: str
    changed_fields: list[str]


class WorkItemPortalSettingsChanged(DomainEvent):
    """The tenant's portal settings changed (WP-032 D8): open portals reload them live."""

    event_type: ClassVar[str] = "work_items.portal_settings.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item_portal_settings"

    changed_fields: list[str]


class WorkItemApprovalSettingsChanged(DomainEvent):
    """The tenant's approval settings changed (the D-146 chair): open settings pages reload."""

    event_type: ClassVar[str] = "work_items.approval_settings.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item_approval_settings"

    changed_fields: list[str]


class WorkItemSurveySettingsChanged(DomainEvent):
    """The tenant's survey settings changed (D-199): open settings pages reload. Names only."""

    event_type: ClassVar[str] = "work_items.survey_settings.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item_survey_settings"

    changed_fields: list[str]


class _ConversationEvent(DomainEvent):
    aggregate_type: ClassVar[str] = "work_item_conversation"

    work_item_id: uuid.UUID
    entry_id: uuid.UUID
    kind: str
    visibility: str


class WorkItemConversationAdded(_ConversationEvent):
    """A reply or note was saved (WP-020b). Notifications (WP-023) and email (WP-024) start here.

    `mentioned_ids` holds only people who may see the record (REQ-INC-063 AC2); `first_response`
    is true when this entry stamped the record's first response (REQ-INC-065).
    """

    event_type: ClassVar[str] = "work_items.conversation.added"
    schema_version: ClassVar[int] = 1

    delivery_state: str | None = None
    first_response: bool = False
    mentioned_ids: list[uuid.UUID] = Field(default_factory=list)
    # An automatic reply (an out-of-office): recorded, it moves nothing and notifies nobody
    # (REQ-INC-024 AC2; WP-024). Additive: older events read as False.
    automatic: bool = False


class WorkItemConversationVisibilityChanged(_ConversationEvent):
    """A note was made public or private (REQ-INC-061 AC3). `visibility` is the new one."""

    event_type: ClassVar[str] = "work_items.conversation.visibility_changed"
    schema_version: ClassVar[int] = 1

    from_visibility: str


class WorkItemConversationRedacted(_ConversationEvent):
    """An entry's text had a person's name taken out by their erasure (ADR-052 S2).

    The timeline refetches the entry; IDs only, never the text.
    """

    event_type: ClassVar[str] = "work_items.conversation.redacted"
    schema_version: ClassVar[int] = 1


class WorkItemConversationDeliveryChanged(_ConversationEvent):
    """A reply's e-mail moved: waiting, queued, retrying, sent or failed (REQ-INC-059).

    Raised when the notification engine learns how the e-mail to the requester went; the timeline
    refetches the entry (codes only, never an address or the server's text).
    """

    event_type: ClassVar[str] = "work_items.conversation.delivery_changed"
    schema_version: ClassVar[int] = 1

    delivery_state: str
    delivery_reason: str | None = None


class _FollowerEvent(DomainEvent):
    aggregate_type: ClassVar[str] = "work_item_follower"

    work_item_id: uuid.UUID
    user_id: uuid.UUID
    reason: str
    grants_access: bool


class WorkItemFollowerAdded(_FollowerEvent):
    """Someone follows the record now (REQ-INC-056/151)."""

    event_type: ClassVar[str] = "work_items.follower.added"
    schema_version: ClassVar[int] = 1


class WorkItemFollowerRemoved(_FollowerEvent):
    """Someone stopped following (themselves, or removed by someone allowed to)."""

    event_type: ClassVar[str] = "work_items.follower.removed"
    schema_version: ClassVar[int] = 1


class WorkItemMajorChanged(DomainEvent):
    """An incident was declared major, or its major status ended (WP-046b S4, REQ-INC-141).

    IDs and the flag only: never the reason (lane B). The notification engine tells the major
    incident team; lists and the record show the marker live.
    """

    event_type: ClassVar[str] = "work_items.major.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item"

    work_item_id: uuid.UUID
    major: bool


class WorkItemWorkflowNotice(DomainEvent):
    """A workflow's notify node tells people about the record (WP-048b S2, REQ-WF-022).

    The one notification engine sends it (work_items' record source maps it to
    `<type>.workflow_notice`): access checked at send time, personal preferences, the delivery
    log. The audience is resolved then; the texts are the node's own, per language.
    """

    event_type: ClassVar[str] = "work_items.workflow.notice"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item"

    record_id: uuid.UUID
    type: str
    instance_id: uuid.UUID
    audience: dict[str, list[str]]  # relatives, user_ids, group_ids
    subject: dict[str, str]
    body: dict[str, str]


class WorkItemManualNotice(DomainEvent):
    """A person tells chosen people about an incident by hand (REQ-NTF-025).

    Sent from a problem or a change to the technicians of its linked incidents: one notice on
    one of each person's own incidents, so the engine checks their access to that incident.
    The same engine as every notice: access and preferences at send time, the delivery log.
    """

    event_type: ClassVar[str] = "work_items.manual.notice"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item"

    record_id: uuid.UUID
    type: str
    recipient_ids: list[
        str
    ]  # SupportX users only, chosen from the sender's sets (never an address)
    subject: dict[str, str]
    body: dict[str, str]  # plain text per language (sanitised when sent)


class WorkItemReplyTemplatesChanged(DomainEvent):
    """A reply template was added, changed or removed (open composers reload the list)."""

    event_type: ClassVar[str] = "work_items.reply_templates.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item_reply_template"

    type: str
    template_id: uuid.UUID


class WorkItemViewChanged(DomainEvent):
    """A saved view was added, changed or removed (WP-020d; the view menus reload)."""

    event_type: ClassVar[str] = "work_items.view.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item_view"

    view_id: uuid.UUID
    type: str
    owner_id: uuid.UUID
    visibility: str


class WorkItemViewUnshared(DomainEvent):
    """A shared view went back to private (D-176).

    Its filter names a field some recipient may not see. IDs and codes only; the owner is told
    through the notification source of saved views.
    """

    event_type: ClassVar[str] = "work_items.view.unshared"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item_view"

    view_id: uuid.UUID
    type: str
    owner_id: uuid.UUID
    field_key: str
    reason: str  # "restricted_field" or "sealed_field"


class WorkItemListSettingsChanged(DomainEvent):
    """A user's columns, sort or page size of one view changed (their other windows follow)."""

    event_type: ClassVar[str] = "work_items.list_settings.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item_list_setting"

    user_id: uuid.UUID
    type: str
    view_key: str


class WorkItemCancellationRequested(DomainEvent):
    """A requester asked to cancel their record (WP-046b S5; REQ-INC-148 AC1).

    IDs only: the reason is the ask's own row, read by those who may decide.
    """

    event_type: ClassVar[str] = "work_items.cancellation_request.created"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item_cancellation_request"

    work_item_id: uuid.UUID
    type: str
    requested_by: uuid.UUID
    request_id: uuid.UUID
    deciders: str  # a `CancellationDeciders` code: who decides it


class WorkItemCancellationDecided(DomainEvent):
    """A requester's ask to cancel was approved, declined or withdrawn (its state code)."""

    event_type: ClassVar[str] = "work_items.cancellation_request.decided"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item_cancellation_request"

    work_item_id: uuid.UUID
    type: str
    state: str  # approved | declined | withdrawn
    requested_by: uuid.UUID


class WorkItemBulkJobProgressed(DomainEvent):
    """A bulk job started, finished a batch or ended (REQ-INC-120 AC3; counts only)."""

    event_type: ClassVar[str] = "work_items.bulk_job.progressed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item_bulk_job"

    job_id: uuid.UUID
    type: str
    requested_by: uuid.UUID | None
    status: str
    processed: int
    total: int


class WorkItemPartChanged(DomainEvent):
    """A task, worklog or link of a record was added, changed or removed (WP-020e).

    The record's screens refresh that part; IDs only, never the part's content.
    """

    event_type: ClassVar[str] = "work_items.part.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item"

    work_item_id: uuid.UUID
    part: Literal["task", "worklog", "link"]
    part_id: uuid.UUID
    change: Literal["added", "changed", "removed"]
    # Tasks only, additive (WP-048b, lane C's task node waits for "done"): the task's status
    # after the change, a code (open, in_progress, done, ...); None for other parts.
    task_status: str | None = None
    # Tasks only, additive (WP-047a S5, lane C's review): who owned it before this change took
    # it away, so their own task lists drop it live; None when the owner did not change.
    previous_owner_id: uuid.UUID | None = None


class WorkItemAssetLinkChanged(DomainEvent):
    """An asset was linked to a record or unlinked (REQ-AST-025). IDs only.

    The record's screens refresh its assets; the assets module may hear it too (an asset's
    "linked to my tickets" scope, D-153).
    """

    event_type: ClassVar[str] = "work_items.asset_link.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item"

    work_item_id: uuid.UUID
    asset_id: uuid.UUID
    change: Literal["added", "removed"]
    # Linked as the record was made, from a form prefilled on the asset page (WP-049b S4):
    # the asset's history says "INC-n raised from this asset". Additive; false for older events.
    at_creation: bool = False


class WorkItemVendorLinkChanged(DomainEvent):
    """A vendor was linked to a record or unlinked (BID-035). IDs only.

    The record's screens refresh its vendors; procurement may count a vendor's tickets later.
    """

    event_type: ClassVar[str] = "work_items.vendor_link.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item"

    work_item_id: uuid.UUID
    vendor_id: uuid.UUID
    change: Literal["added", "removed"]


class WorkItemContractLinkChanged(DomainEvent):
    """A contract was linked to a record or unlinked (BID-035). IDs only."""

    event_type: ClassVar[str] = "work_items.contract_link.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item"

    work_item_id: uuid.UUID
    contract_id: uuid.UUID
    change: Literal["added", "removed"]


class WorkItemCiLinkChanged(DomainEvent):
    """A CI was linked to a record or unlinked (WP-053 S5; REQ-CMDB-019). IDs only.

    The CMDB keeps the CI's Associations counters live from it (lane B); the record's screens
    refresh its CIs. `type` lets a counter know which type changed without reading the record.
    """

    event_type: ClassVar[str] = "work_items.ci_link.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item"

    work_item_id: uuid.UUID
    type: str
    ci_id: uuid.UUID
    change: Literal["added", "removed"]
    at_creation: bool = False
    version: int


class WorkItemPartChangedV2(DomainEvent):
    """As WorkItemPartChanged, with staged records' plan sections, schedules and downtimes.

    WP-058a s4. New allowed values retype `part`, so a new schema version
    (docs/architecture/events.md "Versioning"); v1 stays registered, and tasks, worklogs and
    links still publish it.
    """

    event_type: ClassVar[str] = "work_items.part.changed"
    schema_version: ClassVar[int] = 2
    aggregate_type: ClassVar[str] = "work_item"

    work_item_id: uuid.UUID
    part: Literal["task", "worklog", "link", "plan_section", "stage_schedule", "downtime"]
    part_id: uuid.UUID
    change: Literal["added", "changed", "removed"]


ApprovalChange = Literal["opened", "decided", "closed"]


class WorkItemDowntimeChanged(DomainEvent):
    """A downtime window was added, changed or removed (WP-053 S5; REQ-CMDB-020).

    One row: planned or actual, its kind, its UTC times and the CIs and services it names, for
    the CMDB's own downtime list (lane B's consumer, idempotent by event ID and version). An
    incident's actual downtime names the incident as `source_work_item_id`. No state (derived
    from the times) and no free text: the description stays on the record (§8 rule c).
    """

    event_type: ClassVar[str] = "work_items.downtime.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item"

    work_item_id: uuid.UUID
    type: str
    downtime_id: uuid.UUID
    version: int
    phase: str
    kind: str | None
    starts_at: datetime
    ends_at: datetime
    ci_ids: list[uuid.UUID]
    service_ids: list[uuid.UUID]
    source_work_item_id: uuid.UUID | None
    deleted: bool


class WorkItemPartChangedV3(DomainEvent):
    """As V2, with a record's checklists, personal reminders and timers (WP-046a S2/S3).

    New allowed values retype `part`, so a new schema version (docs/architecture/events.md
    "Versioning"); v1 and v2 stay registered and keep publishing their parts. A reminder or a
    running timer (REQ-INC-082, -069) is its owner's only: realtime tells their personal
    channel, never the record's. `timer` is reserved here for S3, so S3 needs no V4.
    """

    event_type: ClassVar[str] = "work_items.part.changed"
    schema_version: ClassVar[int] = 3
    aggregate_type: ClassVar[str] = "work_item"

    work_item_id: uuid.UUID
    part: Literal[
        "task",
        "worklog",
        "link",
        "plan_section",
        "stage_schedule",
        "downtime",
        "checklist",
        "reminder",
        "timer",
    ]
    part_id: uuid.UUID
    change: Literal["added", "changed", "removed"]


class WorkItemApprovalChanged(DomainEvent):
    """An approval was opened, decided, closed or withdrawn (WP-030 s2, REQ-SR-024).

    `approver_id` None: the approval administrators hold it. IDs and codes only, never the
    comment; the record's screens and the approver's drawer refetch through the API.
    """

    event_type: ClassVar[str] = "work_items.approval.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item"

    work_item_id: uuid.UUID
    type: str
    approval_id: uuid.UUID
    approver_id: uuid.UUID | None
    state: str
    change: ApprovalChange


class SubjectApprovalChanged(DomainEvent):
    """Another record's approval (ADR-060) was opened, decided or closed: the inboxes follow.

    `approver_id` None: the approval administrators hold it. IDs and codes only, never the
    comment or the subject's title (rule c).
    """

    event_type: ClassVar[str] = "work_items.approval.subject_changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item_approval"

    subject_kind: str
    subject_id: uuid.UUID
    approval_id: uuid.UUID
    approver_id: uuid.UUID | None
    state: str
    change: ApprovalChange


SubjectOutcomeCode = Literal["approved", "rejected", "canceled"]


class ApprovalDecided(DomainEvent):
    """Another record's approval completed (ADR-060 §3): its module moves the record.

    Written in the deciding transaction; consumers are idempotent (the event ID, and the round:
    a newer round's outcome wins).
    """

    event_type: ClassVar[str] = "work_items.approval.decided"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "approval_subject"

    subject_kind: str
    subject_id: uuid.UUID
    outcome: SubjectOutcomeCode
    round: int


ClarificationChange = Literal["asked", "answered", "ended"]


class WorkItemApprovalClarification(DomainEvent):
    """An approver's question on a request approval was asked, answered or ended (REQ-SR-037).

    WP-047a S3a. `approver_id` is the person who asked. IDs and codes only: never the question
    or the answer, which their screens read through the API (the coordinator's condition 4).
    """

    event_type: ClassVar[str] = "work_items.approval.clarification"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item"

    work_item_id: uuid.UUID
    type: str
    approval_id: uuid.UUID
    approver_id: uuid.UUID
    clarification_id: uuid.UUID
    addressee: str
    change: ClarificationChange


class ApprovalDelegationChanged(DomainEvent):
    """An approval delegation was set, changed or ended (WP-047a S3b; REQ-SR-035). IDs only.

    Both people are told (the coordinator's condition 1); their screens refresh.
    """

    event_type: ClassVar[str] = "work_items.approval_delegation.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "approval_delegation"

    delegation_id: uuid.UUID
    delegator_id: uuid.UUID
    delegate_id: uuid.UUID
    change: Literal["created", "changed", "ended", "expired"]
    version: int


class WorkItemApprovalRestarted(DomainEvent):
    """A request's approval started again after a relevant change (WP-047a S3b; REQ-SR-041).

    The approvers of the round that ended are told (the coordinator's condition 3). `keys` are
    the changed answer keys (codes), never the answers themselves.
    """

    event_type: ClassVar[str] = "work_items.approval.restarted"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item"

    work_item_id: uuid.UUID
    type: str
    round: int
    approver_ids: list[uuid.UUID]
    keys: list[str]


class ChangeBoardChanged(DomainEvent):
    """A change advisory board was added, changed or removed (WP-045b S2; settings reload)."""

    event_type: ClassVar[str] = "work_items.change_board.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "change_board"

    board_id: uuid.UUID
    change: str


class ChangeWindowChanged(DomainEvent):
    """A freeze or maintenance window was added, changed or removed (WP-045c; ADR-042).

    Open calendars and settings pages refetch; IDs only, never the window's text (rule 5c).
    """

    event_type: ClassVar[str] = "work_items.change_window.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "change_window"

    window_id: uuid.UUID
    change: str


class ChangeApprovalNotice(DomainEvent):
    """Someone must hear about a change's approval (WP-045b; REQ-CHG-040, -053; D-144).

    `notice`: `sent_back` (an approved change needs approval again: the implementer, the owner
    and the board are told), `overridden` (the emergency override was used) or
    `board_has_no_members` (the change manager is told). Recorded now; the change
    notifications (WP-056) send it. IDs only: recipients are worked out when it is sent.
    """

    event_type: ClassVar[str] = "work_items.change.approval_notice"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item"

    work_item_id: uuid.UUID
    notice: str
    stage: str | None
    fields: list[str]
    board_id: uuid.UUID | None


class ChangeReminderDue(DomainEvent):
    """A change's reminder is due (WP-045d S3; REQ-CHG-091, -105), claimed once by the sweep.

    `kind`: `window_start` (an hour before the implementation window), `implementation_overdue`
    (the window ended with implementation not complete), `cab_waiting` (it starts within a day
    and `member_id` has not decided) or `review_due`. `window_start` is the window it was
    claimed for: the source re-reads the change at send time and says nothing if the window
    moved meanwhile (lane B). IDs and times only.
    """

    event_type: ClassVar[str] = "work_items.change.reminder_due"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item"

    work_item_id: uuid.UUID
    kind: str
    window_start: datetime | None = None
    member_id: uuid.UUID | None = None


class WorkItemTaskAssigned(DomainEvent):
    """A task was given to someone (WP-046a S1; REQ-INC-076 AC1): its owner is told.

    Raised when a task is made with an owner or its owner changes to another person. IDs only;
    the notification source reads the task and its record at send time.
    """

    event_type: ClassVar[str] = "work_items.task.assigned"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item"

    work_item_id: uuid.UUID
    task_id: uuid.UUID
    owner_id: uuid.UUID
    # WP-047a S5: who held it before (None: nobody), so their own task lists refresh live too
    # (a task-only owner's portal list loses it). Optional: older events carry none.
    previous_owner_id: uuid.UUID | None = None


class WorkItemTaskReminderDue(DomainEvent):
    """A task's reminder is due (WP-046a S1; REQ-INC-073 AC2, -076), claimed once by the sweep.

    `kind`: `starts_soon` (its owner's reminder before the scheduled start) or `overdue` (open
    past its due time). `at` is the time it was claimed for: the source re-reads the task at
    send time and says nothing if that time moved meanwhile. IDs and times only.
    """

    event_type: ClassVar[str] = "work_items.task.reminder_due"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item"

    work_item_id: uuid.UUID
    task_id: uuid.UUID
    kind: str
    at: datetime


class WorkItemReminderDue(DomainEvent):
    """A person's own reminder on a record alerts them (WP-046a S2; REQ-INC-082 AC1).

    Raised once by the sweep at its time minus its lead. IDs only; the source re-reads the
    reminder at send time and says nothing if it moved, was completed, or its owner can no
    longer see the record (the coordinator).
    """

    event_type: ClassVar[str] = "work_items.reminder.due"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item"

    work_item_id: uuid.UUID
    reminder_id: uuid.UUID
    user_id: uuid.UUID
    remind_at: datetime


class ProblemRepeatDetected(DomainEvent):
    """A repeat incident rule found a new set (WP-044c D16, REQ-PRB-068): the group is told.

    IDs and a count only; the incidents are read through the API by who may create problems.
    """

    event_type: ClassVar[str] = "work_items.problem_repeat.detected"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "problem_repeat_hit"

    hit_id: uuid.UUID
    rule_id: uuid.UUID
    group_id: uuid.UUID | None
    incident_count: int


class ProblemRepeatChanged(DomainEvent):
    """A repeat rule or hit was added, changed, handled or removed (screens refetch)."""

    event_type: ClassVar[str] = "work_items.problem_repeat.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "problem_repeat"

    kind: Literal["rule", "hit"]
    id: uuid.UUID


class WorkItemAssigneeUnavailable(_WorkItemEvent):
    """A rule or escalation could not put the person it names on the record (D-154 "rules").

    The record went to the step's group with nobody on it; the step's owner (or, with none,
    the administrators) is told once, in the app. `reason`: inactive, away or not_in_group.
    """

    event_type: ClassVar[str] = "work_items.work_item.assignee_unavailable"
    schema_version: ClassVar[int] = 1

    person_id: uuid.UUID
    reason: str
    step: str  # the history ref's kind: business_rule, trigger or sla_escalation
    owner_id: uuid.UUID | None = None


class WorkItemDraftChanged(DomainEvent):
    """A person's kept draft was saved or discarded (REQ-INC-019): their other tabs refresh.

    The person and the form only, never what the draft holds (lane B's condition 7).
    """

    event_type: ClassVar[str] = "work_items.draft.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "user"

    owner_id: uuid.UUID
    form_key: str
    version: int


class SurveyDefinitionChanged(DomainEvent):
    """A survey definition changed (survey engine SV1): lists and open editors refetch.

    IDs and codes only: never the survey's texts. `change` says what happened.
    """

    event_type: ClassVar[str] = "work_items.survey_definition.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "survey_definition"

    definition_id: uuid.UUID
    change: Literal[
        "created", "updated", "published", "draft_opened", "enabled", "disabled", "retired"
    ]
    version: int


class SurveySent(DomainEvent):
    """A survey invite was made for a closed record (survey engine SV2).

    IDs only. `requester_id` is None for an anonymous survey: the invite keeps the person
    internally (erasure finds by it), never in an event (Haider, 2026-11-30).
    """

    event_type: ClassVar[str] = "work_items.survey.sent"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "survey_invite"

    invite_id: uuid.UUID
    definition_id: uuid.UUID
    version_number: int
    work_item_id: uuid.UUID
    requester_id: uuid.UUID | None


class SurveyAnswered(DomainEvent):
    """A survey was answered (SV2): the level's code only, never free text or a name."""

    event_type: ClassVar[str] = "work_items.survey.answered"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "survey_invite"

    invite_id: uuid.UUID
    definition_id: uuid.UUID
    work_item_id: uuid.UUID
    level: str | None
    channel: Literal["portal", "mail", "mobile"]
    requester_id: uuid.UUID | None  # None when anonymous, as `SurveySent`


class WorkItemSourceRecovered(DomainEvent):
    """An outside problem recovered but its incident stays open (WP-053 S7a, D-050).

    A person has worked on it (or the tenant's closure rules held it open), so it is not resolved:
    its assignee is told (`incident.source_recovered`). IDs and codes only.
    """

    event_type: ClassVar[str] = "work_items.work_item.source_recovered"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "work_item"

    work_item_id: uuid.UUID
    type: str
    source_kind: str  # monetx, alert_webhook
    why: Literal["touched", "not_asked", "closure_rules"]


EVENTS: tuple[type[DomainEvent], ...] = (
    SubjectApprovalChanged,
    ApprovalDecided,
    WorkItemDraftChanged,
    ServiceRequestReadyToFulfil,
    ServiceRequestWorkflowWaiting,
    WorkItemAssetLinkChanged,
    WorkItemVendorLinkChanged,
    WorkItemContractLinkChanged,
    WorkItemAssigneeUnavailable,
    WorkItemCreated,
    WorkItemWorkflowNotice,
    WorkItemManualNotice,
    SurveyDefinitionChanged,
    SurveySent,
    SurveyAnswered,
    WorkItemSourceRecovered,
    WorkItemMajorChanged,
    WorkItemUpdated,
    WorkItemStatusChanged,
    WorkItemStageChanged,
    WorkItemRolesChanged,
    WorkItemAssigned,
    WorkItemDeleted,
    WorkItemRestored,
    WorkItemSettingsChanged,
    WorkItemPortalSettingsChanged,
    WorkItemApprovalSettingsChanged,
    WorkItemSurveySettingsChanged,
    WorkItemConversationAdded,
    WorkItemConversationRedacted,
    WorkItemConversationVisibilityChanged,
    WorkItemConversationDeliveryChanged,
    WorkItemFollowerAdded,
    WorkItemFollowerRemoved,
    WorkItemReplyTemplatesChanged,
    WorkItemViewChanged,
    WorkItemViewUnshared,
    WorkItemListSettingsChanged,
    WorkItemCancellationRequested,
    WorkItemCancellationDecided,
    WorkItemBulkJobProgressed,
    WorkItemPartChanged,
    WorkItemPartChangedV2,
    WorkItemPartChangedV3,
    WorkItemDowntimeChanged,
    WorkItemCiLinkChanged,
    WorkItemReminderDue,
    WorkItemApprovalChanged,
    WorkItemApprovalClarification,
    ApprovalDelegationChanged,
    WorkItemApprovalRestarted,
    ChangeBoardChanged,
    ChangeWindowChanged,
    ChangeApprovalNotice,
    ChangeReminderDue,
    WorkItemTaskAssigned,
    WorkItemTaskReminderDue,
    ProblemRepeatDetected,
    ProblemRepeatChanged,
)
