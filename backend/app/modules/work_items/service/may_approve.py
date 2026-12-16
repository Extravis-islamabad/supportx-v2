"""Whether a person can approve anything (Haider's portal pass G2, 12-15; lane A's conditions).

The portal shows its Approvals entry to people who approve, and hides it from everyone else as
Tasks and Surveys are hidden. "Can approve" is one boolean, decided here on the server through
public ports, never from a per-item scan in the browser, and never saying which rule matched:

1. something waits for them now (their own row, or one routed away by their delegation), in
   any record type, checked first as it is the cheapest and the surest (lane A's condition 1);
2. they hold `work_items.approve_any` (the approval administrators, REQ-SR-023);
3. someone has delegated their approvals to them, now;
4. the live catalogue could ask them: named on a stage or as its backup, a member of a named
   group, or the relative an approver kind resolves to that they are (a manager, a manager's
   manager, a department head, a group lead) (service_catalog.approver_reach);
5. an enabled workflow or trigger names them or one of their groups (automation's port);
6. a staged type's approval levels name them or one of their groups, or they sit on a change
   advisory board.

Record roles (a release's manager, a workflow's role ask) are per record: a person holding one
is asked through a row, which rule 1 then sees. Memoised per request in `session.info`.
"""

import uuid
from collections.abc import Iterable
from datetime import UTC, datetime

from sqlalchemy import exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import automation, organization, service_catalog
from app.modules.identity_access import Subject, direct_reports
from app.modules.service_catalog import ApproverKind
from app.modules.work_items.domain import approvals as rules
from app.modules.work_items.domain.types import TYPES, WorkItemTypeCode
from app.modules.work_items.infra.models import (
    ApprovalDelegation,
    ChangeBoard,
    ChangeBoardMember,
    WorkItemApproval,
    WorkItemStage,
)
from app.modules.work_items.service.access import APPROVE_ANY

_MEMO = "work_items.may_approve"
_MANAGERS = frozenset({ApproverKind.REQUESTED_FOR_MANAGER.value})


async def may_approve(session: AsyncSession, subject: Subject) -> bool:
    """Whether the person approves anything, now or as configured (the module docstring)."""
    memo: dict[uuid.UUID, bool] = session.info.setdefault(_MEMO, {})
    if subject.user_id not in memo:
        memo[subject.user_id] = await _decide(session, subject)
    return memo[subject.user_id]


async def _decide(session: AsyncSession, subject: Subject) -> bool:
    me = subject.user_id
    if await _waiting(session, me) or subject.holds(APPROVE_ANY) or await _delegate(session, me):
        return True
    groups = await _live(session, subject.group_ids)
    item = await service_catalog.approver_reach(session)
    if me in item.person_ids or groups & item.group_ids:
        return True
    if await _relative(session, me, item.kinds):
        return True
    flows = await automation.workflow_approver_reach(session)
    if me in flows.user_ids or groups & flows.group_ids:
        return True
    return await _staged(session, me, groups)


async def _live(session: AsyncSession, group_ids: Iterable[uuid.UUID]) -> frozenset[uuid.UUID]:
    wanted = frozenset(group_ids)
    return frozenset(await organization.active_groups(session, wanted)) if wanted else wanted


async def _waiting(session: AsyncSession, me: uuid.UUID) -> bool:
    found = await session.scalar(
        select(
            exists().where(
                or_(WorkItemApproval.approver_id == me, WorkItemApproval.on_behalf_of_id == me),
                WorkItemApproval.state == rules.ApprovalState.PENDING.value,
                WorkItemApproval.deleted_at.is_(None),
            )
        )
    )
    return bool(found)


async def _delegate(session: AsyncSession, me: uuid.UUID) -> bool:
    now = datetime.now(UTC)
    found = await session.scalar(
        select(
            exists().where(
                ApprovalDelegation.delegate_id == me,
                ApprovalDelegation.deleted_at.is_(None),
                ApprovalDelegation.ended_at.is_(None),
                ApprovalDelegation.starts_at <= now,
                ApprovalDelegation.ends_at > now,
            )
        )
    )
    return bool(found)


async def _relative(session: AsyncSession, me: uuid.UUID, kinds: frozenset[str]) -> bool:
    """Whether the person is who a relative approver kind in use resolves to, for someone."""
    reports: list[uuid.UUID] | None = None
    if kinds & _MANAGERS or ApproverKind.MANAGER_OF_MANAGER.value in kinds:
        reports = await direct_reports(session, me)
        if reports and kinds & _MANAGERS:
            return True
    if reports and ApproverKind.MANAGER_OF_MANAGER.value in kinds:
        for report in reports:
            if await direct_reports(session, report):
                return True
    if ApproverKind.DEPARTMENT_HEAD.value in kinds and await organization.heads_department(
        session, me
    ):
        return True
    return ApproverKind.GROUP_LEADS.value in kinds and bool(
        await organization.led_groups(session, me)
    )


async def _staged(session: AsyncSession, me: uuid.UUID, groups: frozenset[uuid.UUID]) -> bool:
    """A staged type's approval levels name the person or a group of theirs, or a board has them."""
    rows = await session.execute(
        select(WorkItemStage.type, WorkItemStage.approvals).where(
            WorkItemStage.approvals.is_not(None), WorkItemStage.disabled_at.is_(None)
        )
    )
    for type_code, raw in rows.all():
        wtype = TYPES.get(WorkItemTypeCode(type_code))
        if wtype is None or not isinstance(raw, dict):
            continue
        # Only the levels matter here: the outcome statuses are taken as given (they were
        # checked against the stage's statuses when saved, ADR-041 §2). The parser reads the
        # map as "is it an outcome": the raising status is not, the two outcomes are. All True
        # refused every stage (found by the coverage gate on #973), so no level ever matched.
        statuses = {
            str(raw.get("raised_by")): False,
            str(raw.get("approved")): True,
            str(raw.get("rejected")): True,
        }
        settings, _problems = rules.parse_stage_approvals(
            raw,
            stage_statuses=statuses,
            roles=wtype.roles,
            boards=wtype.code is WorkItemTypeCode.CHANGE,
        )
        for level in settings.levels if settings is not None else ():
            if me in level.user_ids or groups & set(level.group_ids):
                return True
    member = or_(ChangeBoardMember.user_id == me, ChangeBoardMember.group_id.in_(groups))
    found = await session.scalar(
        select(
            exists()
            .where(member, ChangeBoard.deleted_at.is_(None))
            .where(ChangeBoard.id == ChangeBoardMember.board_id)
        )
    )
    return bool(found)


__all__ = ["may_approve"]
