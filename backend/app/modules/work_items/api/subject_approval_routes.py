"""Approvals of other records over HTTP (ADR-060), under /api/v1/approvals. No business logic.

    GET  /approvals/subjects/mine             another kind's approvals waiting for you
    POST /approvals/{approval_id}/decision    approve or reject any approval (If-Match)

Any signed-in person reaches these: the service decides (being the approver of that row, the
approval administrators, the kind's policy). Deciding is the one `decide_row`, so a work item's
approval decided here is decided exactly as on its own type's route.
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from app.core.authorization import require_signed_in
from app.core.database import TenantSession
from app.core.errors import ProblemDetail
from app.modules.audit import AuditNote, audited
from app.modules.identity_access import Subject, user_contacts
from app.modules.work_items.api.approval_routes import OUTCOMES, DecisionIn, _channel
from app.modules.work_items.api.people import PersonOut, people_out
from app.modules.work_items.domain import approvals as rules
from app.modules.work_items.service import approvals as service
from app.modules.work_items.service import subject_approvals
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.ratelimit import rate_limit
from app.shared.history import source_of

router = APIRouter(
    prefix="/approvals",
    tags=["approvals"],
    dependencies=[Depends(rate_limit("work_items"))],
    responses={
        401: {"model": ProblemDetail, "description": "Not signed in."},
        403: {
            "model": ProblemDetail,
            "description": "not_an_approver, approval_segregation or approval_own_side.",
        },
    },
)
SignedIn = Annotated[Subject, Depends(require_signed_in())]


class SummaryLineOut(BaseModel):
    """A type-specific fact as a label key and its params (rule d): the app words it."""

    key: str
    params: dict[str, str]


class ApprovalSummaryOut(BaseModel):
    """The subject as its module names it (ADR-060 §6).

    The amount only for you as its approver, or with the kind's cost right.
    """

    title: str = Field(description="The record's own text (what a person typed).")
    icon: str = Field(description="An icon code the app maps.")
    console_link: str | None = Field(description="The subject's console page; null: none.")
    portal_link: str | None = Field(
        description="The subject's portal page; null: none (show the summary in place)."
    )
    amount: str | None = Field(description="A decimal string; always with `currency`.")
    currency: str | None
    lines: list[SummaryLineOut] = Field(description="At most two, as label keys with params.")


class SubjectApprovalOut(BaseModel):
    """Another record's approval waiting for you."""

    approval_id: uuid.UUID
    approval_version: int
    subject_kind: str = Field(
        description="A code: purchase_order, asset_disposal (label `approval_subject.<code>`)."
    )
    subject_id: uuid.UUID
    display_id: str | None = Field(description="As at request time.")
    title: str | None = Field(description="As at request time.")
    requester_id: uuid.UUID | None
    for_id: uuid.UUID | None
    on_behalf_of_id: uuid.UUID | None = Field(
        description="You decide it as the delegate of this person."
    )
    stage: int
    round: int
    origin: rules.ApproverOrigin
    comments_required: bool
    created_at: datetime
    state: rules.ApprovalState = rules.ApprovalState.PENDING
    decided_at: datetime | None = None
    summary: ApprovalSummaryOut | None = Field(
        description="The subject's module's summary; null when it registered none (§6)."
    )


class MySubjectApprovalsOut(BaseModel):
    """Your waiting approvals of other records, with the names of the people in them."""

    items: list[SubjectApprovalOut]
    people: dict[str, PersonOut]


class SubjectDecisionOut(BaseModel):
    """An approval of any kind after your decision."""

    approval_id: uuid.UUID
    subject_kind: str
    subject_id: uuid.UUID | None
    state: rules.ApprovalState
    version: int
    completed: str | None = Field(
        default=None,
        description="Another kind's subject: its outcome when your vote completed it (label"
        " `approval_subject_outcome.<code>`: approved, rejected, canceled).",
    )


async def _listed(
    session: TenantSession, found: list[subject_approvals.PendingSubject]
) -> MySubjectApprovalsOut:
    names = {
        p for f in found for p in (f.row.requester_id, f.row.for_id, f.row.on_behalf_of_id) if p
    }
    return MySubjectApprovalsOut(
        items=[_item(f) for f in found],
        people=people_out(await user_contacts(session, sorted(str(n) for n in names))),
    )


async def subjects_out(
    session: TenantSession, found: list[subject_approvals.PendingSubject]
) -> MySubjectApprovalsOut:
    """Other kinds' approvals as this API shows them (the portal inbox reads them too)."""
    return await _listed(session, found)


def _item(f: subject_approvals.PendingSubject) -> SubjectApprovalOut:
    return SubjectApprovalOut(
        approval_id=f.row.id,
        approval_version=f.row.version,
        subject_kind=f.row.subject_kind,
        subject_id=f.row.subject_id,  # type: ignore[arg-type]  # set on every subject row
        display_id=f.row.subject_display_id,
        title=f.row.subject_title,
        requester_id=f.row.requester_id,
        for_id=f.row.for_id,
        on_behalf_of_id=f.row.on_behalf_of_id,
        stage=f.row.stage,
        round=f.row.round,
        origin=rules.ApproverOrigin(f.row.origin),
        comments_required=f.row.comments_required,
        created_at=f.row.created_at,
        state=rules.ApprovalState(f.row.state),
        decided_at=f.row.decided_at,
        summary=None
        if f.summary is None
        else ApprovalSummaryOut(
            title=f.summary.title,
            icon=f.summary.icon,
            console_link=f.summary.console_link,
            portal_link=f.summary.portal_link,
            amount=f.summary.amount,
            currency=f.summary.currency,
            lines=[SummaryLineOut(key=x.key, params=dict(x.params)) for x in f.summary.lines[:2]],
        ),
    )


@router.get("/subjects/mine", summary="Approvals of other records waiting for you")
async def my_subject_approvals(session: TenantSession, subject: SignedIn) -> MySubjectApprovalsOut:
    """Oldest first; never one the kind's policy refuses you (your own purchase order)."""
    return await _listed(session, await subject_approvals.mine(session, subject))


@router.get("/subjects/decided", summary="Approvals of other records you decided lately")
async def my_decided_subject_approvals(
    session: TenantSession, subject: SignedIn
) -> MySubjectApprovalsOut:
    """The last 30 days, newest first (the inbox's "decided" list)."""
    return await _listed(session, await subject_approvals.decided_by_me(session, subject))


Decided = Annotated[
    AuditNote, audited("approval.decided", object_type="approval", object_param="approval_id")
]


@router.post(
    "/{approval_id}/decision",
    summary="Approve or reject",
    responses={
        404: {"model": ProblemDetail, "description": "approval_not_found"},
        409: {
            "model": ProblemDetail,
            "description": "approval_changed, approval_closed or approval_expired.",
        },
    },
)
async def decide_approval(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    approval_id: uuid.UUID,
    body: DecisionIn,
    version: ExpectedVersion,
    session: TenantSession,
    subject: SignedIn,
    request: Request,
    response: Response,
    note: Decided,
) -> SubjectDecisionOut:
    """Any approval, by its ID (If-Match: its version); refusals are audited (§5).

    A money kind's own side refused is audited under the kind's own action (one entry, by the
    error observer after the rollback); every other refusal as `approval.decided`.
    """
    try:
        decided = await service.decide_row(
            session,
            subject,
            approval_id,
            decision=body.decision,
            comment=body.comment,
            private=body.private,
            expected_version=version,
            channel=_channel(request),
            source=source_of(request),
        )
    except subject_approvals.OwnSideRefused as refused:
        if refused.audit_action is not None:
            note.refusal_action = refused.audit_action
            note.refusal_details = {
                "subject_kind": refused.subject_kind,
                **({"subject_id": str(refused.subject_id)} if refused.subject_id else {}),
            }
        raise
    row = decided.row
    note.details = {"outcome": OUTCOMES[body.decision], "subject_kind": row.subject_kind}
    set_etag(response, row.version)
    return SubjectDecisionOut(
        approval_id=row.id,
        subject_kind=row.subject_kind,
        subject_id=row.subject_id,
        state=rules.ApprovalState(row.state),
        version=row.version,
        completed=getattr(decided, "completed", None),
    )
