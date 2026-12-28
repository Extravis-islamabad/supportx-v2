"""Approvals for other records (ADR-060): the port other modules call, and its narrow path.

The engine's rows (`work_item_approvals`) carry a subject. A work item's rows go every way they
went before; another kind's (a purchase order, an asset disposal) are opened and progressed
here, and decided through the ONE `decide_row`, which loads the row first (lane A's review).
Not offered for other kinds (§4): workflows, change boards, re-approval on edit, approver
changes mid-stage, and `request_stages`, which never sees these rows.

- `register_subject_kind(kind, policy, summaries)`: once per kind, at import, by its module.
- `request(session, by, subject, stages)`: opens stage 1 (later stages wait in `subject_plan`)
  and returns the round. A money kind's own side never holds a row, even as a group's member;
  a stage left with nobody goes to the administrators (never approved automatically).
- `cancel(session, by, subject)`: the subject was withdrawn or deleted.
- `state_of(session, subjects)`: pending, approved, rejected or canceled, per subject.

When a subject's approval completes, `work_items.approval.decided` (kind, ID, outcome, round,
and `decided_by`: whose vote completed it, None for a cancel) goes to the outbox in the deciding
transaction; the owning module consumes it idempotently. A money kind's own side refused at the
decision is audited under the kind's own action (`OwnSideRefused`, ADR-060 §5).
"""

import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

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

from app.core.database import SESSION_TENANT_KEY
from app.core.errors import NotFound, PermissionDenied
from app.modules.identity_access import Subject
from app.modules.work_items.domain import approval_subjects as domain
from app.modules.work_items.domain import approvals as rules
from app.modules.work_items.domain.approval_subjects import (
    ApprovalSubject,
    StageSpec,
    SubjectPolicy,
)
from app.modules.work_items.events import ApprovalDecided, SubjectApprovalChanged
from app.modules.work_items.infra.models import WorkItemApproval
from app.modules.work_items.service import delegations
from app.modules.work_items.service.access import APPROVE_ANY
from app.shared import action_links
from app.shared.events import record_event
from app.shared.ids import new_id


class SubjectOutcome(StrEnum):
    """Where a subject's approval stands (`state_of`, and the decided event's outcome)."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELED = "canceled"


@dataclass(frozen=True, slots=True)
class SummaryLine:
    """One type-specific fact: a label key and its params, never text (rule d).

    The inbox renders it in the reader's language (a PO: "Vendor: {{vendor}}").
    """

    key: str
    params: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ApprovalSummary:
    """A subject as the approvals inbox shows it (ADR-060 §6), from its module's port.

    `title` is the record's own text (what a person typed), never a code. `icon`: an icon code
    the inbox maps. `console_link` / `portal_link`: the subject's page in each app, None where
    it has none (the portal then shows the summary in place). `amount`: a decimal string, only
    for the row's approver, pending or decided by them (D-184, D-189), and the kind's cost right
    (D-164), and always with
    its `currency`. `lines`: at most two.
    """

    title: str
    icon: str
    console_link: str | None = None
    portal_link: str | None = None
    amount: str | None = None
    currency: str | None = None
    lines: tuple[SummaryLine, ...] = ()

    def __post_init__(self) -> None:
        """An amount never travels without its currency (lane C, R5-UX-42)."""
        if self.amount is not None and not self.currency:
            msg = "an approval summary's amount needs its currency"
            raise ValueError(msg)


Summaries = Callable[
    [AsyncSession, Subject, Sequence[uuid.UUID]], Awaitable[Mapping[uuid.UUID, ApprovalSummary]]
]


@dataclass(frozen=True)
class _Kind:
    policy: SubjectPolicy
    summaries: Summaries | None = None


_KINDS: dict[str, _Kind] = {}


def register_subject_kind(
    kind: str, policy: SubjectPolicy, summaries: Summaries | None = None
) -> None:
    """Once per kind, at import, by the module that owns its records."""
    if kind == domain.WORK_ITEM:
        msg = "work_item is the engine's own kind"
        raise ValueError(msg)
    _KINDS[kind] = _Kind(policy, summaries)


def unregister_subject_kind(kind: str) -> None:
    """Tests only."""
    _KINDS.pop(kind, None)


def policy_of(kind: str) -> SubjectPolicy:
    """The kind's policy; an unregistered kind is a programming error."""
    found = _KINDS.get(kind)
    if found is None:
        msg = f"approval subject kind {kind!r} is not registered"
        raise ValueError(msg)
    return found.policy


def summaries_of(kind: str) -> Summaries | None:
    """The kind's summary port, when its module registered one."""
    found = _KINDS.get(kind)
    return None if found is None else found.summaries


def _set(value: uuid.UUID | None) -> uuid.UUID:
    assert value is not None  # noqa: S101 - every subject row carries its requester
    return value


def _tenant(session: AsyncSession) -> uuid.UUID:
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    return tenant


# --- events -------------------------------------------------------------------------------------


async def subject_event(session: AsyncSession, row: WorkItemApproval, change: str) -> None:
    """The row's change for the inboxes (rule c): IDs and codes only, never the comment."""
    assert row.subject_id is not None  # noqa: S101 - set on every subject row (a check)
    await record_event(
        session,
        SubjectApprovalChanged(
            subject_kind=row.subject_kind,
            subject_id=row.subject_id,
            approval_id=row.id,
            approver_id=row.approver_id,
            state=row.state,
            change=change,  # type: ignore[arg-type]  # one of ApprovalChange, by the callers
        ),
        aggregate_id=row.id,
        aggregate_version=row.version,
    )


async def _decided(  # noqa: PLR0913 - the subject, its outcome and who completed it
    session: AsyncSession,
    kind: str,
    subject_id: uuid.UUID,
    outcome: SubjectOutcome,
    round_: int,
    *,
    decided_by: uuid.UUID | None,
) -> None:
    """The subject's approval completed; `decided_by`: whose vote completed it, None: no vote."""
    await record_event(
        session,
        ApprovalDecided(
            subject_kind=kind,
            subject_id=subject_id,
            outcome=outcome.value,  # type: ignore[arg-type]  # never PENDING: callers complete it
            round=round_,
            decided_by=decided_by,
        ),
        aggregate_id=subject_id,
        aggregate_version=round_,
    )


# --- opening ------------------------------------------------------------------------------------


async def _rows(
    session: AsyncSession, kind: str, subject_id: uuid.UUID, *, lock: bool = False
) -> list[WorkItemApproval]:
    statement = (
        select(WorkItemApproval)
        .where(
            WorkItemApproval.subject_kind == kind,
            WorkItemApproval.subject_id == subject_id,
            WorkItemApproval.deleted_at.is_(None),
        )
        .order_by(WorkItemApproval.round, WorkItemApproval.stage, WorkItemApproval.created_at)
    )
    if lock:
        statement = statement.with_for_update()
    return list(await session.scalars(statement))


async def _open_stage(  # noqa: PLR0913 - the subject, its stage and the plan after it
    session: AsyncSession,
    subject: ApprovalSubject,
    policy: SubjectPolicy,
    stage: StageSpec,
    *,
    number: int,
    round_: int,
    rest: list[StageSpec],
    by: uuid.UUID | None,
) -> list[WorkItemApproval]:
    people, to_administrators = domain.stage_approvers(stage, subject, policy)
    common: dict[str, Any] = {
        "tenant_id": _tenant(session),
        "work_item_id": None,
        "subject_kind": subject.kind,
        "subject_id": subject.id,
        "requester_id": subject.requester_id,
        "for_id": subject.for_id,
        "subject_title": subject.title,
        "subject_display_id": subject.display_id,
        "subject_plan": [s.as_json() for s in rest],
        "stage": number,
        "round": round_,
        "rule": stage.rule.value,
        "purpose": rules.ApprovalPurpose.RECORD.value,
        "state": rules.ApprovalState.PENDING.value,
        # §5: a money kind's row never allows its own side, whatever the caller wanted.
        "self_approval": not policy.money,
        "created_by": by,
    }
    if to_administrators:
        rows = [
            WorkItemApproval(
                id=new_id(),
                approver_id=None,
                origin=rules.ApproverOrigin.ADMINISTRATORS.value,
                route_reason=(
                    rules.RouteReason.SELF_APPROVAL_BLOCKED.value
                    if stage.approvers
                    else rules.RouteReason.NO_APPROVER.value
                ),
                source_kind=rules.ApprovalSource.FALLBACK.value,
                **common,
            )
        ]
    else:
        rows = [
            WorkItemApproval(
                id=new_id(),
                approver_id=person,
                origin=rules.ApproverOrigin.NAMED.value,
                source_kind=rules.ApprovalSource.NAMED.value,
                **common,
            )
            for person in people
        ]
        await _route_delegates(session, subject, rows)
    session.add_all(rows)
    await session.flush()
    for row in rows:
        await subject_event(session, row, "opened")
    return rows


async def _route_delegates(
    session: AsyncSession, subject: ApprovalSubject, rows: Sequence[WorkItemApproval]
) -> None:
    """An approver's active delegate takes the row, as for a request (REQ-SR-035).

    Never the subject's own side, nobody already on the stage, and no chains.
    """
    on_stage = {r.approver_id for r in rows if r.approver_id is not None}
    for row in rows:
        if row.approver_id is None:
            continue
        delegate = await delegations.delegate_for(
            session, row.approver_id, exclude=subject.own_side() | on_stage
        )
        if delegate is not None:
            row.on_behalf_of_id, row.approver_id = row.approver_id, delegate
            on_stage.add(delegate)


async def request(
    session: AsyncSession,
    by: uuid.UUID | None,
    subject: ApprovalSubject,
    stages: Sequence[StageSpec],
) -> int:
    """Open a subject's approval (ADR-060 §1): stage 1 now, the rest as each one completes.

    A new round when it has been asked before (a re-submitted PO). Returns the round.
    """
    if problems := domain.subject_problems(subject, stages):
        msg = f"approval request refused: {problems}"
        raise ValueError(msg)
    policy = policy_of(subject.kind)
    last = await session.scalar(
        select(func.max(WorkItemApproval.round)).where(
            WorkItemApproval.subject_kind == subject.kind,
            WorkItemApproval.subject_id == subject.id,
        )
    )
    round_ = (last or 0) + 1
    await _close(session, subject.kind, subject.id, rules.ApprovalState.WITHDRAWN)
    await _open_stage(
        session,
        subject,
        policy,
        stages[0],
        number=1,
        round_=round_,
        rest=list(stages[1:]),
        by=by,
    )
    return round_


async def _close(
    session: AsyncSession, kind: str, subject_id: uuid.UUID, state: rules.ApprovalState
) -> list[WorkItemApproval]:
    """Close every pending row of a subject; their events sent, their links revoked."""
    pending = [
        r
        for r in await _rows(session, kind, subject_id, lock=True)
        if r.state == rules.ApprovalState.PENDING
    ]
    if not pending:
        return []
    await session.execute(
        update(WorkItemApproval)
        .where(WorkItemApproval.id.in_([r.id for r in pending]))
        .values(state=state.value, version=WorkItemApproval.version + 1)
        .execution_options(synchronize_session="fetch")
    )
    for row in pending:
        await subject_event(session, row, "closed")
        await action_links.revoke_for(session, LINK_OBJECT, row.id)
    return pending


async def cancel(session: AsyncSession, by: uuid.UUID | None, subject: ApprovalSubject) -> bool:
    """The subject was withdrawn or deleted: its pending approval ends, canceled (§1).

    Whether there was one; the decided event says so, so the inboxes and the module follow.
    """
    del by
    closed = await _close(session, subject.kind, subject.id, rules.ApprovalState.WITHDRAWN)
    if closed:
        # Nobody's vote completed it: the subject's module withdrew it (decided_by None).
        await _decided(
            session,
            subject.kind,
            subject.id,
            SubjectOutcome.CANCELED,
            closed[0].round,
            decided_by=None,
        )
    return bool(closed)


def _outcome_of(rows: Sequence[WorkItemApproval]) -> SubjectOutcome:
    """A round's outcome from its rows: pending while any row is; else the last stage's."""
    if not rows:
        return SubjectOutcome.PENDING
    latest = max(r.round for r in rows)
    current = [r for r in rows if r.round == latest]
    states = {rules.ApprovalState(r.state) for r in current}
    if rules.ApprovalState.PENDING in states:
        return SubjectOutcome.PENDING
    if states <= {rules.ApprovalState.WITHDRAWN}:
        return SubjectOutcome.CANCELED
    if rules.ApprovalState.REJECTED in states:
        return SubjectOutcome.REJECTED
    return SubjectOutcome.APPROVED


async def state_of(
    session: AsyncSession, kind: str, subject_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, SubjectOutcome | None]:
    """{subject: where its latest round stands}, None for one never asked (§1)."""
    wanted = list(dict.fromkeys(subject_ids))
    found: dict[uuid.UUID, list[WorkItemApproval]] = {i: [] for i in wanted}
    for start in range(0, len(wanted), 1_000):
        for row in await session.scalars(
            select(WorkItemApproval).where(
                WorkItemApproval.subject_kind == kind,
                WorkItemApproval.subject_id.in_(wanted[start : start + 1_000]),
                WorkItemApproval.deleted_at.is_(None),
            )
        ):
            assert row.subject_id is not None  # noqa: S101 - filtered by it
            found[row.subject_id].append(row)
    return {i: _outcome_of(rows) if rows else None for i, rows in found.items()}


async def approvers_of(
    session: AsyncSession, kind: str, subject_id: uuid.UUID
) -> frozenset[uuid.UUID]:
    """Who approved the subject in its latest round, for separation of duties (B3 receiving).

    Lane B's port, reviewed by lane C (rule 8). Read-only; deciding is untouched. Every stage of
    the latest round counts (a staged PO's stage-1 and stage-2 approvers both). For each APPROVED
    vote, both the person who decided (`decided_by`, also the deciding admin of an
    administrators' row) and, for a delegate's vote, the person it was decided for
    (`on_behalf_of_id`): a manager who delegated approved through their delegate. Live rows only.

    The latest round's approvers are returned whatever its outcome (pending, rejected): an
    approver never stops being one half-way through a vote. Empty for a subject never asked
    (purchase orders until B2 registers their kind).
    """
    latest = await session.scalar(
        select(func.max(WorkItemApproval.round)).where(
            WorkItemApproval.subject_kind == kind,
            WorkItemApproval.subject_id == subject_id,
            WorkItemApproval.deleted_at.is_(None),
        )
    )
    if latest is None:
        return frozenset()
    rows = await session.execute(
        select(WorkItemApproval.decided_by, WorkItemApproval.on_behalf_of_id).where(
            WorkItemApproval.subject_kind == kind,
            WorkItemApproval.subject_id == subject_id,
            WorkItemApproval.round == latest,
            WorkItemApproval.state == rules.ApprovalState.APPROVED.value,
            WorkItemApproval.deleted_at.is_(None),
        )
    )
    return frozenset(
        person for row in rows for person in (row.decided_by, row.on_behalf_of_id) if person
    )


@dataclass(frozen=True, slots=True)
class RoundRow:
    """One approval row of a subject's round, as the subject's own page shows it (no comment)."""

    approval_id: uuid.UUID
    stage: int
    rule: str
    approver_id: uuid.UUID | None  # None: the approval administrators hold it
    on_behalf_of_id: uuid.UUID | None  # set when a delegate holds it for this person
    state: str
    decided_at: datetime | None
    decided_by: uuid.UUID | None
    version: int
    comments_required: bool


@dataclass(frozen=True, slots=True)
class SubjectRound:
    """A subject's latest round: its opened rows, the stages still to open, and the viewer's own.

    `mine` is the viewer's pending row only when the engine would let them decide it right now
    (`may_decide`, then the kind's own-side policy: `check_decider`'s two tests), so a page can
    offer Approve/Reject exactly when the decision would be accepted. A delegate counts, as in
    deciding; the subject's own side (requester, for_id, or anyone deciding for them) never does.
    """

    round: int
    rows: tuple[RoundRow, ...]
    planned: tuple[StageSpec, ...]
    mine: RoundRow | None


def _round_row(row: WorkItemApproval) -> RoundRow:
    return RoundRow(
        approval_id=row.id,
        stage=row.stage,
        rule=row.rule or rules.LevelRule.ANY.value,
        approver_id=row.approver_id,
        on_behalf_of_id=row.on_behalf_of_id,
        state=row.state,
        decided_at=row.decided_at,
        decided_by=row.decided_by,
        version=row.version,
        comments_required=row.comments_required,
    )


async def rows_of(
    session: AsyncSession, kind: str, subject_id: uuid.UUID, viewer: Subject
) -> SubjectRound | None:
    """A subject's latest round for its own page (lane B's B2-UI port; lane C's review, rule 8).

    Read-only; deciding is untouched (it stays `decide_row`). The rows of every opened stage of
    the latest round, oldest first; the stages planned after the highest opened one (its rows'
    `subject_plan`, so stage 2's people show before it opens); and the viewer's own decidable
    row, if any. None for a subject never asked.
    """
    rows = await _rows(session, kind, subject_id)
    if not rows:
        return None
    latest = max(r.round for r in rows)
    current = [r for r in rows if r.round == latest]
    top = max(r.stage for r in current)
    plan = next((r.subject_plan for r in current if r.stage == top and r.subject_plan), None)
    planned = tuple(StageSpec.of_json(s) for s in plan or [])
    mine = next(
        (r for r in current if may_decide(viewer, r) and not own_side_refused(viewer, r)), None
    )
    return SubjectRound(
        round=latest,
        rows=tuple(_round_row(r) for r in current),
        planned=planned,
        mine=None if mine is None else _round_row(mine),
    )


# --- deciding (through the one decide_row) ------------------------------------------------------


def may_decide(subject: Subject, row: WorkItemApproval) -> bool:
    """Whether the subject may decide this row: being named on it is enough.

    The approver a delegation moved it from may too; an administrators' row needs
    `work_items.approve_any`. No type permission: the subject's module checks who may read the
    record, and deciding needs only being the approver (§8).
    """
    if row.state != rules.ApprovalState.PENDING:
        return False
    if row.approver_id is None:
        return subject.active and subject.holds(APPROVE_ANY)
    named = subject.user_id in {row.approver_id, row.on_behalf_of_id}
    return named and subject.active


def own_side_refused(subject: Subject, row: WorkItemApproval) -> bool:
    """Whether the kind's policy refuses this decider (§5), read before any self-approval setting.

    A money kind's own side never decides it, nor anyone deciding for them (the actual decider,
    a delegate included).
    """
    if row.self_approval and not policy_of(row.subject_kind).money:
        return False
    own = {p for p in (row.requester_id, row.for_id) if p is not None}
    acting_for = row.on_behalf_of_id if subject.user_id == row.approver_id else None
    return domain.own_side_decides(subject.user_id, acting_for, own)


@dataclass
class Vote:
    """What deciding one subject row did, for the caller's answer."""

    row: WorkItemApproval
    completed: SubjectOutcome | None = None
    opened: list[WorkItemApproval] = field(default_factory=list)


class OwnSideRefused(PermissionDenied):
    """`approval_own_side` (403), with what the attempt's audit entry names (ADR-060 §5).

    The refusal rolls the decision back, so its entry is written after the rollback by the
    decision route's error observer (`log_refusal`). A money kind's refusal is audited under the
    kind's own action (`SubjectPolicy.audit_action`: purchase_order.approval_own_side), with the
    subject; `audit_action` None keeps the route's generic entry. Never in the problem's params:
    the UI sees only the kind.
    """

    def __init__(self, row: WorkItemApproval) -> None:
        """The refused row's kind and subject, and the kind's action when it is a money kind."""
        super().__init__(code="approval_own_side", params={"kind": row.subject_kind})
        policy = policy_of(row.subject_kind)
        self.subject_kind = row.subject_kind
        self.subject_id = row.subject_id
        self.audit_action = policy.audit_action if policy.money else None


def check_decider(subject: Subject, row: WorkItemApproval) -> None:
    """403s in the engine's order: not an approver, then the kind's policy (§5)."""
    if not may_decide(subject, row):
        raise PermissionDenied(code="not_an_approver")
    if own_side_refused(subject, row):
        raise OwnSideRefused(row)


async def after_vote(session: AsyncSession, row: WorkItemApproval) -> Vote:
    """One vote on a subject row: its stage's rule, then the next stage or the end.

    The tie chair (D-146) is not offered to other kinds yet: a majority split rejects, as
    without a chair (the work-item default).

    The decided event's `decided_by` is this vote's decider: the round completes only on the
    vote that ends its last stage (`all`: the last approval or the first rejection; `any`: the
    first vote; `majority`: the vote reaching the majority, making it unreachable, or making
    the split), and that vote is the one deciding here.
    """
    assert row.subject_id is not None  # noqa: S101 - a subject row
    rows = [
        r for r in await _rows(session, row.subject_kind, row.subject_id) if r.round == row.round
    ]
    stage = [r for r in rows if r.stage == row.stage]
    outcome = rules.level_outcome(
        rules.LevelRule(row.rule or rules.LevelRule.ANY),
        [rules.ApprovalState(r.state) for r in stage],
    )
    vote = Vote(row)
    if outcome is rules.LevelOutcome.PENDING:
        return vote
    others = [r for r in stage if r.state == rules.ApprovalState.PENDING]
    if others:
        await session.execute(
            update(WorkItemApproval)
            .where(WorkItemApproval.id.in_([r.id for r in others]))
            .values(
                state=rules.ApprovalState.NOT_NEEDED.value, version=WorkItemApproval.version + 1
            )
            .execution_options(synchronize_session="fetch")
        )
        for other in others:
            await subject_event(session, other, "closed")
            await action_links.revoke_for(session, LINK_OBJECT, other.id)
    plan = [StageSpec.of_json(s) for s in (row.subject_plan or [])]
    if outcome is rules.LevelOutcome.APPROVED and plan:
        subject = ApprovalSubject(
            kind=row.subject_kind,
            id=row.subject_id,
            title=row.subject_title or "",
            display_id=row.subject_display_id or "",
            requester_id=_set(row.requester_id),
            for_id=row.for_id,
        )
        vote.opened = await _open_stage(
            session,
            subject,
            policy_of(row.subject_kind),
            plan[0],
            number=row.stage + 1,
            round_=row.round,
            rest=plan[1:],
            by=None,
        )
        return vote
    vote.completed = (
        SubjectOutcome.APPROVED
        if outcome is rules.LevelOutcome.APPROVED
        else SubjectOutcome.REJECTED
    )
    await _decided(
        session,
        row.subject_kind,
        row.subject_id,
        vote.completed,
        row.round,
        decided_by=row.decided_by,
    )
    return vote


@dataclass(frozen=True)
class PendingSubject:
    """One of another kind's approvals waiting for the viewer, with its module's summary."""

    row: WorkItemApproval
    summary: ApprovalSummary | None


def _mine_where(subject: Subject) -> list[ColumnElement[bool]]:
    """What `mine` lists, as SQL: the rules `may_decide` and `own_side_refused` apply.

    Lane B's design (#996): all SQL, no Python filter left, so a page and its count(*) agree.
    Only LISTING and COUNTING use it; deciding keeps `check_decider`'s own checks, never this.
    NULL-safe throughout: a missing for_id is never "me" (explicit IS NOT NULL). A parity test
    holds this to the Python rules (tests/db/test_approval_list_parity.py).
    """
    me = subject.user_id
    any_ = subject.holds(APPROVE_ANY)
    kinds = sorted(_KINDS)
    money = sorted(k for k, v in _KINDS.items() if v.policy.money)
    named = or_(WorkItemApproval.approver_id == me, WorkItemApproval.on_behalf_of_id == me)
    # may_decide: only while active; unnamed for approve_any; else named (or delegated from).
    if not subject.active:
        decides: ColumnElement[bool] = false()
    else:
        decides = or_(
            and_(WorkItemApproval.approver_id.is_not(None), named),
            and_(WorkItemApproval.approver_id.is_(None), true() if any_ else false()),
        )
    # own_side_refused: unless self-approval is allowed for a non-money kind, never the
    # requester, the person it is for, or a delegate deciding for either (ADR-060 §5).
    is_for_me = and_(WorkItemApproval.for_id.is_not(None), WorkItemApproval.for_id == me)
    own_side = or_(
        WorkItemApproval.requester_id.is_not_distinct_from(me),
        is_for_me,
        and_(
            # NULL-safe: an unnamed row may carry on_behalf_of_id (lane B, #998); `= me` would
            # be NULL there and, under the NOT below, drop a row the Python rule lists.
            WorkItemApproval.approver_id.is_not_distinct_from(me),
            WorkItemApproval.on_behalf_of_id.is_not(None),
            or_(
                WorkItemApproval.on_behalf_of_id.is_not_distinct_from(
                    WorkItemApproval.requester_id
                ),
                and_(
                    WorkItemApproval.for_id.is_not(None),
                    WorkItemApproval.on_behalf_of_id == WorkItemApproval.for_id,
                ),
            ),
        ),
    )
    self_ok = and_(
        WorkItemApproval.self_approval.is_(True),
        WorkItemApproval.subject_kind.not_in(money) if money else true(),
    )
    holders = [named] + ([WorkItemApproval.approver_id.is_(None)] if any_ else [])
    return [
        or_(*holders),
        WorkItemApproval.subject_kind != domain.WORK_ITEM,
        WorkItemApproval.subject_kind.in_(kinds) if kinds else false(),
        WorkItemApproval.state == rules.ApprovalState.PENDING.value,
        WorkItemApproval.deleted_at.is_(None),
        decides,
        or_(self_ok, not_(own_side)),
    ]


MINE_LIMIT = 200  # the most `mine` lists; `count_mine` counts them all


async def mine(
    session: AsyncSession,
    subject: Subject,
    *,
    after: tuple[datetime, uuid.UUID] | None = None,
    limit: int = MINE_LIMIT,
) -> list[PendingSubject]:
    """Other kinds' approvals the viewer may decide now, oldest first (ADR-060 §4, §6).

    Never one the kind's policy refuses them (their own PO), as the work-item inbox never offers
    a request's own requester its approval. Each kind's summary port names its rows; without
    one, the title and display ID stored at request time stand (§6). At most `limit`, filtered
    in SQL; `after` (created_at, id) continues past a page; `count_mine` gives the total.
    """
    query = select(WorkItemApproval).where(*_mine_where(subject))
    if after is not None:
        query = query.where(tuple_(WorkItemApproval.created_at, WorkItemApproval.id) > after)
    rows = list(
        await session.scalars(
            query.order_by(WorkItemApproval.created_at, WorkItemApproval.id).limit(limit)
        )
    )
    return await _with_summaries(session, subject, rows)


async def count_mine(session: AsyncSession, subject: Subject) -> int:
    """How many other-kind approvals wait for the viewer: `mine`'s filter with no limit."""
    found = await session.scalar(
        select(func.count()).select_from(WorkItemApproval).where(*_mine_where(subject))
    )
    return int(found or 0)


DECIDED_DAYS = 30  # as the work-item inbox's "decided lately" (WP-032 D6)


async def decided_by_me(session: AsyncSession, subject: Subject) -> list[PendingSubject]:
    """Other kinds' approvals the viewer decided in the last 30 days, newest first."""
    since = datetime.now(UTC) - timedelta(days=DECIDED_DAYS)
    rows = list(
        await session.scalars(
            select(WorkItemApproval)
            .where(
                WorkItemApproval.decided_by == subject.user_id,
                WorkItemApproval.decided_at >= since,
                WorkItemApproval.subject_kind != domain.WORK_ITEM,
                WorkItemApproval.deleted_at.is_(None),
            )
            .order_by(WorkItemApproval.decided_at.desc(), WorkItemApproval.id)
            .limit(200)
        )
    )
    return await _with_summaries(session, subject, [r for r in rows if r.subject_kind in _KINDS])


async def _with_summaries(
    session: AsyncSession, subject: Subject, rows: list[WorkItemApproval]
) -> list[PendingSubject]:
    summaries: dict[tuple[str, uuid.UUID], ApprovalSummary] = {}
    for kind in {r.subject_kind for r in rows}:
        port = summaries_of(kind)
        if port is None:
            continue
        ids = [r.subject_id for r in rows if r.subject_kind == kind and r.subject_id]
        for subject_id, summary in (await port(session, subject, ids)).items():
            summaries[(kind, subject_id)] = summary
    return [PendingSubject(r, summaries.get((r.subject_kind, _set(r.subject_id)))) for r in rows]


async def row_of(session: AsyncSession, approval_id: uuid.UUID) -> WorkItemApproval:
    """One approval row of any kind, locked (404 when it is not there)."""
    row = await session.scalar(
        select(WorkItemApproval)
        .where(WorkItemApproval.id == approval_id, WorkItemApproval.deleted_at.is_(None))
        .with_for_update()
    )
    if row is None:
        raise NotFound(code="approval_not_found")
    return row


LINK_OBJECT = "work_item_approval"  # the same links table object as a work item's (approvals.py)

__all__ = [
    "ApprovalSubject",
    "ApprovalSummary",
    "StageSpec",
    "SubjectOutcome",
    "SubjectPolicy",
    "cancel",
    "register_subject_kind",
    "request",
    "state_of",
]
