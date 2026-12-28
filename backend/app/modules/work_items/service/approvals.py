"""Approval decisions, withdrawal and the approver's inbox (WP-030 s2; REQ-SR-021..028, -061).

Who may decide: the approval's own approver holding the type's approve permission, or, for an
approval held by the administrators (REQ-SR-023), anyone with `work_items.approve_any`. The
requested-by and requested-for people never decide their own request unless the item allows
self-approval (REQ-SR-027 AC2, 403 `approval_segregation`). An approver need not see the record
in their view scope: the approval itself gives them its summary (REQ-SR-025).

At MVP the first decision decides the stage (domain/approvals.py): approve moves the request
on (to "new", or "assigned" with the item's technician after approval), reject ends it. The
record's approval status, history and events are written in the same transaction (outbox).
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import (
    ColumnElement,
    and_,
    false,
    func,
    not_,
    or_,
    select,
    true,
    tuple_,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import Database
from app.core.errors import Conflict, NotFound, PermissionDenied
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules import service_catalog
from app.modules.audit import WORKER
from app.modules.audit import record as record_audit
from app.modules.identity_access import Subject, person_placement
from app.modules.service_catalog import link_only_allowed
from app.modules.work_items.domain import approval_reminders as rules_reminders
from app.modules.work_items.domain import approvals as rules
from app.modules.work_items.domain import request_stages as progression
from app.modules.work_items.domain import service_requests as sr_rules
from app.modules.work_items.domain.approval_subjects import WORK_ITEM as WORK_ITEM_KIND
from app.modules.work_items.domain.clarifications import ClarificationEnd
from app.modules.work_items.domain.lifecycle import FINAL_CATEGORIES, StatusCategory, WorkItemAction
from app.modules.work_items.domain.service_requests import ApprovalStatus
from app.modules.work_items.domain.types import (
    SERVICE_REQUEST,
    TYPES,
    WorkItemType,
    WorkItemTypeCode,
)
from app.modules.work_items.infra.models import WorkItem, WorkItemApproval
from app.modules.work_items.service import catalogue as config
from app.modules.work_items.service import (
    change_freeze,
    clarification_rows,
    fulfilment,
    request_stages,
    stage_approvals,
    subject_approvals,
    workflow_approvals,
)
from app.modules.work_items.service import work_items as items
from app.modules.work_items.service.access import APPROVE, APPROVE_ANY
from app.modules.work_items.service.approval_stage import approval_event, requested_for
from app.shared import action_links
from app.shared.events import ConsumerSpec, EventEnvelope
from app.shared.history import Source
from app.shared.tenants import Keep, each_tenant

WITHDRAWN_REASON = "withdrawn_by_requester"  # REQ-SR-061 AC1
log = get_logger(__name__)


@dataclass(frozen=True)
class ApprovalView:
    """One approval as a viewer may see it: a private comment only for staff and its author."""

    row: WorkItemApproval
    comment: str | None
    can_decide: bool
    self_approved: bool
    # WP-047a S2a: a skipped stage's condition, shown with it (REQ-SR-032 AC2).
    condition: Mapping[str, Any] | None = None
    # WP-047a S2b (REQ-SR-033): the rule that approved it automatically (its name, for anyone
    # who sees the approval), and the answer keys it read (staff only, like the condition).
    auto_rule: Mapping[str, str] | None = None
    auto_keys: tuple[str, ...] | None = None


@dataclass(frozen=True)
class PendingApproval:
    """One entry of the approver's inbox (REQ-SR-025)."""

    approval: WorkItemApproval
    record: WorkItem


def _staff(subject: Subject, wtype: WorkItemType) -> bool:
    return subject.holds(wtype.permission("edit"))


def _may_decide(subject: Subject, wtype: WorkItemType, row: WorkItemApproval) -> bool:
    if row.state != rules.ApprovalState.PENDING:
        return False
    if row.record_stage is not None or row.purpose == rules.ApprovalPurpose.WORKFLOW:
        # A workflow's approval node names its approvers as a stage does (WP-048b S2, REQ-WF-014),
        # so the same rule: lane B reviews it with the S2 PR.
        # A staged record's approval (WP-058a s5; the coordinator's and lane B's rule): the person
        # named on it decides it by being named, with no extra permission. The type's approve
        # permission, or approve_any, is for deciding an approval one is not named on.
        # Only while they may act at all: a deactivated person's subject keeps their id (an
        # e-mailed link or a reply mail compiles it), so being named is not enough on its own.
        if row.approver_id == subject.user_id and subject.active:
            return True
        return subject.holds(APPROVE_ANY) or subject.holds(wtype.permission(APPROVE))
    if row.approver_id is None:
        return subject.holds(APPROVE_ANY)
    # WP-047a S3b (REQ-SR-035): the approver a delegation routed it away from may still act.
    named = subject.user_id in {row.approver_id, row.on_behalf_of_id}
    return named and subject.holds(wtype.permission(APPROVE))


def _involved(subject: Subject, record: WorkItem) -> bool:
    return subject.user_id in {record.requester_id, record.on_behalf_of_id}


def _shown(
    subject: Subject, wtype: WorkItemType, record: WorkItem, row: WorkItemApproval
) -> ApprovalView:
    private = row.comment_private and not (
        _staff(subject, wtype) or row.decided_by == subject.user_id
    )
    return ApprovalView(
        row=row,
        comment=None if private else row.comment,
        can_decide=_may_decide(subject, wtype, row)
        and not rules.blocked_for_self(
            subject.user_id,
            requested_by=record.requester_id,
            requested_for=requested_for(record),
            self_approval=row.self_approval,
        ),
        self_approved=row.decided_by is not None
        and row.decided_by in {record.requester_id, requested_for(record)},
        # The item's set-up, for staff only (lane C's #582 review): a requester sees why a
        # stage was skipped (the labelled reason), never the item's condition itself.
        condition=request_stages.condition_of(record, row.stage)
        if row.skip_reason is not None and _staff(subject, wtype)
        else None,
        **_auto_rule_shown(subject, wtype, record, row),
    )


def _auto_rule_shown(
    subject: Subject, wtype: WorkItemType, record: WorkItem, row: WorkItemApproval
) -> dict[str, Any]:
    """The rule an automatic approval names (REQ-SR-033): its name, and for staff its keys."""
    if row.auto_reason != rules.AutoReason.RULE_MATCHED:
        return {}
    rule = request_stages.auto_rule_of(record, row.stage, row.auto_ref)
    if rule is None:
        return {}
    keys = tuple(progression.matched_keys(rule.condition)) if _staff(subject, wtype) else None
    return {"auto_rule": dict(rule.name), "auto_keys": keys}


async def _record(session: AsyncSession, wtype: WorkItemType, record_id: uuid.UUID) -> WorkItem:
    found: WorkItem | None = await session.scalar(
        select(WorkItem).where(
            WorkItem.id == record_id, WorkItem.type == wtype.code, WorkItem.deleted_at.is_(None)
        )
    )
    if found is None:
        raise NotFound(code="work_item_not_found")  # one code for every type, as the engine
    return found


async def _rows(session: AsyncSession, record_id: uuid.UUID) -> list[WorkItemApproval]:
    return list(
        await session.scalars(
            select(WorkItemApproval)
            .where(
                WorkItemApproval.work_item_id == record_id, WorkItemApproval.deleted_at.is_(None)
            )
            .order_by(WorkItemApproval.stage, WorkItemApproval.created_at, WorkItemApproval.id)
        )
    )


async def list_for_record(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record_id: uuid.UUID
) -> list[ApprovalView]:
    """A record's approvals, for those who see the record and for its approvers (REQ-SR-024)."""
    record = await _record(session, wtype, record_id)
    found = await _rows(session, record_id)
    is_approver = any(
        r.approver_id == subject.user_id or (r.approver_id is None and subject.holds(APPROVE_ANY))
        for r in found
    )
    if not is_approver:
        await items.get(session, subject, wtype, record_id)  # 404 outside the view scope
        hidden = (await config.load(session, wtype)).approvals_hidden_from_requesters
        if hidden and not _staff(subject, wtype):
            return []  # REQ-SR-024 AC3: the record's own status still says it waits
    return [_shown(subject, wtype, record, r) for r in found]


# WP-047a S3a (REQ-SR-037): the clarification service checks and answers as deciding does.
record_of = _record
may_decide = _may_decide
view_of = _shown


ModifyRefused = Literal["no_permission", "out_of_scope", "approval_not_running"]


async def modify_refused(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record_id: uuid.UUID
) -> ModifyRefused | None:
    """Why the viewer may not adjust this request's running approval (REQ-SR-042 AC2).

    None for other types, and when they may: the screen shows the actions disabled with this
    reason, and the server refuses them on its own anyway.
    """
    if wtype.code is not WorkItemTypeCode.SERVICE_REQUEST:
        return None
    refused = await items.action_refused(session, subject, wtype, "modify_approvers", record_id)
    if refused is not None:
        return "out_of_scope" if refused == "out_of_scope" else "no_permission"
    record = await _record(session, wtype, record_id)
    running = record.approval_status == ApprovalStatus.PENDING and (
        StatusCategory(record.status_category) not in FINAL_CATEGORIES
    )
    return None if running else "approval_not_running"


MINE_LIMIT = 200  # the most `mine` lists; `count_mine` counts them all


def _mine_where(subject: Subject, wtype: WorkItemType) -> list[ColumnElement[bool]]:
    """What `mine` lists, as SQL: the same rules `_may_decide` and `blocked_for_self` apply.

    Filtered in the query so a page and its count(*) agree past any limit (the coordinator's
    total-count rule). Only LISTING and COUNTING use this; deciding keeps its own checks in
    Python (`_may_decide`, and the engine's at decision time), never this list. The subject's
    facts (active, approve_any, the type's approve permission) are evaluated here, so only the
    branches that can hold are built (lane A's review). A parity test holds the two to the same
    answer over every branch (tests/db/test_approval_list_parity.py).
    """
    me = subject.user_id
    any_ = subject.holds(APPROVE_ANY)
    typed = subject.holds(wtype.permission(APPROVE))
    named = or_(WorkItemApproval.approver_id == me, WorkItemApproval.on_behalf_of_id == me)
    # Who it is shown to at all (unchanged): named, delegated from, or unnamed for approve_any.
    holders = [named] + ([WorkItemApproval.approver_id.is_(None)] if any_ else [])
    staged = or_(
        WorkItemApproval.record_stage.is_not(None),
        WorkItemApproval.purpose == rules.ApprovalPurpose.WORKFLOW.value,
    )
    # A staged or workflow row: named and active, or approve_any, or the type's permission.
    staged_ok: list[ColumnElement[bool]] = []
    if subject.active:
        staged_ok.append(WorkItemApproval.approver_id == me)
    if any_ or typed:
        staged_ok.append(true())
    # Otherwise: unnamed needs approve_any; named (or delegated from) needs the type's permission.
    plain_ok: list[ColumnElement[bool]] = []
    if any_:
        plain_ok.append(WorkItemApproval.approver_id.is_(None))
    if typed:
        plain_ok.append(and_(WorkItemApproval.approver_id.is_not(None), named))
    decides = or_(
        and_(staged, or_(*staged_ok)) if staged_ok else false(),
        and_(not_(staged), or_(*plain_ok)) if plain_ok else false(),
    )
    # Not your own request (QA6-SR-03, REQ-SR-027 AC2) unless the row allows self-approval:
    # NULL-safe, as requested_for is on_behalf_of_id or else requester_id (lane A's trap 1).
    not_own = or_(
        WorkItemApproval.self_approval.is_(True),
        and_(
            WorkItem.requester_id.is_distinct_from(me),
            func.coalesce(WorkItem.on_behalf_of_id, WorkItem.requester_id).is_distinct_from(me),
        ),
    )
    return [
        or_(*holders),
        WorkItemApproval.state == rules.ApprovalState.PENDING.value,
        WorkItemApproval.deleted_at.is_(None),
        WorkItem.type == wtype.code,
        WorkItem.deleted_at.is_(None),
        decides,
        not_own,
    ]


async def mine(
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    *,
    after: tuple[datetime, uuid.UUID] | None = None,
    limit: int = MINE_LIMIT,
) -> list[PendingApproval]:
    """The approvals waiting for the subject, oldest first (the console drawer, REQ-SR-025).

    At most `limit`, filtered in SQL, so they are exactly the oldest ones the subject may decide;
    `after` (created_at, id) continues past a page (the portal inbox pages through all of them);
    `count_mine` gives the total.
    """
    query = select(WorkItemApproval, WorkItem).join(
        WorkItem, WorkItem.id == WorkItemApproval.work_item_id
    )
    query = query.where(*_mine_where(subject, wtype))
    if after is not None:
        query = query.where(tuple_(WorkItemApproval.created_at, WorkItemApproval.id) > after)
    rows = await session.execute(
        query.order_by(WorkItemApproval.created_at, WorkItemApproval.id).limit(limit)
    )
    return [PendingApproval(a, r) for a, r in rows.all()]


async def count_mine(session: AsyncSession, subject: Subject, wtype: WorkItemType) -> int:
    """How many approvals wait for the subject: the same filter as `mine`, with no limit."""
    found = await session.scalar(
        select(func.count())
        .select_from(WorkItemApproval)
        .join(WorkItem, WorkItem.id == WorkItemApproval.work_item_id)
        .where(*_mine_where(subject, wtype))
    )
    return int(found or 0)


DECIDED_DAYS = 30  # the portal inbox lists what you decided this long ago (WP-032 D6)


async def decided_by_me(
    session: AsyncSession, subject: Subject, wtype: WorkItemType
) -> list[PendingApproval]:
    """The approvals the subject decided in the last 30 days, newest first (REQ-PRT-008)."""
    since = datetime.now(UTC) - timedelta(days=DECIDED_DAYS)
    rows = await session.execute(
        select(WorkItemApproval, WorkItem)
        .join(WorkItem, WorkItem.id == WorkItemApproval.work_item_id)
        .where(
            WorkItemApproval.decided_by == subject.user_id,
            WorkItemApproval.decided_at >= since,
            WorkItemApproval.deleted_at.is_(None),
            WorkItem.type == wtype.code,
            WorkItem.deleted_at.is_(None),
        )
        .order_by(WorkItemApproval.decided_at.desc(), WorkItemApproval.id)
        .limit(200)
    )
    return [PendingApproval(a, r) for a, r in rows.all()]


def _still_open(row: WorkItemApproval | None) -> WorkItemApproval:
    """404 when it is not there; 409 once decided, or expired (WP-047a S4; lane C)."""
    if row is None:
        raise NotFound(code="approval_not_found")
    if row.state == rules.ApprovalState.EXPIRED:
        raise Conflict(code="approval_expired")
    if row.state != rules.ApprovalState.PENDING:
        raise Conflict(code="approval_closed", params={"state": row.state})
    return row


async def decide(  # noqa: PLR0913 - the decision and its context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    approval_id: uuid.UUID,
    *,
    decision: rules.Decision,
    comment: str | None,
    private: bool,
    expected_version: int,
    channel: rules.DecisionChannel,
    source: Source,
) -> ApprovalView:
    """Approve or reject one approval; the first decision decides the stage (REQ-SR-025)."""
    record = await _record(session, wtype, record_id)
    row: WorkItemApproval | None = await session.scalar(
        select(WorkItemApproval)
        .where(
            WorkItemApproval.id == approval_id,
            WorkItemApproval.work_item_id == record_id,
            WorkItemApproval.deleted_at.is_(None),
        )
        .with_for_update()
    )
    row = _still_open(row)
    if not _may_decide(subject, wtype, row):
        raise PermissionDenied(code="not_an_approver")
    # D-223: never one's own record through one's own group, also for a row that predates it or
    # someone who joined the group while the level waited. The refusal rolls this transaction
    # back; the decision route's error observer audits the attempt in its own (log_refusal).
    if await stage_approvals.own_group_decider(session, wtype, record, row) is not None:
        raise PermissionDenied(code="approval_own_request")
    if rules.blocked_for_self(
        subject.user_id,
        requested_by=record.requester_id,
        requested_for=requested_for(record),
        self_approval=row.self_approval,
    ):
        raise PermissionDenied(code="approval_segregation")
    staged_or_workflow = (
        row.record_stage is not None or row.purpose == rules.ApprovalPurpose.WORKFLOW
    )
    if staged_or_workflow and subject.user_id in await stage_approvals.segregated(
        session, record
    ):  # REQ-CHG-039: an implementer named before they became one is refused too, on a
        # workflow's approval as on a stage's (lane B's #366 review)
        raise PermissionDenied(code="approval_segregation", params={"reason": "segregated_role"})
    if row.version != expected_version:
        raise Conflict(code="approval_changed", params={"version": row.version})
    if problems := rules.decision_problems(
        decision, comment, comments_required=row.comments_required
    ):
        raise items.field_errors(problems)
    approving = decision is rules.Decision.APPROVE
    if not (comment or "").strip() and await change_freeze.reason_needed(
        session, record, row, approving=approving
    ):  # D-156: the emergency CAB passing a freeze says why
        raise items.field_errors([("comment", "reason_required")])
    approved = decision is rules.Decision.APPROVE
    state = rules.ApprovalState.APPROVED if approved else rules.ApprovalState.REJECTED
    now = items.now()
    row.state = state.value
    row.decided_at = now
    row.decided_by = subject.user_id
    row.channel = channel.value
    row.comment = (comment or "").strip() or None
    row.comment_private = private
    row.version += 1
    await session.flush()
    await approval_event(session, record, row, "decided")
    if approved and subject.user_id in {record.requester_id, requested_for(record)}:
        # D-223 answer (Haider, 2026-12-15): one's own request is approved only where the
        # catalogue item allows self-approval, directly or through one's own group, and every
        # such approval is audited as self-approved (an own-side rejection is not one; lane B's
        # #964 note). Here, so the record page, the inbox, bulk
        # approval, the mail and the link all tag it the same way.
        await record_audit(
            session,
            action_code=f"{record.type}.approval_self_approved",
            facts=session.info.get(stage_approvals.REQUEST_FACTS, WORKER),
            object_type=record.type,
            object_id=str(record.id),
            details={"display_id": record.display_id, "approval_id": str(row.id)},
        )
    await action_links.revoke_for(session, LINK_OBJECT, row.id)  # decided another way
    await clarification_rows.end_open(session, record, [row.id], ClarificationEnd.DECIDED)
    await close_family(session, record, row)  # REQ-SR-036 AC2: the first of them settles it
    await _after_vote(session, wtype, record, row, approved=approved, source=source)
    if approved:
        await session.refresh(record)
        await change_freeze.after_cab_vote(
            session, record, row, decided_by=subject.user_id, source=source
        )
    return _shown(subject, wtype, record, row)


@dataclass(frozen=True)
class SubjectDecision:
    """Another record's approval as its decider sees it after deciding (ADR-060)."""

    row: WorkItemApproval
    completed: str | None  # the subject's outcome when this vote completed it


async def decide_row(  # noqa: PLR0913 - the decision and its context, explicit
    session: AsyncSession,
    subject: Subject,
    approval_id: uuid.UUID,
    *,
    decision: rules.Decision,
    comment: str | None,
    private: bool,
    expected_version: int,
    channel: rules.DecisionChannel,
    source: Source,
) -> ApprovalView | SubjectDecision:
    """The ONE decision for every kind (ADR-060 §5; lane A's review): the row first.

    A work item's row goes the way it always went (`decide`, unchanged). Another kind's: being
    its approver, then the kind's policy before any self-approval setting (a money kind's own
    side, or anyone deciding for them, is refused), then the stage's rule, the next stage or
    the end (`work_items.approval.decided`).
    """
    row = await subject_approvals.row_of(session, approval_id)
    if row.subject_kind == WORK_ITEM_KIND:
        record = await session.get(WorkItem, row.work_item_id)
        if record is None:  # pragma: no cover - the foreign key keeps the record
            raise NotFound(code="approval_not_found")
        return await decide(
            session,
            subject,
            TYPES[WorkItemTypeCode(record.type)],
            record.id,
            row.id,
            decision=decision,
            comment=comment,
            private=private,
            expected_version=expected_version,
            channel=channel,
            source=source,
        )
    del source  # another kind's history is its module's: it moves its record on the event
    row = _still_open(row)
    subject_approvals.check_decider(subject, row)
    if row.version != expected_version:
        raise Conflict(code="approval_changed", params={"version": row.version})
    if problems := rules.decision_problems(
        decision, comment, comments_required=row.comments_required
    ):
        raise items.field_errors(problems)
    approved = decision is rules.Decision.APPROVE
    row.state = (rules.ApprovalState.APPROVED if approved else rules.ApprovalState.REJECTED).value
    row.decided_at = items.now()
    row.decided_by = subject.user_id
    row.channel = channel.value
    row.comment = (comment or "").strip() or None
    row.comment_private = private
    row.version += 1
    await session.flush()
    await subject_approvals.subject_event(session, row, "decided")
    await action_links.revoke_for(session, LINK_OBJECT, row.id)
    vote = await subject_approvals.after_vote(session, row)
    return SubjectDecision(row, None if vote.completed is None else vote.completed.value)


async def _after_vote(  # noqa: PLR0913 - the vote and its context, explicit
    session: AsyncSession,
    wtype: WorkItemType,
    record: WorkItem,
    row: WorkItemApproval,
    *,
    approved: bool,
    source: Source,
) -> None:
    """What one vote decides, by what the approval is for."""
    if row.purpose == rules.ApprovalPurpose.WORKFLOW:  # a workflow's node: its level decides
        await workflow_approvals.after_decision(session, record, row)
        return
    if row.record_stage is not None:  # a staged record: the level's rule decides (WP-058a s5)
        await stage_approvals.after_decision(session, wtype, record, row, source=source)
        return
    if (
        wtype.code is WorkItemTypeCode.INCIDENT  # its own rule decides (WP-046b S1, REQ-INC-083)
        or row.purpose == rules.ApprovalPurpose.AD_HOC  # a request's ad hoc ask (REQ-SR-042)
    ):
        await _incident_vote(session, record, row, source=source)
        return
    if record.approval_stages is not None and row.purpose == rules.ApprovalPurpose.RECORD:
        await _request_stage_vote(session, wtype, record, row, source=source)  # WP-047a S2a
        return
    await _close_others(
        session, record, row.stage, keep=row.id, state=rules.ApprovalState.NOT_NEEDED
    )
    status = ApprovalStatus.APPROVED if approved else ApprovalStatus.REJECTED
    if wtype.code is WorkItemTypeCode.PROBLEM:
        # A problem's approvals decide, but never move its status (WP-044b s4).
        await _problem_decided(session, record, status, purpose=row.purpose, source=source)
        return
    await _finish(session, wtype, record, status, source=source)


async def _request_stage_vote(
    session: AsyncSession,
    wtype: WorkItemType,
    record: WorkItem,
    row: WorkItemApproval,
    *,
    source: Source,
) -> None:
    """A staged request's vote: its stage's rule, then the next step or the end (REQ-SR-029)."""
    outcome = request_stages.stage_outcome(record, await _rows(session, record.id), row.stage)
    if outcome is rules.LevelOutcome.PENDING:
        return
    await _close_others(
        session, record, row.stage, keep=row.id, state=rules.ApprovalState.NOT_NEEDED
    )
    if outcome is rules.LevelOutcome.REJECTED:  # REQ-SR-030 AC2: the step's others withdrawn
        for number in request_stages.step_of(record, row.stage):
            if number != row.stage:
                await _close_others(
                    session, record, number, keep=None, state=rules.ApprovalState.NOT_NEEDED
                )
    overall = await request_stages.advance(session, record)
    if overall is rules.LevelOutcome.PENDING:
        return
    await finish_staged(
        session, wtype, record, approved=overall is rules.LevelOutcome.APPROVED, source=source
    )


async def finish_staged(
    session: AsyncSession,
    wtype: WorkItemType,
    record: WorkItem,
    *,
    approved: bool,
    source: Source,
) -> None:
    """A staged request's approval is decided: the record moves on as today (`_finish`)."""
    status = ApprovalStatus.APPROVED if approved else ApprovalStatus.REJECTED
    await _finish(session, wtype, record, status, source=source)


async def _close_others(
    session: AsyncSession,
    record: WorkItem,
    stage: int,
    *,
    keep: uuid.UUID | None,
    state: rules.ApprovalState,
) -> None:
    others = [
        r
        for r in await _rows(session, record.id)
        if r.stage == stage and r.id != keep and r.state == rules.ApprovalState.PENDING
    ]
    if not others:
        return
    await session.execute(
        update(WorkItemApproval)
        .where(WorkItemApproval.id.in_([r.id for r in others]))
        .values(state=state.value, version=WorkItemApproval.version + 1)
        .execution_options(synchronize_session="fetch")
    )
    for r in others:
        await approval_event(session, record, r, "closed")
        await action_links.revoke_for(session, LINK_OBJECT, r.id)  # REQ-SR-061 AC2
    await clarification_rows.end_open(  # WP-047a S3a: a closed approval asks nothing more
        session, record, [r.id for r in others], ClarificationEnd.CLOSED
    )


async def close_family(session: AsyncSession, record: WorkItem, decided: WorkItemApproval) -> int:
    """Close the rest of a decided row's family: its primary and the rows escalated from it.

    WP-047a S3a (REQ-SR-036 AC2): an escalation keeps the primary's approval open until one of
    them decides; that decision is the family's one vote, so the others are not needed (their
    events sent, their links revoked). How many were closed.
    """
    root = rules_reminders.family_of(decided)
    others = [
        r
        for r in await _rows(session, record.id)
        if r.id != decided.id
        and rules_reminders.family_of(r) == root
        and r.state == rules.ApprovalState.PENDING
    ]
    if not others:
        return 0
    await session.execute(
        update(WorkItemApproval)
        .where(WorkItemApproval.id.in_([r.id for r in others]))
        .values(state=rules.ApprovalState.NOT_NEEDED.value, version=WorkItemApproval.version + 1)
        .execution_options(synchronize_session="fetch")
    )
    for r in others:
        await approval_event(session, record, r, "closed")
        await action_links.revoke_for(session, LINK_OBJECT, r.id)
    await clarification_rows.end_open(
        session, record, [r.id for r in others], ClarificationEnd.CLOSED
    )
    return len(others)


async def withdraw_pending(session: AsyncSession, record: WorkItem) -> int:
    """Withdraw every pending approval of a record, moving nothing (WP-046b S2, a conversion).

    The record becomes another type's; its open approvals are never carried as approved (lane
    B), so each pending row is withdrawn, its event sent and its e-mailed link revoked.
    """
    stages = sorted(
        {r.stage for r in await _rows(session, record.id) if r.state == rules.ApprovalState.PENDING}
    )
    for stage in stages:
        await _close_others(session, record, stage, keep=None, state=rules.ApprovalState.WITHDRAWN)
    return len(stages)


async def _finish(
    session: AsyncSession,
    wtype: WorkItemType,
    record: WorkItem,
    status: ApprovalStatus,
    *,
    source: Source,
) -> None:
    """The record after its stage was decided: approval status, status move, technician."""
    cat = await config.load(session, wtype)
    action = WorkItemAction.APPROVE if status is ApprovalStatus.APPROVED else WorkItemAction.REJECT
    technician = record.technician_id
    item = None
    if status is ApprovalStatus.APPROVED and record.catalog_item_id is not None:
        item = await service_catalog.item_decides(
            session, record.catalog_item_id, record.catalog_item_version
        )
        if item is not None:
            technician = sr_rules.after_approval(
                sr_rules.ItemDecides(
                    needs_approval=True,
                    default_priority=item.default_priority,
                    group_id=item.group_id,
                    technician_id=item.technician_id,
                    technician_after_approval=item.technician_after_approval,
                ),
                current_technician=record.technician_id,
            )
    await items.decided_move(
        session,
        wtype,
        cat,
        record,
        action,
        approval_status=status.value,
        technician_id=technician,
        source=source,
    )
    if item is not None:
        await items.refresh_expected_delivery(session, record, source=source)  # REQ-SR-015 AC3
    if status is ApprovalStatus.APPROVED and record.type == SERVICE_REQUEST.code.value:
        await _fix_approved_estimate(session, record, source=source)
    await fulfilment.start_plan(session, record, item, source=source)  # REQ-SR-021 AC1


async def _fix_approved_estimate(
    session: AsyncSession, record: WorkItem, *, source: Source
) -> None:
    """D-189: the estimate the approvers just approved is what fulfilment will charge.

    Set on every approval, a re-approval after a material change (D-192) included; the history
    line shows the old figure beside the new one, so a re-approval reads as one.
    """
    fresh = await session.get(WorkItem, record.id, populate_existing=True)
    assert fresh is not None  # noqa: S101 - locked by the decision above
    changes = {
        "approved_estimate": fresh.estimated_cost,
        "approved_estimate_period": fresh.estimate_period,
    }
    if all(getattr(fresh, k) == v for k, v in changes.items()):
        return
    # History names the change and why, never the amount: money shows only to those who may
    # see it (D-184), and history is read by everyone who may view the record.
    why = "re_approved" if fresh.approved_estimate is not None else "approved"
    await items.set_fields(
        session,
        fresh,
        changes,
        expected_version=fresh.version,
        source=source,
        reason=why,
        unrecorded=frozenset(changes),
    )


ACCEPT_REVIEW_DAYS = 90  # REQ-PRB-050, Appendix A: accepted known errors are looked at again


async def _incident_vote(
    session: AsyncSession, record: WorkItem, row: WorkItemApproval, *, source: Source
) -> None:
    """An incident's approvers decide by its rule: any one, all, or a majority (REQ-INC-083).

    Under "all" one rejection rejects (AC3). Once decided, the others are no longer needed and
    the record's approval status says how it went; its status never moves (an incident's work
    goes on, as a problem's does). The technician hears of a rejection through the approval's
    "decided" event (the notifications engine).
    """
    level = [r for r in await _rows(session, record.id) if r.stage == row.stage]
    outcome = rules.level_outcome(
        rules.LevelRule(row.rule or rules.LevelRule.ANY),
        [rules.ApprovalState(r.state) for r in level],
    )
    if outcome is rules.LevelOutcome.PENDING:
        return
    await _close_others(session, record, row.stage, keep=None, state=rules.ApprovalState.NOT_NEEDED)
    approved = outcome is rules.LevelOutcome.APPROVED
    fresh = await session.get(WorkItem, record.id, populate_existing=True)
    assert fresh is not None  # noqa: S101 - locked by the decision above
    status = ApprovalStatus.APPROVED if approved else ApprovalStatus.REJECTED
    await items.set_fields(
        session, fresh, {"approval_status": status.value}, expected_version=fresh.version,
        source=source,
    )  # fmt: skip


async def _problem_decided(
    session: AsyncSession,
    record: WorkItem,
    status: ApprovalStatus,
    *,
    purpose: str,
    source: Source,
) -> None:
    """The problem's approval status; an approved acceptance sets its review date."""
    fresh = await session.get(WorkItem, record.id, populate_existing=True)
    assert fresh is not None  # noqa: S101 - locked by the decision above
    columns: dict[str, object] = {"approval_status": status.value}
    if status is ApprovalStatus.APPROVED and purpose == rules.ApprovalPurpose.ACCEPT_WITHOUT_FIX:
        now = items.now()
        review = now + timedelta(days=ACCEPT_REVIEW_DAYS)
        columns |= {"accepted_at": now, "accept_review_at": review}
    await items.set_fields(session, fresh, columns, expected_version=fresh.version, source=source)


async def withdraw(  # noqa: PLR0913 - the withdrawal and its context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> WorkItem:
    """The requester withdraws a request awaiting approval (REQ-SR-061 AC1)."""
    record = await _record(session, wtype, record_id)
    if not _involved(subject, record):
        await items.get(session, subject, wtype, record_id)  # 404 outside the view scope
        raise PermissionDenied(code="withdraw_not_allowed")
    if record.approval_status != ApprovalStatus.PENDING:
        raise Conflict(
            code="withdraw_not_pending", params={"approval_status": record.approval_status or ""}
        )
    if record.version != expected_version:
        await items.update_columns(session, record, expected_version, {})  # 409 with what changed
    rows = [r for r in await _rows(session, record_id) if r.state == rules.ApprovalState.PENDING]
    for r in rows:
        await _close_others(
            session, record, r.stage, keep=None, state=rules.ApprovalState.WITHDRAWN
        )
        break  # one call closes the whole stage
    cat = await config.load(session, wtype)
    return await items.decided_move(
        session,
        wtype,
        cat,
        record,
        WorkItemAction.CANCEL,
        approval_status=ApprovalStatus.WITHDRAWN.value,
        technician_id=record.technician_id,
        source=source,
        reason_code=WITHDRAWN_REASON,
    )


__all__ = [
    "APPROVER_LEFT",
    "LINK_ACTION",
    "WITHDRAWN_REASON",
    "ApprovalLinkHandler",
    "ApprovalView",
    "PendingApproval",
    "SubjectDecision",
    "count_mine",
    "decide",
    "decide_row",
    "decided_by_me",
    "inactive_approvers_schedule",
    "issue_links",
    "list_for_record",
    "mine",
    "on_user_status_changed",
    "reroute_inactive",
    "withdraw",
]


async def reroute_from(
    session: AsyncSession,
    leaver: uuid.UUID,
    *,
    reason: rules.RouteReason = rules.RouteReason.APPROVER_INACTIVE,
) -> int:
    """Move `leaver`'s pending approvals to the approval administrators (REQ-SR-023).

    Never decided on the way: the administrators decide. `reason` ("approver inactive", or
    "approver erased" from the erasure, ADR-052) becomes each one's reason; the leaver's inbox
    and the administrators' screens hear about it. Idempotent: a second run finds nothing
    pending for that person.
    """
    rows = list(
        await session.scalars(
            select(WorkItemApproval)
            .where(
                WorkItemApproval.approver_id == leaver,
                WorkItemApproval.state == rules.ApprovalState.PENDING.value,
                WorkItemApproval.deleted_at.is_(None),
            )
            .with_for_update()
        )
    )
    for row in rows:
        if row.subject_kind != WORK_ITEM_KIND:  # ADR-060: another kind's row moves the same way
            await subject_approvals.subject_event(session, row, "closed")
            row.approver_id = None
            row.origin = rules.ApproverOrigin.ADMINISTRATORS.value
            row.route_reason = reason.value
            row.version += 1
            await session.flush()
            await subject_approvals.subject_event(session, row, "opened")
            continue
        record = await session.get(WorkItem, row.work_item_id)
        if record is None:  # pragma: no cover - the foreign key keeps the record
            continue
        await approval_event(session, record, row, "closed")  # the leaver's inbox drops it
        row.approver_id = None
        row.origin = rules.ApproverOrigin.ADMINISTRATORS.value
        row.route_reason = reason.value
        row.version += 1
        await session.flush()
        await approval_event(session, record, row, "opened")  # the administrators' inboxes
    return len(rows)


async def on_user_status_changed(envelope: EventEnvelope, session: AsyncSession | None) -> None:
    """A deactivated approver's pending approvals go to the fallback (REQ-SR-023 AC2).

    So do a blocked approver's, at the block (D-209): they may not decide, so nothing waits on
    them.
    """
    if session is None:
        return
    blocked = envelope.event_type == "identity_access.user.sign_in_blocked"
    if not blocked and envelope.payload.get("status") != "disabled":
        return
    await reroute_from(session, uuid.UUID(str(envelope.payload["user_id"])))


async def reroute_inactive(session: AsyncSession) -> int:
    """The daily check (REQ-SR-023 AC3): no approval waits on someone no longer active.

    Catches what the deactivation event could not (a person removed another way, an event
    lost to an outage); the administrators then find them in their approvals inbox.
    """
    approvers = set(
        await session.scalars(
            select(WorkItemApproval.approver_id)
            .where(
                WorkItemApproval.approver_id.is_not(None),
                WorkItemApproval.state == rules.ApprovalState.PENDING.value,
                WorkItemApproval.deleted_at.is_(None),
            )
            .distinct()
        )
    )
    moved = 0
    for approver in approvers:
        if approver is None:
            continue
        placement = await person_placement(session, approver)
        if not placement.active or placement.sign_in_blocked:  # D-209: a blocked one too
            moved += await reroute_from(session, approver)
    return moved


# ADR-055 (D-201): a leaver's approvals still move (security).
WHEN_READ_ONLY = Keep("D-201: security, approvals leave people no longer active")


async def inactive_approvers_schedule(database: Database, settings: Settings) -> None:
    """Every tenant, daily: approvals held by people no longer active go to the fallback."""
    del settings
    async for tenant in each_tenant(
        database, purpose="work_items__inactive_approvers", when_read_only=WHEN_READ_ONLY
    ):
        async with database.tenant_session(TenantContext(tenant)) as session:
            if moved := await reroute_inactive(session):
                log.info("approvals_rerouted", tenant_id=str(tenant), approvals=moved)


# --- signed action links (WP-030 s3, REQ-SR-026; lane B's conditions) --------------------------

LINK_ACTION = "service_request.approval"
LINK_OBJECT = "work_item_approval"


async def issue_links(session: AsyncSession, rows: list[WorkItemApproval]) -> dict[uuid.UUID, str]:
    """One link per named approver's pending approval, bound to it at its version.

    The tokens go only into the approvers' own messages (never stored, never logged); the
    administrators' approvals get none, as no single person holds them.
    """
    return {
        row.id: await action_links.issue(
            session,
            recipient_id=row.approver_id,
            action=LINK_ACTION,
            object_type=LINK_OBJECT,
            object_id=row.id,
            object_version=row.version,
        )
        for row in rows
        if row.approver_id is not None and row.state == rules.ApprovalState.PENDING
    }


async def _link_lines(
    session: AsyncSession, subject: Subject, row: WorkItemApproval
) -> list[dict[str, object]]:
    """Another kind's summary lines for its approval link (key and params), every one.

    The link page is all a no-sign-in approver has (lane B, 12-23), so nothing is cut; the inbox
    card's two-line limit is the card's, not this page's.
    """
    port = subject_approvals.summaries_of(row.subject_kind)
    if port is None or row.subject_id is None:
        return []
    shown = (await port(session, subject, [row.subject_id])).get(row.subject_id)
    if shown is None:
        return []
    return [{"key": line.key, "params": dict(line.params)} for line in shown.lines]


class ApprovalLinkHandler:
    """Approve or reject from a link: the same decision as the app, run again now (condition 5)."""

    feature = SERVICE_REQUEST.feature

    async def sign_in_required(self, session: AsyncSession, object_id: uuid.UUID) -> bool:
        """Sign-in, unless this is a service request from an item allowed link-only (D-244).

        Haider 12-25: no item is low-risk by default; an admin marks one, and the catalogue
        refuses the mark on an item that issues an asset, grants access or costs anything, and
        re-checks the version the request was raised on and the live item now. A purchase order,
        a disposal, a change, any other kind, and anything missing always ask for sign-in. D-132's
        `approvals_require_sign_in` is no longer read: a tenant that had it on keeps sign-in, and
        one that had it off gets sign-in too, except on the items an admin marks.
        """
        row = await session.get(WorkItemApproval, object_id)
        if row is None or row.deleted_at is not None or row.subject_kind != WORK_ITEM_KIND:
            return True
        record = await session.get(WorkItem, row.work_item_id)
        if record is None or record.deleted_at is not None:
            return True
        if record.type != WorkItemTypeCode.SERVICE_REQUEST.value:
            return True
        return not await link_only_allowed(
            session, record.catalog_item_id, record.catalog_item_version
        )

    async def version_of(self, session: AsyncSession, object_id: uuid.UUID) -> int | None:
        """The approval's version; None once it is no longer pending or is gone."""
        row = await session.get(WorkItemApproval, object_id)
        if row is None or row.deleted_at is not None:
            return None
        return row.version if row.state == rules.ApprovalState.PENDING else None

    async def summary(
        self, session: AsyncSession, subject: Subject, object_id: uuid.UUID
    ) -> dict[str, object]:
        """The request's summary as its approver sees it in the app (REQ-SR-025).

        Another kind's row (ADR-060) shows what it stored at request time, and whether this
        person may decide it under the kind's policy (§5: the same check as the inbox).
        """
        row = await session.get(WorkItemApproval, object_id)
        if row is not None and row.subject_kind != WORK_ITEM_KIND:
            refused = row.state != rules.ApprovalState.PENDING or not (
                subject_approvals.may_decide(subject, row)
            )
            can_decide = not refused and not subject_approvals.own_side_refused(subject, row)
            return {
                "subject_kind": row.subject_kind,
                "record_id": str(row.subject_id),
                "display_id": row.subject_display_id,
                "subject": row.subject_title,
                "approval_id": str(row.id),
                "approval_version": row.version,
                "comments_required": row.comments_required,
                "can_decide": can_decide,
                # The kind's summary lines (lane B, 12-23): a link's approver may not open the
                # record, so these are what they decide on. Only for someone who may decide it.
                "lines": await _link_lines(session, subject, row) if can_decide else [],
            }
        record = await session.get(WorkItem, row.work_item_id) if row is not None else None
        if row is None or record is None:
            raise NotFound(code="approval_not_found")
        wtype = TYPES[WorkItemTypeCode(record.type)]
        view = _shown(subject, wtype, record, row)
        return {
            "record_id": str(record.id),
            "display_id": record.display_id,
            "subject": record.subject,
            "approval_id": str(row.id),
            "approval_version": row.version,
            "comments_required": row.comments_required,
            "can_decide": view.can_decide,
        }

    async def act(
        self,
        session: AsyncSession,
        subject: Subject,
        object_id: uuid.UUID,
        body: Mapping[str, object],
    ) -> dict[str, object]:
        """Decide with the link's channel; the approval's own rules apply as in the app.

        Through the one `decide_row` (ADR-060 §5): another kind's row gets the same policy check
        as the inbox.
        """
        row = await session.get(WorkItemApproval, object_id)
        if row is None:
            raise NotFound(code="approval_not_found")
        raw = body.get("decision")
        if raw not in set(rules.Decision):
            raise items.field_errors([("decision", "invalid_choice")])
        comment = body.get("comment")
        decided = await decide_row(
            session,
            subject,
            row.id,
            decision=rules.Decision(str(raw)),
            comment=comment if isinstance(comment, str) else None,
            private=bool(body.get("private", False)),
            expected_version=row.version,
            channel=rules.DecisionChannel.EMAIL_LINK,
            source="email",  # history: decided from an e-mail link
        )
        # A work item's row inserted without the model's default has no subject_id: its record.
        record_id = row.work_item_id if row.subject_kind == WORK_ITEM_KIND else row.subject_id
        return {"state": decided.row.state, "record_id": str(record_id)}


action_links.register_handler(LINK_ACTION, ApprovalLinkHandler())


APPROVER_LEFT = ConsumerSpec(
    name="work_items__approver_left",
    event_types=("identity_access.user.status_changed", "identity_access.user.sign_in_blocked"),
    handler=on_user_status_changed,
    when_read_only=Keep("D-201: security, a leaver's approvals move"),
)
