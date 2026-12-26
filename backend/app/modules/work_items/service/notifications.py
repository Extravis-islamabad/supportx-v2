"""Incident notifications: what the notification engine may know of an incident (WP-023).

Registered through `app.shared.notifications.ports` (agreed with lane A, 2026-10-28); the
engine in the notifications module does rules, recipients, templates and channels. Everything
here follows the work items' own rules:

- which events notify: REQ-INC-130 and file 01 Appendix A (D-041) for the defaults;
- who may see what, at send time: `visible_record` (group scope D-052, the hand-over rule) and
  `sees_private` (staff), the same checks as the record page and its files (REQ-NTF-010);
- requesters and anyone who may not see private notes get `public_variables`: a private note's
  text is never among them.

A public **reply** is itself the message to the requester (sent by the e-mail channel, WP-024),
so its notification reaches the requester in-app and followers by e-mail, never a second e-mail
to the requester; a public **note** has no message of its own and notifies the requester on both
channels.
"""

import html
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import nh3
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.core.errors import NotFound
from app.core.tenancy import ANY_SOURCE
from app.modules import sla
from app.modules.identity_access import subject_for, user_names
from app.modules.organization import unit_heads, users_in_groups
from app.modules.work_items.domain.conversation import (
    DeliveryReason,
    DeliveryState,
    EntryKind,
    Visibility,
)
from app.modules.work_items.domain.lifecycle import StatusCategory, WorkItemAction
from app.modules.work_items.domain.portal import portal_status
from app.modules.work_items.domain.requester_rules import CancellationDeciders
from app.modules.work_items.domain.types import INCIDENT, TYPES, WorkItemTypeCode
from app.modules.work_items.events import (
    WorkItemApprovalChanged,
    WorkItemAssigned,
    WorkItemCancellationRequested,
    WorkItemConversationAdded,
    WorkItemConversationDeliveryChanged,
    WorkItemCreated,
    WorkItemFollowerAdded,
    WorkItemMajorChanged,
    WorkItemManualNotice,
    WorkItemSourceRecovered,
    WorkItemStatusChanged,
    WorkItemUpdated,
    WorkItemWorkflowNotice,
)
from app.modules.work_items.infra.models import (
    WorkItem,
    WorkItemApproval,
    WorkItemConversation,
    WorkItemFollower,
)
from app.modules.work_items.service import approvals, catalogue, escalations
from app.modules.work_items.service import work_items as items
from app.modules.work_items.service.closing import resolution_notified
from app.modules.work_items.service.file_access import sees_private
from app.modules.work_items.service.followers import current as current_follow
from app.modules.work_items.service.realtime import RECORD_KIND
from app.modules.work_items.service.requester_names import requester_name_for
from app.shared.action_links import LinkRequest
from app.shared.events import Actor, EventEnvelope, record_event
from app.shared.history import changes_since
from app.shared.notifications.ports import (
    EventDefault,
    LabelRef,
    Localised,
    NotificationCategory,
    NotificationChannel,
    NotificationEvent,
    RecordAccess,
    RecordContext,
    Variable,
    VariableValue,
    register_record_source,
)

IN_APP = (NotificationChannel.IN_APP,)
BOTH = (NotificationChannel.IN_APP, NotificationChannel.EMAIL)
EXCERPT = 500  # characters of a reply or note shown in a notification

# WP-046b S1 (REQ-INC-083): an approver asked (in the app and by e-mail, with their own one-time
# link, D-132 as for service requests) and the technician told when the approval is rejected.
APPROVAL_REQUESTED = "incident.approval_requested"
APPROVAL_REJECTED = "incident.approval_rejected"
# WP-046b S4 (REQ-INC-141): the major incident team hears a declaration and its end.
MAJOR_DECLARED = "incident.major_declared"
# WP-046b S5: an unassigned ask to cancel went to the service desk managers; the requester is told.
CANCELLATION_TO_MANAGERS = "incident.cancellation_to_managers"
MAJOR_ENDED = "incident.major_ended"
MAJOR_TEAM = "major_team"
APPROVER = "approver"

# A workflow's notice (WP-048b S2): its audience is the node's, resolved at send time.
WORKFLOW_AUDIENCE = "workflow_audience"
NOTICE = "incident.workflow_notice"
# REQ-NTF-025: a person's message by hand, to the people they chose (named in the event).
MANUAL_NOTICE = "incident.manual_notice"
NOTIFIED = "notified"
SOURCE_RECOVERED = "incident.source_recovered"

_STATUS_EVENTS: Mapping[str, str] = {
    WorkItemAction.RESOLVE: "incident.resolved",
    WorkItemAction.CLOSE: "incident.closed",
    WorkItemAction.REOPEN: "incident.reopened",
    WorkItemAction.CANCEL: "incident.canceled",
}
# Events that say which work item type they are about.
_TYPED = frozenset(
    {
        WorkItemCreated.event_type,
        WorkItemAssigned.event_type,
        WorkItemStatusChanged.event_type,
        WorkItemUpdated.event_type,
    }
)
UPDATED_IN_GROUP = "incident.updated_in_group"
HISTORY_RECORD_TYPE = "work_item"  # how work items are kept in the shared field history
_QUIET_ACTIONS = frozenset({WorkItemAction.ASSIGN, WorkItemAction.UNASSIGN})

_CONVERSATION = (
    Variable("conversation.author", "notification_variable.conversation.author"),
    Variable("conversation.excerpt", "notification_variable.conversation.excerpt"),
)
_STATUS_CHANGE = (Variable("change.from_status", "notification_variable.change.from_status"),)
_SLA = (Variable("sla.target", "notification_variable.sla.target"),)
# The people an escalation level names (its own recipients, or its fallback list).
ESCALATION_RECIPIENTS = "escalation_recipients"
_SLA_EVENTS: Mapping[str, str] = {
    sla.SlaWarning.event_type: "incident.sla_warning",
    sla.SlaBreached.event_type: "incident.sla_breached",
    sla.SlaEscalated.event_type: "incident.sla_escalated",
}

EVENTS: tuple[NotificationEvent, ...] = (
    NotificationEvent(
        "incident.created",
        NotificationCategory.CREATED,
        # The requester's acknowledgement reaches them when they raised it themself (QA10).
        EventDefault(enabled=True, recipients=("requester",), notify_actor=True),
    ),
    NotificationEvent(
        "incident.created_in_group",
        NotificationCategory.CREATED,
        EventDefault(enabled=False, recipients=("group",)),
    ),
    # WP-056 S2c (REQ-NTF-026): a change with a history entry, for groups that subscribe to it
    # (off by default: every update reaches the whole audience; coordinator).
    NotificationEvent(
        UPDATED_IN_GROUP,
        NotificationCategory.FOLLOWING,
        EventDefault(enabled=False, recipients=("group",)),
    ),
    NotificationEvent(
        "incident.assigned",
        NotificationCategory.ASSIGNMENT,
        EventDefault(enabled=True, recipients=("assignee",)),
        required=True,  # "assigned to me" (Appendix A, file 03)
    ),
    NotificationEvent(
        "incident.public_reply",
        NotificationCategory.CONVERSATION,
        EventDefault(enabled=True, recipients=("requester", "followers")),
        variables=_CONVERSATION,
    ),
    NotificationEvent(
        "incident.public_note",
        NotificationCategory.CONVERSATION,
        EventDefault(enabled=True, recipients=("requester", "followers")),
        variables=_CONVERSATION,
    ),
    NotificationEvent(
        "incident.private_note",
        NotificationCategory.CONVERSATION,
        EventDefault(enabled=False, recipients=("assignee", "followers")),
        variables=_CONVERSATION,
        public=False,
    ),
    NotificationEvent(
        "incident.requester_replied",
        NotificationCategory.CONVERSATION,
        EventDefault(enabled=True, recipients=("assignee",)),
        variables=_CONVERSATION,
    ),
    NotificationEvent(
        "incident.mentioned",
        NotificationCategory.MENTION,
        EventDefault(enabled=True, recipients=("mentioned",)),
        required=True,
        variables=_CONVERSATION,
    ),
    NotificationEvent(
        "incident.status_changed",
        NotificationCategory.STATUS,
        EventDefault(enabled=False, recipients=("requester",)),
        variables=_STATUS_CHANGE,
    ),
    NotificationEvent(
        "incident.resolved",
        NotificationCategory.STATUS,
        EventDefault(enabled=True, recipients=("requester",)),
    ),
    NotificationEvent(
        "incident.closed",
        NotificationCategory.STATUS,
        EventDefault(enabled=False, recipients=("requester",)),
    ),
    # D-050 (WP-053 S7a): the monitoring source recovered, but a person works on it, so it stays
    # open and its technician is told (never the requester; not required, may be muted).
    NotificationEvent(
        SOURCE_RECOVERED,
        NotificationCategory.STATUS,
        EventDefault(enabled=True, recipients=("assignee",)),
        public=False,
    ),
    NotificationEvent(
        "incident.reopened",
        NotificationCategory.STATUS,
        EventDefault(enabled=True, recipients=("assignee",)),
    ),
    NotificationEvent(
        "incident.canceled",
        NotificationCategory.STATUS,
        EventDefault(enabled=False, recipients=("requester",)),
    ),
    NotificationEvent(
        "incident.follower_added",
        NotificationCategory.FOLLOWING,
        EventDefault(enabled=False, recipients=("new_follower",), channels=IN_APP),
    ),
    # SLA (WP-025 session 3): the warning point, a breach, and each escalation level that ran.
    NotificationEvent(
        "incident.sla_warning",
        NotificationCategory.STATUS,
        EventDefault(enabled=True, recipients=("assignee",)),
        variables=_SLA,
    ),
    NotificationEvent(
        "incident.sla_breached",
        NotificationCategory.STATUS,
        EventDefault(enabled=True, recipients=("assignee", "group_head")),
        variables=_SLA,
    ),
    # REQ-NTF-025: sent by hand from a problem or a change to the technicians of its incidents.
    NotificationEvent(
        MANUAL_NOTICE,
        # Exactly as a mention (the coordinator): the same category, so the same channel rules;
        # required, as someone chose to reach this person (the cap and rate limit stop abuse).
        NotificationCategory.MENTION,
        EventDefault(enabled=True, recipients=(NOTIFIED,)),
        required=True,
        public=True,  # the sender's own text, the same for everyone
        variables=(
            Variable("notice.subject", "notification_variable.notice.subject"),
            Variable("notice.body", "notification_variable.notice.body"),
        ),
    ),
    # REQ-WF-022: a workflow's notify node; its own words, to the audience it chose (lane A).
    NotificationEvent(
        NOTICE,
        NotificationCategory.WORKFLOW,
        EventDefault(enabled=True, recipients=(WORKFLOW_AUDIENCE,)),
        public=True,  # the message is the author's own text, the same for everyone
        variables=(
            Variable("notice.subject", "notification_variable.notice.subject"),
            Variable("notice.body", "notification_variable.notice.body"),
        ),
    ),
    NotificationEvent(
        "incident.sla_escalated",
        NotificationCategory.STATUS,
        EventDefault(enabled=True, recipients=(ESCALATION_RECIPIENTS,)),
        variables=_SLA,
    ),
    NotificationEvent(
        APPROVAL_REQUESTED,
        NotificationCategory.APPROVAL,
        EventDefault(enabled=True, recipients=(APPROVER,)),
        required=True,
        variables=(Variable("approval_link", "notification_variable.approval_link"),),
    ),
    NotificationEvent(
        MAJOR_DECLARED,
        NotificationCategory.STATUS,
        EventDefault(enabled=True, recipients=(MAJOR_TEAM,)),
    ),
    NotificationEvent(
        MAJOR_ENDED,
        NotificationCategory.STATUS,
        EventDefault(enabled=True, recipients=(MAJOR_TEAM,)),
    ),
    NotificationEvent(
        APPROVAL_REJECTED,
        NotificationCategory.APPROVAL,
        EventDefault(enabled=True, recipients=("assignee",)),
    ),
    NotificationEvent(
        CANCELLATION_TO_MANAGERS,
        NotificationCategory.STATUS,
        EventDefault(enabled=True, recipients=("requester",)),
    ),
)

RECIPIENT_KINDS = (
    WORKFLOW_AUDIENCE,
    NOTIFIED,
    "requester",
    "on_behalf_of",
    "assignee",
    "previous_assignee",
    "group",
    "group_head",
    "followers",
    "mentioned",
    "new_follower",
    ESCALATION_RECIPIENTS,
    APPROVER,
    MAJOR_TEAM,
)

VARIABLES = (
    Variable("record.display_id", "notification_variable.record.display_id"),
    Variable("record.title", "notification_variable.record.title"),
    Variable("record.priority", "notification_variable.record.priority"),
    Variable("record.status", "notification_variable.record.status"),
    Variable("record.link", "notification_variable.record.link"),
    Variable("requester.name", "notification_variable.requester.name"),
    Variable("assignee.name", "notification_variable.assignee.name"),
    Variable("actor.name", "notification_variable.actor.name"),
    Variable("recipient.name", "notification_variable.recipient.name"),
)


def status_variable(cat: catalogue.Catalogue, code: str | None) -> VariableValue:
    """A status as a variable: the tenant's own name, else the shipped label."""
    if code is None:
        return None
    found = next((s for s in cat.statuses if s.code == code), None)
    return Localised(found.labels or {} if found else {}, fallback=f"work_item_status.{code}")


# The console page of a record: its type's API path, except requests (the console's /requests).
_CONSOLE_PATHS = {WorkItemTypeCode.SERVICE_REQUEST.value: "requests"}


def record_link(record: WorkItem) -> str:
    """The record's console link, by its type (lane B: never /incidents for a request)."""
    code = WorkItemTypeCode(record.type)
    return f"/{_CONSOLE_PATHS.get(code.value, TYPES[code].path)}/{record.id}"


async def saved_with_history(
    session: AsyncSession, record: WorkItem, envelope: EventEnvelope
) -> bool:
    """Whether the save this event reports left a history entry (WP-056 S2c, coordinator).

    "Updated in group" counts what people see changed, never a system field or a version bump.
    """
    version = envelope.aggregate_version
    if version is None:
        return False
    found = await changes_since(session, HISTORY_RECORD_TYPE, record.id, version - 1)
    return bool(found.fields)


async def record_for_preview(session: AsyncSession, ref: str, type_code: str) -> WorkItem | None:
    """A live record of `type_code` by its ID or display ID ("INC-12"), for a template preview."""
    try:
        found = WorkItem.id == uuid.UUID(ref)
    except ValueError:
        found = func.upper(WorkItem.display_id) == ref.strip().upper()
    return await session.scalar(
        select(WorkItem).where(found, WorkItem.type == type_code, WorkItem.deleted_at.is_(None))
    )


async def record_values(
    session: AsyncSession, record: WorkItem, cat: catalogue.Catalogue, actor: uuid.UUID | None
) -> dict[str, VariableValue]:
    """The record's own variables (VARIABLES), for notices and for templates (REQ-INC-041).

    One catalogue: a reply template and a notification name the same things the same way.
    """
    people = [p for p in (record.requester_id, record.technician_id, actor) if p is not None]
    names = await user_names(session, [str(p) for p in people])
    return {
        "record.display_id": record.display_id,
        "record.title": record.subject,
        "record.priority": LabelRef(f"priority.{record.priority}"),
        "record.status": status_variable(cat, record.status),
        "record.link": record_link(record),
        "requester.name": names.get(str(record.requester_id)),
        "assignee.name": names.get(str(record.technician_id)) if record.technician_id else None,
        "actor.name": names.get(str(actor)) if actor else None,
    }


def _uuid(value: object) -> uuid.UUID | None:
    return uuid.UUID(str(value)) if value else None


def _actor(envelope: EventEnvelope) -> uuid.UUID | None:
    if envelope.actor.type != "user":
        return None
    try:
        return uuid.UUID(envelope.actor.id)
    except ValueError:
        return None


def _public_status(
    envelope: EventEnvelope, record: WorkItem, cat: catalogue.Catalogue
) -> dict[str, VariableValue]:
    """The requester's side reads the portal's plain status, never a technician-only one.

    REQ-INC-147 AC2, WP-028 D3: "Awaiting third party" reaches them as "In progress".
    """
    found: dict[str, VariableValue] = {
        "record.status": LabelRef(
            f"portal_status.{portal_status(record.status, StatusCategory(record.status_category))}"
        )
    }
    if envelope.event_type == WorkItemStatusChanged.event_type:
        code = str(envelope.payload.get("from_status") or "")
        known = next((s for s in cat.statuses if s.code == code), None)
        found["change.from_status"] = (
            LabelRef(f"portal_status.{portal_status(code, StatusCategory(known.category))}")
            if known is not None
            else None
        )
    return found


def reply_excerpt(body: str) -> str:
    """A conversation entry's words for a notice: plain text, cut to the excerpt length."""
    text = html.unescape(nh3.clean(body.replace("</p>", "</p>\n"), tags=set())).strip()
    return text if len(text) <= EXCERPT else text[: EXCERPT - 1].rstrip() + "…"


def _conversation_events(payload: Mapping[str, object]) -> tuple[str, ...]:
    if payload.get("automatic"):  # an out-of-office by mail: recorded, notifies nobody (WP-024)
        return ()
    if payload.get("kind") == EntryKind.NOTE:
        private = payload.get("visibility") == Visibility.PRIVATE
        codes = ["incident.private_note" if private else "incident.public_note"]
    else:
        codes = ["incident.public_reply"]
    if payload.get("mentioned_ids"):
        codes.append("incident.mentioned")
    return tuple(codes)


# The notice that tells the requester of a resolution, and the roles that count as telling them.
RESOLUTION_NOTICE = "incident.resolved"
REQUESTER_SIDE = frozenset({"requester", "on_behalf_of"})


async def _workflow_audience(
    session: AsyncSession,
    relatives: Mapping[str, frozenset[uuid.UUID]],
    payload: Mapping[str, Any],
) -> frozenset[uuid.UUID]:
    """A notify node's audience now: relatives through the record, named people, group members.

    The engine still checks each one's access to the record at send time (REQ-NTF-010).
    """
    audience = payload.get("audience") or {}
    people: set[uuid.UUID] = set()
    for kind in audience.get("relatives", []):
        people |= relatives.get(str(kind), frozenset())
    people |= {uuid.UUID(str(u)) for u in audience.get("user_ids", [])}
    groups = frozenset(uuid.UUID(str(g)) for g in audience.get("group_ids", []))
    if groups:
        people |= set(await session.scalars(users_in_groups(groups)))
    return frozenset(people)


async def _named_people(
    session: AsyncSession,
    relatives: Mapping[str, frozenset[uuid.UUID]],
    event_code: str,
    payload: Mapping[str, Any],
) -> dict[str, frozenset[uuid.UUID]]:
    """The people an event names itself: the mentioned, a notify node's audience."""
    if event_code == NOTICE:
        return {WORKFLOW_AUDIENCE: await _workflow_audience(session, relatives, payload)}
    if event_code == MANUAL_NOTICE:
        return {NOTIFIED: frozenset(uuid.UUID(str(u)) for u in payload.get("recipient_ids", []))}
    if event_code == "incident.mentioned":
        return {"mentioned": frozenset(uuid.UUID(str(u)) for u in payload["mentioned_ids"])}
    return {}


async def _major_team(session: AsyncSession) -> frozenset[uuid.UUID]:
    """The major incident team as set now; the engine checks each one's access at send time."""
    major = (await catalogue.load(session, INCIDENT)).major
    team = set(major.user_ids)
    if major.group_id is not None:
        team |= set(await session.scalars(users_in_groups(frozenset({major.group_id}))))
    return frozenset(team)


@dataclass(frozen=True)
class NoticeReach:
    """Who a workflow notice would reach now (VMQA-44, D-247): advisory, for the run's log."""

    told: int
    skipped: tuple[uuid.UUID, ...]  # named, but no access to the record: never sent its content
    empty: tuple[str, ...]  # relatives the node names that resolve to nobody


async def notice_reach(
    session: AsyncSession, record: WorkItem, audience: Mapping[str, Any]
) -> NoticeReach:
    """The notify node's audience now, through the same relatives and `access()` the engine uses.

    D-247 (Haider 12-25): record content never goes to someone without access; the engine still
    decides at send time (and logs no_access there), this only tells the workflow's run so the
    admin doesn't read "Finished" as "everyone was told".
    """
    envelope = EventEnvelope(
        event_id=uuid.uuid4(),
        event_type=WorkItemWorkflowNotice.event_type,
        schema_version=WorkItemWorkflowNotice.schema_version,
        tenant_id=record.tenant_id,
        actor=Actor.system("workflow"),
        occurred_at=datetime.now(UTC),
        aggregate_type=WorkItemWorkflowNotice.aggregate_type,
        aggregate_id=str(record.id),
        payload={"audience": dict(audience)},
    )
    relatives = await _relatives(session, record, NOTICE, envelope) or {}
    people = relatives.get(WORKFLOW_AUDIENCE, frozenset())
    empty = tuple(
        str(kind)
        for kind in audience.get("relatives", [])
        if not relatives.get(str(kind), frozenset())
    )
    source = IncidentNotifications()
    skipped = [
        p
        for p in sorted(people, key=str)
        if await source.access(session, p, record.id) is RecordAccess.NONE
    ]
    return NoticeReach(told=len(people) - len(skipped), skipped=tuple(skipped), empty=empty)


async def _relatives(  # noqa: C901 - one block per event family, flat
    session: AsyncSession, record: WorkItem, event_code: str, envelope: EventEnvelope
) -> dict[str, frozenset[uuid.UUID]] | None:
    """The people relative to the incident for this event (None: the level's run is gone)."""
    payload = envelope.payload
    relatives: dict[str, frozenset[uuid.UUID]] = {
        "requester": frozenset({record.requester_id}),
        "on_behalf_of": frozenset({record.on_behalf_of_id} if record.on_behalf_of_id else ()),
        "assignee": frozenset({record.technician_id} if record.technician_id else ()),
    }
    if record.group_id is not None:
        members = await session.scalars(users_in_groups(frozenset({record.group_id})))
        relatives["group"] = frozenset(members)
    # The group's lead and the department's head, each when there is one: a record with a
    # department and no group still reaches the department head (VMQA-44).
    lead, head = await unit_heads(session, record.group_id, record.department_id)
    relatives["group_head"] = frozenset(p for p in (lead, head) if p is not None)
    followers = await session.scalars(
        select(WorkItemFollower.user_id).where(
            WorkItemFollower.work_item_id == record.id, WorkItemFollower.deleted_at.is_(None)
        )
    )
    relatives["followers"] = frozenset(followers)
    if envelope.event_type == WorkItemCreated.event_type and event_code == "incident.assigned":
        # The technician of the creation, even if someone else holds it by now (their own
        # assignment event tells them).
        relatives["assignee"] = frozenset({uuid.UUID(str(payload["technician_id"]))})
    if envelope.event_type == WorkItemAssigned.event_type:
        before = _uuid((payload.get("audience_before") or {}).get("technician_id"))
        if before is not None and before != record.technician_id:
            relatives["previous_assignee"] = frozenset({before})
    if envelope.event_type == WorkItemFollowerAdded.event_type:
        relatives["new_follower"] = frozenset({uuid.UUID(str(payload["user_id"]))})
    relatives.update(await _named_people(session, relatives, event_code, payload))
    if envelope.event_type == WorkItemApprovalChanged.event_type:
        approver = _uuid(payload.get("approver_id"))
        relatives[APPROVER] = frozenset({approver} if approver is not None else ())
        # Told once the incident's rule has rejected it, not at every single rejection.
        if event_code == APPROVAL_REJECTED and record.approval_status != "rejected":
            return None
    if event_code in {MAJOR_DECLARED, MAJOR_ENDED}:
        relatives[MAJOR_TEAM] = await _major_team(session)
    if event_code == "incident.sla_escalated":
        found = await sla.escalation_run(session, uuid.UUID(str(payload["run_id"])))
        if found is None:
            return None
        relatives[ESCALATION_RECIPIENTS], _fallback = await escalations.level_people(
            session, record, found[1]
        )
    return relatives


def _approval_events(payload: Mapping[str, Any]) -> tuple[str, ...]:
    """An incident's approval opened for a named person, or one of them rejected it."""
    if payload.get("type") != INCIDENT.code.value:
        return ()
    if payload.get("change") == "opened" and payload.get("state") == "pending":
        return (APPROVAL_REQUESTED,) if payload.get("approver_id") else ()
    if payload.get("change") == "decided" and payload.get("state") == "rejected":
        return (APPROVAL_REJECTED,)
    return ()


# Events that are one notification each, of their own code.
_ONE_NOTICE = {
    WorkItemWorkflowNotice.event_type: NOTICE,
    WorkItemManualNotice.event_type: MANUAL_NOTICE,
    # WP-053 S7a (D-050): the outside problem recovered, the incident kept open; its assignee.
    WorkItemSourceRecovered.event_type: SOURCE_RECOVERED,
}


async def move_reply_delivery(  # noqa: PLR0913 - the port's fields, explicit
    session: AsyncSession,
    *,
    record_id: uuid.UUID,
    entry_id: uuid.UUID,
    state: str,
    reason: str | None,
    at: datetime,
) -> None:
    """Move a reply's delivery state (REQ-INC-059), in order and never back from sent.

    Only replies move (notes have no delivery state, and a reply the requester sent by mail
    is theirs, not ours to deliver). Each applied change bumps the entry's version, so a
    resend from a stale screen is refused, and the timeline hears of it live. Shared by every
    record type's source (incidents, requests, changes, releases).
    """
    entry = await session.scalar(
        select(WorkItemConversation)
        .where(
            WorkItemConversation.id == entry_id,
            WorkItemConversation.work_item_id == record_id,
            WorkItemConversation.deleted_at.is_(None),
        )
        .with_for_update()
    )
    if entry is None or entry.delivery_state not in MOVABLE:
        return
    if entry.delivery_updated_at is not None and at <= entry.delivery_updated_at:
        return  # an older report arriving late
    new_state, new_reason = DeliveryState(state), DeliveryReason(reason) if reason else None
    if (entry.delivery_state, entry.delivery_reason) == (new_state.value, reason):
        entry.delivery_updated_at = at
        return
    entry.delivery_state = new_state.value
    entry.delivery_reason = new_reason.value if new_reason else None
    entry.delivery_updated_at = at
    entry.version += 1
    await record_event(
        session,
        WorkItemConversationDeliveryChanged(
            work_item_id=record_id,
            entry_id=entry.id,
            kind=entry.kind,
            visibility=entry.visibility,
            delivery_state=entry.delivery_state,
            delivery_reason=entry.delivery_reason,
        ),
        aggregate_id=entry.id,
        aggregate_version=entry.version,
    )


class IncidentNotifications:
    """`RecordSource` for incidents."""

    record_type = "incident"
    channel_kind = RECORD_KIND
    events = EVENTS
    recipient_kinds = RECIPIENT_KINDS
    variables = VARIABLES
    conditions = ("priority", "status_category", "channel")
    event_types = (
        WorkItemCreated.event_type,
        WorkItemUpdated.event_type,
        WorkItemAssigned.event_type,
        WorkItemConversationAdded.event_type,
        WorkItemStatusChanged.event_type,
        WorkItemFollowerAdded.event_type,
        WorkItemWorkflowNotice.event_type,
        WorkItemManualNotice.event_type,
        WorkItemApprovalChanged.event_type,
        WorkItemMajorChanged.event_type,
        WorkItemCancellationRequested.event_type,
        *_SLA_EVENTS,
    )

    def events_for(self, envelope: EventEnvelope) -> tuple[str, ...]:  # noqa: C901, PLR0911, PLR0912 - one branch per event family, flat
        """Notification events of one committed work item event (incidents only)."""
        payload = envelope.payload
        kind = envelope.event_type
        if kind in _SLA_EVENTS:
            if payload.get("record_type") != INCIDENT.code.value:
                return ()
            if kind == sla.SlaEscalated.event_type and not payload.get("notify"):
                return ()  # the level only acts
            return (_SLA_EVENTS[kind],)
        if kind in _TYPED and payload.get("type") != INCIDENT.code.value:
            return ()
        if kind == WorkItemApprovalChanged.event_type:
            return _approval_events(payload)
        if kind == WorkItemCancellationRequested.event_type:
            # Only when it fell to the service desk managers (S5 condition 1); IDs only.
            to_managers = payload.get("deciders") == CancellationDeciders.MANAGERS.value
            return (CANCELLATION_TO_MANAGERS,) if to_managers else ()
        if kind == WorkItemMajorChanged.event_type:  # incidents only (`context` checks the type)
            return (MAJOR_DECLARED if payload.get("major") else MAJOR_ENDED,)
        if kind in _ONE_NOTICE:  # a workflow's notice, an assignee left out (incidents only)
            return (_ONE_NOTICE[kind],) if payload.get("type") == INCIDENT.code.value else ()
        if kind == WorkItemCreated.event_type:
            # Created already assigned: the technician hears it like any assignment.
            assigned = ("incident.assigned",) if payload.get("technician_id") else ()
            return ("incident.created", "incident.created_in_group", *assigned)
        if kind == WorkItemAssigned.event_type:
            return ("incident.assigned",) if payload.get("technician_id") else ()
        if kind == WorkItemUpdated.event_type:  # `context` keeps only saves with history
            return (UPDATED_IN_GROUP,)
        if kind == WorkItemStatusChanged.event_type:
            action = payload["action"]
            quiet = action in _QUIET_ACTIONS
            return () if quiet else (_STATUS_EVENTS.get(action, "incident.status_changed"),)
        # Conversation and follower events carry no type: incidents are the only work items now;
        # `context` returns None for a record of another type.
        if kind == WorkItemFollowerAdded.event_type:
            return ("incident.follower_added",)
        return _conversation_events(payload)

    async def recipient_links(
        self,
        session: AsyncSession,
        envelope: EventEnvelope,
        recipient_id: uuid.UUID,
        channel: NotificationChannel,
    ) -> Mapping[str, LinkRequest]:
        """The approver's own one-time decision link, made at send (D-132, as for requests)."""
        payload = envelope.payload
        if (
            channel is not NotificationChannel.EMAIL
            or envelope.event_type != WorkItemApprovalChanged.event_type
            or _approval_events(payload) != (APPROVAL_REQUESTED,)
        ):
            return {}
        row = await session.get(WorkItemApproval, uuid.UUID(str(payload["approval_id"])))
        if row is None or row.approver_id != recipient_id:
            return {}  # only the approval's own approver, never anyone else on the message
        return {
            "approval_link": LinkRequest(
                recipient_id=recipient_id,
                action=approvals.LINK_ACTION,
                object_type=approvals.LINK_OBJECT,
                object_id=row.id,
                object_version=row.version,
            )
        }

    async def context(  # noqa: C901 - one block per event family, flat
        self, session: AsyncSession, event_code: str, envelope: EventEnvelope
    ) -> RecordContext | None:
        """The incident as it is now, with the people relative to it for this event."""
        payload = envelope.payload
        record_id = uuid.UUID(str(payload.get("work_item_id") or payload["record_id"]))
        record = await session.scalar(
            select(WorkItem).where(WorkItem.id == record_id, WorkItem.deleted_at.is_(None))
        )
        if record is None or record.type != INCIDENT.code.value:
            return None
        actor = _actor(envelope)
        if event_code == "incident.requester_replied" or (
            event_code == "incident.public_reply" and actor == record.requester_id
        ):
            # A reply by the requester (portal, e-mail) tells the assignee instead.
            event_code = "incident.requester_replied"
        if event_code == UPDATED_IN_GROUP and not await saved_with_history(
            session, record, envelope
        ):
            return None  # a system field or a version bump only: nothing a person changed
        relatives = await _relatives(session, record, event_code, envelope)
        if relatives is None:
            return None
        cat = await catalogue.load(session, INCIDENT)

        def status_value(code: str | None) -> VariableValue:
            return status_variable(cat, code)

        shared = await record_values(session, record, cat, actor)
        if envelope.event_type == WorkItemStatusChanged.event_type:
            shared["change.from_status"] = status_value(payload.get("from_status"))
        if envelope.event_type in _SLA_EVENTS:
            shared["sla.target"] = LabelRef(f"sla_target_kind.{payload['kind']}")
        if event_code in {NOTICE, MANUAL_NOTICE}:  # the sender's own words, per language
            shared["notice.subject"] = Localised(dict(payload.get("subject") or {}))
            shared["notice.body"] = Localised(dict(payload.get("body") or {}))
        full = dict(shared)
        public = dict(shared)
        public.update(_public_status(envelope, record, cat))
        if envelope.event_type == WorkItemConversationAdded.event_type:
            entry = await session.scalar(
                select(WorkItemConversation).where(
                    WorkItemConversation.id == uuid.UUID(str(payload["entry_id"])),
                    WorkItemConversation.deleted_at.is_(None),
                )
            )
            if entry is None:
                return None
            full["conversation.author"] = shared["actor.name"]
            full["conversation.excerpt"] = reply_excerpt(entry.body)
            if entry.visibility == Visibility.PUBLIC.value:
                public["conversation.author"] = shared["actor.name"]
                public["conversation.excerpt"] = full["conversation.excerpt"]
        return RecordContext(
            record_id=record.id,
            display_id=record.display_id,
            link=f"/incidents/{record.id}",
            public_link=f"/requests/{record.id}",  # the portal's record (WP-028, REQ-PRT-024)
            variables=full,
            public_variables=public,
            relatives=relatives,
            conditions={
                "priority": record.priority,
                "status_category": record.status_category,
                "channel": record.channel,
            },
            # P1, and every SLA warning, breach and escalation: never held for a digest.
            urgent=record.priority == "p1" or envelope.event_type in _SLA_EVENTS,
            event_code=event_code,
            entry_id=uuid.UUID(str(payload["entry_id"])) if "entry_id" in payload else None,
            group_id=record.group_id,
        )

    async def preview_context(self, session: AsyncSession, ref: str) -> RecordContext | None:
        """The incident as a template preview reads it (WP-056 S2b, REQ-NTF-012; PreviewContext).

        The values `context` builds, from the incident as it is now; event-only values are
        absent (the preview marks them). No relatives: a preview sends nothing.
        """
        record = await record_for_preview(session, ref, INCIDENT.code.value)
        if record is None:
            return None
        cat = await catalogue.load(session, INCIDENT)
        shared = await record_values(session, record, cat, None)
        public = dict(shared)
        public["record.status"] = LabelRef(
            f"portal_status.{portal_status(record.status, StatusCategory(record.status_category))}"
        )
        return RecordContext(
            record_id=record.id,
            display_id=record.display_id,
            link=f"/incidents/{record.id}",
            public_link=f"/requests/{record.id}",
            variables=shared,
            public_variables=public,
            relatives={},
            conditions={},
        )

    async def delivery_changed(  # noqa: PLR0913 - the port's fields, explicit
        self,
        session: AsyncSession,
        *,
        record_id: uuid.UUID,
        entry_id: uuid.UUID,
        state: str,
        reason: str | None,
        at: datetime,
    ) -> None:
        """Move a reply's delivery state (REQ-INC-059); the same for every type's replies."""
        await move_reply_delivery(
            session, record_id=record_id, entry_id=entry_id, state=state, reason=reason, at=at
        )

    async def access(
        self, session: AsyncSession, user_id: uuid.UUID, record_id: uuid.UUID
    ) -> RecordAccess:
        """FULL for staff who may see the incident, PUBLIC for requesters and its approvers.

        The incident's own requester (and the person it is for) always sees its public side,
        as the portal will show it (WP-028), even without a console permission.
        """
        tenant = session.info[SESSION_TENANT_KEY].tenant_id
        subject = await subject_for(session, tenant, user_id, source=ANY_SOURCE)
        try:
            await items.visible_record(session, subject, INCIDENT, record_id)
        except NotFound:
            people = (
                await session.execute(
                    select(WorkItem.requester_id, WorkItem.on_behalf_of_id).where(
                        WorkItem.id == record_id, WorkItem.deleted_at.is_(None)
                    )
                )
            ).first()
            own = people is not None and user_id in (people.requester_id, people.on_behalf_of_id)
            if own:
                return RecordAccess.PUBLIC
            # A follower who may not open it (the duplicate's requester after a merge, WP-046b
            # S2) hears its public side by e-mail: following grants no portal or console reach.
            if await current_follow(session, record_id, user_id) is not None:
                return RecordAccess.PUBLIC
            # A named approver need not see the incident (the engine's rule, as for service
            # requests): they get its public side, enough to decide (WP-046b S1).
            approver = await session.scalar(
                select(WorkItemApproval.id)
                .where(
                    WorkItemApproval.work_item_id == record_id,
                    WorkItemApproval.deleted_at.is_(None),
                    WorkItemApproval.approver_id == user_id,
                )
                .limit(1)
            )
            return RecordAccess.PUBLIC if approver is not None else RecordAccess.NONE
        return RecordAccess.FULL if sees_private(subject, INCIDENT) else RecordAccess.PUBLIC

    async def recipient_variables(
        self,
        session: AsyncSession,
        context: RecordContext,
        recipient_id: uuid.UUID,
        access: RecordAccess,
    ) -> Mapping[str, VariableValue]:
        """The requester's name only to readers near them (requester_names, one rule)."""
        if access is not RecordAccess.PUBLIC:  # FULL reads everything; NONE gets nothing
            return {}
        record = await session.get(WorkItem, context.record_id)
        if record is None:  # pragma: no cover - the context was just read
            return {}
        name = context.public_variables.get("requester.name")
        shown = await requester_name_for(session, record, recipient_id, access, name)
        return {} if shown is name else {"requester.name": shown}

    async def delivered(  # noqa: PLR0913 - the delivery's facts, explicit
        self,
        session: AsyncSession,
        *,
        event_code: str,
        record_id: uuid.UUID,
        user_id: uuid.UUID,
        reasons: tuple[str, ...],
        event_at: datetime,
        at: datetime,
    ) -> None:
        """The resolution notice reached the requester: auto-close may count from now (BUG-02).

        Only the resolution notice, and only when it went to the requester or the person it is
        for; a copy to an assignee or a follower tells the requester nothing.
        """
        del user_id  # the reasons say in which role this person was told
        if event_code != RESOLUTION_NOTICE or not set(reasons) & REQUESTER_SIDE:
            return
        await resolution_notified(session, record_id, event_at=event_at, at=at)


# The states the engine may move a reply out of, named one by one (lane A's review): never
# "sent" (final) and never a state added later, such as a reply the requester wrote by mail
# ("received"), unless it is listed here on purpose.
MOVABLE = frozenset(
    {
        DeliveryState.NOT_SENT.value,
        DeliveryState.WAITING.value,
        DeliveryState.QUEUED.value,
        DeliveryState.RETRYING.value,
        DeliveryState.FAILED.value,
    }
)

SOURCE = IncidentNotifications()


def register() -> None:
    """Make incidents notify (idempotent; called when work_items is imported)."""
    register_record_source(SOURCE)
