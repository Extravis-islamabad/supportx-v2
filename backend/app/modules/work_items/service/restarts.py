"""Restarting a request's approval after a relevant change (WP-047a S3b; REQ-SR-041).

The item marks the questions whose answers restart approval, and may add the quantity and the
requested-for person (`RequestItem.restart_keys`). When one of those changes after approval
started (pending, or approved before fulfilment started), the coordinator's condition 3 holds:

- this round's pending approvals end as not needed, with the reason in history;
- the approvers of the round that ended are told (`work_items.approval.restarted`);
- every link of that round is revoked, never reused (`action_links.revoke_for`);
- a new round opens from the first stage (conditions and automatic rules read the new answers),
  and the request goes back to awaiting approval (AC1). Earlier decisions stay in history.

An unmarked change restarts nothing (AC2). After fulfilment started, the change is recorded and
flagged on the record's history, with no restart (the WP plan's Q7).
"""

import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound
from app.modules import service_catalog
from app.modules.audit import RequestFacts
from app.modules.audit import record as record_audit
from app.modules.identity_access import Subject
from app.modules.work_items.domain import approvals as rules
from app.modules.work_items.domain import delegations as domain
from app.modules.work_items.domain import stage_snapshot
from app.modules.work_items.domain.clarifications import ClarificationEnd
from app.modules.work_items.domain.parts import TaskStatus
from app.modules.work_items.domain.service_requests import ApprovalStatus
from app.modules.work_items.domain.types import SERVICE_REQUEST, WorkItemType
from app.modules.work_items.events import WorkItemApprovalRestarted
from app.modules.work_items.infra.models import WorkItem, WorkItemApproval
from app.modules.work_items.service import approval_rows, clarification_rows, parts
from app.modules.work_items.service import work_items as items
from app.modules.work_items.service.approval_stage import approval_event, open_stage
from app.modules.work_items.service.followers import RECORD_TYPE
from app.shared import action_links
from app.shared.events import record_event
from app.shared.history import Change, Source, record_changes

RESTARTED = "service_request.approval_restarted"  # the audit entry
KEPT_AUDIT = "service_request.approval_kept"  # D-192: the system kept earlier stages' decisions
FIELD = "approval_restarted"  # the record's history line
FLAGGED = "approval_restart_skipped"  # before D-192: changed after fulfilment started (history)
KEPT = "approval_kept"  # D-192: earlier stages' decisions kept into the new round (system)
IN_FULFILMENT = "request_in_fulfilment"  # D-192: a material edit once fulfilment started
REFUSED = "edit_refused"  # D-192: the refused edit's own history line (keys and why, no values)
LINK_OBJECT = "work_item_approval"
_RUNNING = (ApprovalStatus.PENDING.value, ApprovalStatus.APPROVED.value)


async def _fulfilment_started(session: AsyncSession, record: WorkItem) -> bool:
    """Whether any of the request's tasks has moved on from open."""
    return any(t.status != TaskStatus.OPEN.value for t in await parts.tasks_of(session, record.id))


def _change(
    item: service_catalog.RequestItem,
    before_answers: Mapping[str, Any],
    after_answers: Mapping[str, Any],
    *,
    quantity: tuple[int | None, int | None],
    requested_for: tuple[uuid.UUID | None, uuid.UUID | None],
) -> domain.Material:
    """D-192's material change for this item: marked and priced answers, quantity, person."""
    marked = [k for k in item.restart_keys if k not in (domain.QUANTITY, domain.REQUESTED_FOR)]
    return domain.material(
        before_answers,
        after_answers,
        marked,
        item.option_prices.keys(),
        quantity=quantity,
        requested_for=requested_for,
    )


async def check(  # noqa: PLR0913 - what changed and how, explicit
    session: AsyncSession,
    wtype: WorkItemType,
    record: WorkItem,
    *,
    before_answers: Mapping[str, Any],
    before_quantity: int | None,
    before_for: uuid.UUID | None,
    source: Source,
    facts: RequestFacts,
) -> list[str]:
    """After a saved change: D-192's restart when the change is material; the keys that did.

    Material (`domain.material`): a marked or priced answer, the quantity, the requested-for
    person. Before fulfilment starts, approval restarts at the first affected stage (stage 1 for a
    price-moving change) and the earlier stages keep their decisions. A material change once
    fulfilment started never reaches here: `change_answers` refuses it first (409). A request
    that needs no approval takes the new figure as approved at once (D-189).
    """
    if record.type != SERVICE_REQUEST.code.value or record.catalog_item_id is None:
        return []
    item = await service_catalog.item_decides(
        session, record.catalog_item_id, record.catalog_item_version
    )
    if item is None:
        return []
    change = _change(
        item,
        before_answers,
        record.answers or {},
        quantity=(before_quantity, record.quantity),
        requested_for=(before_for, record.on_behalf_of_id),
    )
    if not change.keys:
        return []  # not material: nothing restarts (a phone, a note)
    if await _fulfilment_started(session, record):
        # D-192 for every request, with or without an approval (lane B's #656 notes): once
        # fulfilment started a material change is refused, and the whole save rolls back.
        raise Conflict(code=IN_FULFILMENT, params={"keys": ",".join(change.keys)})
    if record.approval_status == ApprovalStatus.NOT_NEEDED.value:
        if change.price_moving:
            await _approved_now(session, record, source)
        return []
    if record.approval_status not in _RUNNING:
        return []
    keys = list(change.keys)
    stages = stage_snapshot.from_json(record.approval_stages) if record.approval_stages else ()
    start = domain.first_affected_stage(stages, change)
    await restart(
        session, wtype, record, keys, source=source, facts=facts, item=item, start_stage=start
    )
    return keys


async def _approved_now(session: AsyncSession, record: WorkItem, source: Source) -> None:
    """D-189: with no approval to wait for, the new estimate is approved as it is saved."""
    changes = {
        "approved_estimate": record.estimated_cost,
        "approved_estimate_period": record.estimate_period,
    }
    if any(getattr(record, k) != v for k, v in changes.items()):
        await items.set_fields(  # named, never the amount (D-184); why: no approval needed
            session,
            record,
            changes,
            expected_version=record.version,
            source=source,
            reason="no_approval_needed",
            unrecorded=frozenset(changes),
        )


async def _history(
    session: AsyncSession,
    record: WorkItem,
    field: str,
    said: dict[str, Any],
    source: Source,
) -> None:
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=record.id,
        version=record.version,
        kind="child_changed",
        changes=[Change(field, None, said)],
        source=source,
        reason="answers_changed",
        subtype=record.type,
    )


async def restart(  # noqa: PLR0913 - the request, why and its item, explicit
    session: AsyncSession,
    wtype: WorkItemType,
    record: WorkItem,
    keys: list[str],
    *,
    source: Source,
    facts: RequestFacts,
    item: service_catalog.RequestItem,
    start_stage: int = 1,
) -> int:
    """End this round and open the next; the new round's number.

    It opens from `start_stage` (D-192): the decisions of the earlier stages are kept into the
    new round as a system action (`kept_from_id`), never as new decisions by their approvers;
    stage 1 keeps nothing. The request's open fulfilment tasks are cancelled; once approved
    again, the plan starts afresh from the approved answers (new tasks, new IDs).
    """
    rows = list(
        await session.scalars(
            select(WorkItemApproval).where(
                WorkItemApproval.work_item_id == record.id,
                WorkItemApproval.purpose == rules.ApprovalPurpose.RECORD.value,
                WorkItemApproval.record_stage.is_(None),
                WorkItemApproval.deleted_at.is_(None),
            )
        )
    )
    ending = await approval_rows.current_round(session, record)
    this_round = [r for r in rows if r.round == ending]
    pending = [r for r in this_round if r.state == rules.ApprovalState.PENDING]
    if pending:
        await session.execute(
            update(WorkItemApproval)
            .where(WorkItemApproval.id.in_([r.id for r in pending]))
            .values(
                state=rules.ApprovalState.NOT_NEEDED.value, version=WorkItemApproval.version + 1
            )
            .execution_options(synchronize_session="fetch")
        )
        for r in pending:
            await approval_event(session, record, r, "closed")
        await clarification_rows.end_open(
            session, record, [r.id for r in pending], ClarificationEnd.CLOSED
        )
    for r in this_round:  # every link of the round, decided or not, is never reused
        await action_links.revoke_for(session, LINK_OBJECT, r.id)
    told = sorted({r.approver_id for r in this_round if r.approver_id is not None}, key=str)
    told += sorted({r.on_behalf_of_id for r in this_round if r.on_behalf_of_id}, key=str)
    next_round = ending + 1
    said = {"round": next_round, "keys": keys}
    await _history(session, record, FIELD, said, source)
    await record_audit(
        session,
        action_code=RESTARTED,
        facts=facts,
        object_type="service_request",
        object_id=str(record.id),
        details={"display_id": record.display_id, **said},
    )
    await record_event(
        session,
        WorkItemApprovalRestarted(
            work_item_id=record.id,
            type=record.type,
            round=next_round,
            approver_ids=list(dict.fromkeys(told)),
            keys=keys,
        ),
        aggregate_id=record.id,
        aggregate_version=record.version,
    )
    updated = await items.back_to_approval(
        session, wtype, record, approval_round=next_round, source=source
    )
    # Never past a stage still waiting (lane B's #656 review): a partly decided stage is opened
    # again in full, never kept half-way, so nobody is left un-asked.
    # `pending` was read before this round's open rows were closed above (their state moved on).
    start_stage = min([start_stage, *(r.stage for r in pending)])
    kept = [
        r
        for r in this_round
        if r.stage < start_stage and r.state == rules.ApprovalState.APPROVED.value
    ]
    if kept:
        await _keep(session, updated, kept, ending=ending, next_round=next_round, facts=facts)
    await _cancel_open_tasks(session, updated, source=source)
    await _open(session, wtype, updated, item, source=source)
    return next_round


# A kept row's columns that are its own, never copied from the original.
_NOT_COPIED = frozenset(
    {
        "id",
        "round",
        "version",
        "created_at",
        "updated_at",
        "created_by",
        "updated_by",
        "kept_from_id",
    }
)


async def _keep(  # noqa: PLR0913 - the request, its kept rows and the two rounds, explicit
    session: AsyncSession,
    record: WorkItem,
    rows: list[WorkItemApproval],
    *,
    ending: int,
    next_round: int,
    facts: RequestFacts,
) -> None:
    """Earlier stages' decisions carried into the new round (D-192; the coordinator's cond. 2).

    Each copy keeps the original's approver, decision and decision time, and points at it
    (`kept_from_id`): the approver made no new decision and is asked for nothing. History and
    audit record it as the system's, saying which round and stages were kept and why.
    """
    columns = [c.key for c in WorkItemApproval.__table__.columns if c.key not in _NOT_COPIED]
    for row in rows:
        copy = WorkItemApproval(**{c: getattr(row, c) for c in columns})
        copy.round = next_round
        copy.kept_from_id = row.id
        session.add(copy)
    await session.flush()
    stages = sorted({r.stage for r in rows})
    said = {"round": ending, "stages": stages, "why": "change_did_not_affect"}
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=record.id,
        version=record.version,
        kind="child_changed",
        changes=[Change(KEPT, None, said)],
        source="system",
        subtype=record.type,
    )
    await record_audit(
        session,
        action_code=KEPT_AUDIT,
        facts=facts,
        object_type="service_request",
        object_id=str(record.id),
        details={"display_id": record.display_id, **said},
    )


async def _cancel_open_tasks(session: AsyncSession, record: WorkItem, *, source: Source) -> None:
    """The plan's open tasks end with the old approval (D-192); worked ones wait for review."""
    # Imported here: fulfilment builds on the work item service, as this module does.
    from app.modules.work_items.service import fulfilment  # noqa: PLC0415 - see above

    for task in await parts.tasks_of(session, record.id):
        if task.status == TaskStatus.OPEN.value:
            await fulfilment.drop_step(session, record, task, source=source)


async def _open(
    session: AsyncSession,
    wtype: WorkItemType,
    record: WorkItem,
    item: service_catalog.RequestItem,
    *,
    source: Source,
) -> None:
    """The new round from stage 1: the snapshot's stages as raised, or today's single stage.

    The snapshot stays the one taken at submission (never the item as it is now); its
    conditions and automatic rules read the new answers as the stages open.
    """
    if record.approval_stages is None:
        await open_stage(session, record, item)
        return
    # Imported here: request_stages and approvals reach the work item service, as this does.
    from app.modules.work_items.service import approvals, request_stages  # noqa: PLC0415

    outcome = await request_stages.advance(session, record)
    if outcome is not rules.LevelOutcome.PENDING:  # every stage skipped or automatic
        await approvals.finish_staged(
            session, wtype, record, approved=outcome is rules.LevelOutcome.APPROVED, source=source
        )


async def _check_change(  # noqa: PLR0913 - the change and its context, explicit
    session: AsyncSession,
    subject: Subject,
    item: service_catalog.RequestItem,
    record: WorkItem,
    merged: Mapping[str, Any],
    *,
    answers: Mapping[str, Any] | None,
    quantity: int | None,
) -> None:
    """422 when the changed answers or quantity break the item's form (as `change_answers` says)."""
    problems = list(item.answer_problems) if answers is not None else []
    if answers is not None:  # WP-047b S2c (REQ-CAT-009 AC2): a changed lookup is checked too
        problems += await items.lookup_answer_problems(
            session,
            subject,
            item,
            {
                "answers": merged,
                "requester_id": record.requester_id,
                "on_behalf_of_id": record.on_behalf_of_id,
            },
        )
    if quantity is not None:
        if item.max_quantity is None:
            problems.append(("quantity", "not_allowed"))
        elif not 1 <= quantity <= item.max_quantity:
            problems.append(("quantity", "quantity_over_max"))
    if problems:
        raise items.field_errors(problems, quantity={"max": item.max_quantity})


async def change_answers(  # noqa: PLR0913 - the request, its new values and context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    *,
    answers: Mapping[str, Any] | None,
    quantity: int | None,
    expected_version: int,
    source: Source,
    facts: RequestFacts,
) -> tuple[WorkItem, list[str]]:
    """Change a request's answers or quantity after submitting (staff: the edit right; If-Match).

    The answers given replace those keys (others stay); they are checked against the item's form
    as at raising, the quantity against its maximum. Then a marked change restarts approval
    (`check`). The record, and the keys that restarted it (empty: nothing did).
    """
    if wtype.code is not SERVICE_REQUEST.code:
        raise NotFound(code="work_item_not_found")
    record = await items.record_for_action(session, subject, wtype, "edit", record_id)
    if record.catalog_item_id is None:
        raise items.field_errors([("answers", "not_allowed")])
    merged = {**(record.answers or {}), **(answers or {})}
    item = await service_catalog.item_decides_with(
        session,
        record.catalog_item_id,
        merged,
        quantity=quantity if quantity is not None else record.quantity,
        version=record.catalog_item_version,
    )
    if item is None:
        raise NotFound(code="catalog_item_not_found")
    await _check_change(session, subject, item, record, merged, answers=answers, quantity=quantity)
    before_answers, before_quantity = dict(record.answers or {}), record.quantity
    # D-192: once fulfilment has started, a material change is refused (fulfilment follows the
    # approved version); the audited route records the refusal and why.
    change = _change(
        item,
        before_answers,
        merged,
        quantity=(before_quantity, quantity if quantity is not None else before_quantity),
        # The person never changes through answers or quantity (the record's own PATCH does that,
        # and `check` guards it there): unchanged on purpose (lane B's #656 comment).
        requested_for=(record.on_behalf_of_id, record.on_behalf_of_id),
    )
    if change.keys and await _fulfilment_started(session, record):
        raise Conflict(code=IN_FULFILMENT, params={"keys": ",".join(change.keys)})
    updated = await items.save_request_answers(
        session,
        record,
        expected_version=expected_version,
        answers=items.ruled_answers(item, merged),
        quantity=quantity,
        source=source,
        # WP-047b S1 (D-184): the estimate follows the new answers, priced from the item as it is
        # now (live), while the answers are checked against the request's own version (S4a).
        item=await service_catalog.item_decides(session, record.catalog_item_id) or item,
    )
    keys = await check(
        session,
        wtype,
        updated,
        before_answers=before_answers,
        before_quantity=before_quantity,
        before_for=updated.on_behalf_of_id,
        source=source,
        facts=facts,
    )
    if not keys:  # WP-047a S5 (REQ-SR-048 AC2): a restart re-plans from approval anyway
        # Imported here: fulfilment builds on the work item service, as this module does.
        from app.modules.work_items.service import fulfilment  # noqa: PLC0415 - see above

        await fulfilment.replan_conditions(session, updated, source=source)
    return updated, keys


__all__ = ["FIELD", "FLAGGED", "RESTARTED", "change_answers", "check", "restart"]


async def note_refused(
    session: AsyncSession, record_id: uuid.UUID, keys: Sequence[str], *, source: Source
) -> None:
    """D-192: a refused edit's history line, written in its own transaction after the refusal.

    Who tried (the session's person), which keys, and why (`request_in_fulfilment`); never the
    values or an amount. The caller opens a fresh tenant session: the refused request's own
    transaction rolls back, as an audited refusal's entry does (`log_refusal`).
    """
    version = await session.scalar(select(WorkItem.version).where(WorkItem.id == record_id))
    if version is None:
        return
    record_type = await session.scalar(select(WorkItem.type).where(WorkItem.id == record_id))
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=record_id,
        version=version,
        kind="child_changed",
        changes=[Change(REFUSED, None, {"keys": list(keys)})],
        source=source,
        reason=IN_FULFILMENT,
        subtype=record_type,
    )


async def note_refused_in_own_session(
    database: Any,  # noqa: ANN401 - the app's Database (app.state.db), as log_refusal takes it
    context: Any,  # noqa: ANN401 - the request's TenantContext
    record_id: uuid.UUID,
    refused: Conflict,
    *,
    source: Source,
) -> None:
    """D-192: after an in-fulfilment refusal, its history line in a fresh transaction.

    Any route whose edit may be refused this way calls it before re-raising (the answers and the
    record's own PATCH); other conflicts are left alone.
    """
    if refused.instance_code != IN_FULFILMENT:
        return
    keys = [k for k in str(refused.params.get("keys", "")).split(",") if k]
    async with database.tenant_session(context) as own:
        await note_refused(own, record_id, keys, source=source)
