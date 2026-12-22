"""The approvals engine, as procurement calls it (ADR-060's wiring note; WP-065 B2, lane B).

Procurement can't import work_items (work_items → assets → procurement), so this module registers
the engine with procurement at import, mapping procurement's own shapes to the engine's:
ApprovalRequestSubject → ApprovalSubject, ApprovalStagePlan → StageSpec, (money, audit_action)
→ SubjectPolicy, and ApprovalSummaryOut → ApprovalSummary. The engine itself is unchanged: every
rule (money kinds never self-approved, delegation, the tie chair, the inbox) stays its own.
"""

import uuid
from collections.abc import Mapping, Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.procurement import (
    ApprovalEngine,
    ApprovalRequestSubject,
    ApprovalStagePlan,
    SummariesPort,
    register_approval_engine,
)
from app.modules.work_items.domain.approval_subjects import (
    ApprovalSubject,
    StageSpec,
    SubjectPolicy,
)
from app.modules.work_items.domain.approvals import LevelRule
from app.modules.work_items.service import subject_approvals as engine
from app.modules.work_items.service.subject_approvals import ApprovalSummary, SummaryLine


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


def register() -> None:
    """Once, at work_items' import."""
    register_approval_engine(
        ApprovalEngine(
            request=_request,
            cancel=_cancel,
            approvers_of=engine.approvers_of,
            register_kind=_register_kind,
        )
    )
