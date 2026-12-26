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

import base64
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_permission
from app.core.database import TenantSession
from app.core.errors import BadRequest, ProblemDetail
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
from app.shared.codes import DefaultCodes, data_uri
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
    # Their display name (lane A's Received card), or null when the person is gone, unnamed, or
    # their name is withheld (an address used as a name, D-180);
    # never contact data, and no users.view needed (identity_access's public user_names).
    received_by_name: str | None
    received_at: datetime
    note: str | None
    site_id: uuid.UUID | None
    lines: list[ReceiptLineOut]


class ReceivedOut(BaseModel):
    """The new receipt, the order as it now stands, and what each line did."""

    receipt: ReceiptOut
    order: PurchaseOrderOut
    lines: list[ReceivedLineOut]


def _receipt_out(
    receipt: PoReceipt, lines: list[ReceiptLineOut], names: dict[str, str]
) -> ReceiptOut:
    return ReceiptOut(
        id=receipt.id,
        display_id=receipt.display_id,
        received_by=receipt.received_by,
        # Null, never "": an unknown person and a withheld name (shown_name's "") read alike.
        received_by_name=names.get(str(receipt.received_by)) or None,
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
                await service.receiver_names(session, [done.receipt]),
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
    names = await service.receiver_names(session, receipts)
    return [_receipt_out(r, by_receipt[r.id], names) for r in receipts]


# --- receive-only reads (B3-3: mobile receiving) ------------------------------------------------
# For purchase_orders.receive holders, who may not hold purchase_orders.view. NO money: these
# models list every field they carry, and a test pins the set.

Receiving = Receive  # purchase_orders.receive


class ReceivableLineOut(BaseModel):
    """A line of an order being received: what it is and how many are still to come."""

    id: uuid.UUID
    kind: PoLineKind
    item_text: str
    quantity: int
    received_quantity: int
    open: int
    makes_records: bool = Field(
        description="Receiving makes assets, stock or licences (a catalogue product); false: "
        "counted only, its serials kept on the receipt, or refused for a software line without "
        "its title (VMQA-62)."
    )


class ReceivableOrderOut(BaseModel):
    """An order waiting for goods (no money)."""

    id: uuid.UUID
    display_id: str
    title: str
    status: str
    version: int
    vendor_name: str
    deliver_site_id: uuid.UUID | None
    deliver_site_name: str | None
    needed_by: date | None  # when the goods are needed (lane C's phone cards)
    open_lines: int
    open_units: int


class ReceivableOrderDetailOut(ReceivableOrderOut):
    """One order waiting for goods, with its lines (no money)."""

    lines: list[ReceivableLineOut]


class ReceivableOrdersPage(BaseModel):
    """A page of orders waiting for goods; `next_cursor` continues it (None: the last page)."""

    items: list[ReceivableOrderOut]
    next_cursor: str | None


def _order_out(order: service.ReceivableOrder) -> dict[str, object]:
    return {
        "id": order.id,
        "display_id": order.display_id,
        "title": order.title,
        "status": order.status,
        "version": order.version,
        "vendor_name": order.vendor_name,
        "deliver_site_id": order.deliver_site_id,
        "deliver_site_name": order.deliver_site_name,
        "needed_by": order.needed_by,
        "open_lines": order.open_lines,
        "open_units": order.open_units,
    }


def _cursor(value: tuple[datetime, uuid.UUID] | None) -> str | None:
    if value is None:
        return None
    raw = f"{value[0].isoformat()}|{value[1]}".encode()
    return base64.urlsafe_b64encode(raw).decode()


def _after(cursor: str | None) -> tuple[datetime, uuid.UUID] | None:
    if not cursor:
        return None
    try:
        when, ident = base64.urlsafe_b64decode(cursor.encode()).decode().split("|", 1)
        return datetime.fromisoformat(when), uuid.UUID(ident)
    except (ValueError, UnicodeDecodeError) as exc:
        raise BadRequest(code="invalid_cursor") from exc


@router.get("/receivable-orders", summary="Orders waiting for goods (receiving)")
async def list_receivable_orders(
    session: TenantSession,
    subject: Receiving,
    q: Annotated[str | None, Query(max_length=200, description="By number or title.")] = None,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=service.RECEIVABLE_PAGE_MAX)] = 50,
) -> ReceivableOrdersPage:
    """Ordered or partly received orders, oldest first (purchase_orders.receive). No money."""
    found, more = await service.receivable_orders(
        session, subject, text=q, after=_after(cursor), limit=limit
    )
    return ReceivableOrdersPage(
        items=[ReceivableOrderOut.model_validate(_order_out(o)) for o in found],
        next_cursor=_cursor(more),
    )


class ReceivingCodesOut(BaseModel):
    """The order's number as a QR code and a Code 128 barcode, for its receiving sheet."""

    number: str = Field(description="The purchase order's number, as the codes carry it.")
    qr: str = Field(description="A QR code of the number: an SVG image's data: URI.")
    code128: str = Field(description="A Code 128 barcode of the number: an SVG image's data: URI.")


@router.get(
    "/receivable-orders/{order_id}/codes",
    summary="The order's number as codes for its receiving sheet",
    responses={404: {"model": ProblemDetail, "description": "purchase_order_not_found"}},
)
async def get_receiving_codes(
    order_id: uuid.UUID, session: TenantSession, subject: Receiving
) -> ReceivingCodesOut:
    """Annexure B item 22: the storekeeper scans our own sheet on the phone receiving page.

    The same gate as the receive-only read (purchase_orders.receive, the order receivable and
    visible: 404 otherwise, lane B's condition). Only the server-made number goes into the codes,
    and they come back as images, never markup.
    """
    order = await service.receivable_order(session, subject, order_id)
    codes = DefaultCodes()
    return ReceivingCodesOut(
        number=order.display_id,
        qr=data_uri(codes.qr(order.display_id)),
        code128=data_uri(codes.code128(order.display_id, width_mm=60, height_mm=14)),
    )


@router.get(
    "/receivable-orders/{order_id}",
    summary="One order waiting for goods (receiving)",
    responses={404: {"model": ProblemDetail, "description": "purchase_order_not_found"}},
)
async def get_receivable_order(
    order_id: uuid.UUID, session: TenantSession, subject: Receiving, response: Response
) -> ReceivableOrderDetailOut:
    """Its lines and what is still open (purchase_orders.receive); 404 when not receivable."""
    order = await service.receivable_order(session, subject, order_id)
    response.headers["ETag"] = f'"{order.version}"'
    return ReceivableOrderDetailOut.model_validate(
        {
            **_order_out(order),
            "lines": [
                {
                    "id": line.id,
                    "kind": line.kind,
                    "item_text": line.item_text,
                    "quantity": line.quantity,
                    "received_quantity": line.received_quantity,
                    "open": line.open,
                    "makes_records": line.makes_records,
                }
                for line in order.lines
            ],
        }
    )
