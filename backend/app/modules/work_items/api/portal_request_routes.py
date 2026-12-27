"""The portal's service requests for requesters over HTTP (WP-030 D9; REQ-SR-051, -062).

    GET /api/v1/portal/service-requests             own (or a wider reach held), open first
    GET /api/v1/portal/service-requests/{id}        one: its item and answers, plain status
    GET /api/v1/portal/service-requests/{id}/steps  fulfilment progress, internal names hidden
    POST …/{id}/resolution/confirm | reject         received it, or not done (REQ-SR-059)
    GET  …/{id}/conversation                        public replies and notes (WP-047a S3a)
    POST …/{id}/replies                             the requester's public reply (Idempotency-Key)
    GET|PUT …/{id}/missing-answers                  made from mail: what it still needs, and
                                                    the answers, then submitted (WP-047a S4)

The same reach and plain-status rules as the portal's incidents (service/portal.py, D-129).
Approvals (respecting "hide approvals from requesters") and withdrawal use the engine's own
routes, which apply the requester's rules (`/service-requests/{id}/approvals`, `/withdraw`).
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_signed_in
from app.core.database import TenantSession
from app.modules import service_catalog
from app.modules.identity_access import PolicyService, Subject, get_policy
from app.modules.organization import base_currency
from app.modules.work_items.api.portal_panel_out import PortalPanelOut, panel_out
from app.modules.work_items.api.portal_routes import (
    PortalConversationOut,
    PortalEntryOut,
    PortalRejectIn,
    PortalReplyIn,
)
from app.modules.work_items.domain import service_requests as sr_rules
from app.modules.work_items.domain.conversation import EntryKind
from app.modules.work_items.domain.portal import PortalReach, PortalStatus
from app.modules.work_items.domain.types import SERVICE_REQUEST
from app.modules.work_items.service import answer_names, form_links, parts
from app.modules.work_items.service import portal as service
from app.modules.work_items.service.named_approvers import is_named_approver
from app.modules.work_items.service.portal_panel import standing_of
from app.modules.work_items.service.portal_waiting import Waiting, waiting_on
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.listing import ListQuery, list_query
from app.shared.api.ratelimit import rate_limit
from app.shared.history import source_of

router = APIRouter(
    prefix="/portal/service-requests",
    tags=["portal"],
    dependencies=[Depends(rate_limit("work_items"))],
)
SignedIn = Annotated[Subject, Depends(require_signed_in())]
Query_ = Annotated[
    ListQuery, Depends(list_query(service.FIELDS, extra_parameters=frozenset({"state", "q"})))
]


class PortalWaitingOut(BaseModel):
    """What the request waits on now (Haider's portal pass, fix 4): an approval or a step."""

    kind: Literal["approval", "step"]
    names: list[str] = Field(
        default_factory=list, description="The pending approvers' names (names only, D-180)."
    )
    administrators: bool = Field(
        default=False, description="The approval administrators hold it (no names given)."
    )
    step: str | None = Field(default=None, description="The step's name; None when internal.")
    position: int | None = None
    total: int | None = None
    group: str | None = Field(
        default=None, description="A step: the name of the group working on it."
    )

    @classmethod
    def of(cls, w: Waiting) -> "PortalWaitingOut":
        kind: Literal["approval", "step"] = "approval" if w.kind == "approval" else "step"
        return cls(
            kind=kind,
            names=list(w.names),
            administrators=w.administrators,
            step=w.step,
            position=w.position,
            total=w.total,
            group=w.group,
        )


class PortalRequestOut(BaseModel):
    """A service request as its requester's side sees it."""

    id: uuid.UUID
    display_id: str
    subject: str
    portal_status: PortalStatus
    reach: PortalReach
    requester_id: uuid.UUID
    on_behalf_of_id: uuid.UUID | None = None
    catalog_item_id: uuid.UUID | None = None
    item_icon: str | None = Field(
        default=None, description="The catalogue item's icon code (lists only; None: none)."
    )
    answers: dict[str, Any] = Field(default_factory=dict)
    approval_status: str | None = None
    # WP-047a S1: how many (REQ-SR-014), when needed and when expected (REQ-SR-015).
    quantity: int | None = None
    needed_by: datetime | None = None
    expected_delivery_at: datetime | None = Field(
        default=None, description="From the item's SLA; updated when approval completes."
    )
    needed_earlier: bool = False
    # WP-047b S1 (D-184): the estimate, base currency; to an approver always, to the requester's
    # side only when the tenant shows prices (off by default). Never the charge or actual cost.
    estimated_cost: Decimal | None = None
    estimate_period: str | None = None
    currency: str | None = Field(
        default=None,
        description="The estimate's currency (the tenant's base), set whenever the estimate is"
        " (R5-UX-42: an approver sees it even when the tenant hides item prices).",
    )
    created_at: datetime
    updated_at: datetime
    resolution: str | None = None
    resolution_due_at: datetime | None = Field(
        default=None,
        description="Expected delivery, when the tenant shows it to requesters (WP-028 D5).",
    )
    version: int
    # Haider's portal pass, fix 4: on the list's cards, what it waits on now (None: nothing).
    waiting_on: PortalWaitingOut | None = None
    # R-07 (Haider 12-17): the list's own columns, as the record page's panel names them
    # (lists only; D-241, D-180/181: a name only, masked where names are masked).
    technician: str | None = Field(
        default=None, description="Who has it: a name only, or none yet (lists only)."
    )
    late: bool = Field(
        default=False,
        description="Past its due time and still open (lists only): the page says it is taking "
        "longer than expected.",
    )
    # R-08: the record page's status panel (one request only; never on the list's cards).
    panel: PortalPanelOut | None = None


class PortalRequestPage(BaseModel):
    """One page of the requester's service requests."""

    items: list[PortalRequestOut]
    next_cursor: str | None
    has_more: bool


class PortalStepOut(BaseModel):
    """One fulfilment step: its name, unless it is internal (REQ-SR-051 AC2)."""

    position: int
    title: str | None = Field(description="None for an internal step: 'step n of m' only.")
    done: bool


class PortalStepsOut(BaseModel):
    """How far the request's fulfilment is."""

    items: list[PortalStepOut]
    done: int
    total: int


async def _prices_shown(session: TenantSession) -> bool:
    """Whether the tenant shows prices and estimates to requesters (D-184; off by default)."""
    return (await service_catalog.catalog_settings(session)).requesters_see_prices


def _out(
    found: service.PortalRecord,
    *,
    prices_shown: bool = False,
    currency: str | None = None,
    approver: bool = False,
) -> PortalRequestOut:
    r = found.record
    money = prices_shown or approver or found.reach is PortalReach.APPROVER
    return PortalRequestOut(
        id=r.id,
        display_id=r.display_id,
        subject=r.subject,
        portal_status=found.status,
        reach=found.reach,
        requester_id=r.requester_id,
        on_behalf_of_id=r.on_behalf_of_id,
        catalog_item_id=r.catalog_item_id,
        answers=dict(found.answers),  # filtered by the service: the requester's questions only
        approval_status=r.approval_status,
        quantity=r.quantity,
        needed_by=r.needed_by,
        expected_delivery_at=r.expected_delivery_at,
        needed_earlier=sr_rules.needed_earlier(r.needed_by, r.expected_delivery_at),
        estimated_cost=r.estimated_cost if money else None,
        estimate_period=r.estimate_period if money and r.estimated_cost is not None else None,
        currency=currency if money and r.estimated_cost is not None else None,
        created_at=r.created_at,
        updated_at=r.updated_at,
        resolution=r.resolution,
        resolution_due_at=r.resolution_due_at if "resolution_due_at" in found.fields else None,
        version=r.version,
    )


@router.get("", summary="Your service requests in the portal")
async def list_portal_requests(
    session: TenantSession,
    query: Query_,
    subject: SignedIn,
    state: Annotated[service.PortalState | None, Query(description="Open or closed.")] = None,
    q: Annotated[
        str | None,
        Query(max_length=service.SEARCH_MAX, description="Words of the subject, or the ID."),
    ] = None,
) -> PortalRequestPage:
    """Own requests, plus those of a wider reach the person holds (REQ-SR-062)."""
    # Searched as the Issues tab is (Haider's portal pass, 12-15): the same words-or-ID rule.
    rows, page = await service.list_records(
        session, subject, query, wtype=SERVICE_REQUEST, state=state, search=q
    )
    shown = await _prices_shown(session)
    currency = await base_currency(session)
    waits = await waiting_on(session, [r.record.id for r in rows])
    standing = await standing_of(session, [r.record for r in rows], now=datetime.now(UTC))
    # Haider 12-16: each card shows its item's icon (one read for the page).
    faces = await service_catalog.item_faces(
        session, sorted({r.record.catalog_item_id for r in rows if r.record.catalog_item_id})
    )
    return PortalRequestPage(
        items=[
            _out(r, prices_shown=shown, currency=currency).model_copy(
                update={
                    "waiting_on": PortalWaitingOut.of(w)
                    if (w := waits.get(r.record.id)) is not None
                    else None,
                    "technician": standing[r.record.id].technician,
                    "late": standing[r.record.id].late,
                    "item_icon": face.icon
                    if r.record.catalog_item_id
                    and (face := faces.get(r.record.catalog_item_id)) is not None
                    else None,
                }
            )
            for r in rows
        ],
        next_cursor=page.next_cursor,
        has_more=page.has_more,
    )


@router.get("/{record_id}", summary="One of your service requests in the portal")
async def get_portal_request(
    record_id: uuid.UUID, session: TenantSession, subject: SignedIn
) -> PortalRequestOut:
    """Out of reach reads as not found (404), never forbidden."""
    found = await service.get_record(session, subject, record_id, SERVICE_REQUEST)
    out = _out(
        found,
        prices_shown=await _prices_shown(session),
        currency=await base_currency(session),
        # An approver who also reaches it another way (the requester's manager) still sees
        # the estimate they approve (D-184; lane C's #972 review).
        # The portal's one rule for "approver" (named on an approval, open or decided: D-189).
        approver=await is_named_approver(session, subject.user_id, record_id),
    )
    out.panel = await panel_out(session, found.record)  # R-08: the record page's side panel
    return out


class PortalAnswerNamesOut(BaseModel):
    """The records your request's lookup answers chose (WP-047b S2c)."""

    names: dict[str, str | None] = Field(
        description="Each chosen record's name; null: you may not see it (or it is gone)."
    )


@router.get("/{record_id}/answer-names", summary="Names of the records your answers chose")
async def portal_answer_names(
    record_id: uuid.UUID, session: TenantSession, subject: SignedIn
) -> PortalAnswerNamesOut:
    """Out of reach reads as not found (404); a record you may not see has no name (null)."""
    found = await service.get_record(session, subject, record_id, SERVICE_REQUEST)
    # The requester's questions only, as the portal's own record read (lane C's #659 review).
    names = await answer_names.answer_names(session, subject, found.record, found.answers)
    return PortalAnswerNamesOut(names={str(k): v for k, v in names.items()})


class PortalRequestAgainOut(BaseModel):
    """Request again (REQ-SR-016): the item's form with the earlier answers."""

    catalog_item_id: uuid.UUID
    available: bool = Field(description="False when the item can no longer be requested (AC3).")
    reason: str | None = Field(
        default=None,
        description="Why not, a label code (errors.<code>): catalog_item_retired, "
        "catalog_item_unavailable.",
    )
    answers: dict[str, Any] = Field(
        description="The earlier answers the form still asks; attachments never copied (AC1)."
    )
    dropped: list[str] = Field(
        description="Keys of earlier answers to questions the form no longer has (AC2)."
    )


@router.get("/{record_id}/request-again", summary="Request this again")
async def portal_request_again(
    record_id: uuid.UUID, session: TenantSession, subject: SignedIn
) -> PortalRequestAgainOut:
    """Your own past request's item, prefilled; nothing is created until you submit the form."""
    found = await service.request_again(session, subject, record_id)
    return PortalRequestAgainOut(
        catalog_item_id=found.item_id,
        available=found.available,
        reason=found.reason,
        answers=dict(found.answers),
        dropped=list(found.dropped),
    )


@router.get("/{record_id}/steps", summary="The fulfilment progress of your service request")
async def portal_request_steps(
    record_id: uuid.UUID, session: TenantSession, subject: SignedIn
) -> PortalStepsOut:
    """The plan's steps in order; an internal one shows no name (REQ-SR-051 AC2)."""
    await service.get_record(session, subject, record_id, SERVICE_REQUEST)  # 404 out of reach
    planned = [t for t in await parts.tasks_of(session, record_id) if t.from_plan]
    live = [t for t in planned if t.status != "canceled"]
    return PortalStepsOut(
        items=[
            PortalStepOut(
                position=i + 1, title=None if t.internal else t.title, done=t.status == "done"
            )
            for i, t in enumerate(live)
        ],
        done=sum(t.status == "done" for t in live),
        total=len(live),
    )


@router.post("/{record_id}/resolution/confirm", summary="Confirm you received it")
async def portal_request_confirm(
    record_id: uuid.UUID, session: TenantSession, subject: SignedIn, request: Request
) -> PortalRequestOut:
    """It is fulfilled for you (REQ-SR-059, as WP-020f); 409 `not_resolved` otherwise."""
    return _out(
        await service.answer_resolution(
            session,
            subject,
            record_id,
            confirmed=True,
            comment=None,
            source=source_of(request),
            wtype=SERVICE_REQUEST,
        )
    )


@router.post("/{record_id}/resolution/reject", summary="Say it is not done")
async def portal_request_reject(
    record_id: uuid.UUID,
    body: PortalRejectIn,
    session: TenantSession,
    subject: SignedIn,
    request: Request,
) -> PortalRequestOut:
    """It reopens; the comment is your public reply (REQ-SR-059)."""
    return _out(
        await service.answer_resolution(
            session,
            subject,
            record_id,
            confirmed=False,
            comment=body.comment,
            source=source_of(request),
            wtype=SERVICE_REQUEST,
        )
    )


# WP-047a S3a (REQ-SR-037 AC1): an approver's question to the requester is a public reply, so the
# portal shows the request's public conversation and takes the requester's answer, as it does
# for incidents and changes.
@router.get("/{record_id}/conversation", summary="The public conversation of your request")
async def portal_request_conversation(
    record_id: uuid.UUID, session: TenantSession, subject: SignedIn
) -> PortalConversationOut:
    """Public replies and notes only; private notes never."""
    entries = await service.conversation(session, subject, record_id, SERVICE_REQUEST)
    return PortalConversationOut(
        items=[
            PortalEntryOut(
                id=e.id,
                kind=EntryKind(e.kind),
                body=e.body,
                created_at=e.created_at,
                author_name=e.author_name,
                by_you=e.by_you,
            )
            for e in entries
        ]
    )


@router.post(
    "/{record_id}/replies",
    summary="Reply on your request",
    status_code=status.HTTP_201_CREATED,
    response_model=PortalRequestOut,
)
async def portal_request_reply(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    record_id: uuid.UUID,
    body: PortalReplyIn,
    session: TenantSession,
    subject: SignedIn,
    request: Request,
    policy: Annotated[PolicyService, Depends(get_policy)],
    idempotency: Idempotency,
) -> Response:
    """A public reply in your name, on your own request only (Idempotency-Key)."""

    async def run() -> Created:
        await service.reply(
            session,
            subject,
            record_id,
            body=body.body,
            source=source_of(request),
            holders=policy,
            wtype=SERVICE_REQUEST,
        )
        return Created(
            body=_out(await service.get_record(session, subject, record_id, SERVICE_REQUEST))
        )

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


class MissingAnswersOut(BaseModel):
    """A request made from mail that waits for answers (WP-047a S4; REQ-SR-017 AC2)."""

    catalog_item_id: uuid.UUID = Field(description="The item whose form asks the questions.")
    missing: list[str] = Field(description="Keys of the required questions still unanswered.")
    version: int


class MissingAnswersIn(BaseModel):
    """The missing answers (and any others the requester may give on the item's form)."""

    model_config = ConfigDict(extra="forbid")

    answers: dict[str, Any] = Field(max_length=200)


@router.get("/{record_id}/missing-answers", summary="What your request made from mail still needs")
async def portal_missing_answers(
    record_id: uuid.UUID, session: TenantSession, subject: SignedIn, response: Response
) -> MissingAnswersOut:
    """Only your own request waiting for answers; anything else is 404 (REQ-SR-017 AC2)."""
    found = await service.missing_answers(session, subject, record_id)
    set_etag(response, found.version)
    return MissingAnswersOut(
        catalog_item_id=found.catalog_item_id, missing=list(found.keys), version=found.version
    )


@router.put("/{record_id}/missing-answers", summary="Give the missing answers and submit")
async def portal_complete_answers(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    record_id: uuid.UUID,
    body: MissingAnswersIn,
    version: ExpectedVersion,
    session: TenantSession,
    subject: SignedIn,
    request: Request,
    response: Response,
    policy: Annotated[PolicyService, Depends(get_policy)],
) -> PortalRequestOut:
    """Checked as your form answers (every required one); then submitted as any request (AC3)."""
    found = await service.complete_answers(
        session,
        subject,
        record_id,
        body.answers,
        expected_version=version,
        source=source_of(request),
        holders=policy,
    )
    # WP-047b S2c (REQ-CAT-009 AC3): the chosen assets and CIs, linked as on any raise.
    await form_links.link_form_records(session, subject, found.record, source=source_of(request))
    set_etag(response, found.record.version)
    return _out(found)


__all__ = ["router"]
