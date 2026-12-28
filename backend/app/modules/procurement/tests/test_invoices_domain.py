"""Invoices and the three-way match, pure (WP-065 B5; PUR-011, PUR-012)."""

import uuid
from datetime import date
from decimal import Decimal

from app.modules.procurement.domain import invoices as inv
from app.modules.procurement.domain.invoices import Billed, Invoice, MatchReason, MatchState
from app.modules.procurement.domain.purchase_orders import MACHINE, PoAction, PoStatus

LAPTOPS, DOCKS = uuid.uuid4(), uuid.uuid4()
LINES = {
    LAPTOPS: inv.OrderLine(LAPTOPS, quantity=5, received=2, unit_cost=Decimal("1000.00")),
    DOCKS: inv.OrderLine(DOCKS, quantity=5, received=5, unit_cost=Decimal("200.00")),
}
EXACT = inv.Tolerance()


def _invoice(*lines: Billed, amount: str | None = None) -> Invoice:
    total = inv.billed_total(lines)
    return Invoice(uuid.uuid4(), Decimal(amount) if amount is not None else total, lines)


def _match(
    invoice: Invoice,
    others: tuple[Invoice, ...] = (),
    tolerance: inv.Tolerance = EXACT,
    tax: Decimal | None = None,
) -> list[MatchReason]:
    return inv.match(invoice, others=others, order_lines=LINES, tax_rate=tax, tolerance=tolerance)


def test_billing_what_was_received_at_the_ordered_price_matches() -> None:
    invoice = _invoice(Billed(LAPTOPS, 2, Decimal(1000)), Billed(DOCKS, 5, Decimal(200)))
    assert _match(invoice) == []
    assert inv.state_after_save([]) is MatchState.MATCHED


def test_three_billed_where_two_were_received_is_flagged() -> None:  # PUR-012 AC1
    invoice = _invoice(Billed(LAPTOPS, 3, Decimal(1000)))
    assert _match(invoice) == [MatchReason.OVER_INVOICED]
    assert inv.state_after_save([MatchReason.OVER_INVOICED]) is MatchState.FLAGGED


def test_the_invoice_that_tips_a_line_over_is_flagged_counting_the_others() -> None:
    first = _invoice(Billed(LAPTOPS, 2, Decimal(1000)))
    second = _invoice(Billed(LAPTOPS, 1, Decimal(1000)))
    assert _match(first, others=(first,)) == []  # itself among the others is not counted twice
    assert _match(second, others=(first, second)) == [MatchReason.OVER_INVOICED]


def test_a_price_off_the_order_is_flagged_unless_within_the_tolerance() -> None:
    invoice = _invoice(Billed(DOCKS, 5, Decimal("204.00")))  # 2% over
    assert _match(invoice) == [MatchReason.PRICE_OFF]
    assert _match(invoice, tolerance=inv.Tolerance(percent=Decimal(2))) == []
    assert _match(invoice, tolerance=inv.Tolerance(amount=Decimal(4))) == []
    assert _match(invoice, tolerance=inv.Tolerance(percent=Decimal("1.99"))) == [
        MatchReason.PRICE_OFF
    ]


def test_an_amount_apart_from_its_lines_and_the_orders_tax_is_flagged() -> None:
    lines = (Billed(DOCKS, 5, Decimal(200)),)
    assert _match(_invoice(*lines, amount="1000.00")) == []
    assert _match(_invoice(*lines, amount="1050.00"), tax=Decimal(5)) == []  # 5% sales tax
    assert _match(_invoice(*lines, amount="1000.00"), tax=Decimal(5)) == [MatchReason.AMOUNT_OFF]
    assert _match(_invoice(*lines, amount="1000.01")) == [MatchReason.AMOUNT_OFF]
    near = inv.Tolerance(amount=Decimal("0.01"))
    assert _match(_invoice(*lines, amount="1000.01"), tolerance=near) == []


def test_every_reason_is_said_once() -> None:
    invoice = _invoice(
        Billed(LAPTOPS, 3, Decimal(1100)), Billed(DOCKS, 6, Decimal(250)), amount="1.00"
    )
    assert _match(invoice) == [
        MatchReason.OVER_INVOICED,
        MatchReason.PRICE_OFF,
        MatchReason.AMOUNT_OFF,
    ]


def test_input_problems_refuse_a_line_from_elsewhere_twice_or_out_of_range() -> None:
    stranger = uuid.uuid4()
    found = inv.input_problems(
        number=" ",
        received_on=date(2027, 1, 10),
        due_on=date(2027, 1, 9),
        amount=Decimal(-1),
        lines=[
            Billed(stranger, 1, Decimal(1)),
            Billed(DOCKS, 0, Decimal(1)),
            Billed(DOCKS, 1, Decimal(-1)),
        ],
        order_lines=LINES,
    )
    assert [(where, code) for where, code, _ in found] == [
        ("number", "required"),
        ("due_on", "invoice_due_before_received"),
        ("amount", "out_of_range"),
        ("lines.0.line_id", "invoice_line_not_on_order"),
        ("lines.1.quantity", "out_of_range"),
        ("lines.2.line_id", "invoice_line_twice"),
        ("lines.2.unit_cost", "out_of_range"),
    ]
    none = inv.input_problems(
        number="INV-1",
        received_on=date(2027, 1, 10),
        due_on=None,
        amount=Decimal(0),
        lines=[],
        order_lines=LINES,
    )
    assert [code for _, code, _ in none] == ["invoice_no_lines"]


def test_nobody_accepts_an_invoice_they_entered_or_last_changed_but_may_dispute_it() -> None:
    clerk, editor, finance = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    def refused(
        state: MatchState, actor: uuid.UUID, *, accept: bool = True, changed: uuid.UUID = clerk
    ) -> list[str]:
        return inv.decide_problems(
            state, accept=accept, entered_by=clerk, changed_by=changed, actor=actor
        )

    flagged = MatchState.FLAGGED
    assert refused(flagged, clerk) == ["invoice_self_accept"]
    assert refused(flagged, clerk, accept=False) == []
    assert refused(flagged, finance) == []
    # The editor changed what it bills after the clerk entered it: no accepting it either.
    assert refused(flagged, editor, changed=editor) == ["invoice_self_accept"]
    assert refused(flagged, clerk, changed=editor) == ["invoice_self_accept"]
    assert refused(flagged, editor, accept=False, changed=editor) == []
    for state in (MatchState.MATCHED, MatchState.ACCEPTED, MatchState.DISPUTED):
        assert refused(state, finance) == ["invoice_not_flagged"]


def test_a_received_order_moves_to_invoice_received_and_back() -> None:  # PUR-011 AC1
    assert inv.status_after(PoStatus.RECEIVED, live_invoices=1) is PoStatus.INVOICE_RECEIVED
    assert inv.status_after(PoStatus.INVOICE_RECEIVED, live_invoices=0) is PoStatus.RECEIVED
    assert inv.status_after(PoStatus.PARTLY_RECEIVED, live_invoices=1) is PoStatus.PARTLY_RECEIVED
    assert inv.status_after(PoStatus.CLOSED, live_invoices=0) is PoStatus.CLOSED


def test_only_an_order_with_goods_in_takes_invoices_and_invoice_received_closes() -> None:
    assert {
        PoStatus.PARTLY_RECEIVED,
        PoStatus.RECEIVED,
        PoStatus.INVOICE_RECEIVED,
        PoStatus.CLOSED,
    } == inv.INVOICEABLE
    assert MACHINE.apply(PoStatus.INVOICE_RECEIVED, PoAction.CLOSE) == PoStatus.CLOSED


def test_the_invoiced_total_adds_every_live_invoice() -> None:
    a = _invoice(Billed(DOCKS, 2, Decimal(200)))
    b = _invoice(Billed(DOCKS, 1, Decimal(200)), amount="210.00")
    assert inv.invoiced_total([a, b]) == Decimal("610.00")
