"""Purchase orders: statuses, lines and totals (WP-065 B1; parity 07 PUR-005..008).

Pure domain code, no I/O.

* **status** changes only through named actions (MACHINE) and, from B3, receiving
  (`received_status`): draft → waiting for approval → approved → ordered → partly received →
  received → closed, or canceled before anything arrives.
* **submit** asks for approval. With no approval stages for the order (B2 adds them on the
  approval port, ADR-060) the service approves it at once, as a system step in the history.
* a line is an asset, a consumable, software or a service, with a quantity and a unit cost;
  totals are the lines' sum, the sales tax on it at the order's rate, and the two together.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

from app.shared.domain import StatusMachine

TITLE_MAX = 200
ITEM_TEXT_MAX = 300
TEXT_MAX = 10_000
REASON_MAX = 500
COST_CENTRE_MAX = 100
DELIVER_NOTE_MAX = 300
LINES_MAX = 200  # one order's lines; a bigger purchase is split
QUANTITY_MAX = 1_000_000
COST_MAX = Decimal(10) ** 12  # a sanity ceiling on numeric(14, 2)
TAX_RATE_MAX = Decimal(100)
DISPLAY_PREFIX = "PO"  # the default; the tenant sets its own format (D-234, po_numbers.py)
CENT = Decimal("0.01")


class PoStatus(StrEnum):
    """A purchase order's fixed-meaning status. Stored as a code; the UI shows a label."""

    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    REJECTED = "rejected"  # B2: an approver said no; reopen it to change and resubmit, or cancel
    APPROVED = "approved"
    ORDERED = "ordered"
    PARTLY_RECEIVED = "partly_received"
    RECEIVED = "received"
    INVOICE_RECEIVED = "invoice_received"  # B5: a received order's first invoice (PUR-011 AC1)
    CLOSED = "closed"
    CANCELED = "canceled"


class PoLineKind(StrEnum):
    """What a line buys: receiving (B3) makes assets, stocks consumables or adds licences."""

    ASSET = "asset"
    CONSUMABLE = "consumable"
    SOFTWARE = "software"
    SERVICE = "service"


class PoAction(StrEnum):
    """PoStatus actions, in the order the UI shows them."""

    SUBMIT = "submit"
    WITHDRAW = "withdraw"
    REOPEN = "reopen"  # B2: a rejected order back to draft (PUR-007)
    MARK_ORDERED = "mark_ordered"
    CLOSE = "close"
    CANCEL = "cancel"


MACHINE = StatusMachine(
    {
        PoStatus.DRAFT: {
            PoAction.SUBMIT: PoStatus.PENDING_APPROVAL,
            PoAction.CANCEL: PoStatus.CANCELED,
        },
        PoStatus.PENDING_APPROVAL: {
            PoAction.WITHDRAW: PoStatus.DRAFT,
            PoAction.CANCEL: PoStatus.CANCELED,
        },
        # Approved and rejected are reached by the approvers' decision (the approvals engine's
        # event), never by an action here (B2, ADR-060 §3).
        PoStatus.REJECTED: {
            PoAction.REOPEN: PoStatus.DRAFT,
            PoAction.CANCEL: PoStatus.CANCELED,
        },
        PoStatus.APPROVED: {
            PoAction.MARK_ORDERED: PoStatus.ORDERED,
            PoAction.CANCEL: PoStatus.CANCELED,
        },
        # Canceled only while nothing has arrived (the service checks the lines).
        PoStatus.ORDERED: {PoAction.CANCEL: PoStatus.CANCELED},
        # Closed short: the rest will not come (a reason is kept).
        PoStatus.PARTLY_RECEIVED: {PoAction.CLOSE: PoStatus.CLOSED},
        PoStatus.RECEIVED: {PoAction.CLOSE: PoStatus.CLOSED},
        # Reached and left by invoices only (B5, invoices.status_after), never by an action.
        PoStatus.INVOICE_RECEIVED: {PoAction.CLOSE: PoStatus.CLOSED},
        PoStatus.CLOSED: {},
        PoStatus.CANCELED: {},
    },
    order=tuple(PoAction),
)

# Actions that take a reason (kept in the history, shown on the History tab).
REASON_ACTIONS = frozenset({PoAction.CANCEL, PoAction.CLOSE, PoAction.WITHDRAW})
# A reason is required for these.
REASON_REQUIRED = frozenset({PoAction.CANCEL})
# Only a draft's fields and lines change; from approval on the order is what was approved.
EDITABLE = frozenset({PoStatus.DRAFT})
# The order is still open for receiving (B3).
RECEIVABLE = frozenset({PoStatus.ORDERED, PoStatus.PARTLY_RECEIVED})


@dataclass(frozen=True)
class Line:
    """The parts of a line the totals and the checks need."""

    quantity: int
    unit_cost: Decimal | None
    received: int = 0


@dataclass(frozen=True, slots=True)
class LineProduct:
    """A line's kind and product, as saved (`current`) or as it would be after a save."""

    kind: PoLineKind
    product_id: uuid.UUID | None


def product_to_check(after: LineProduct, current: LineProduct | None) -> LineProduct | None:
    """The product a save must check (PO-PRODUCT-CHECK), or None.

    None when the line names no product, is a service (`service_names_product` refuses that
    apart), or keeps the kind and product it has: an unchanged product on an existing line
    still saves even if since hidden or retired, as `vendor_problem`'s `current`. A new kind
    with the same product is a change: the product must suit the new kind.
    """
    if after.product_id is None or after.kind is PoLineKind.SERVICE or after == current:
        return None
    return after


def service_names_product(after: LineProduct, current: LineProduct | None) -> bool:
    """A save that leaves a service line naming a product (a service has none), unless it was."""
    return after.kind is PoLineKind.SERVICE and after.product_id is not None and after != current


def products_by_kind(picks: Iterable[LineProduct]) -> dict[PoLineKind, list[uuid.UUID]]:
    """The distinct product IDs per kind, first seen first: one check call per kind."""
    found: dict[PoLineKind, dict[uuid.UUID, None]] = {}
    for pick in picks:
        if pick.product_id is not None:
            found.setdefault(pick.kind, {})[pick.product_id] = None
    return {kind: list(ids) for kind, ids in found.items()}


def line_total(line: Line) -> Decimal | None:
    """Quantity times unit cost, to the cent; None while the cost is not set."""
    if line.unit_cost is None:
        return None
    return (line.unit_cost * line.quantity).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Totals:
    """An order's money: the lines' sum, the tax on it and the total."""

    subtotal: Decimal
    tax: Decimal
    total: Decimal


def totals(lines: Iterable[Line], tax_rate: Decimal | None) -> Totals:
    """Lines without a cost count as nothing until it is set (submit needs every cost)."""
    subtotal = sum((t for ln in lines if (t := line_total(ln)) is not None), Decimal(0))
    subtotal = subtotal.quantize(CENT)
    rate = tax_rate or Decimal(0)
    tax = (subtotal * rate / 100).quantize(CENT, rounding=ROUND_HALF_UP)
    return Totals(subtotal=subtotal, tax=tax, total=subtotal + tax)


def submit_problems(lines: list[Line], *, vendor_active: bool) -> list[str]:
    """Why a draft cannot be submitted now (empty when it can)."""
    problems: list[str] = []
    if not lines:
        problems.append("purchase_order_no_lines")
    elif any(ln.unit_cost is None for ln in lines):
        problems.append("purchase_order_line_cost_missing")
    if not vendor_active:
        problems.append("vendor_inactive")
    return problems


def received_status(lines: list[Line]) -> PoStatus:
    """Where receiving leaves an ordered order: nothing, part or all of it in (B3)."""
    if lines and all(ln.received >= ln.quantity for ln in lines):
        return PoStatus.RECEIVED
    if any(ln.received > 0 for ln in lines):
        return PoStatus.PARTLY_RECEIVED
    return PoStatus.ORDERED


def cancel_problems(status: str, lines: list[Line]) -> list[str]:
    """An order is canceled only while nothing has arrived."""
    if status == PoStatus.ORDERED and any(ln.received > 0 for ln in lines):
        return ["purchase_order_partly_received"]
    return []
