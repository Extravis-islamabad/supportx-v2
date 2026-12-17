"""Goods receipts against purchase orders (WP-065 B3-1): take a delivery in, list what came.

- `POST /procurement/purchase-orders/{order_id}/receipts`: one delivery, in one transaction
  (service/receiving.py). `purchase_orders.receive`. Send an Idempotency-Key: a retry replays
  the stored answer and never takes the goods in twice.
  No If-Match: a receipt is a new document, and the order's counts are guarded by row locks and
  "never past what is open", so two store-keepers receiving different boxes at once both
  succeed; the answer carries the order's new ETag.
- `GET .../receipts`: the order's receipts with their lines, oldest first (purchase_orders.view).

Amounts are never in a receipt; the order in the answer withholds money without
purchase_orders.view_costs (D-164), as every order read does.
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_permission
from app.core.database import TenantSession
from app.core.errors import ProblemDetail
from app.modules.audit import audited
from app.modules.identity_access import Subject
from app.modules.procurement.api.po_routes import PurchaseOrderOut, _out
from app.modules.procurement.domain import receiving as rules
from app.modules.procurement.domain.purchase_orders import PoLineKind
from app.modules.procurement.infra.models import PoReceipt
from app.modules.procurement.service import purchase_orders as orders
from app.modules.procurement.service import receiving as service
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
            "description": "Missing permission, or receive_by_approver (separation of duties).",
        },
    },
)

Receive = Annotated[Subject, Depends(require_permission(service.RECEIVE))]
View = Annotated[Subject, Depends(require_permission(orders.VIEW))]


class ReceiptLineIn(BaseModel):
    """How many of one order line came in, and any serial numbers read off the boxes."""

    model_config = ConfigDict(extra="forbid")

    line_id: uuid.UUID
    quantity: int = Field(ge=1, le=1_000_000)
    serials: list[str] = Field(default_factory=list, max_length=1000)


class ReceiptIn(BaseModel):
    """One delivery: at least one line, an optional note."""

    model_config = ConfigDict(extra="forbid")

    lines: list[ReceiptLineIn] = Field(min_length=1, max_length=200)
    note: str | None = Field(default=None, max_length=rules.NOTE_MAX)
    site_id: uuid.UUID | None = Field(
        default=None, description="Where it was taken in; the order's delivery site if left out."
    )


class LicenceRefOut(BaseModel):
    """A licence the receipt made (assets'): open it by its ID; show its display ID."""

    id: uuid.UUID
    display_id: str
    quantity: int


class AssetRefOut(BaseModel):
    """An asset the receipt made: open it by its ID; show its tag."""

    id: uuid.UUID
    tag: str | None
    serial: str | None


class StockRefOut(BaseModel):
    """Stock the receipt added: the consumable and how much."""

    consumable_id: uuid.UUID
    quantity: Decimal


class ReceivedLineOut(BaseModel):
    """What one line of the receipt did."""

    line_id: uuid.UUID
    kind: PoLineKind
    quantity: int
    made: Literal["licences", "assets", "stock", "counted"] = Field(
        description="licences / assets / stock: those records were made (see the list of the "
        "same name). counted: the units were counted as received and no record was made for "
        "them (a service, or an asset or consumable line before assets receives them)."
    )
    licences: list[LicenceRefOut]
    assets: list[AssetRefOut]
    stock: list[StockRefOut]


class ReceiptLineOut(BaseModel):
    """A receipt line as listed."""

    line_id: uuid.UUID
    quantity: int
    serials: list[str]


class ReceiptOut(BaseModel):
    """A receipt (append-only): who took it in, when, and its lines."""

    id: uuid.UUID
    display_id: str
    received_by: uuid.UUID
    received_at: datetime
    note: str | None
    site_id: uuid.UUID | None
    lines: list[ReceiptLineOut]


class ReceivedOut(BaseModel):
    """The new receipt, the order as it now stands, and what each line did."""

    receipt: ReceiptOut
    order: PurchaseOrderOut
    lines: list[ReceivedLineOut]


def _receipt_out(receipt: PoReceipt, lines: list[ReceiptLineOut]) -> ReceiptOut:
    return ReceiptOut(
        id=receipt.id,
        display_id=receipt.display_id,
        received_by=receipt.received_by,
        received_at=receipt.received_at,
        note=receipt.note,
        site_id=receipt.site_id,
        lines=lines,
    )


@router.post(
    "/purchase-orders/{order_id}/receipts",
    summary="Receive goods against a purchase order",
    status_code=status.HTTP_201_CREATED,
    response_model=ReceivedOut,
    responses={
        404: {"model": ProblemDetail, "description": "purchase_order_not_found"},
        409: {
            "model": ProblemDetail,
            "description": "purchase_order_not_receivable or receiving_unavailable",
        },
        422: {
            "model": ProblemDetail,
            "description": "receive_more_than_open (params: open), receipt_no_lines,"
            " software_licence_line_no_title, receipt_serials_more_than_units,"
            " receipt_serial_repeated, unknown_value, value_too_long",
        },
    },
    dependencies=[
        audited("purchase_order.received", object_type="purchase_order", object_param="order_id")
    ],
)
async def receive_goods(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    order_id: uuid.UUID,
    body: ReceiptIn,
    session: TenantSession,
    subject: Receive,
    idempotency: Idempotency,
    request: Request,
) -> Response:
    """Take one delivery in (purchase_orders.receive). Send an Idempotency-Key."""

    async def run() -> Created:
        done = await service.receive(
            session,
            subject,
            order_id,
            [rules.Taken(ln.line_id, ln.quantity, tuple(ln.serials)) for ln in body.lines],
            note=body.note,
            site_id=body.site_id,
            source=source_of(request),
        )
        out = ReceivedOut(
            receipt=_receipt_out(
                done.receipt,
                [
                    ReceiptLineOut(
                        line_id=ln.line_id, quantity=ln.quantity, serials=list(ln.serials)
                    )
                    for ln in done.lines
                ],
            ),
            order=await _out(session, subject, done.order),
            lines=[
                ReceivedLineOut(
                    line_id=ln.line_id,
                    kind=ln.kind,
                    quantity=ln.quantity,
                    made=ln.made,
                    licences=[
                        LicenceRefOut(id=r.id, display_id=r.display_id, quantity=r.quantity)
                        for r in ln.licences
                    ],
                    assets=[AssetRefOut(id=r.id, tag=r.tag, serial=r.serial) for r in ln.assets],
                    stock=[
                        StockRefOut(consumable_id=r.consumable_id, quantity=r.quantity)
                        for r in ln.stock
                    ],
                )
                for ln in done.lines
            ],
        )
        return Created(body=out, headers={"ETag": f'"{done.order.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.get(
    "/purchase-orders/{order_id}/receipts",
    summary="An order's goods receipts",
    responses={404: {"model": ProblemDetail, "description": "purchase_order_not_found"}},
)
async def list_receipts(
    order_id: uuid.UUID, session: TenantSession, subject: View
) -> list[ReceiptOut]:
    """Every receipt of the order with its lines, oldest first (purchase_orders.view)."""
    await orders.get_order(session, subject, order_id)  # 404 first, and the reader's scope
    receipts = await service.receipts_of(session, order_id)
    lines = await service.receipt_lines(session, [r.id for r in receipts])
    by_receipt: dict[uuid.UUID, list[ReceiptLineOut]] = {r.id: [] for r in receipts}
    for ln in lines:
        by_receipt[ln.receipt_id].append(
            ReceiptLineOut(
                line_id=ln.purchase_order_line_id, quantity=ln.quantity, serials=list(ln.serials)
            )
        )
    return [_receipt_out(r, by_receipt[r.id]) for r in receipts]
