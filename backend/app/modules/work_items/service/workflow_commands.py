"""Workflow commands on work items (WP-048b, ADR-043 §6; lane A's review).

Automation's `run_command` port, carried out through this module's public services only, as the
workflow's own identity (its compiled Subject and the worker policy, lane B's review), so every
check a person meets applies: permissions, field rights, stage access, reason and closure rules.

- `move`: a life-cycle action by its code (`transition`); on a staged type, a listed status move
  (`move_status`, ADR-041 §8). System statuses are refused by those services as for anyone.
- `update_fields`: the record's own edit (`update`).
- `add_note`: a note, private unless the node says public (`add_entry`); first response is
  stamped by the tenant's `first_response_on` exactly as for a person's note.

History names the workflow: each call runs inside `history.automated(ref)`, scoped to this
command only, so explicit refs still win and nothing outside the call inherits it. Status events
of a workflow's move are `automatic`, like a rule's.

A refusal is returned as the command's result (its stable code), never raised: the node's error
output decides (ADR-043 §6).
"""

import html
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, BadRequest, PermissionDenied
from app.modules import automation, sla
from app.modules.identity_access import Subject, worker_policy
from app.modules.work_items.domain.conversation import EntryKind, Visibility
from app.modules.work_items.domain.lifecycle import WorkItemAction
from app.modules.work_items.domain.types import WorkItemType
from app.modules.work_items.events import WorkItemWorkflowNotice
from app.modules.work_items.infra.models import WorkItem
from app.modules.work_items.service import (
    conversations,
    notifications,
    parts,
    workflow_approvals,
)
from app.modules.work_items.service import work_items as items
from app.modules.work_items.service.rule_assignment import place_person
from app.shared.events import record_event
from app.shared.history import Source, automated

SOURCE: Source = "workflow"
# The interpreter's command kinds (automation.CommandKind values).
MOVE, UPDATE_FIELDS, ADD_NOTE = "move", "update_fields", "add_note"
ASSIGNMENT_FIELDS = ("group_id", "technician_id")  # set through the assignment path
OPEN_APPROVAL = "open_approval"  # decided later: the result comes with the decision
OPEN_TASKS = "open_tasks"  # done later: the result comes when every task is done
NOTIFY = "notify"  # through the one notification engine (an outbox event), done at once
# WP-047a S4 (REQ-SR-044): an approval node's timeout passed; the result names the output.
EXPIRE_APPROVAL = "expire_approval"
# The types whose notification source maps a workflow notice (REQ-WF-022): incidents now.
NOTICE_TYPES = frozenset({"incident"})


async def _version(session: AsyncSession, record_id: uuid.UUID) -> int | None:
    return await session.scalar(
        select(WorkItem.version).where(WorkItem.id == record_id, WorkItem.deleted_at.is_(None))
    )


def _note_body(text: Mapping[str, Any]) -> str:
    """The note's English text, else the first language given; plain text, escaped."""
    chosen = text.get("en") or next(iter(text.values()), "")
    return f"<p>{html.escape(str(chosen))}</p>"


async def _with_group(
    session: AsyncSession,
    record_id: uuid.UUID,
    payload: Mapping[str, Any],
    ref: Mapping[str, Any],
) -> tuple[Mapping[str, Any], Mapping[str, Any]]:
    """A field step that sets a technician moves the record with them (D-154 "rules", as triggers).

    The step's own group for them when it sets one, else theirs; someone inactive, Away or out of
    that group leaves the record with the group only, and the history ref says why.
    """
    values = dict(payload.get("values", {}))
    person = _id(values.get("technician_id"))
    if person is None:
        return payload, ref
    current = await session.scalar(select(WorkItem.group_id).where(WorkItem.id == record_id))
    placement = await place_person(
        session, person, _id(values.get("group_id")), record_group_id=current
    )
    placed = {**payload, "values": {**values, **placement.values}}
    if placement.unavailable is None:
        return placed, ref
    return placed, {**ref, "unavailable": placement.unavailable.value, "person_id": str(person)}


def _refusal(wtype: WorkItemType, refused: AppError) -> str:
    """The step's error for a refused command, in words the Runs tab can say.

    The record was found just before (`_version`), so a not-found on the record or a permission
    refusal here means the workflow's run-as identity may not see or change it, never that the
    record is gone (the coordinator, 2026-11-11: it read "Work Item Not Found"). The code names
    the identity's missing right only: nothing about the record leaks to anyone.
    """
    # Only the plain "may not": a refusal with its own code (a rule, a state) keeps it, and a
    # licence refusal is EntitlementRequired, never this (lane B's #416 review).
    record_gone = {"work_item_not_found", f"{wtype.code}_not_found", PermissionDenied.code}
    if refused.instance_code in record_gone:
        return "workflow_identity_not_permitted"
    return refused.instance_code


def runner(wtype: WorkItemType) -> automation.CommandRunner:
    """The `run_command` of one work item type."""

    async def run(  # noqa: PLR0913, PLR0917 - the port's signature, positional by contract
        session: AsyncSession,
        subject: Subject,
        record_id: uuid.UUID,
        kind: str,
        payload: Mapping[str, Any],
        ref: Mapping[str, Any],
    ) -> automation.CommandResult:
        version = await _version(session, record_id)
        if version is None:
            return automation.CommandResult(ok=False, error="not_found")
        if kind in {OPEN_APPROVAL, OPEN_TASKS, NOTIFY, EXPIRE_APPROVAL}:
            return await _people_command(
                session, wtype, record_id, kind=kind, payload=payload, ref=ref
            )
        policy = worker_policy()
        if kind == UPDATE_FIELDS:
            payload, ref = await _with_group(session, record_id, payload, ref)
        try:
            with automated(session, ref):
                handled = await _carry_out(
                    session,
                    subject,
                    wtype,
                    record_id,
                    kind=kind,
                    payload=payload,
                    ref=ref,
                    version=version,
                    policy=policy,
                )
        except AppError as refused:  # the person-like checks said no: the node decides
            return automation.CommandResult(ok=False, error=_refusal(wtype, refused))
        if not handled:
            return automation.CommandResult(ok=False, error="command_not_supported")
        return automation.CommandResult(ok=True)

    return run


async def _open_approval(
    session: AsyncSession,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    payload: Mapping[str, Any],
    ref: Mapping[str, Any],
) -> automation.CommandResult:
    """The approval node (REQ-WF-014): one level opened now; the decision continues the node."""
    if wtype.code not in workflow_approvals.APPROVAL_TYPES:
        return automation.CommandResult(ok=False, error="approval_not_offered")
    record = await session.get(WorkItem, record_id)
    if record is None:
        return automation.CommandResult(ok=False, error="not_found")
    try:
        await workflow_approvals.open_for(
            session,
            record,
            instance_id=uuid.UUID(str(ref["instance_id"])),
            command=str(ref["command"]),
            approvers=payload.get("approvers") or {},
            rule=str(payload.get("rule") or "any"),
        )
    except ValueError:  # an approver or a rule the definition should not have held
        return automation.CommandResult(ok=False, error="approval_invalid")
    return automation.CommandResult(ok=True, pending=True)


async def _expire_approval(
    session: AsyncSession,
    record_id: uuid.UUID,
    payload: Mapping[str, Any],
    ref: Mapping[str, Any],
) -> automation.CommandResult:
    """An approval node's timeout (REQ-SR-044): `timed_out`, or the decision made first."""
    record = await session.get(WorkItem, record_id)
    if record is None:
        return automation.CommandResult(ok=False, error="not_found")
    port = await workflow_approvals.expire_for(
        session,
        record,
        instance_id=uuid.UUID(str(ref["instance_id"])),
        command=str(payload.get("opened") or ""),
    )
    return automation.CommandResult(ok=True, port=port)


def _id(value: Any) -> uuid.UUID | None:  # noqa: ANN401 - untrusted JSON
    return uuid.UUID(str(value)) if value else None


async def _people_command(  # noqa: PLR0913 - one command and its context, explicit
    session: AsyncSession,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    *,
    kind: str,
    payload: Mapping[str, Any],
    ref: Mapping[str, Any],
) -> automation.CommandResult:
    """An approval, a checklist or a notice: their results come through the record's own parts."""
    if kind == OPEN_APPROVAL:
        return await _open_approval(session, wtype, record_id, payload, ref)
    if kind == EXPIRE_APPROVAL:
        return await _expire_approval(session, record_id, payload, ref)
    if kind == OPEN_TASKS:
        return await _open_tasks(session, record_id, payload, ref)
    return await _notify(session, wtype, record_id, payload, ref)


async def _notify(
    session: AsyncSession,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    payload: Mapping[str, Any],
    ref: Mapping[str, Any],
) -> automation.CommandResult:
    """The notify node (REQ-WF-022): one outbox event the notification engine sends.

    Never mail from here: the engine resolves the audience, checks each person's access to the
    record and their preferences at send time, and logs the delivery (lane A's design). The
    step's log line says who it skips and which roles name nobody (VMQA-44, D-247), so a
    "Finished" notice never reads as "everyone was told".
    """
    if wtype.code.value not in NOTICE_TYPES:
        return automation.CommandResult(ok=False, error="notify_not_offered")
    audience = payload.get("audience") or {}
    sent = {
        key: [str(v) for v in audience.get(key, [])]
        for key in ("relatives", "user_ids", "group_ids")
    }
    await record_event(
        session,
        WorkItemWorkflowNotice(
            record_id=record_id,
            type=wtype.code.value,
            instance_id=uuid.UUID(str(ref["instance_id"])),
            audience=sent,
            subject={str(k): str(v) for k, v in dict(payload.get("subject") or {}).items()},
            body={str(k): str(v) for k, v in dict(payload.get("body") or {}).items()},
        ),
        aggregate_id=record_id,
    )
    record = await session.get(WorkItem, record_id)
    if record is None:
        return automation.CommandResult(ok=True)
    reach = await notifications.notice_reach(session, record, sent)
    detail: dict[str, Any] = {"told": reach.told}
    if reach.skipped:
        detail["skipped"] = [str(p) for p in reach.skipped]  # IDs: the run view names them
    if reach.empty:
        detail["nobody_for"] = list(reach.empty)
    return automation.CommandResult(ok=True, detail=detail)


async def _open_tasks(
    session: AsyncSession,
    record_id: uuid.UUID,
    payload: Mapping[str, Any],
    ref: Mapping[str, Any],
) -> automation.CommandResult:
    """The task node (REQ-WF-015): its checklist opened now; all done continues the node."""
    record = await session.get(WorkItem, record_id)
    if record is None:
        return automation.CommandResult(ok=False, error="not_found")
    due_days = payload.get("due_days")
    due_at = None
    if isinstance(due_days, int) and not isinstance(due_days, bool):
        # Working days on the record's own calendar (its resolution target's, else the
        # tenant's operating hours), as the record's other business-day rules count.
        calendar = await sla.record_calendar(session, record_id)
        due_at = calendar.add_working_days(datetime.now(UTC), due_days)
    try:
        await parts.open_workflow_tasks(
            session,
            record,
            instance_id=uuid.UUID(str(ref["instance_id"])),
            command=str(ref["command"]),
            titles=[dict(t) for t in payload.get("titles") or []],
            owner_id=_id(payload.get("owner_user_id")),
            group_id=_id(payload.get("owner_group_id")),
            due_at=due_at,
        )
    except ValueError:  # an owner id the definition should not have held
        return automation.CommandResult(ok=False, error="tasks_invalid")
    return automation.CommandResult(ok=True, pending=True)


async def _carry_out(  # noqa: PLR0913 - the command and its context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    *,
    kind: str,
    payload: Mapping[str, Any],
    ref: Mapping[str, Any],
    version: int,
    policy: Any,  # noqa: ANN401 - identity's worker policy (holders and subjects)
) -> bool:
    """Carry out one command; False: not a command this module knows."""
    if kind == MOVE:
        raw = payload.get("action")
        if not isinstance(raw, str) or raw == "":
            # A move with no action is the definition's fault: a clear refusal, never "None"
            # sent on as a target (lane A's review).
            raise BadRequest(code="workflow_move_without_action")
        action = raw
        if action in {a.value for a in WorkItemAction}:
            await items.transition(
                session,
                subject,
                wtype,
                record_id,
                WorkItemAction(action),
                expected_version=version,
                reason_code=None,
                reason_text=None,
                source=SOURCE,
                holders=policy,
            )
        else:  # a staged type's listed status move (ADR-041 §8)
            await items.move_status(
                session,
                subject,
                wtype,
                record_id,
                target=action,
                expected_version=version,
                reason_code=None,
                reason_text=None,
                source=SOURCE,
            )
    elif kind == UPDATE_FIELDS:
        values = dict(payload.get("values", {}))
        # The group and technician go through the assignment path, as a trigger's do (D-154
        # "rules"): `update` edits fields only and never assignment, so a workflow setting a
        # technician changed nothing before. History names the workflow, and a person left out
        # tells the workflow's owner.
        assignment = {k: values.pop(k) for k in ASSIGNMENT_FIELDS if k in values}
        if values:
            await items.update(
                session,
                subject,
                wtype,
                record_id,
                expected_version=version,
                values=values,
                source=SOURCE,
            )
        if assignment:
            await items.automated_update(
                session,
                wtype,
                record_id,
                assignment,
                ref=ref,
                cause_id=uuid.UUID(str(ref["instance_id"])),
                source=SOURCE,
            )
    elif kind == ADD_NOTE:
        await conversations.add_entry(
            session,
            subject,
            wtype,
            record_id,
            kind=EntryKind.NOTE,
            visibility=Visibility.PRIVATE if payload.get("private", True) else Visibility.PUBLIC,
            body=_note_body(dict(payload.get("text", {}))),
            reply_mode=None,
            to=(),
            cc=(),
            source=SOURCE,
            policy=policy,
        )
    else:
        return False
    return True
