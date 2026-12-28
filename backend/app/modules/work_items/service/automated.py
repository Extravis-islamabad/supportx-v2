"""Work items as trigger sources and targets (WP-029 part 2; REQ-RUL-009, 010).

Registers, for every work item type, how automation reads a record's current values, sets
fields through the record's own save path, adds a private note, and reads this module's
events. Automation never reads work item tables itself (CLAUDE.md rule e).
"""

import dataclasses
import uuid
from collections.abc import Mapping, Sequence
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import automation
from app.modules.identity_access import Subject
from app.modules.work_items.domain.lifecycle import StatusCategory
from app.modules.work_items.domain.types import TYPES, WorkItemType
from app.modules.work_items.infra.models import WorkItem, WorkItemTemplate
from app.modules.work_items.service import conversations, workflow_approvals, workflow_commands
from app.modules.work_items.service import sla as sla_service
from app.modules.work_items.service import work_items as items
from app.modules.work_items.service.audit_subtype import status_category
from app.modules.work_items.service.rule_assignment import place_person
from app.shared.events import EventEnvelope
from app.shared.history import Change, Source, record_changes

_RECORD_EVENTS = {
    "work_items.work_item.created": automation.TriggerEvent.CREATED,
    "work_items.work_item.updated": automation.TriggerEvent.UPDATED,
    "work_items.work_item.status_changed": automation.TriggerEvent.STATUS_CHANGED,
    "work_items.work_item.assigned": automation.TriggerEvent.ASSIGNED,
}
_CONVERSATION = "work_items.conversation.added"
# VMQA-58: the SLA clock's own bookkeeping (its stamp columns, and the escalation lines a firing
# writes beside them). A system save that changed only these is the clock keeping time, not
# someone updating the record: "updated" triggers and workflow waits never hear it. An
# escalation's actions are saves of their own, with their own events. No trigger condition reads
# these fields (they are not among the condition fields), so no rule loses what it could match.
SLA_BOOKKEEPING = frozenset({*sla_service.STAMP_COLUMNS, "sla_escalation", "sla_actions_skipped"})
CANCEL = "cancel"  # the life-cycle action automation stops a record's workflows on


def _stage_of(type_code: object, status_code: object) -> str | None:
    """The stage a staged type's status belongs to (None for other types or unknown codes)."""
    wtype = next((w for w in TYPES.values() if w.code.value == type_code), None)
    if wtype is None or wtype.stages is None or not isinstance(status_code, str):
        return None
    try:
        return wtype.stages.status(status_code).stage
    except KeyError:
        return None


async def read_event(
    session: AsyncSession, envelope: EventEnvelope
) -> Sequence[automation.RecordEvent]:
    """A committed work item event as triggers see it: always one record, or none (S5d)."""
    happened = await _read_one(session, envelope)
    return [] if happened is None else [happened]


async def _read_one(
    session: AsyncSession, envelope: EventEnvelope
) -> automation.RecordEvent | None:
    """A committed work item event as triggers see it (None: nothing to react to)."""
    payload = envelope.payload
    if envelope.event_type == _CONVERSATION:
        return await _conversation(session, envelope)
    event = _RECORD_EVENTS.get(envelope.event_type)
    if event is None:
        return None
    record_id = uuid.UUID(str(payload.get("work_item_id") or envelope.aggregate_id))
    changed: list[str] = []
    known: dict[str, Any] = {}
    action = None
    if event == automation.TriggerEvent.UPDATED:
        changed = list(payload.get("changed_fields") or [])
        if envelope.actor.type == "system" and changed and set(changed) <= SLA_BOOKKEEPING:
            return None
    elif event == automation.TriggerEvent.STATUS_CHANGED:
        changed = ["status", "status_category"]
        known = {"status": payload.get("from_status")}
        # A staged type's move into another stage is also a stage entry (WP-058b S3).
        before = _stage_of(payload.get("type"), payload.get("from_status"))
        after = _stage_of(payload.get("type"), payload.get("to_status"))
        if after is not None and before != after:
            changed.append("stage")
            known["stage"] = before
        action = payload.get("action")
        if action != CANCEL and status_category(payload.get("type"), payload.get("to_status")) == (
            StatusCategory.CANCELED.value
        ):
            # A staged type cancels by a stage move into its canceled status (releases, changes):
            # its workflows stop as an incident's do (lane A's review of #374, REQ-WF-026 AC3).
            action = CANCEL
    elif event == automation.TriggerEvent.ASSIGNED:
        changed = ["group_id", "technician_id"]
    return automation.RecordEvent(
        record_type=str(payload["type"]),
        record_id=record_id,
        event=event,
        changed=changed,
        known_before=known,
        action=action,
    )


async def _conversation(
    session: AsyncSession, envelope: EventEnvelope
) -> automation.RecordEvent | None:
    payload = envelope.payload
    record_id = uuid.UUID(str(payload["work_item_id"]))
    row = (
        await session.execute(
            select(WorkItem.type, WorkItem.requester_id, WorkItem.on_behalf_of_id).where(
                WorkItem.id == record_id, WorkItem.deleted_at.is_(None)
            )
        )
    ).first()
    if row is None:
        return None
    if payload.get("kind") == "note":
        event = automation.TriggerEvent.NOTE_ADDED
    elif (
        payload.get("kind") == "reply"
        and envelope.actor.type == "user"
        and envelope.actor.id
        in {
            str(row.requester_id),
            str(row.on_behalf_of_id),
        }
    ):
        event = automation.TriggerEvent.REQUESTER_REPLIED
    else:
        return None
    return automation.RecordEvent(record_type=str(row.type), record_id=record_id, event=event)


def _facts(wtype: WorkItemType) -> automation.FactsReader:
    async def facts(session: AsyncSession, record_id: uuid.UUID) -> Mapping[str, Any] | None:
        return await items.automation_facts(session, wtype, record_id)

    return facts


def _apply(wtype: WorkItemType) -> automation.Applier:
    async def apply(
        session: AsyncSession,
        record_id: uuid.UUID,
        values: Mapping[str, Any],
        change: automation.AutomatedChange,
    ) -> list[str]:
        values, ref = await _with_group(session, record_id, values, change.ref)
        return await items.automated_update(
            session, wtype, record_id, values, ref=ref, cause_id=change.cause_id
        )

    return apply


async def _with_group(
    session: AsyncSession,
    record_id: uuid.UUID,
    values: Mapping[str, Any],
    ref: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """A trigger that sets a technician moves the record with them (D-154 "rules").

    The trigger's own group for them when it sets one, else theirs; someone inactive, Away or
    out of that group leaves the record with the group only, and the ref says why.
    """
    person = values.get("technician_id")
    if not person:
        return dict(values), dict(ref)
    current = await session.scalar(select(WorkItem.group_id).where(WorkItem.id == record_id))
    group = values.get("group_id")
    placement = await place_person(
        session,
        uuid.UUID(str(person)),
        uuid.UUID(str(group)) if group else None,
        record_group_id=current,
    )
    if placement.unavailable is None:
        return {**values, **placement.values}, dict(ref)
    return {**values, **placement.values}, {
        **ref,
        "unavailable": placement.unavailable.value,
        "person_id": str(person),
    }


def _note(wtype: WorkItemType) -> automation.Noter:
    async def note(
        session: AsyncSession, record_id: uuid.UUID, text: str, change: automation.AutomatedChange
    ) -> None:
        await conversations.automated_note(
            session, wtype, record_id, text, ref=change.ref, cause_id=change.cause_id
        )

    return note


async def _record_migration(
    session: AsyncSession,
    record_id: uuid.UUID,
    ref: Mapping[str, Any],
    old_version: int,
    new_version: int,
) -> None:
    """A workflow run on the record moved to another version: one history line naming it."""
    record = await session.get(WorkItem, record_id)
    if record is None:
        return
    await record_changes(
        session,
        record_type=items.RECORD_TYPE,
        record_id=record.id,
        version=record.version,
        kind="updated",
        changes=[Change("workflow_version", old_version, new_version)],
        source="workflow",
        automation_ref=dict(ref),
        subtype=record.type,
    )


async def _record_stop(
    session: AsyncSession,
    record_id: uuid.UUID,
    ref: Mapping[str, Any],
    reason: str,
    source: str,
) -> None:
    """A person stopped a workflow run on the record: one history line, with their reason.

    The stop's own source (ui or api) with the person as the actor (the session's), and the
    workflow by its name, never its ID (lane C's #636 review); `automation_ref` keeps the IDs.
    """
    record = await session.get(WorkItem, record_id)
    if record is None:
        return
    await record_changes(
        session,
        record_type=items.RECORD_TYPE,
        record_id=record.id,
        version=record.version,
        kind="updated",
        changes=[Change("workflow_stopped", None, str(ref.get("workflow_name") or ""))],
        source=cast("Source", source),
        reason=reason,
        automation_ref=dict(ref),
        subtype=record.type,
    )


def _known_templates(wtype: WorkItemType) -> automation.TemplateCheck:
    async def check(session: AsyncSession, ids: Sequence[uuid.UUID]) -> set[uuid.UUID]:
        if not ids:
            return set()
        found = await session.scalars(
            select(WorkItemTemplate.id).where(
                WorkItemTemplate.id.in_(list(ids)),
                WorkItemTemplate.type == wtype.code.value,
                WorkItemTemplate.deleted_at.is_(None),
            )
        )
        return set(found)

    return check


def _may_edit(wtype: WorkItemType) -> automation.RecordEditCheck:
    async def check(session: AsyncSession, subject: Subject, record_id: uuid.UUID) -> bool:
        return await items.may_edit(session, subject, wtype, record_id)

    return check


def _may_view(wtype: WorkItemType) -> automation.RecordViewCheck:
    async def check(session: AsyncSession, subject: Subject, record_id: uuid.UUID) -> bool:
        return await items.may_view(session, subject, wtype, record_id)

    return check


def _labels(wtype: WorkItemType) -> automation.RecordLabeler:
    async def labels(
        session: AsyncSession, record_ids: Sequence[uuid.UUID]
    ) -> Mapping[uuid.UUID, tuple[str, str]]:
        return await items.labels_of(session, wtype, record_ids)

    return labels


async def _ask_approval(
    session: AsyncSession,
    record_id: uuid.UUID,
    trigger_id: uuid.UUID,
    approvers: Mapping[str, Any],
    rule: str,
) -> str:
    """A rule's ad hoc ask on the record (WP-047a S4; the coordinator's option a)."""
    return await workflow_approvals.ask_for(
        session, record_id, trigger_id=trigger_id, approvers=approvers, rule=rule, source="rule"
    )


def register_triggers() -> None:
    """Give every registered work item type its trigger hooks (module import, after types)."""
    for wtype in TYPES.values():
        current = automation.record_type(wtype.code.value)
        if current is None:
            continue
        automation.register_record_type(
            dataclasses.replace(
                current,
                facts=_facts(wtype),
                apply=_apply(wtype),
                add_note=_note(wtype),
                run_command=workflow_commands.runner(wtype),  # WP-048b, ADR-043 §6
                transition_actions=tuple(a.value for a in items.ACTION_PERMISSION),
                approval_roles=(
                    wtype.roles if wtype.code in workflow_approvals.APPROVAL_TYPES else None
                ),
                notices=wtype.code.value in workflow_commands.NOTICE_TYPES,
                may_edit=_may_edit(wtype),  # ADR-043 §10: run, stop, restart on the record
                may_view=_may_view(wtype),  # a test run shows the record's facts (REQ-WF-022)
                labels=_labels(wtype),  # the workflow overview's record names (S5a)
                close_workflow=workflow_approvals.close_for_instance,  # REQ-WF-026
                ask_approval=(  # WP-047a S4 (REQ-SR-044): a trigger's ad hoc ask
                    _ask_approval if wtype.code in workflow_approvals.APPROVAL_TYPES else None
                ),
                record_migration=_record_migration,  # REQ-WF-021 AC2
                record_stop=_record_stop,  # REQ-SR-054 AC1
                known_templates=_known_templates(wtype),  # REQ-WF-010, -027
            )
        )
    automation.register_event_reader((*_RECORD_EVENTS, _CONVERSATION), read_event)
