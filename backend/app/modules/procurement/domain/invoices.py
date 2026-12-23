"""A purchase order's invoices and the three-way match (WP-065 B5; parity 07 PUR-011, PUR-012).

Pure domain code, no I/O.

* An order takes invoices once something has arrived (partly received, received, invoice
  received or closed); the first live invoice on a received order moves it to invoice received
  (PUR-011 AC1), and removing the last one moves it back.
* **Matching** compares, per order line, what all the order's live invoices bill with what was
  ordered and received (PUR-012): more billed than received is `over_invoiced` (AC1: 3 billed,
  2 received); a unit price further from the order's than the tolerance is `price_off`; an
  invoice whose amount is further from its lines (plus the order's tax) than the tolerance is
  `amount_off`. No reason: matched. Any reason: flagged, for a person to accept or dispute with a
  reason (AC2). A line from another order is refused outright, never flagged.
* The tolerance is the tenant's: a percent and an absolute amount, in the order's currency (never
  converted). A difference within either passes.
* Nobody accepts an invoice they entered (no self-approval on money, Haider 12-15); disputing it
  is allowed.

Problems are (field, code, params) so the API answers RFC 9457 field errors (rule d).
"""

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Any

from app.modules.procurement.domain.purchase_orders import (
    CENT,
    COST_MAX,
    QUANTITY_MAX,
    PoStatus,
)

NUMBER_MAX = 100
COMMENTS_MAX = 2000
REASON_MAX = 500
LINES_MAX = 200
TOLERANCE_PERCENT_MAX = Decimal(100)

# An order takes invoices once goods have arrived; payments (PUR-013) are LATER.
INVOICEABLE = frozenset(
    {PoStatus.PARTLY_RECEIVED, PoStatus.RECEIVED, PoStatus.INVOICE_RECEIVED, PoStatus.CLOSED}
)


class MatchState(StrEnum):
    """Where an invoice stands against its order."""

    MATCHED = "matched"
    FLAGGED = "flagged"
    ACCEPTED = "accepted"  # a person took the flagged differences, with a reason
    DISPUTED = "disputed"  # a person sent it back to the vendor, with a reason


class MatchReason(StrEnum):
    """Why an invoice is flagged."""

    OVER_INVOICED = "over_invoiced"
    PRICE_OFF = "price_off"
    AMOUNT_OFF = "amount_off"


# A decided invoice keeps its decision until its lines or amount change.
DECIDED = frozenset({MatchState.ACCEPTED, MatchState.DISPUTED})

Problem = tuple[str, str, Mapping[str, Any]]


@dataclass(frozen=True)
class Tolerance:
    """How far an invoice may be from the order and still match: either bound passes."""

    percent: Decimal = Decimal(0)
    amount: Decimal = Decimal(0)

    def within(self, expected: Decimal, actual: Decimal) -> bool:
        """Whether `actual` is close enough to `expected`."""
        diff = abs(actual - expected)
        if diff <= self.amount:
            return True
        return diff <= (abs(expected) * self.percent / 100).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class OrderLine:
    """What matching needs of an order line."""

    id: uuid.UUID
    quantity: int
    received: int
    unit_cost: Decimal | None


@dataclass(frozen=True)
class Billed:
    """One invoice line: an order line, how many and at what unit price."""

    line_id: uuid.UUID
    quantity: int
    unit_cost: Decimal


@dataclass(frozen=True)
class Invoice:
    """What matching needs of an invoice."""

    id: uuid.UUID
    amount: Decimal
    lines: tuple[Billed, ...]


def billed_total(lines: Iterable[Billed]) -> Decimal:
    """The invoice lines' sum, to the cent."""
    return sum(
        ((b.unit_cost * b.quantity).quantize(CENT, rounding=ROUND_HALF_UP) for b in lines),
        Decimal(0),
    )


def with_tax(subtotal: Decimal, tax_rate: Decimal | None) -> Decimal:
    """A subtotal plus the order's tax on it, as the order's own totals work it out."""
    rate = tax_rate or Decimal(0)
    return subtotal + (subtotal * rate / 100).quantize(CENT, rounding=ROUND_HALF_UP)


def input_problems(  # noqa: PLR0913 - an invoice's fields, keyword-only
    *,
    number: str,
    received_on: date,
    due_on: date | None,
    amount: Decimal,
    lines: Sequence[Billed],
    order_lines: Mapping[uuid.UUID, OrderLine],
) -> list[Problem]:
    """What is wrong with an invoice as entered, before any matching (empty when nothing)."""
    problems: list[Problem] = []
    if not number.strip():
        problems.append(("number", "required", {}))
    elif len(number.strip()) > NUMBER_MAX:
        problems.append(("number", "too_long", {"max": NUMBER_MAX}))
    if due_on is not None and due_on < received_on:
        problems.append(("due_on", "invoice_due_before_received", {}))
    if amount < 0 or amount >= COST_MAX:
        problems.append(("amount", "out_of_range", {"min": 0, "max": str(COST_MAX)}))
    return problems + _line_problems(lines, order_lines)


def _line_problems(
    lines: Sequence[Billed], order_lines: Mapping[uuid.UUID, OrderLine]
) -> list[Problem]:
    if not lines:
        return [("lines", "invoice_no_lines", {})]
    if len(lines) > LINES_MAX:
        return [("lines", "too_many", {"max": LINES_MAX})]
    problems: list[Problem] = []
    seen: set[uuid.UUID] = set()
    for i, b in enumerate(lines):
        where = f"lines.{i}"
        if b.line_id not in order_lines:
            problems.append((f"{where}.line_id", "invoice_line_not_on_order", {}))
        elif b.line_id in seen:
            problems.append((f"{where}.line_id", "invoice_line_twice", {}))
        seen.add(b.line_id)
        if not 1 <= b.quantity <= QUANTITY_MAX:
            problems.append((f"{where}.quantity", "out_of_range", {"min": 1, "max": QUANTITY_MAX}))
        if b.unit_cost < 0 or b.unit_cost >= COST_MAX:
            problems.append(
                (f"{where}.unit_cost", "out_of_range", {"min": 0, "max": str(COST_MAX)})
            )
    return problems


def match(
    invoice: Invoice,
    *,
    others: Iterable[Invoice],
    order_lines: Mapping[uuid.UUID, OrderLine],
    tax_rate: Decimal | None,
    tolerance: Tolerance,
) -> list[MatchReason]:
    """Why `invoice` doesn't match its order (empty: it matches).

    `others` are the order's other live invoices: a line is over-invoiced when all of them
    together bill more than has been received, and the one that tips it over is flagged.
    """
    reasons: list[MatchReason] = []
    billed_before: dict[uuid.UUID, int] = {}
    for other in others:
        if other.id == invoice.id:
            continue
        for b in other.lines:
            billed_before[b.line_id] = billed_before.get(b.line_id, 0) + b.quantity
    for b in invoice.lines:
        line = order_lines[b.line_id]  # input_problems refused a line from elsewhere
        if billed_before.get(b.line_id, 0) + b.quantity > line.received:
            reasons.append(MatchReason.OVER_INVOICED)
            break
    for b in invoice.lines:
        line = order_lines[b.line_id]
        if line.unit_cost is None or not tolerance.within(line.unit_cost, b.unit_cost):
            reasons.append(MatchReason.PRICE_OFF)
            break
    expected = with_tax(billed_total(invoice.lines), tax_rate)
    if not tolerance.within(expected, invoice.amount):
        reasons.append(MatchReason.AMOUNT_OFF)
    return reasons


def state_after_save(reasons: Sequence[MatchReason]) -> MatchState:
    """A saved invoice's state: matched, or flagged for a person (a change undoes a decision)."""
    return MatchState.FLAGGED if reasons else MatchState.MATCHED


def decide_problems(
    state: MatchState,
    *,
    accept: bool,
    entered_by: uuid.UUID | None,
    changed_by: uuid.UUID | None,
    actor: uuid.UUID,
) -> list[str]:
    """Why this person can't accept or dispute the invoice now (empty when they can).

    No self-approval on money (Haider 12-15): neither the person who entered the invoice nor
    the one who last changed it (who may have set what it bills) accepts it. Either may dispute.
    """
    if state != MatchState.FLAGGED:
        return ["invoice_not_flagged"]
    if accept and actor in {entered_by, changed_by}:
        return ["invoice_self_accept"]
    return []


def status_after(status: PoStatus, *, live_invoices: int) -> PoStatus:
    """Where invoices leave the order: received ↔ invoice received (PUR-011 AC1)."""
    if status == PoStatus.RECEIVED and live_invoices > 0:
        return PoStatus.INVOICE_RECEIVED
    if status == PoStatus.INVOICE_RECEIVED and live_invoices == 0:
        return PoStatus.RECEIVED
    return status


def invoiced_total(invoices: Iterable[Invoice]) -> Decimal:
    """What the order's live invoices bill together.

    Disputed ones are included: whether they are still owed is for payments (LATER).
    """
    return sum((i.amount for i in invoices), Decimal(0))
