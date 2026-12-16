"""Orders of several catalogue items over HTTP (WP-047b S4b-1; REQ-SR-013, REQ-CAT-023).

POST /api/v1/service-requests/orders        one request per line, all or none (Idempotency-Key)
GET  /api/v1/service-requests/orders/{id}   the order and the requests you may see

Registered before the service request routes, so `orders` is never read as a record ID.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field

from app.core.authorization import require_permission, require_signed_in
from app.core.database import TenantSession
from app.modules.identity_access import PolicyService, Subject, get_policy
from app.modules.work_items.domain import orders as rules
from app.modules.work_items.domain.lifecycle import StatusCategory
from app.modules.work_items.domain.types import SERVICE_REQUEST
from app.modules.work_items.service import orders as service
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.ratelimit import rate_limit
from app.shared.history import source_of

router = APIRouter(
    prefix="/service-requests/orders",
    tags=["service-requests"],
    dependencies=[Depends(rate_limit("work_items"))],
)
SignedIn = Annotated[Subject, Depends(require_signed_in())]
Create = Annotated[Subject, Depends(require_permission(SERVICE_REQUEST.permission("create")))]
Policy = Annotated[PolicyService, Depends(get_policy)]

_CHANNEL = {"portal": "portal", "ui": "console"}


class RequestOrderLineIn(BaseModel):
    """One line: an item with its form's answers, as a single request takes them."""

    catalog_item_id: uuid.UUID
    answers: dict[str, Any] = Field(default_factory=dict)
    quantity: int | None = Field(default=None, ge=1)
    subject: str | None = Field(
        default=None,
        description="As a single request: the item's subject template fills it when absent.",
    )


class RequestOrderIn(BaseModel):
    """A cart's lines (REQ-SR-013 AC1): every line becomes one request, or none does."""

    lines: list[RequestOrderLineIn] = Field(min_length=1, max_length=rules.MAX_ORDER_LINES)
    requester_id: uuid.UUID | None = Field(
        default=None, description="Raising for someone else (REQ-SR-010); yourself when absent."
    )
    on_behalf_of_id: uuid.UUID | None = None
    cart_version: int | None = Field(
        default=None,
        ge=1,
        description="Sent from your cart at this version (S4b-2): the cart is emptied with the "
        "order; changed in another tab since, 409 cart_changed and nothing is made.",
    )


class RequestOrderItemOut(BaseModel):
    """One request of the order you may see (IDs and statuses; the record has the rest)."""

    id: uuid.UUID
    display_id: str
    subject: str
    catalog_item_id: uuid.UUID | None
    status: str
    status_category: str
    part: rules.OrderPart = Field(description="How it counts in the order's progress.")


class RequestOrderPartCount(BaseModel):
    """How many of the requests you see are in one part of their life."""

    part: rules.OrderPart
    count: int


class RequestOrderOut(BaseModel):
    """An order: its own status, the requests you may see, and how many more there are."""

    id: uuid.UUID
    display_id: str
    status: rules.OrderStatus
    source: rules.OrderSource
    bundle_item_id: uuid.UUID | None
    requester_id: uuid.UUID
    created_at: datetime
    closed_at: datetime | None
    version: int
    requests: list[RequestOrderItemOut]
    hidden: int | None = Field(
        description="How many of its requests you may not see (never which); null when you may "
        "not know: only its requester or submitter, or a reader of every request, is told."
    )
    progress: list[RequestOrderPartCount] = Field(
        description="Counts over the requests you see only (REQ-SR-013 AC2)."
    )

    @classmethod
    def of(cls, view: service.OrderView) -> "RequestOrderOut":
        o = view.order
        return cls(
            id=o.id,
            display_id=o.display_id,
            status=rules.OrderStatus(o.status),
            source=rules.OrderSource(o.source),
            bundle_item_id=o.bundle_item_id,
            requester_id=o.requester_id,
            created_at=o.created_at,
            closed_at=o.closed_at,
            version=o.version,
            requests=[
                RequestOrderItemOut(
                    id=r.id,
                    display_id=r.display_id,
                    subject=r.subject,
                    catalog_item_id=r.catalog_item_id,
                    status=r.status,
                    status_category=r.status_category,
                    part=rules.part_of(r.status, StatusCategory(r.status_category)),
                )
                for r in view.requests
            ],
            hidden=view.hidden,
            progress=[RequestOrderPartCount(part=p, count=n) for p, n in view.progress.items()],
        )


@router.post(
    "",
    summary="Submit an order of several catalogue items",
    status_code=status.HTTP_201_CREATED,
    response_model=RequestOrderOut,
)
async def submit_order(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    body: RequestOrderIn,
    session: TenantSession,
    subject: Create,
    idempotency: Idempotency,
    request: Request,
    policy: Policy,
) -> Any:  # noqa: ANN401 - the idempotency runner's response
    """One request per line in one transaction; a line's problem is under `lines.<i>`.

    Send an Idempotency-Key: a retry returns the first order (AC1).
    """

    async def run() -> Created:
        source = source_of(request)
        view = await service.submit(
            session,
            subject,
            [
                service.OrderLine(line.catalog_item_id, line.answers, line.quantity, line.subject)
                for line in body.lines
            ],
            requester_id=body.requester_id or subject.user_id,
            on_behalf_of_id=body.on_behalf_of_id,
            channel=_CHANNEL.get(source, "api"),
            source=source,
            holders=policy,
            cart_version=body.cart_version,
        )
        out = RequestOrderOut.of(view)
        return Created(body=out, headers={"Location": f"/api/v1/service-requests/orders/{out.id}"})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


class RequestOrderLineCheckIn(RequestOrderLineIn):
    """One line to check before it goes in the cart, and for whom."""

    requester_id: uuid.UUID | None = Field(
        default=None, description="Raising for someone else (REQ-SR-010); yourself when absent."
    )
    on_behalf_of_id: uuid.UUID | None = None


@router.post(
    "/check-line",
    summary="Check a cart line without raising anything",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def check_line(
    body: RequestOrderLineCheckIn,
    session: TenantSession,
    subject: Create,
    request: Request,
    policy: Policy,
) -> None:
    """Raised as a submit would, then rolled back: 204, or the line's own 422 (S4b-2).

    Leaves no record, number, history, audit, mail or event behind.
    """
    await service.check_line(
        session,
        subject,
        service.OrderLine(body.catalog_item_id, body.answers, body.quantity, body.subject),
        requester_id=body.requester_id or subject.user_id,
        on_behalf_of_id=body.on_behalf_of_id,
        source=source_of(request),
        holders=policy,
    )


@router.get("/{order_id}", summary="One order and the requests you may see")
async def get_order(
    order_id: uuid.UUID, session: TenantSession, subject: SignedIn
) -> RequestOrderOut:
    """Not found when you may see none of its requests and it isn't yours."""
    return RequestOrderOut.of(await service.get(session, subject, order_id))


__all__ = ["router"]
