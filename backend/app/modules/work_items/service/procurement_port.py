"""The approvals engine, as procurement calls it (ADR-060's wiring note; WP-065 B2, lane B).

Procurement can't import work_items (work_items → assets → procurement), so this module registers
the engine with procurement at import (and, WP-065 B6, the worklog minutes and visible incidents
contract lines need; B8, the incident counts vendor scorecards need), mapping procurement's own
shapes to the engine's:
ApprovalRequestSubject → ApprovalSubject, ApprovalStagePlan → StageSpec, (money, audit_action)
→ SubjectPolicy, and ApprovalSummaryOut → ApprovalSummary. The engine itself is unchanged: every
rule (money kinds never self-approved, delegation, the tie chair, the inbox) stays its own.
"""

import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity_access import Subject
from app.modules.procurement import (
    ApprovalEngine,
    ApprovalRequestSubject,
    ApprovalRound,
    ApprovalRoundRow,
    ApprovalStagePlan,
    IncidentTally,
    SummariesPort,
    register_approval_engine,
    register_contract_work,
    register_incident_counts,
)
from app.modules.work_items.domain.approval_subjects import (
    ApprovalSubject,
    StageSpec,
    SubjectPolicy,
)
from app.modules.work_items.domain.approvals import LevelRule
from app.modules.work_items.service import subject_approvals as engine
from app.modules.work_items.service.incident_counts import ItemRef, incident_counts_by_group
from app.modules.work_items.service.subject_approvals import (
    ApprovalSummary,
    RoundRow,
    SummaryLine,
)
from app.modules.work_items.service.visible_incidents import visible_incidents
from app.modules.work_items.service.worklog_minutes import worklog_minutes


def _subject(s: ApprovalRequestSubject) -> ApprovalSubject:
    return ApprovalSubject(
        kind=s.kind,
        id=s.id,
        title=s.title,
        display_id=s.display_id,
        requester_id=s.requester_id,
        for_id=s.for_id,
    )


async def _request(
    session: AsyncSession,
    by: uuid.UUID | None,
    subject: ApprovalRequestSubject,
    stages: Sequence[ApprovalStagePlan],
) -> int:
    plan = [StageSpec(approvers=tuple(s.approvers), rule=LevelRule(s.rule)) for s in stages]
    return await engine.request(session, by, _subject(subject), plan)


async def _cancel(
    session: AsyncSession, by: uuid.UUID | None, subject: ApprovalRequestSubject
) -> bool:
    return await engine.cancel(session, by, _subject(subject))


def _row(r: RoundRow) -> ApprovalRoundRow:
    return ApprovalRoundRow(
        approval_id=r.approval_id,
        stage=r.stage,
        rule=r.rule,
        approver_id=r.approver_id,
        on_behalf_of_id=r.on_behalf_of_id,
        state=r.state,
        decided_at=r.decided_at,
        decided_by=r.decided_by,
        version=r.version,
        comments_required=r.comments_required,
    )


async def _round_of(
    session: AsyncSession, kind: str, subject_id: uuid.UUID, viewer: object
) -> ApprovalRound | None:
    """B2-UI (lane B): the engine's rows_of, in procurement's shapes. The viewer is a Subject."""
    assert isinstance(viewer, Subject)  # noqa: S101 - procurement passes its request's Subject
    found = await engine.rows_of(session, kind, subject_id, viewer)
    if found is None:
        return None
    return ApprovalRound(
        round=found.round,
        rows=tuple(_row(r) for r in found.rows),
        planned=tuple(
            ApprovalStagePlan(approvers=tuple(s.approvers), rule=s.rule.value)
            for s in found.planned
        ),
        mine=None if found.mine is None else _row(found.mine),
    )


def _register_kind(
    kind: str,
    money: bool,  # noqa: FBT001 - the port's positional shape (procurement's Callable)
    audit_action: str,
    summaries: SummariesPort | None,
) -> None:
    async def mapped(
        session: AsyncSession, viewer: object, ids: Sequence[uuid.UUID]
    ) -> Mapping[uuid.UUID, ApprovalSummary]:
        assert summaries is not None  # noqa: S101 - only wrapped when given
        found = await summaries(session, viewer, ids)
        return {
            sid: ApprovalSummary(
                title=out.title,
                icon=out.icon,
                console_link=out.console_link,
                portal_link=out.portal_link,
                amount=out.amount,
                currency=out.currency,
                lines=tuple(SummaryLine(line.key, dict(line.params)) for line in out.lines),
            )
            for sid, out in found.items()
        }

    engine.register_subject_kind(
        kind,
        SubjectPolicy(money=money, audit_action=audit_action),
        mapped if summaries is not None else None,
    )


async def _incident_counts(
    session: AsyncSession,
    groups: Mapping[uuid.UUID, Sequence[ItemRef]],
    since: datetime,
    until: datetime,
) -> Mapping[uuid.UUID, IncidentTally]:
    """WP-065 B8: lane A's incident counts in procurement's shape (vendor scorecards)."""
    found = await incident_counts_by_group(session, groups, since, until)
    return {
        key: IncidentTally(c.total, c.resolved, c.with_sla, c.resolved_within_sla)
        for key, c in found.items()
    }


def register() -> None:
    """Once, at work_items' import."""
    # WP-065 B6 (lane C's ports, rule 8 OK 12-24): contract lines' usage and linked work.
    register_contract_work(worklog_minutes, visible_incidents)
    # WP-065 B8 (D-229): the incidents on a vendor's covered items, for its scorecard.
    register_incident_counts(_incident_counts)
    register_approval_engine(
        ApprovalEngine(
            request=_request,
            cancel=_cancel,
            approvers_of=engine.approvers_of,
            round_of=_round_of,
            register_kind=_register_kind,
        )
    )
