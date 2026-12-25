"""Receiving's rules, pure (WP-065 B3-1): what a delivery may take in, and why not."""

import uuid

from app.modules.procurement.domain import receiving
from app.modules.procurement.domain.purchase_orders import PoLineKind, PoStatus

LAPTOPS, OFFICE, UNTITLED = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
LINES = {
    LAPTOPS: receiving.OrderLine(PoLineKind.ASSET, quantity=20, received=15, has_title=True),
    OFFICE: receiving.OrderLine(PoLineKind.SOFTWARE, quantity=50, received=0, has_title=True),
    UNTITLED: receiving.OrderLine(PoLineKind.SOFTWARE, quantity=5, received=0, has_title=False),
}


def _codes(taken: list[receiving.Taken]) -> list[tuple[str, str]]:
    return [(where, code) for where, code, _ in receiving.problems(LINES, taken)]


def test_only_an_ordered_or_partly_received_order_takes_deliveries() -> None:
    allowed = {s for s in PoStatus if receiving.receivable(s)}
    assert allowed == {PoStatus.ORDERED, PoStatus.PARTLY_RECEIVED}


def test_a_delivery_within_what_is_open_passes() -> None:
    taken = [
        receiving.Taken(LAPTOPS, 5, ("SN-1", "SN-2")),  # exactly the 5 still open
        receiving.Taken(OFFICE, 50),
    ]
    assert receiving.problems(LINES, taken) == []


def test_never_past_what_is_open_and_the_open_count_is_said() -> None:
    found = receiving.problems(LINES, [receiving.Taken(LAPTOPS, 6)])
    assert found == [("lines.0.quantity", "receive_more_than_open", {"open": 5})]


def test_nothing_taken_a_zero_a_repeated_line_or_another_orders_line_is_refused() -> None:
    assert _codes([]) == [("lines", "receipt_no_lines")]
    assert _codes([receiving.Taken(LAPTOPS, 0)]) == [("lines.0.quantity", "out_of_range")]
    twice = [receiving.Taken(OFFICE, 1), receiving.Taken(OFFICE, 1)]
    assert _codes(twice) == [("lines.1.line_id", "unknown_value")]
    assert _codes([receiving.Taken(uuid.uuid4(), 1)]) == [("lines.0.line_id", "unknown_value")]


def test_a_software_line_needs_its_title() -> None:
    found = _codes([receiving.Taken(UNTITLED, 1)])
    assert found == [("lines.0.line_id", "software_licence_line_no_title")]


def test_serials_one_per_unit_short_and_never_twice_in_a_receipt() -> None:
    too_many = [receiving.Taken(LAPTOPS, 1, ("A", "B"))]
    assert _codes(too_many) == [("lines.0.serials", "receipt_serials_more_than_units")]
    long = [receiving.Taken(LAPTOPS, 1, ("X" * 101,))]
    assert _codes(long) == [("lines.0.serials", "value_too_long")]
    repeated = [receiving.Taken(LAPTOPS, 2, ("sn-9", "SN-9"))]  # case aside
    assert _codes(repeated) == [("lines.0.serials", "receipt_serial_repeated")]


def test_serials_are_trimmed_and_empty_ones_dropped() -> None:
    assert receiving.clean_serials(["  SN 1 ", "", "   ", "SN\t2"]) == ("SN 1", "SN 2")


def test_only_a_product_line_makes_records() -> None:
    """VMQA-62: a free-text line is counted only; the screens warn before Receive."""
    product = uuid.uuid4()
    assert receiving.makes_records(PoLineKind.ASSET, product)
    assert receiving.makes_records(PoLineKind.SOFTWARE, product)
    assert receiving.makes_records(PoLineKind.CONSUMABLE, product)
    assert not receiving.makes_records(PoLineKind.ASSET, None)
    assert not receiving.makes_records(PoLineKind.CONSUMABLE, None)
    assert not receiving.makes_records(PoLineKind.SERVICE, product)
