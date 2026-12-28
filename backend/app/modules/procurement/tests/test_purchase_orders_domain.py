"""Purchase order rules (WP-065 B1): statuses, totals, submit and cancel checks. No I/O."""

import uuid
from decimal import Decimal

import pytest

from app.modules.procurement.domain import purchase_orders as rules
from app.modules.procurement.domain.purchase_orders import (
    Line,
    LineProduct,
    PoAction,
    PoLineKind,
    PoStatus,
)
from app.shared.domain import InvalidTransition


def test_the_mocks_order_totals_with_18_percent_sales_tax() -> None:
    """The bid's PO: 20 each of four items, PKR, 18 % sales tax."""
    lines = [
        Line(20, Decimal(350000)),
        Line(20, Decimal(65000)),
        Line(20, Decimal(52000)),
        Line(20, Decimal(27000)),
    ]
    found = rules.totals(lines, Decimal(18))
    assert found.subtotal == Decimal("9880000.00")
    assert found.tax == Decimal("1778400.00")
    assert found.total == Decimal("11658400.00")


def test_totals_round_half_up_to_the_cent_and_skip_lines_without_a_cost() -> None:
    lines = [Line(3, Decimal("0.35")), Line(1, None)]
    found = rules.totals(lines, Decimal("17.5"))
    assert found.subtotal == Decimal("1.05")
    assert found.tax == Decimal("0.18")  # 0.18375 → 0.18
    assert found.total == Decimal("1.23")
    assert rules.totals([], None).total == Decimal("0.00")
    assert rules.line_total(Line(2, None)) is None


def test_submit_needs_lines_every_cost_and_an_active_vendor() -> None:
    assert rules.submit_problems([], vendor_active=True) == ["purchase_order_no_lines"]
    assert rules.submit_problems([Line(1, None)], vendor_active=True) == [
        "purchase_order_line_cost_missing"
    ]
    assert rules.submit_problems([Line(1, Decimal(1))], vendor_active=False) == ["vendor_inactive"]
    assert rules.submit_problems([Line(1, Decimal(0))], vendor_active=True) == []


def test_statuses_move_only_by_their_actions() -> None:
    machine = rules.MACHINE
    assert machine.apply(PoStatus.DRAFT, PoAction.SUBMIT) == PoStatus.PENDING_APPROVAL
    assert machine.apply(PoStatus.PENDING_APPROVAL, PoAction.WITHDRAW) == PoStatus.DRAFT
    assert machine.apply(PoStatus.APPROVED, PoAction.MARK_ORDERED) == PoStatus.ORDERED
    assert machine.apply(PoStatus.PARTLY_RECEIVED, PoAction.CLOSE) == PoStatus.CLOSED
    assert machine.apply(PoStatus.ORDERED, PoAction.CANCEL) == PoStatus.CANCELED
    for closed in (PoStatus.CLOSED, PoStatus.CANCELED):
        assert not machine.actions_from(closed)
    with pytest.raises(InvalidTransition):
        machine.apply(PoStatus.DRAFT, PoAction.MARK_ORDERED)
    with pytest.raises(InvalidTransition):
        machine.apply(PoStatus.RECEIVED, PoAction.CANCEL)  # something arrived: close instead


def test_an_order_is_canceled_only_while_nothing_has_arrived() -> None:
    nothing = [Line(2, Decimal(1), 0)]
    some = [Line(2, Decimal(1), 1)]
    assert rules.cancel_problems(PoStatus.ORDERED, nothing) == []
    assert rules.cancel_problems(PoStatus.ORDERED, some) == ["purchase_order_partly_received"]


def test_receiving_moves_an_ordered_order_by_what_has_arrived() -> None:
    assert rules.received_status([Line(2, None, 0)]) == PoStatus.ORDERED
    assert rules.received_status([Line(2, None, 1), Line(1, None, 0)]) == (PoStatus.PARTLY_RECEIVED)
    assert rules.received_status([Line(2, None, 2), Line(1, None, 1)]) == PoStatus.RECEIVED


# --- PO-PRODUCT-CHECK: which products a save checks ---------------------------------------------

_P1, _P2 = uuid.uuid4(), uuid.uuid4()


def test_a_new_line_s_product_is_checked_and_a_line_without_one_is_not() -> None:
    asset = LineProduct(PoLineKind.ASSET, _P1)
    assert rules.product_to_check(asset, None) == asset
    assert rules.product_to_check(LineProduct(PoLineKind.ASSET, None), None) is None


def test_an_unchanged_product_on_an_existing_line_stays_unchecked() -> None:
    """As vendor_problem's `current`: since hidden or retired, it still saves."""
    saved = LineProduct(PoLineKind.SOFTWARE, _P1)
    assert rules.product_to_check(LineProduct(PoLineKind.SOFTWARE, _P1), saved) is None


def test_a_changed_product_or_kind_is_checked() -> None:
    saved = LineProduct(PoLineKind.ASSET, _P1)
    other = LineProduct(PoLineKind.ASSET, _P2)
    assert rules.product_to_check(other, saved) == other
    rekinded = LineProduct(PoLineKind.CONSUMABLE, _P1)  # the product must suit the new kind
    assert rules.product_to_check(rekinded, saved) == rekinded


def test_a_service_line_is_never_checked_but_naming_a_product_is_refused() -> None:
    service = LineProduct(PoLineKind.SERVICE, _P1)
    assert rules.product_to_check(service, None) is None
    assert rules.service_names_product(service, None)
    assert rules.service_names_product(service, LineProduct(PoLineKind.ASSET, _P1))
    assert not rules.service_names_product(service, service)  # already so: not this save's doing
    assert not rules.service_names_product(LineProduct(PoLineKind.SERVICE, None), None)
    assert not rules.service_names_product(LineProduct(PoLineKind.ASSET, _P1), None)


def test_products_are_grouped_per_kind_once_each_in_order() -> None:
    picks = [
        LineProduct(PoLineKind.ASSET, _P1),
        LineProduct(PoLineKind.SOFTWARE, _P2),
        LineProduct(PoLineKind.ASSET, _P2),
        LineProduct(PoLineKind.ASSET, _P1),
        LineProduct(PoLineKind.CONSUMABLE, None),
    ]
    assert rules.products_by_kind(picks) == {
        PoLineKind.ASSET: [_P1, _P2],
        PoLineKind.SOFTWARE: [_P2],
    }
    assert rules.products_by_kind([]) == {}
