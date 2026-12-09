"""Triggers: run after a change is committed, from its event (WP-029 part 2).

Requirements: REQ-RUL-009, 010, 028; REQ-WF-003 "after".

The consumer `automation__triggers` reads each committed record event through the publishing
module's reader. A rolled-back save never reaches the outbox, and the consumer's idempotency
record means a redelivered event runs nothing twice. Each trigger's actions run in order, each
in its own savepoint: a failed action is logged as failed with its reason and the others still
apply. Every automated change carries its run log entry as the event's cause, so the next
event knows its chain: depth and triggers. The loop guard stops a chain at a clear limit, logs
it, marks the record and tells the owners once.
"""

import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.core.errors import AppError, Conflict, NotFound, PermissionDenied
from app.modules import licensing
from app.modules.automation.domain import field_refs
from app.modules.automation.domain.field_refs import sealed_problems, sealed_untouched
from app.modules.automation.domain.rules import (
    MAX_RULES,
    NAME_MAX,
    ActionMode,
    JsonValue,
    RuleState,
    matches,
)
from app.modules.automation.domain.triggers import (
    Cause,
    ChainLink,
    LoopStop,
    TriggerActionKind,
    TriggerEvent,
    before_from,
    check_trigger,
    loop_stop,
)
from app.modules.automation.domain.workflows import approvers_problem
from app.modules.automation.events import (
    AutomationChanged,
    AutomationRuleFailing,
    AutomationRunsChanged,
    AutomationStopped,
)
from app.modules.automation.infra.models import (
    AutomationRun,
    AutomationTrigger,
    TransitionSetting,
    Workflow,
    WorkflowInstance,
)
from app.modules.automation.service import workflow_runtime
from app.modules.automation.service.access import action_problems, require_area
from app.modules.automation.service.business_rules import (
    DESCRIPTION_MAX,
    _text,
    invalid_fields,
    person_group_problems,
)
from app.modules.automation.service.registry import (
    AutomatedChange,
    RecordEvent,
    RecordType,
    each_record,
    event_reader,
)
from app.modules.automation.service.registry import record_type as registered
from app.modules.identity_access import Subject
from app.shared.db.repository import Repository
from app.shared.events import EventEnvelope, record_event
from app.shared.history import Source
from app.shared.history.config import (
    ConfigHistory,
    config_history,
    find,
    record_config,
    record_order,
    restorable,
    restoring,
)
from app.shared.ids import new_id

RECORD_TYPE = "automation_trigger"  # its configuration history (REQ-RUL-026)
RESTORABLE = (
    "name",
    "description",
    "events",
    "site_id",
    "conditions",
    "actions",
    "fire_on_own_change",
    "state",
)
TOLD_AGAIN_AFTER = timedelta(hours=1)  # a loop stop is told once per record per hour
# REQ-RUL-027: this many failed runs of one trigger within the window tell its admins, at most
# once an hour per trigger. Constants in R1; tenant settings later (the coordinator, 12-06).
FAILURES_TO_ALERT = 3
_ALERT_LOCK = 724127  # first key of the two-int advisory lock: "failing-rule alert"
FAILURE_WINDOW = timedelta(minutes=60)
# Every work item event a trigger or a transition "after" may react to (the consumer's filter).
TRIGGER_EVENT_TYPES = (
    "work_items.work_item.created",
    "work_items.work_item.updated",
    "work_items.work_item.status_changed",
    "work_items.work_item.assigned",
    "work_items.conversation.added",
    # WP-053 S5d: configuration items (cmdb's reader). Every event type a module registers a
    # reader for must be here, or the consumers never hear it: tests/test_trigger_offers.py.
    "cmdb.ci.created",
    "cmdb.ci.updated",
    "cmdb.relationship.changed",
    "cmdb.downtime.changed",  # a downtime becoming active (downtime_started)
)


class TriggerRepository(Repository[AutomationTrigger]):
    """Triggers of the session's tenant."""

    model = AutomationTrigger


# --- definitions ---------------------------------------------------------------------------------


async def check(
    session: AsyncSession, values: Mapping[str, Any]
) -> tuple[dict[str, Any], list[tuple[str, str, Mapping[str, Any]]]]:
    """Cleaned values and their problems, against the trigger's record type (REQ-RUL-029)."""
    kind = registered(str(values.get("record_type", "")))
    if kind is None:
        return {}, [("record_type", "unknown_record_type", {})]
    fields = await kind.fields(session)
    problems: list[tuple[str, str, Mapping[str, Any]]] = []
    name = _text(values.get("name"))
    if name is None:
        problems.append(("name", "required", {}))
    elif len(name) > NAME_MAX:
        problems.append(("name", "value_too_long", {"max_length": NAME_MAX}))
    description = _text(values.get("description"))
    if description is not None and len(description) > DESCRIPTION_MAX:
        problems.append(("description", "value_too_long", {"max_length": DESCRIPTION_MAX}))
    problems += check_trigger(values, fields, kind.offered_events)
    problems += sealed_problems(
        fields, {"conditions": values.get("conditions"), "actions": values.get("actions")}
    )
    if kind.add_note is None:  # WP-053 S5d: a type with no notes (a CI) is never given one
        problems += [
            (f"actions.{i}.kind", "action_not_offered", {"kind": TriggerActionKind.NOTE.value})
            for i, action in enumerate(values.get("actions") or [])
            if isinstance(action, Mapping) and action.get("kind") == TriggerActionKind.NOTE.value
        ]
    actions = values.get("actions") or []
    if not problems:
        settable = {a["field"]: a.get("value") for a in actions if a.get("kind") == "set"}
        found = dict(await kind.check_values(session, settable))
        found = await person_group_problems(session, settable) | found
        for field, code in found.items():
            index = next(i for i, a in enumerate(actions) if a.get("field") == field)
            problems.append((f"actions.{index}.value", code, {"field": field}))
    state = values.get("state", RuleState.DRAFT.value)
    if state not in {s.value for s in RuleState}:
        problems.append(("state", "invalid_choice", {}))
    if not problems:
        enabled = state == RuleState.ENABLED.value
        problems += await _workflow_problems(session, kind.code, actions, enabled=enabled)
        problems += await _ask_problems(session, kind, actions)
    cleaned = {
        "record_type": kind.code,
        "name": name,
        "description": description,
        "events": sorted(set(values.get("events") or [])),
        "site_id": values.get("site_id"),
        "conditions": values.get("conditions"),
        "actions": [_clean_action(a) for a in actions],
        "fire_on_own_change": bool(values.get("fire_on_own_change", False)),
        "state": state,
    }
    return cleaned, problems


async def _workflow_problems(
    session: AsyncSession, record_type: str, actions: Sequence[Mapping[str, Any]], *, enabled: bool
) -> list[tuple[str, str, Mapping[str, Any]]]:
    """A "start a workflow" action names a workflow of this record type that can start.

    A draft trigger may name a workflow not yet published or switched on (both are prepared
    together); an enabled one may not. One switched off later is logged on the run instead.
    """
    problems: list[tuple[str, str, Mapping[str, Any]]] = []
    for index, action in enumerate(actions):
        if action.get("kind") != TriggerActionKind.START_WORKFLOW.value:
            continue
        where = f"actions.{index}.workflow_id"
        workflow = await session.get(Workflow, uuid.UUID(str(action["workflow_id"])))
        if workflow is None or workflow.deleted_at is not None:
            problems.append((where, "workflow_not_found", {}))
        elif workflow.record_type != record_type:
            problems.append((where, "workflow_wrong_record_type", {}))
        elif enabled and workflow.published_version is None:
            problems.append((where, "workflow_not_published", {}))
        elif enabled and not workflow.enabled:
            problems.append((where, "workflow_disabled", {}))
    return problems


async def _ask_problems(
    session: AsyncSession, kind: RecordType, actions: Sequence[Mapping[str, Any]]
) -> list[tuple[str, str, Mapping[str, Any]]]:
    """A "start an approval" action (WP-047a S4, REQ-SR-044; lane C's shape).

    Offered only by a type whose approvals can be decided (`approval_roles`), else
    `action_not_offered`; its approvers checked by the approval node's own function (one rule
    for both); behind the workflows licence (Professional), checked again at run.
    """
    problems: list[tuple[str, str, Mapping[str, Any]]] = []
    for index, action in enumerate(actions):
        if action.get("kind") != TriggerActionKind.START_APPROVAL.value:
            continue
        if kind.approval_roles is None or kind.ask_approval is None:
            problems.append(
                (f"actions.{index}.kind", "action_not_offered", {"kind": "start_approval"})
            )
            continue
        found = approvers_problem(action.get("approvers"), frozenset(kind.approval_roles))
        if found is not None:
            problems.append((f"actions.{index}.approvers", found[1], found[2]))
        elif not await licensing.has_feature(_tenant(session), licensing.Feature.WORKFLOWS):
            raise PermissionDenied(
                code="entitlement_required", params={"feature": licensing.Feature.WORKFLOWS.value}
            )
    return problems


def _clean_action(action: Mapping[str, Any]) -> dict[str, Any]:
    if action.get("kind") == TriggerActionKind.START_WORKFLOW.value:
        return {"kind": "start_workflow", "workflow_id": str(action.get("workflow_id"))}
    if action.get("kind") == TriggerActionKind.START_APPROVAL.value:
        return {
            "kind": "start_approval",
            "approvers": {
                key: [str(v) for v in (action.get("approvers") or {}).get(key, [])]
                for key in ("user_ids", "group_ids", "roles")
            },
            "rule": str(action.get("rule") or "any"),
        }
    if action.get("kind") == TriggerActionKind.NOTE.value:
        return {"kind": "note", "text": str(action.get("text") or "").strip()}
    return {
        "kind": "set",
        "field": action.get("field"),
        "value": action.get("value"),
        "mode": action.get("mode", ActionMode.FILL_EMPTY.value),
    }


async def list_triggers(session: AsyncSession, record_type: str) -> list[AutomationTrigger]:
    """A type's triggers in their order (drafts and disabled ones included)."""
    rows = await session.scalars(
        select(AutomationTrigger)
        .where(AutomationTrigger.record_type == record_type, AutomationTrigger.deleted_at.is_(None))
        .order_by(AutomationTrigger.position, AutomationTrigger.created_at, AutomationTrigger.id)
    )
    return list(rows)


async def _changed(session: AsyncSession, trigger: AutomationTrigger, change: str) -> None:
    await record_event(
        session,
        AutomationChanged(
            kind="trigger",
            definition_id=trigger.id,
            record_type=trigger.record_type,
            change=change,  # type: ignore[arg-type]  # one of the Literal's values
        ),
        aggregate_id=trigger.id,
        aggregate_version=trigger.version,
    )


def _author_problems(
    author: Subject, values: Mapping[str, Any]
) -> list[tuple[str, str, Mapping[str, Any]]]:
    """What the author may not put in this trigger.

    Fields they do not see in clear (ADR-047 §8), and actions that reach beyond the record,
    which only `automation.manage` saves (WP-048a S3: a workflow can call out).
    """
    named = field_refs.refused(
        author.field_access,
        str(values.get("record_type", "")),
        [values.get("conditions"), values.get("actions")],
    )
    return [("conditions", "field_not_permitted", {"field": f}) for f in named] + action_problems(
        author, values.get("actions")
    )


def snapshot(trigger: AutomationTrigger) -> dict[str, Any]:
    """The trigger as one version of its history (JSON)."""
    return {
        "name": trigger.name,
        "description": trigger.description,
        "events": list(trigger.events),
        "site_id": str(trigger.site_id) if trigger.site_id else None,
        "conditions": trigger.conditions,
        "actions": trigger.actions,
        "fire_on_own_change": trigger.fire_on_own_change,
        "state": trigger.state,
    }


async def create_trigger(
    session: AsyncSession, values: Mapping[str, Any], *, author: Subject, source: Source = "api"
) -> AutomationTrigger:
    """A new trigger, last in its type's order; a draft unless switched on deliberately.

    The author's area is the body's record type (WP-048a S3).
    """
    require_area(author, str(values.get("record_type", "")))
    cleaned, problems = await check(session, values)
    problems += _author_problems(author, values)
    if problems:
        raise invalid_fields(problems)
    existing = await list_triggers(session, cleaned["record_type"])
    if len(existing) >= MAX_RULES:
        raise Conflict(code="too_many_rules", params={"max": MAX_RULES})
    context = session.info[SESSION_TENANT_KEY]
    trigger = await TriggerRepository(session).add(
        AutomationTrigger(
            **cleaned,
            position=max((t.position for t in existing), default=0) + 1,
            owner_id=context.user_id,
        )
    )
    await record_config(
        session,
        record_type=RECORD_TYPE,
        record_id=trigger.id,
        version=trigger.version,
        before=None,
        after=snapshot(trigger),
        source=source,
    )
    await _changed(session, trigger, "created")
    return trigger


async def update_trigger(  # noqa: PLR0913 - the trigger, its values and the save's parts
    session: AsyncSession,
    trigger_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    expected_version: int,
    author: Subject,
    source: Source = "api",
) -> AutomationTrigger:
    """Change a trigger (If-Match). Its record type never changes, and decides the area."""
    current = await TriggerRepository(session).get(trigger_id)
    require_area(author, current.record_type)
    before = snapshot(current)
    merged = {
        "record_type": current.record_type,
        "name": current.name,
        "description": current.description,
        "events": current.events,
        "site_id": current.site_id,
        "conditions": current.conditions,
        "actions": current.actions,
        "fire_on_own_change": current.fire_on_own_change,
        "state": current.state,
        **{k: v for k, v in values.items() if k != "record_type"},
    }
    cleaned, problems = await check(session, merged)
    problems = sealed_untouched(problems, values, ("conditions", "actions"))
    problems += _author_problems(author, merged)
    if problems:
        raise invalid_fields(problems)
    cleaned.pop("record_type")
    trigger = await TriggerRepository(session).update(
        trigger_id, expected_version=expected_version, changes=cleaned
    )
    await record_config(
        session,
        record_type=RECORD_TYPE,
        record_id=trigger.id,
        version=trigger.version,
        before=before,
        after=snapshot(trigger),
        source=source,
    )
    await _changed(session, trigger, "updated")
    return trigger


async def trigger_versions(
    session: AsyncSession, trigger_id: uuid.UUID, *, reader: Subject
) -> tuple[AutomationTrigger, ConfigHistory]:
    """The trigger and its versions (newest first); its area's managers only."""
    trigger = await TriggerRepository(session).get(trigger_id)
    require_area(reader, trigger.record_type)
    history = await config_history(
        session, RECORD_TYPE, trigger_id, current=snapshot(trigger), current_version=trigger.version
    )
    return trigger, history


async def restore_trigger(  # noqa: PLR0913 - the trigger, the version and the save's parts
    session: AsyncSession,
    trigger_id: uuid.UUID,
    version: int,
    *,
    expected_version: int,
    author: Subject,
    source: Source = "api",
) -> AutomationTrigger:
    """Bring back an earlier version through the normal change (REQ-RUL-026 AC2)."""
    _, history = await trigger_versions(session, trigger_id, reader=author)
    found = find(history, version)
    if found is None:
        raise NotFound(code="config_version_not_found", params={"version": version})
    content = restorable(found)
    values = {k: content[k] for k in RESTORABLE if k in content}
    if values.get("site_id") is not None:
        values["site_id"] = uuid.UUID(str(values["site_id"]))
    with restoring(session, version):
        return await update_trigger(
            session,
            trigger_id,
            values,
            expected_version=expected_version,
            author=author,
            source=source,
        )


async def delete_trigger(
    session: AsyncSession, trigger_id: uuid.UUID, *, expected_version: int, actor: Subject
) -> None:
    """Remove a trigger (kept for the history and log entries that name it); area: stored type."""
    current = await TriggerRepository(session).get(trigger_id)
    require_area(actor, current.record_type)
    before = snapshot(current)
    trigger = await TriggerRepository(session).soft_delete(
        trigger_id, expected_version=expected_version
    )
    await record_config(
        session,
        record_type=RECORD_TYPE,
        record_id=trigger.id,
        version=trigger.version,
        before=before,
        after=None,
        source="api",
    )
    await _changed(session, trigger, "deleted")


async def reorder_triggers(
    session: AsyncSession, record_type: str, trigger_ids: Sequence[uuid.UUID], *, actor: Subject
) -> list[AutomationTrigger]:
    """The new order of a type's triggers; the list must name each of them exactly once."""
    require_area(actor, record_type)
    triggers = await list_triggers(session, record_type)
    if sorted(t.id for t in triggers) != sorted(trigger_ids) or len(set(trigger_ids)) != len(
        trigger_ids
    ):
        raise Conflict(code="order_out_of_date")
    by_id = {t.id: t for t in triggers}
    for position, trigger_id in enumerate(trigger_ids, start=1):
        moved = by_id[trigger_id]
        if moved.position != position:
            old = moved.position
            moved.position = position
            moved.version += 1
            # Keeps the trigger's versions contiguous for its history (REQ-RUL-026).
            await record_order(
                session,
                record_type=RECORD_TYPE,
                record_id=trigger_id,
                version=moved.version,
                old=old,
                new=position,
            )
    await session.flush()
    context = session.info[SESSION_TENANT_KEY]
    await record_event(
        session,
        AutomationChanged(
            kind="trigger", definition_id=None, record_type=record_type, change="reordered"
        ),
        aggregate_id=context.tenant_id,
    )
    return [by_id[i] for i in trigger_ids]


# --- running -------------------------------------------------------------------------------------


async def _cause(session: AsyncSession, envelope: EventEnvelope) -> Cause:
    """The chain an event belongs to: its cause is a run log entry of an earlier trigger."""
    if envelope.causation_id is None:
        return Cause()
    run = await session.get(AutomationRun, envelope.causation_id)
    if run is None or run.kind != "trigger":
        return Cause()
    detail = run.detail or {}
    chain = tuple(ChainLink(str(c["id"]), str(c["name"])) for c in detail.get("chain", []))
    return Cause(int(detail.get("depth", len(chain))), chain)


async def _recent_changes(session: AsyncSession, record_id: uuid.UUID) -> int:
    since = datetime.now(UTC) - timedelta(minutes=1)
    count = await session.scalar(
        select(func.count())
        .select_from(AutomationRun)
        .where(
            AutomationRun.record_id == record_id,
            AutomationRun.kind == "trigger",
            AutomationRun.outcome.in_(("applied", "partial")),
            AutomationRun.occurred_at >= since,
        )
    )
    return int(count or 0)


def _definitions(
    triggers: Sequence[AutomationTrigger],
    happened: RecordEvent,
    kind: RecordType,
) -> list[tuple[ChainLink, AutomationTrigger | None, Mapping[str, Any] | None, list[Any]]]:
    # Only the events the type still offers (WP-053 S5d, lane C's shape): a stored trigger on an
    # event its type no longer offers is read here and never runs. The one place that decides.
    # Each trigger is listed once, however many of its events match (one run per event).
    codes = {e.value for e in kind.offered_events}
    return [
        (ChainLink(str(t.id), t.name), t, t.conditions, list(t.actions))
        for t in triggers
        if _fires(
            [e for e in t.events if e in codes],
            happened,
            status_is_an_edit=kind.status_is_an_edit,
        )
    ]


def _fires(
    events: Sequence[str], happened: RecordEvent, *, status_is_an_edit: bool = False
) -> bool:
    """Whether a trigger listening to `events` reacts to this event.

    A stage entry is a status move whose stage changed (WP-058b S3): one event, so a trigger
    listening to both status_changed and stage_entered still runs once. Where the status is an
    ordinary field (a CI's state, S5d), a save that changed it and something else is also an
    "updated" one; its reader lists the status among the changed fields.
    """
    if happened.event is None:
        return False
    if happened.event.value in events:
        return True
    if (
        status_is_an_edit
        and happened.event == TriggerEvent.STATUS_CHANGED
        and TriggerEvent.UPDATED.value in events
        and len(set(happened.changed)) > 1
    ):
        return True
    return (
        TriggerEvent.STAGE_ENTERED.value in events
        and happened.event == TriggerEvent.STATUS_CHANGED
        and "stage" in happened.changed
    )


async def _transition_after(
    session: AsyncSession, happened: RecordEvent
) -> list[tuple[ChainLink, AutomationTrigger | None, Mapping[str, Any] | None, list[Any]]]:
    if happened.event != TriggerEvent.STATUS_CHANGED or happened.action is None:
        return []
    setting = await session.get(
        TransitionSetting, (_tenant(session), happened.record_type, happened.action)
    )
    if setting is None or not setting.after_actions:
        return []
    return [
        (
            ChainLink(f"transition:{happened.action}", happened.action),
            None,
            None,
            list(setting.after_actions),
        )
    ]


async def _candidates(
    session: AsyncSession, happened: RecordEvent, kind: RecordType
) -> list[tuple[ChainLink, AutomationTrigger | None, Mapping[str, Any] | None, list[Any]]]:
    """A move's "after" actions first, then the enabled triggers for the event, in order."""
    triggers = await session.scalars(
        select(AutomationTrigger)
        .where(
            AutomationTrigger.record_type == happened.record_type,
            AutomationTrigger.state == RuleState.ENABLED.value,
            AutomationTrigger.deleted_at.is_(None),
        )
        .order_by(AutomationTrigger.position, AutomationTrigger.created_at, AutomationTrigger.id)
    )
    return [
        *await _transition_after(session, happened),
        *_definitions(list(triggers), happened, kind),
    ]


def _applies(
    trigger: AutomationTrigger | None,
    conditions: Mapping[str, Any] | None,
    before: Mapping[str, JsonValue],
    after: Mapping[str, JsonValue],
) -> bool:
    site = trigger.site_id if trigger is not None else None
    if site is not None and str(after.get("site_id")) != str(site):
        return False
    return matches(conditions, before, after)


def _tenant(session: AsyncSession) -> uuid.UUID:
    return uuid.UUID(str(session.info[SESSION_TENANT_KEY].tenant_id))


async def on_record_event(envelope: EventEnvelope, session: AsyncSession | None) -> None:
    """Consumer: run the triggers (and a move's "after" actions) for one committed event."""
    assert session is not None  # noqa: S101 - transactional consumer
    reader = event_reader(envelope.event_type)
    found = await reader(session, envelope) if reader is not None else ()
    # Each record on its own (WP-053 S5d, lane C's (b)): a loop stop or a record gone ends only
    # that record, never the others the event touched.
    for happened in each_record(found):
        await _on_one(session, envelope, happened)


async def _on_one(session: AsyncSession, envelope: EventEnvelope, happened: RecordEvent) -> None:
    """The triggers (and a move's "after" actions) for one record the event touched."""
    kind = registered(happened.record_type)
    if kind is None or kind.facts is None:
        return
    candidates = await _candidates(session, happened, kind)
    if not candidates:
        return
    cause = await _cause(session, envelope)
    # Conditions see the record as the event left it: a later trigger never reacts to what an
    # earlier one changed here (that change has its own event and chain).
    seen = await kind.facts(session, happened.record_id)
    if seen is None:
        return  # deleted meanwhile: nothing to act on
    before = before_from(seen, happened.changed, happened.known_before)
    for link, trigger, conditions, actions in candidates:
        if not _applies(trigger, conditions, before, seen):
            continue
        stop = loop_stop(
            cause,
            link.trigger_id,
            fire_on_own_change=trigger.fire_on_own_change if trigger is not None else False,
            recent_changes=await _recent_changes(session, happened.record_id),
        )
        if stop == LoopStop.OWN_CHANGE:
            await _log(session, happened, link, "own_change", {"event_id": str(envelope.event_id)})
            continue
        if stop is not None:
            await _stopped(session, happened, cause.then(link), stop)
            return
        latest = await kind.facts(session, happened.record_id)
        if latest is None:
            return
        await _run(
            session,
            kind=kind,
            happened=happened,
            link=link,
            actions=actions,
            current=latest,
            cause=cause.then(link),
            envelope=envelope,
        )


async def _run(  # noqa: PLR0913 - one trigger's run and its context, explicit
    session: AsyncSession,
    *,
    kind: RecordType,
    happened: RecordEvent,
    link: ChainLink,
    actions: Sequence[Mapping[str, Any]],
    current: Mapping[str, JsonValue],
    cause: Cause,
    envelope: EventEnvelope,
) -> None:
    """One trigger's actions in order, each in its own savepoint (REQ-RUL-010)."""
    run_id = new_id()
    is_transition = link.trigger_id.startswith("transition:")
    ref: dict[str, Any] = (
        {"kind": "transition", "action": link.name}
        if is_transition
        else {"kind": "trigger", "trigger_id": link.trigger_id, "trigger": link.name}
    )
    change = AutomatedChange(ref=ref, cause_id=run_id)
    outcomes = [
        await _action(
            session,
            kind=kind,
            record_id=happened.record_id,
            action=a,
            current=current,
            change=change,
            cause=envelope.causation_id,
        )
        for a in actions
    ]
    outcome = _overall([o["outcome"] for o in outcomes])
    session.add(
        AutomationRun(
            tenant_id=_tenant(session),
            id=run_id,
            record_type=happened.record_type,
            record_id=happened.record_id,
            kind="trigger",
            automation_id=None if is_transition else uuid.UUID(link.trigger_id),
            automation_name=link.name,
            outcome=outcome,
            detail={
                "event_id": str(envelope.event_id),
                "source": "transition" if is_transition else "trigger",
                "depth": cause.depth,
                "chain": [{"id": c.trigger_id, "name": c.name} for c in cause.chain],
                "actions": outcomes,
            },
        )
    )
    await session.flush()
    if outcome in {"failed", "partial"}:
        # The run log follows the record type's list for runs that changed the record; a failure
        # changes nothing, so it says so itself (the coordinator, #769; same transaction, rule b).
        await record_event(
            session,
            AutomationRunsChanged(record_type=happened.record_type),
            aggregate_id=run_id,
        )
    if outcome == "failed" and not is_transition:
        await _failing(session, happened, uuid.UUID(link.trigger_id), link.name)


async def _failing(
    session: AsyncSession, happened: RecordEvent, trigger_id: uuid.UUID, name: str
) -> None:
    """REQ-RUL-027: the trigger's admins are told once it keeps failing (once an hour at most).

    Windows are measured on the database's clock, as `occurred_at` is written. Two deliveries
    failing together are serialised on the trigger (a transaction lock) before the "already
    told" check, so they never tell twice.
    """
    now = func.now()
    failures = int(
        await session.scalar(
            select(func.count())
            .select_from(AutomationRun)
            .where(
                AutomationRun.automation_id == trigger_id,
                AutomationRun.kind == "trigger",
                AutomationRun.outcome == "failed",
                AutomationRun.occurred_at >= now - FAILURE_WINDOW,
            )
        )
        or 0
    )
    if failures < FAILURES_TO_ALERT:
        return
    await session.execute(
        select(func.pg_advisory_xact_lock(_ALERT_LOCK, func.hashtext(str(trigger_id))))
    )
    told = await session.scalar(
        select(func.count())
        .select_from(AutomationRun)
        .where(
            AutomationRun.automation_id == trigger_id,
            AutomationRun.kind == "failure_alert",
            AutomationRun.occurred_at >= now - TOLD_AGAIN_AFTER,
        )
    )
    if told:
        return
    session.add(
        AutomationRun(
            tenant_id=_tenant(session),
            record_type=happened.record_type,
            record_id=happened.record_id,
            kind="failure_alert",
            automation_id=trigger_id,
            automation_name=name,
            outcome="failing",
            detail={"failures": failures, "window_minutes": _minutes(FAILURE_WINDOW)},
        )
    )
    await session.flush()
    await record_event(
        session,
        AutomationRuleFailing(
            automation_id=trigger_id,
            record_type=happened.record_type,
            failures=failures,
            window_minutes=_minutes(FAILURE_WINDOW),
        ),
        aggregate_id=trigger_id,
    )


def _minutes(span: timedelta) -> int:
    return int(span.total_seconds() // 60)


def _overall(outcomes: Sequence[str]) -> str:
    """A run's outcome from its actions': failed, partial, applied or no change."""
    failed, applied = "failed" in outcomes, "applied" in outcomes
    if failed:
        return "partial" if applied else "failed"
    return "applied" if applied else "no_change"


async def _action(  # noqa: PLR0913 - the action and the record it works on, explicit
    session: AsyncSession,
    *,
    kind: RecordType,
    record_id: uuid.UUID,
    action: Mapping[str, Any],
    current: Mapping[str, JsonValue],
    change: AutomatedChange,
    cause: uuid.UUID | None,
) -> dict[str, Any]:
    """Run one action; a failure is rolled back to its savepoint and reported, never raised."""
    shown = {"kind": action.get("kind"), "field": action.get("field")}
    if action.get("kind") == TriggerActionKind.START_WORKFLOW.value:
        shown = {"kind": action.get("kind"), "workflow_id": action.get("workflow_id")}
    if action.get("kind") == TriggerActionKind.START_APPROVAL.value:
        shown = {"kind": action.get("kind")}
    try:
        async with session.begin_nested():
            if action.get("kind") == TriggerActionKind.START_WORKFLOW.value:
                result = await _start_workflow(session, kind, record_id, action, cause)
            elif action.get("kind") == TriggerActionKind.START_APPROVAL.value:
                result = await _start_approval(session, kind, record_id, action, change)
            elif action.get("kind") == TriggerActionKind.NOTE.value:
                result = await _note(session, kind, record_id, action, change)
            else:
                result = await _set(
                    session,
                    kind=kind,
                    record_id=record_id,
                    action=action,
                    current=current,
                    change=change,
                )
    except AppError as error:
        # A workflow's refusal says which (already running, switched off ...), not "conflict".
        starting = action.get("kind") == TriggerActionKind.START_WORKFLOW.value
        result = {"outcome": "failed", "reason": error.instance_code if starting else error.code}
    return {**shown, **result}


async def _start_workflow(
    session: AsyncSession,
    kind: RecordType,
    record_id: uuid.UUID,
    action: Mapping[str, Any],
    cause: uuid.UUID | None,
) -> dict[str, Any]:
    """Start the workflow on the record (REQ-WF-010), as the workflow's run-as identity.

    Loop guard: a change the workflow itself made (its event's cause is one of the workflow's
    instances, `workflow_runtime`) never starts that workflow again. Already running, switched
    off or unpublished are Conflicts: the caller logs their code and the other actions still run.
    """
    workflow_id = uuid.UUID(str(action.get("workflow_id")))
    caused = await session.get(WorkflowInstance, cause) if cause is not None else None
    if caused is not None and caused.workflow_id == workflow_id:
        return {"outcome": "kept", "reason": "own_change"}
    instance = await workflow_runtime.start(
        session, workflow_id=workflow_id, record_type=kind.code, record_id=record_id, how="trigger"
    )
    return {"outcome": "applied", "instance_id": str(instance.id)}


async def _start_approval(
    session: AsyncSession,
    kind: RecordType,
    record_id: uuid.UUID,
    action: Mapping[str, Any],
    change: AutomatedChange,
) -> dict[str, Any]:
    """Ask named approvers on the record (WP-047a S4; the coordinator's option a).

    Never an error that stops the other actions: a lapsed licence skips (`approval_feature_lapsed`),
    and an ask already pending is kept (`approval_pending`), so a rule never asks twice.
    """
    trigger_id = change.ref.get("trigger_id") if change.ref else None
    if kind.ask_approval is None or trigger_id is None:  # pragma: no cover - checked on save
        return {"outcome": "failed", "reason": "not_supported"}
    if not await licensing.has_feature(_tenant(session), licensing.Feature.WORKFLOWS):
        return {"outcome": "kept", "reason": "approval_feature_lapsed"}
    found = await kind.ask_approval(
        session,
        record_id,
        uuid.UUID(str(trigger_id)),
        dict(action.get("approvers") or {}),
        str(action.get("rule") or "any"),
    )
    return {"outcome": "applied"} if found == "applied" else {"outcome": "kept", "reason": found}


async def _note(
    session: AsyncSession,
    kind: RecordType,
    record_id: uuid.UUID,
    action: Mapping[str, Any],
    change: AutomatedChange,
) -> dict[str, Any]:
    if kind.add_note is None:
        return {"outcome": "failed", "reason": "not_supported"}
    await kind.add_note(session, record_id, str(action.get("text") or ""), change)
    return {"outcome": "applied"}


async def _set(  # noqa: PLR0913 - the action and the record it works on, explicit
    session: AsyncSession,
    *,
    kind: RecordType,
    record_id: uuid.UUID,
    action: Mapping[str, Any],
    current: Mapping[str, JsonValue],
    change: AutomatedChange,
) -> dict[str, Any]:
    if kind.apply is None:
        return {"outcome": "failed", "reason": "not_supported"}
    field = str(action.get("field"))
    filled = current.get(field) not in (None, "", [])
    if action.get("mode") != ActionMode.OVERWRITE.value and filled:
        return {"outcome": "kept", "reason": "has_value"}
    problems = await kind.check_values(session, {field: action.get("value")})
    if problems:
        return {"outcome": "failed", "reason": problems[field]}
    changed = await kind.apply(session, record_id, {field: action.get("value")}, change)
    return {"outcome": "applied" if changed else "no_change"}


async def _log(
    session: AsyncSession,
    happened: RecordEvent,
    link: ChainLink,
    outcome: str,
    detail: Mapping[str, Any],
) -> None:
    session.add(
        AutomationRun(
            tenant_id=_tenant(session),
            record_type=happened.record_type,
            record_id=happened.record_id,
            kind="trigger",
            automation_id=None
            if link.trigger_id.startswith("transition:")
            else uuid.UUID(link.trigger_id),
            automation_name=link.name,
            outcome=outcome,
            detail=dict(detail),
        )
    )
    await session.flush()


async def _stopped(
    session: AsyncSession, happened: RecordEvent, chain: Cause, stop: LoopStop
) -> None:
    """A cap was hit: log it, naming the triggers, and tell the owners once (REQ-RUL-028)."""
    cap = "chain_depth" if stop == LoopStop.DEPTH else "per_minute"
    names = chain.names()
    told_since = datetime.now(UTC) - TOLD_AGAIN_AFTER
    already = await session.scalar(
        select(func.count())
        .select_from(AutomationRun)
        .where(
            AutomationRun.record_id == happened.record_id,
            AutomationRun.kind == "loop_guard",
            AutomationRun.occurred_at >= told_since,
        )
    )
    session.add(
        AutomationRun(
            tenant_id=_tenant(session),
            record_type=happened.record_type,
            record_id=happened.record_id,
            kind="loop_guard",
            automation_name=", ".join(names)[:200],
            outcome=cap,
            detail={"triggers": names, "depth": chain.depth},
        )
    )
    await session.flush()
    if already:
        return
    ids = sorted(
        {uuid.UUID(c.trigger_id) for c in chain.chain if not c.trigger_id.startswith("transition:")}
    )
    await record_event(
        session,
        AutomationStopped(
            record_type=happened.record_type,
            record_id=happened.record_id,
            cap=cap,  # type: ignore[arg-type]  # one of the Literal's values
            automation_ids=ids,
        ),
        aggregate_id=happened.record_id,
    )


async def recent_loop_stops(session: AsyncSession) -> list[AutomationRun]:
    """Loops stopped in the last 24 hours, newest first (at most 50)."""
    rows = await session.scalars(
        select(AutomationRun)
        .where(
            AutomationRun.kind == "loop_guard",
            AutomationRun.occurred_at >= datetime.now(UTC) - timedelta(hours=24),
        )
        .order_by(AutomationRun.occurred_at.desc())
        .limit(50)
    )
    return list(rows)
