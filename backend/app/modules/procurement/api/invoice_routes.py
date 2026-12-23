"""A purchase order's invoices and the three-way match (WP-065 B5; PUR-011, PUR-012).

- `GET /procurement/purchase-orders/{order_id}/invoices`: the order's live invoices with their
  lines and match, plus the invoiced and outstanding amounts.
- `POST .../invoices`: enter one (Idempotency-Key and the ORDER's If-Match: an invoice is a child
  of its order, as the lines are, and one invoice can change how the next one matches).
- `PUT .../invoices/{invoice_id}`: change one (all of it is sent; the order's If-Match).
- `DELETE .../invoices/{invoice_id}`: remove one entered by mistake (the order's If-Match).
- `POST .../invoices/{invoice_id}/accept` and `/dispute`: decide a flagged one, with a reason.

Rights (interim, the coordinator 12-23; Haider decides in the 24 Dec report): reading needs
purchase_orders.view and .view_costs (an invoice is money, D-164: without it, 404); entering,
changing and removing need .edit as well; accepting and disputing need .match_invoices, and neither
the person who entered an invoice nor the one who last changed it may accept it (403
invoice_self_accept).
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_permission
from app.core.database import TenantSession
from app.core.errors import ProblemDetail
from app.modules.audit import audited
from app.modules.identity_access import Subject
from app.modules.procurement.domain import invoices as rules
from app.modules.procurement.domain.invoices import Billed, MatchReason, MatchState
from app.modules.procurement.infra.models import PoInvoice, PoInvoiceLine
from app.modules.procurement.service import invoices as service
from app.modules.procurement.service import purchase_orders as orders
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.ratelimit import rate_limit
from app.shared.history import source_of

router = APIRouter(
    prefix="/procurement",
    tags=["procurement"],
    dependencies=[Depends(rate_limit("procurement"))],
    responses={
        401: {"model": ProblemDetail, "description": "Not signed in."},
        403: {
            "model": ProblemDetail,
            "description": "Missing permission, or invoice_self_accept (separation of duties).",
        },
    },
)

View = Annotated[Subject, Depends(require_permission(orders.VIEW))]

Responses = dict[int | str, dict[str, object]]
_NOT_FOUND = {
    "model": ProblemDetail,
    "description": "purchase_order_not_found, purchase_order_invoice_not_found (also without "
    "purchase_orders.view_costs: invoices are money)",
}
WRITE: Responses = {
    404: _NOT_FOUND,
    409: {
        "model": ProblemDetail,
        "description": "version_conflict (the order's If-Match), purchase_order_not_invoiceable",
    },
    422: {
        "model": ProblemDetail,
        "description": "invoice_number_taken, invoice_line_not_on_order, invoice_line_twice, "
        "invoice_no_lines, invoice_due_before_received, invoice_reminder_needs_due_date, "
        "out_of_range, required, value_too_long",
    },
}
DECIDE: Responses = {
    404: _NOT_FOUND,
    409: {"model": ProblemDetail, "description": "version_conflict, invoice_not_flagged"},
    422: {"model": ProblemDetail, "description": "required, value_too_long (the reason)"},
}


class InvoiceLineIn(BaseModel):
    """What the invoice bills for one order line."""

    model_config = ConfigDict(extra="forbid")

    line_id: uuid.UUID = Field(description="One of the order's own lines.")
    quantity: int = Field(ge=1, le=1_000_000)
    unit_cost: Decimal = Field(ge=0, max_digits=14, decimal_places=2)


class InvoiceIn(BaseModel):
    """An invoice as the vendor sent it, in the order's currency (never converted)."""

    model_config = ConfigDict(extra="forbid")

    number: str = Field(min_length=1, max_length=rules.NUMBER_MAX)
    received_on: date
    due_on: date | None = None
    amount: Decimal = Field(ge=0, max_digits=16, decimal_places=2)
    comments: str | None = Field(default=None, max_length=rules.COMMENTS_MAX)
    remind: bool = Field(
        default=False, description="Tell the order's requester 3 days before it is due (once)."
    )
    lines: list[InvoiceLineIn] = Field(min_length=1, max_length=rules.LINES_MAX)

    def as_input(self) -> service.InvoiceInput:
        """The service's shape."""
        return service.InvoiceInput(
            number=self.number,
            received_on=self.received_on,
            due_on=self.due_on,
            amount=self.amount,
            comments=self.comments,
            remind=self.remind,
            lines=tuple(Billed(ln.line_id, ln.quantity, ln.unit_cost) for ln in self.lines),
        )


class InvoiceDecisionIn(BaseModel):
    """Why a flagged invoice is accepted or disputed (kept with who and when)."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=rules.REASON_MAX)


class InvoiceLineOut(BaseModel):
    """A billed line."""

    line_id: uuid.UUID
    quantity: int
    unit_cost: Decimal


class InvoiceOut(BaseModel):
    """An invoice, its lines and where it stands against the order."""

    id: uuid.UUID
    purchase_order_id: uuid.UUID
    number: str
    received_on: date
    due_on: date | None
    amount: Decimal
    comments: str | None
    remind: bool
    reminded_on: date | None
    match_state: MatchState
    match_reasons: list[MatchReason]
    decided_by: uuid.UUID | None
    decided_by_name: str | None
    decided_at: datetime | None
    decision_reason: str | None
    created_at: datetime
    created_by: uuid.UUID | None
    created_by_name: str | None
    lines: list[InvoiceLineOut]
    may_accept: bool = Field(
        description="Whether the reader may accept it now: flagged, holds match_invoices, and "
        "neither entered nor last changed it."
    )
    may_dispute: bool

    @classmethod
    def of(
        cls,
        row: PoInvoice,
        lines: list[PoInvoiceLine],
        names: dict[str, str],
        subject: Subject,
    ) -> "InvoiceOut":
        """From the row and its lines."""
        state = MatchState(row.match_state)
        deciding = subject.holds(service.MATCH)
        return cls(
            id=row.id,
            purchase_order_id=row.purchase_order_id,
            number=row.number,
            received_on=row.received_on,
            due_on=row.due_on,
            amount=row.amount,
            comments=row.comments,
            remind=row.remind,
            reminded_on=row.reminded_on,
            match_state=state,
            match_reasons=[MatchReason(r) for r in row.match_reasons],
            decided_by=row.decided_by,
            decided_by_name=None if row.decided_by is None else names.get(str(row.decided_by)),
            decided_at=row.decided_at,
            decision_reason=row.decision_reason,
            created_at=row.created_at,
            created_by=row.created_by,
            created_by_name=None if row.created_by is None else names.get(str(row.created_by)),
            lines=[
                InvoiceLineOut(
                    line_id=ln.purchase_order_line_id, quantity=ln.quantity, unit_cost=ln.unit_cost
                )
                for ln in lines
            ],
            may_accept=deciding
            and not rules.decide_problems(
                state,
                accept=True,
                entered_by=row.created_by,
                changed_by=row.updated_by,
                actor=subject.user_id,
            ),
            may_dispute=deciding and state is MatchState.FLAGGED,
        )


class OrderInvoicesOut(BaseModel):
    """An order's live invoices, oldest first, and what they bill against the order's total."""

    invoices: list[InvoiceOut]
    invoiced_total: Decimal
    outstanding: Decimal = Field(description="The order's total less what is invoiced.")
    currency: str


async def _listing(
    session: TenantSession, subject: Subject, order_id: uuid.UUID
) -> OrderInvoicesOut:
    found = await service.invoices_of(session, subject, order_id)
    names = await service.people_names(session, found.invoices)
    order = await orders.get_order(session, subject, order_id)
    return OrderInvoicesOut(
        invoices=[InvoiceOut.of(i, found.lines[i.id], names, subject) for i in found.invoices],
        invoiced_total=found.invoiced_total,
        outstanding=found.outstanding,
        currency=order.currency,
    )


@router.get(
    "/purchase-orders/{order_id}/invoices",
    summary="A purchase order's invoices",
    responses={404: _NOT_FOUND},
)
async def list_invoices(
    order_id: uuid.UUID, session: TenantSession, subject: View, response: Response
) -> OrderInvoicesOut:
    """Live invoices, oldest first, with the invoiced and outstanding amounts (view_costs)."""
    out = await _listing(session, subject, order_id)
    order = await orders.get_order(session, subject, order_id)
    set_etag(response, order.version)
    return out


@router.post(
    "/purchase-orders/{order_id}/invoices",
    summary="Enter an invoice against a purchase order",
    status_code=status.HTTP_201_CREATED,
    response_model=OrderInvoicesOut,
    responses=WRITE,
    dependencies=[
        audited(
            "purchase_order.invoice_added", object_type="purchase_order", object_param="order_id"
        )
    ],
)
async def add_invoice(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    order_id: uuid.UUID,
    body: InvoiceIn,
    session: TenantSession,
    subject: View,
    version: ExpectedVersion,
    idempotency: Idempotency,
    request: Request,
) -> Response:
    """Matched at once against what was ordered and received. Idempotency-Key and If-Match."""

    async def run() -> Created:
        order, _ = await service.add_invoice(
            session,
            subject,
            order_id,
            body.as_input(),
            expected_version=version,
            source=source_of(request),
        )
        out = await _listing(session, subject, order_id)
        return Created(body=out, headers={"ETag": f'"{order.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.put(
    "/purchase-orders/{order_id}/invoices/{invoice_id}",
    summary="Change an invoice",
    responses=WRITE,
    dependencies=[
        audited(
            "purchase_order.invoice_changed", object_type="purchase_order", object_param="order_id"
        )
    ],
)
async def put_invoice(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    order_id: uuid.UUID,
    invoice_id: uuid.UUID,
    body: InvoiceIn,
    session: TenantSession,
    subject: View,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> OrderInvoicesOut:
    """All of it is sent; matched again (a change to what it bills undoes a decision)."""
    order, _ = await service.update_invoice(
        session,
        subject,
        order_id,
        invoice_id,
        body.as_input(),
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, order.version)
    return await _listing(session, subject, order_id)


@router.delete(
    "/purchase-orders/{order_id}/invoices/{invoice_id}",
    summary="Remove an invoice",
    responses=WRITE,
    dependencies=[
        audited(
            "purchase_order.invoice_removed", object_type="purchase_order", object_param="order_id"
        )
    ],
)
async def delete_invoice(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    order_id: uuid.UUID,
    invoice_id: uuid.UUID,
    session: TenantSession,
    subject: View,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> OrderInvoicesOut:
    """One entered by mistake: no longer listed; the order's history keeps that it was."""
    order = await service.remove_invoice(
        session, subject, order_id, invoice_id, expected_version=version, source=source_of(request)
    )
    set_etag(response, order.version)
    return await _listing(session, subject, order_id)


async def _decide(  # noqa: PLR0913 - the request's parts
    session: TenantSession,
    subject: Subject,
    order_id: uuid.UUID,
    invoice_id: uuid.UUID,
    body: InvoiceDecisionIn,
    *,
    accept: bool,
    version: int,
    response: Response,
    request: Request,
) -> OrderInvoicesOut:
    order, _ = await service.decide(
        session,
        subject,
        order_id,
        invoice_id,
        accept=accept,
        reason=body.reason,
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, order.version)
    return await _listing(session, subject, order_id)


@router.post(
    "/purchase-orders/{order_id}/invoices/{invoice_id}/accept",
    summary="Accept a flagged invoice",
    responses=DECIDE,
    dependencies=[
        audited(
            "purchase_order.invoice_accepted",
            object_type="purchase_order",
            object_param="order_id",
        )
    ],
)
async def accept_invoice(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    order_id: uuid.UUID,
    invoice_id: uuid.UUID,
    body: InvoiceDecisionIn,
    session: TenantSession,
    subject: View,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> OrderInvoicesOut:
    """Take its differences, with a reason (match_invoices; never one's own entry)."""
    return await _decide(
        session,
        subject,
        order_id,
        invoice_id,
        body,
        accept=True,
        version=version,
        response=response,
        request=request,
    )


@router.post(
    "/purchase-orders/{order_id}/invoices/{invoice_id}/dispute",
    summary="Dispute a flagged invoice",
    responses=DECIDE,
    dependencies=[
        audited(
            "purchase_order.invoice_disputed",
            object_type="purchase_order",
            object_param="order_id",
        )
    ],
)
async def dispute_invoice(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    order_id: uuid.UUID,
    invoice_id: uuid.UUID,
    body: InvoiceDecisionIn,
    session: TenantSession,
    subject: View,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> OrderInvoicesOut:
    """Send it back to the vendor, with a reason (match_invoices)."""
    return await _decide(
        session,
        subject,
        order_id,
        invoice_id,
        body,
        accept=False,
        version=version,
        response=response,
        request=request,
    )
