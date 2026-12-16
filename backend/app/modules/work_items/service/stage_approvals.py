"""Approvals of a staged record's stages (WP-058a s5; REQ-REL-031; ADR-041).

The work-item approval engine (WP-030; lane A's review), with two additions for staged types:
each approval row names the record's stage it belongs to (`record_stage`) and how its level is
decided (`rule`: any, all, majority). The stage's settings (`work_item_stages.approvals`) say which
status raises them, which system-only statuses their outcome sets, and the levels with their
approvers: people, groups (each member) and record roles (the holders when the level opens,
REQ-REL-023 AC2).

A named approver decides their approval by being named (as in WP-030), with no extra permission;
`releases.approve` (admins by default) or `work_items.approve_any` decides approvals one is not
named on. Nobody is left without someone who can decide: an inactive approver, a role nobody
holds, or a requester barred by segregation of duties is replaced by one row for the approval
administrators, with the reason shown.

The release guard registered here keeps the rules inside the move's transaction: it opens level 1
when a record reaches the raising status, closes a stage's open approvals when the record goes back,
and refuses a person's move to a completing status while that stage still needs its approvals.
"""

import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import organization
from app.modules.audit import WORKER
from app.modules.audit import record as record_audit
from app.modules.identity_access import active_user_ids
from app.modules.organization import users_in_groups
from app.modules.work_items.domain import approvals as rules
from app.modules.work_items.domain.change_boards import BoardRule
from app.modules.work_items.domain.stages import Move, SetBy
from app.modules.work_items.domain.templates import REJECTED_BY_APPROVAL
from app.modules.work_items.domain.types import TYPES, WorkItemType, WorkItemTypeCode
from app.modules.work_items.infra.models import (
    WorkItem,
    WorkItemApproval,
    WorkItemRoleHolder,
    WorkItemStage,
    WorkItemStageEntry,
)
from app.modules.work_items.service import catalogue, change_boards, closing, record_roles
from app.modules.work_items.service import stages as stage_service
from app.modules.work_items.service.approval_stage import approval_event, requested_for
from app.shared.history import Source

APPROVALS_PENDING = "approvals_pending"  # a guard refusal code (labels: action_reason.*)


async def settings_of(
    session: AsyncSession, wtype: WorkItemType, record: WorkItem, stage: str | None
) -> rules.StageApprovals | None:
    """The stage's approval settings (None: it needs none)."""
    if stage is None:
        return None
    row = await session.get(WorkItemStage, (catalogue.tenant_of(session), record.type, stage))
    if row is None or not row.approvals:
        return None
    model = await stage_service.load_model(session, wtype, record.lifecycle_version)
    statuses = {s.code: s.set_by == SetBy.SYSTEM for s in model.statuses_of(stage)}
    settings, _problems = rules.parse_stage_approvals(
        row.approvals,
        stage_statuses=statuses,
        roles=wtype.roles,
        boards=wtype.code is WorkItemTypeCode.CHANGE,
    )
    return settings  # checked on save; a status removed since makes it None (no approvals)


async def _rows(session: AsyncSession, record: WorkItem, stage: str) -> list[WorkItemApproval]:
    return list(
        await session.scalars(
            select(WorkItemApproval)
            .where(
                WorkItemApproval.work_item_id == record.id,
                WorkItemApproval.record_stage == stage,
                WorkItemApproval.deleted_at.is_(None),
            )
            .order_by(WorkItemApproval.stage, WorkItemApproval.created_at)
        )
    )


Sourced = tuple[rules.ApprovalSource, str | None]  # why a person is on a level, and the role
NAMED_SOURCE: Sourced = (rules.ApprovalSource.NAMED, None)


async def _candidates(
    session: AsyncSession, record: WorkItem, level: rules.LevelApprovers
) -> tuple[list[uuid.UUID], bool]:
    """The level's people now (in order, once each), and whether a named role had no holder."""
    people, unheld, _sources = await _sourced_candidates(session, record, level)
    return people, unheld


async def _sourced_candidates(
    session: AsyncSession, record: WorkItem, level: rules.LevelApprovers
) -> tuple[list[uuid.UUID], bool, dict[uuid.UUID, Sourced]]:
    """`_candidates`, with why each person is there (0243).

    Named directly (a person or a group's member) wins over a role: such a row is never closed
    by a role change. Otherwise the first role, in the level's order, that names them.
    """
    # The order is today's: people, role holders, then every group's members.
    people: list[uuid.UUID] = list(level.user_ids)
    groups = set(level.group_ids)
    unheld = False
    role_of: dict[uuid.UUID, str] = {}  # a person's first role, in the level's order
    role_groups: list[tuple[str, frozenset[uuid.UUID]]] = []
    if level.roles:
        # Through the record-roles overlay: a change's owner is its technician (F-02).
        held = await record_roles.role_holders(session, record, level.roles)
        unheld = any(held.get(r, ([], [])) == ([], []) for r in level.roles)
        for role in level.roles:
            users, grps = held.get(role, ([], []))
            people += users
            for person in users:
                role_of.setdefault(person, role)
            if grps:
                role_groups.append((role, frozenset(grps)))
            groups |= set(grps)
    if groups:
        people += list(await session.scalars(users_in_groups(frozenset(groups))))
    named = set(level.user_ids)
    if level.group_ids:
        named |= set(await session.scalars(users_in_groups(frozenset(level.group_ids))))
    for role, of_role in role_groups:
        for person in await session.scalars(users_in_groups(of_role)):
            role_of.setdefault(person, role)
    sources: dict[uuid.UUID, Sourced] = {
        p: NAMED_SOURCE
        if p in named or p not in role_of
        else (rules.ApprovalSource.ROLE, role_of[p])
        for p in people
    }
    return list(dict.fromkeys(people)), unheld, sources


async def level_people(
    session: AsyncSession, record: WorkItem, level: rules.LevelApprovers
) -> tuple[list[uuid.UUID], bool]:
    """A level's people now and whether a named role had no holder (a workflow's node too)."""
    return await _candidates(session, record, level)


async def own_group_only(
    session: AsyncSession, record: WorkItem, level: rules.LevelApprovers
) -> dict[uuid.UUID, uuid.UUID]:
    """The record's own side reached only through a group they belong to: person -> group.

    The requester or the person it is for, a member of one of the level's groups (named, or a
    role's holder group), and not named in person or holding one of its roles in person.
    """
    own_side = {record.requester_id, requested_for(record)}
    groups = set(level.group_ids)
    in_person: set[uuid.UUID] = set(level.user_ids)
    if level.roles:
        held = await record_roles.role_holders(session, record, level.roles)
        in_person |= {u for users, _ in held.values() for u in users}
        groups |= {g for _, grps in held.values() for g in grps}
    found: dict[uuid.UUID, uuid.UUID] = {}
    for group in sorted(groups, key=str):
        members = set(await session.scalars(users_in_groups(frozenset({group}))))
        for person in (members & own_side) - in_person:
            found.setdefault(person, group)
    return found


async def own_group_decider(
    session: AsyncSession, wtype: WorkItemType, record: WorkItem, row: WorkItemApproval
) -> uuid.UUID | None:
    """D-223 at decision time: the group through which the record's own side holds this row.

    A stage row decided by the requester or requested-for person who reached it only through a
    group they belong to (a row from before D-223, or someone who joined the group while the
    level waited): the group, else None. A stage's self-approval setting never opens the group path:
    Haider (2026-12-15) keeps D-223's "the flag wins" to catalogue items only.
    """
    if row.record_stage is None or row.approver_id is None:
        return None
    if row.approver_id not in {record.requester_id, requested_for(record)}:
        return None
    settings = await settings_of(session, wtype, record, row.record_stage)
    if settings is None or not 1 <= row.stage <= len(settings.levels):
        return None
    found = await own_group_only(session, record, settings.levels[row.stage - 1])
    return found.get(row.approver_id)


async def self_named(
    session: AsyncSession, record: WorkItem, roles: Sequence[str]
) -> set[uuid.UUID]:
    """People who named themselves holders of one of these roles (Haider's item 87, option a).

    Whoever may set a role could name themselves and then approve through it; their own holder
    row (created_by is the holder) never makes them an approver, before or after the level opens.
    Someone else naming them does.
    """
    if not roles:
        return set()
    return set(
        await session.scalars(
            select(WorkItemRoleHolder.user_id).where(
                WorkItemRoleHolder.work_item_id == record.id,
                WorkItemRoleHolder.role.in_(list(roles)),
                WorkItemRoleHolder.user_id.is_not(None),
                WorkItemRoleHolder.user_id == WorkItemRoleHolder.created_by,
            )
        )
    )


async def segregated(
    session: AsyncSession, record: WorkItem, *, strict: bool | None = None
) -> set[uuid.UUID]:
    """People who may not approve this record: holders of its type's segregated roles.

    The requester is kept out by the self-approval rule; these are the others (REQ-CHG-039,
    Haider's decision): by default the people assigned (a change's implementer) and the record's
    owner (its technician). Strict also bars every member of an implementing group; `None` takes
    the tenant's setting (`segregation_strict`, WP-045b S3), recommended for regulated
    organisations.
    """
    wtype = TYPES.get(WorkItemTypeCode(record.type))
    if wtype is None or not wtype.segregated_roles:
        return set()
    if strict is None:
        strict = (await catalogue.load(session, wtype)).segregation_strict
    held = (
        await session.execute(
            select(WorkItemRoleHolder.user_id, WorkItemRoleHolder.group_id).where(
                WorkItemRoleHolder.work_item_id == record.id,
                WorkItemRoleHolder.role.in_(wtype.segregated_roles),
            )
        )
    ).all()
    people = {r.user_id for r in held if r.user_id}
    if record.technician_id is not None:
        people.add(record.technician_id)  # the change owner
    groups = frozenset(r.group_id for r in held if r.group_id)
    if strict and groups:
        people |= set(await session.scalars(users_in_groups(groups)))
    return people


@dataclass(frozen=True)
class PlannedLevel:
    """Who a level names now, and why the administrators decide too (if they do).

    `barred` are the people left out, each with their reason, so a submit can warn before the
    approval opens (REQ-CHG-039: the fallback approver is named, never a silent skip).
    """

    level: rules.LevelApprovers
    named: tuple[uuid.UUID, ...]
    reason: rules.RouteReason | None
    barred: tuple[tuple[uuid.UUID, rules.RouteReason], ...]
    board_of: dict[uuid.UUID, change_boards.Reviewing]
    empty_board: change_boards.Reviewing | None
    advisory: tuple[uuid.UUID, ...] = ()  # optional board members: shown, never counted
    source_of: dict[uuid.UUID, Sourced] = field(default_factory=dict)  # 0243: why each is named

    def source(self, person: uuid.UUID) -> Sourced:
        """Why this person is on the level (a board member is named directly)."""
        return self.source_of.get(person, NAMED_SOURCE)


async def plan_level(
    session: AsyncSession, record: WorkItem, settings: rules.StageApprovals, *, index: int
) -> PlannedLevel:
    """Level `index` (0-based) as it would open now; changes nothing."""
    level = settings.levels[index]
    people, unheld, sources = await _sourced_candidates(session, record, level)
    boards = await _boards(session, record, level)
    board_of = {p: b for b in reversed(boards) for p in b.people}  # a person's first board
    people = list(dict.fromkeys([*people, *(p for b in boards for p in b.people)]))
    level = _with_board_rule(level, boards)
    active = await active_user_ids(session, people)
    barred = await segregated(session, record)
    # Item 87 (a): their own naming is not a way to approve; shown as segregation of duties.
    barred |= await self_named(session, record, level.roles)
    own_group = await own_group_only(session, record, level)
    named: list[uuid.UUID] = []
    left_out: list[tuple[uuid.UUID, rules.RouteReason]] = []
    reason: rules.RouteReason | None = rules.RouteReason.NO_HOLDER if unheld else None
    empty = next((b for b in boards if not b.people), None)
    if empty is not None:  # REQ-CHG-040: a board with no members yet
        reason = rules.RouteReason.BOARD_HAS_NO_MEMBERS
    for person in people:
        why = _left_out_why(
            person, record, settings, active=active, own_group=own_group, barred=barred
        )
        if why is None:
            named.append(person)  # named: decides by being named, no extra permission needed
            continue
        left_out.append((person, why))
        reason = reason or why
    if not people and reason is None:
        reason = rules.RouteReason.NO_HOLDER
    # D-223: a group whose only members were the record's own side asks its lead, never
    # approves automatically; with no lead to ask, the administrators' fallback.
    if own_group and not named:
        named += await _own_group_leads(session, record, own_group, barred)
        reason = rules.RouteReason.OWN_REQUEST_VIA_GROUP
    active |= await active_user_ids(session, [p for b in boards for p in b.advisory])
    advisory = [
        p
        for b in boards
        for p in b.advisory
        if p in active and p not in barred and p not in named and p != record.requester_id
    ]
    for b in boards:
        for p in b.advisory:
            board_of.setdefault(p, b)
    return PlannedLevel(
        level,
        tuple(named),
        reason,
        tuple(left_out),
        board_of,
        empty,
        tuple(dict.fromkeys(advisory)),
        sources,
    )


def _left_out_why(  # noqa: PLR0913 - the person and what decides, explicit
    person: uuid.UUID,
    record: WorkItem,
    settings: rules.StageApprovals,
    *,
    active: Collection[uuid.UUID],
    own_group: Mapping[uuid.UUID, uuid.UUID],
    barred: Collection[uuid.UUID],
) -> rules.RouteReason | None:
    """Why a level's candidate is left out, or None when they approve."""
    if person not in active:
        return rules.RouteReason.APPROVER_INACTIVE
    if person in own_group:  # D-223: their own record, through their group
        return rules.RouteReason.OWN_REQUEST_VIA_GROUP
    if not settings.self_approval and person == record.requester_id:
        return rules.RouteReason.SELF_APPROVAL_BLOCKED
    if person in barred:
        return rules.RouteReason.SEGREGATION_OF_DUTIES
    return None


async def _own_group_leads(
    session: AsyncSession,
    record: WorkItem,
    own_group: Mapping[uuid.UUID, uuid.UUID],
    barred: Collection[uuid.UUID],
) -> list[uuid.UUID]:
    """The leads who decide instead for the groups refused under D-223, once each.

    A lead is asked when active, not barred and not the record's own side.
    """
    own_side = {record.requester_id, requested_for(record), *own_group}
    leads: list[uuid.UUID] = []
    for group in dict.fromkeys(own_group.values()):
        lead, _ = await organization.unit_heads(session, group, None)
        if lead is None or lead in own_side or lead in barred or lead in leads:
            continue
        if lead in await active_user_ids(session, [lead]):
            leads.append(lead)
    return leads


async def open_level(
    session: AsyncSession,
    record: WorkItem,
    settings: rules.StageApprovals,
    *,
    stage: str,
    index: int,
) -> list[WorkItemApproval]:
    """Level `index` (0-based) of the stage: one row per approver, never none."""
    plan = await plan_level(session, record, settings, index=index)
    await _refuse_self_named(  # D-216: each self-named holder refused, audited as it opens
        session, record, settings, index=index, people=None, source="level_opened"
    )
    await _refuse_own_group(session, record, settings, index=index, source="level_opened")
    rows = [
        _row(
            record,
            stage=stage,
            index=index,
            level=plan.level,
            approver=p,
            origin=rules.ApproverOrigin.NAMED,
            reason=None,
            board=plan.board_of.get(p),
            source=plan.source(p),
        )
        for p in plan.named
    ]
    if plan.reason is not None:  # someone could not be named: the administrators decide too
        rows.append(
            _row(
                record,
                stage=stage,
                index=index,
                level=plan.level,
                approver=None,
                origin=rules.ApproverOrigin.ADMINISTRATORS,
                reason=plan.reason,
                board=plan.empty_board,
            )
        )
    for person in plan.advisory:  # Haider: recorded and shown, never counted
        advisory = _row(
            record,
            stage=stage,
            index=index,
            level=plan.level,
            approver=person,
            origin=rules.ApproverOrigin.NAMED,
            reason=None,
            board=plan.board_of.get(person),
        )
        advisory.advisory = True
        rows.append(advisory)
    for row in rows:
        row.self_approval = settings.self_approval
        session.add(row)
    await session.flush()
    for row in rows:
        await approval_event(session, record, row, "opened")
    if plan.empty_board is not None:  # REQ-CHG-040: the change manager hears of it
        from app.modules.work_items.service import reapproval  # noqa: PLC0415 - cycle

        await reapproval.notice(
            session,
            record,
            "board_has_no_members",
            stage=stage,
            board_id=plan.empty_board.board_id,
        )
    return rows


async def rerouted_in_this_save(
    session: AsyncSession, record_id: uuid.UUID
) -> list[WorkItemApproval]:
    """The administrators' rows this transaction opened, with why (for the audit, WP-045b S3).

    `created_at` defaults to now(), the transaction's start, so equal means "opened just now".
    """
    return list(
        await session.scalars(
            select(WorkItemApproval).where(
                WorkItemApproval.work_item_id == record_id,
                WorkItemApproval.origin == rules.ApproverOrigin.ADMINISTRATORS.value,
                WorkItemApproval.route_reason.is_not(None),
                WorkItemApproval.created_at == func.now(),
            )
        )
    )


async def _boards(
    session: AsyncSession, record: WorkItem, level: rules.LevelApprovers
) -> list[change_boards.Reviewing]:
    """The change advisory boards the level names (WP-045b S3), chosen for this record."""
    if not level.boards:
        return []
    wtype = TYPES[WorkItemTypeCode(record.type)]
    every = (await catalogue.load(session, wtype)).cab_every_match
    return await change_boards.reviewing(session, record, level.boards, every_match=every)


def _with_board_rule(
    level: rules.LevelApprovers, boards: Sequence[change_boards.Reviewing]
) -> rules.LevelApprovers:
    """A level of boards only decides by its (first) board's rule (REQ-CHG-042).

    A level naming people, groups or roles as well keeps its own rule. The chair's tie-break
    (D-146) comes with lane C's WP-048b S2; until then a chaired board decides by majority.
    """
    if not boards or level.user_ids or level.group_ids or level.roles:
        return level
    rule = boards[0].rule
    # Lane C wires the board's chair into level_outcome(chair=, chair_vote=) with WP-048b S2.
    if rule is BoardRule.MAJORITY_WITH_CHAIR:
        return replace(level, rule=rules.LevelRule.MAJORITY)
    return replace(level, rule=rules.LevelRule(rule.value))


def _row(  # noqa: PLR0913 - one approval row, explicit
    record: WorkItem,
    *,
    stage: str,
    index: int,
    level: rules.LevelApprovers,
    approver: uuid.UUID | None,
    origin: rules.ApproverOrigin,
    reason: rules.RouteReason | None,
    board: change_boards.Reviewing | None = None,
    source: Sourced = NAMED_SOURCE,
) -> WorkItemApproval:
    if origin is rules.ApproverOrigin.ADMINISTRATORS:
        source = (rules.ApprovalSource.FALLBACK, None)
    return WorkItemApproval(
        source_kind=source[0].value,
        source_role=source[1],
        board_id=board.board_id if board else None,
        board_reason=board.reason if board else None,
        tenant_id=record.tenant_id,
        work_item_id=record.id,
        stage=index + 1,  # the engine's levels count from 1
        record_stage=stage,
        rule=level.rule.value,
        approver_id=approver,
        origin=origin.value,
        route_reason=reason.value if reason else None,
        state=rules.ApprovalState.PENDING.value,
    )


async def withdraw_pending(session: AsyncSession, record: WorkItem, stage: str) -> None:
    """The stage's open approvals are not needed any more (an emergency override, D-144)."""
    await _close(session, record, await _rows(session, record, stage))


async def _close(session: AsyncSession, record: WorkItem, rows: Sequence[WorkItemApproval]) -> None:
    """Pending rows no longer needed (the level was decided, or the record went back)."""
    pending = [r for r in rows if r.state == rules.ApprovalState.PENDING]
    if not pending:
        return
    await session.execute(
        update(WorkItemApproval)
        .where(WorkItemApproval.id.in_([r.id for r in pending]))
        .values(state=rules.ApprovalState.NOT_NEEDED.value, version=WorkItemApproval.version + 1)
        .execution_options(synchronize_session="fetch")
    )
    # Imported here: the links service reaches the approval decisions, which import this module.
    from app.modules.work_items.service.approvals import LINK_OBJECT  # noqa: PLC0415 - see above
    from app.shared import action_links  # noqa: PLC0415 - with the line above

    for row in pending:
        await approval_event(session, record, row, "closed")
        await action_links.revoke_for(session, LINK_OBJECT, row.id)


async def after_decision(
    session: AsyncSession,
    wtype: WorkItemType,
    record: WorkItem,
    decided: WorkItemApproval,
    *,
    source: Source,
) -> None:
    """A staged approval was decided: its level's rule says what happens (REQ-REL-031 AC3)."""
    stage = str(decided.record_stage)
    settings = await settings_of(session, wtype, record, stage)
    rows = await _rows(session, record, stage)
    level_rows = [r for r in rows if r.stage == decided.stage]
    if decided.advisory:  # an optional member's vote: shown, never counted (Haider)
        return
    outcome = rules.level_outcome(
        rules.LevelRule(decided.rule or rules.LevelRule.ANY),
        [rules.ApprovalState(r.state) for r in level_rows if not r.advisory],
    )
    if outcome is rules.LevelOutcome.PENDING or settings is None:
        return
    await _close(session, record, level_rows)
    # Imported here: the work item service imports the stage guard registered below.
    from app.modules.work_items.service import work_items as items  # noqa: PLC0415 - see above

    if outcome is rules.LevelOutcome.APPROVED and decided.stage < len(settings.levels):
        await open_level(session, record, settings, stage=stage, index=decided.stage)
        return
    target = settings.approved if outcome is rules.LevelOutcome.APPROVED else settings.rejected
    if outcome is rules.LevelOutcome.APPROVED:  # WP-045b S4: keep what was approved
        from app.modules.work_items.service import reapproval  # noqa: PLC0415 - as above

        await reapproval.take(session, record, stage)
    rejection = (
        None
        if outcome is rules.LevelOutcome.APPROVED
        # A rejection that closes the record closes with "approval_rejected" (closure rules apply).
        else closing.MoveInput(closure_code=REJECTED_BY_APPROVAL, approval_rejection=True)
    )
    await items.system_stage_move(
        session, wtype, record, target=target, source=source, given=rejection
    )


class StagedApprovalGuard:
    """The engine's hooks for approvals (ADR-041 §5); registered for releases."""

    def __init__(self, wtype: WorkItemType) -> None:
        self.wtype = wtype

    async def check(
        self, session: AsyncSession, record: WorkItem, move: Move
    ) -> list[stage_service.Refusal]:
        """The release's own refusals for a move.

        A person may not complete a stage that still needs its approvals; a parent may not enter
        deployment before its sub-releases pass testing (REQ-REL-037).
        """
        from app.modules.work_items.service import release_links  # noqa: PLC0415 - cycle

        refusals = await release_links.sub_release_refusals(session, self.wtype, record, move)
        if move.target.set_by == SetBy.SYSTEM or not move.target.completing:
            return refusals
        settings = await settings_of(session, self.wtype, record, move.target.stage)
        if settings is None:
            return refusals
        return [*refusals, stage_service.Refusal(APPROVALS_PENDING, {"stage": move.target.stage})]

    async def on_entered(
        self, session: AsyncSession, record: WorkItem, entry: WorkItemStageEntry
    ) -> None:
        """Going back or on: the open approvals of the other stages are not needed any more."""
        others = list(
            await session.scalars(
                select(WorkItemApproval).where(
                    WorkItemApproval.work_item_id == record.id,
                    WorkItemApproval.record_stage.is_not(None),
                    WorkItemApproval.record_stage != entry.stage,
                    WorkItemApproval.state == rules.ApprovalState.PENDING,
                )
            )
        )
        await _close(session, record, others)

    async def on_moved(self, session: AsyncSession, record: WorkItem, move: Move) -> None:
        """Reaching the raising status opens level 1, or moves on when nobody can approve."""
        del move
        await raise_or_move_on(session, self.wtype, record)


async def raise_or_move_on(session: AsyncSession, wtype: WorkItemType, record: WorkItem) -> None:
    """The record's stage asks for its approvals now, if it is at the raising status.

    Level 1 opens (once: not while it is open). A stage whose approvals were removed moves on by
    itself instead (QA10-P4-29): its outcome statuses are set by approvals only, so a record at
    the status that used to raise them would wait for a decision nobody can make. Every path that
    may raise a stage's approvals calls this (a move's guard, a send-back for re-approval), so all
    of them behave the same (lane A's review).
    """
    settings = await settings_of(session, wtype, record, record.stage)
    if settings is None:
        await _move_on_without_approvers(session, wtype, record)
        return
    if record.status != settings.raised_by:
        return
    stage = str(record.stage)
    if any(r.state == rules.ApprovalState.PENDING for r in await _rows(session, record, stage)):
        return
    await open_level(session, record, settings, stage=stage, index=0)


# session.info key: the request's audit facts, set by the staged types' routers; a worker's
# transaction (a bulk assign) has none and is audited as the worker (lane B's review of #876).
REQUEST_FACTS = "work_items.request_facts"


async def join_new_holders(
    session: AsyncSession,
    wtype: WorkItemType,
    record: WorkItem,
    *,
    source: str,
    newly_named: Collection[uuid.UUID] = (),
) -> list[WorkItemApproval]:
    """People who now hold a role the waiting level names join it (QA P5-05).

    A level opens with its roles' holders at that moment (REQ-REL-023 AC2); one that found
    nobody it could name waits on the administrators alone. Naming a change manager afterwards
    left it there: a demo change whose only administrator raised it (and so may not approve it,
    REQ-CHG-039) waited for good. Now each person the level would name today gets their own row,
    under the same rules (active, not the requester unless allowed, not segregated, not someone
    who named themselves), unless they already have one in this round, in any state (lane B:
    someone who approved is never asked again).

    When that leaves nothing the level could not fill, the administrators' row, opened only
    because of the gap, is withdrawn (not needed), as if the level opened today: on an "all"
    level it would otherwise wait for the administrators too. They keep their approve right.

    Each row added, and each fallback withdrawn, is audited here (`source`: role_change or
    owner_change), whoever the caller. So is each person in `newly_named` (added by this save)
    refused because they named themselves (D-216): refused and audited, once, not again on a
    later unrelated change.
    """
    if record.stage is None:
        return []
    stage = str(record.stage)
    settings = await settings_of(session, wtype, record, stage)
    if settings is None or record.status != settings.raised_by:
        return []
    rows = await _rows(session, record, stage)
    waiting = [r for r in rows if r.state == rules.ApprovalState.PENDING]
    if waiting and newly_named:
        await _refuse_self_named(
            session, record, settings, index=waiting[0].stage - 1, people=newly_named,
            source=source,
        )  # fmt: skip
    if not waiting:
        return []
    level_no, admins, this_round = _waiting_level(rows, waiting)
    plan = await plan_level(session, record, settings, index=level_no - 1)
    leaving = await _left_their_role(session, record, plan, this_round)
    if not admins and not leaving:
        return []  # a full level gains people only when someone on it left their role
    # A delegated row is its principal's: they never get a second one (the coordinator).
    have = {r.approver_id for r in this_round} | {r.on_behalf_of_id for r in this_round}
    added = await _join(
        session, record, settings, plan, stage=stage, level_no=level_no, have=have, source=source
    )
    # 0243: the new holder joined first (the coordinator's swap rule: a level never looks
    # empty in between, so no fallback opens by mistake); now the one who left goes.
    return await _settle(
        session,
        wtype,
        record,
        settings,
        plan,
        level=_Level(stage, level_no, admins, this_round, added, leaving),
        source=source,
    )


@dataclass(frozen=True)
class _Level:
    """The waiting level as a role change found it."""

    stage: str
    number: int  # the engine counts from 1
    admins: list[WorkItemApproval]  # its open fallback rows
    this_round: list[WorkItemApproval]
    added: list[WorkItemApproval]  # people who joined it just now
    leaving: list[WorkItemApproval]  # open rows of people who left their role (locked)


async def _settle(  # noqa: PLR0913 - the change and its context, explicit
    session: AsyncSession,
    wtype: WorkItemType,
    record: WorkItem,
    settings: rules.StageApprovals,
    plan: PlannedLevel,
    *,
    level: _Level,
    source: str,
) -> list[WorkItemApproval]:
    """After the joiners: those who left go, then the fallback and the level's rule (0243)."""
    added, admins, leaving = list(level.added), level.admins, level.leaving
    await _close(session, record, leaving)
    for row in leaving:
        await _audit(session, record, row, f"{record.type}.approver_removed_from_role", source)
    if leaving and not admins and not any(_counts(r) for r in [*level.this_round, *added]):
        # Nobody is left who decides it: the administrators do, as when a level opens empty.
        added.append(
            await _fall_back(
                session, record, settings, plan, stage=level.stage, level_no=level.number
            )
        )
        return added
    rejudge = leaving[0] if leaving else None
    if plan.reason is None and admins:
        settled = await _withdraw_fallback(session, record, admins, level.this_round, source)
        if not added and settled is not None:
            rejudge = settled
    if rejudge is not None:
        # Lane B (0243): one who left no longer counts, so an "all" level may be complete and
        # a majority's count changes (the tie rule unchanged); applied once, as a decision is.
        await after_decision(session, wtype, record, rejudge, source="system")
    return added


def _waiting_level(
    rows: Sequence[WorkItemApproval], waiting: Sequence[WorkItemApproval]
) -> tuple[int, list[WorkItemApproval], list[WorkItemApproval]]:
    """The waiting level (the engine counts from 1), its open fallback rows and this round."""
    level_no = min(r.stage for r in waiting)
    admins = [
        r
        for r in waiting
        if r.stage == level_no and r.origin == rules.ApproverOrigin.ADMINISTRATORS.value
    ]
    opened = min(r.created_at for r in waiting if r.stage == level_no)
    return level_no, admins, [r for r in rows if r.stage == level_no and r.created_at >= opened]


async def _join(  # noqa: PLR0913 - the level and its context, explicit
    session: AsyncSession,
    record: WorkItem,
    settings: rules.StageApprovals,
    plan: PlannedLevel,
    *,
    stage: str,
    level_no: int,
    have: Collection[uuid.UUID | None],
    source: str,
) -> list[WorkItemApproval]:
    """Each person the level names today without a row in this round gets one, audited."""
    added = [
        _row(
            record,
            stage=stage,
            index=level_no - 1,
            level=plan.level,
            approver=person,
            origin=rules.ApproverOrigin.NAMED,
            reason=None,
            board=plan.board_of.get(person),
            source=plan.source(person),
        )
        for person in plan.named
        if person not in have
    ]
    for row in added:
        row.self_approval = settings.self_approval
        session.add(row)
    await session.flush()
    for row in added:
        await approval_event(session, record, row, "opened")
        await _audit(session, record, row, f"{record.type}.approver_joined", source)
    return added


async def _fall_back(  # noqa: PLR0913 - the level and its context, explicit
    session: AsyncSession,
    record: WorkItem,
    settings: rules.StageApprovals,
    plan: PlannedLevel,
    *,
    stage: str,
    level_no: int,
) -> WorkItemApproval:
    """The administrators' row on a level everyone left (0243), as on one that opens empty."""
    row = _row(
        record,
        stage=stage,
        index=level_no - 1,
        level=plan.level,
        approver=None,
        origin=rules.ApproverOrigin.ADMINISTRATORS,
        reason=rules.RouteReason.NO_HOLDER,
    )
    row.self_approval = settings.self_approval
    session.add(row)
    await session.flush()
    await approval_event(session, record, row, "opened")
    return row


async def _withdraw_fallback(
    session: AsyncSession,
    record: WorkItem,
    admins: Sequence[WorkItemApproval],
    this_round: Sequence[WorkItemApproval],
    source: str,
) -> WorkItemApproval | None:
    """The gap is filled: the administrators' open row goes; a decided row to re-judge by."""
    # Only a pending fallback row (the coordinator): one an administrator already decided
    # stands and counts, and `admins` holds pending rows only.
    await _close(session, record, admins)
    for row in admins:
        await _audit(session, record, row, f"{record.type}.approval_fallback_not_needed", source)
    # Nobody new, but the gap is filled by people already on it (one who approved now also
    # holds the role): the level may be complete with no further decision, so its rule is
    # applied now, as a decision would, never left waiting on the withdrawn row.
    return next(
        (
            r
            for r in this_round
            if not r.advisory
            and r.state in {rules.ApprovalState.APPROVED, rules.ApprovalState.REJECTED}
        ),
        None,
    )


def _counts(row: WorkItemApproval) -> bool:
    """A row that decides its level: open or decided, never an optional member's vote."""
    return not row.advisory and row.state in {
        rules.ApprovalState.PENDING,
        rules.ApprovalState.APPROVED,
        rules.ApprovalState.REJECTED,
    }


async def _left_their_role(
    session: AsyncSession,
    record: WorkItem,
    plan: PlannedLevel,
    this_round: Sequence[WorkItemApproval],
) -> list[WorkItemApproval]:
    """Open role rows of the waiting level whose person no longer holds that role (0243).

    Only rows a role opened (`source_kind` role): one named directly, a fallback, or a row opened
    before 0243 (NULL) is never closed here. The person is the one the row is for: a delegate's
    row goes when the person they act for left, and stays while that person still holds it.
    Someone who left one role but is still on the level another way (another role, named
    directly) keeps their row. Decided rows are never touched. The rows are locked first, as a
    decision locks its row, so a decision and a removal never both win (lane B: a decision on a
    closed row is refused, 409).
    """
    open_role_rows = [
        r
        for r in this_round
        if r.state == rules.ApprovalState.PENDING
        and not r.advisory
        and r.source_kind == rules.ApprovalSource.ROLE
        and r.source_role
    ]
    if not open_role_rows:
        return []
    holders = await _holders(session, record, {str(r.source_role) for r in open_role_rows})
    still_named = set(plan.named)
    gone = [
        r
        for r in open_role_rows
        if (person := r.on_behalf_of_id or r.approver_id) not in still_named
        and person not in holders.get(str(r.source_role), set())
    ]
    if not gone:
        return []
    locked = await session.scalars(
        select(WorkItemApproval)
        .where(WorkItemApproval.id.in_([r.id for r in gone]))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return [r for r in locked if r.state == rules.ApprovalState.PENDING]


async def _holders(
    session: AsyncSession, record: WorkItem, roles: Collection[str]
) -> dict[str, set[uuid.UUID]]:
    """Each role's people now: its holders and its holder groups' members."""
    held = await record_roles.role_holders(session, record, sorted(roles))
    found: dict[str, set[uuid.UUID]] = {}
    for role, (users, groups) in held.items():
        people = set(users)
        if groups:
            people |= set(await session.scalars(users_in_groups(frozenset(groups))))
        found[role] = people
    return found


async def _audit(
    session: AsyncSession, record: WorkItem, row: WorkItemApproval, action: str, source: str
) -> None:
    """One joiner or withdrawn fallback, audited where it happens.

    Every path that changes a role or the owner is covered: a route, take, a move that takes
    the record, a bulk job (lane B's review of #876).
    """
    await record_audit(
        session,
        action_code=action,
        facts=session.info.get(REQUEST_FACTS, WORKER),
        object_type=record.type,
        object_id=record.id,
        details={
            "approval_id": str(row.id),
            "approver_id": str(row.approver_id) if row.approver_id else None,
            "stage": row.record_stage,
            "level": row.stage,
            "source": source,
        },
    )


async def _refuse_self_named(  # noqa: PLR0913 - the refusal and its context, explicit
    session: AsyncSession,
    record: WorkItem,
    settings: rules.StageApprovals,
    *,
    index: int,
    people: Collection[uuid.UUID] | None,
    source: str,
) -> None:
    """Refuse and audit each holder who named themselves (D-216, Haider's item 87).

    Not only left out: audited too. `people` limits it to this save's new holders (None:
    everyone, as a level opens).
    """
    level = settings.levels[index]
    refused = await self_named(session, record, level.roles)
    if people is not None:
        refused &= set(people)
    for person in sorted(refused, key=str):
        await record_audit(
            session,
            action_code=f"{record.type}.approver_refused_self_named",
            facts=session.info.get(REQUEST_FACTS, WORKER),
            object_type=record.type,
            object_id=record.id,
            details={
                "approver_id": str(person),
                "roles": sorted(level.roles),
                "stage": str(record.stage),
                "level": index + 1,
                "source": source,
            },
        )


async def _refuse_own_group(
    session: AsyncSession,
    record: WorkItem,
    settings: rules.StageApprovals,
    *,
    index: int,
    source: str,
) -> None:
    """Audit each own-side person refused through their group as the level opens (D-223)."""
    level = settings.levels[index]
    for person, group in sorted((await own_group_only(session, record, level)).items(), key=str):
        await record_audit(
            session,
            action_code=f"{record.type}.approver_refused_own_group",
            facts=session.info.get(REQUEST_FACTS, WORKER),
            object_type=record.type,
            object_id=record.id,
            details={
                "approver_id": str(person),
                "group_id": str(group),
                "stage": str(record.stage),
                "level": index + 1,
                "source": source,
            },
        )


async def _move_on_without_approvers(
    session: AsyncSession, wtype: WorkItemType, record: WorkItem
) -> None:
    """With nothing to approve, take the approved outcome at once, recorded as the system's."""
    default = wtype.stage_approvals.get(str(record.stage))
    if default is None or record.status != default.get("raised_by"):
        return
    # Imported here: the work item service imports the stage guard registered below.
    from app.modules.work_items.service import work_items as items  # noqa: PLC0415 - see above

    await items.system_stage_move(
        session, wtype, record, target=str(default["approved"]), source="system"
    )


class ReleaseGuard(StagedApprovalGuard):
    """The approvals guard, and a stage's open tasks holding the move out (REQ-REL-048 AC1)."""

    async def check(
        self, session: AsyncSession, record: WorkItem, move: Move
    ) -> list[stage_service.Refusal]:
        """The approvals' refusals, then the open tasks' (unless the release setting is off)."""
        from app.modules.work_items.service import stage_tasks  # noqa: PLC0415 - cycle

        refusals = await super().check(session, record, move)
        if not (await catalogue.load(session, self.wtype)).open_stage_tasks_block:
            return refusals
        held = await stage_tasks.refusal(session, record, move)
        return [*refusals, held] if held is not None else refusals


def register(types: Sequence[WorkItemType]) -> None:
    """Register the guard for every staged type with approvals (releases)."""
    for wtype in types:
        if wtype.stages is not None and wtype.code is WorkItemTypeCode.RELEASE:
            stage_service.register_guard(wtype.code, ReleaseGuard(wtype))
