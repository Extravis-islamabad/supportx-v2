"""Orders (WP-047b S4b; REQ-SR-013 AC2/AC3): progress counted from the requests, and closing."""

from app.modules.work_items.domain.lifecycle import StatusCategory as C
from app.modules.work_items.domain.orders import (
    MAX_ORDER_LINES,
    OrderPart,
    OrderStatus,
    part_of,
    progress,
    status_for,
)


def test_ac2_one_rejected_does_not_stop_the_others() -> None:
    counts = progress(
        [("in_progress", C.OPEN), ("awaiting_approval", C.PAUSED), ("rejected", C.CLOSED)]
    )
    assert counts[OrderPart.IN_PROGRESS] == 2
    assert counts[OrderPart.REJECTED] == 1
    assert counts[OrderPart.CLOSED] == 0  # rejected is its own part, not "closed"
    assert set(counts) == set(OrderPart)  # every part present, 0 when none


def test_each_status_counts_where_the_requester_expects() -> None:
    assert part_of("fulfilled", C.RESOLVED) is OrderPart.FULFILLED
    assert part_of("closed", C.CLOSED) is OrderPart.CLOSED
    assert part_of("canceled", C.CANCELED) is OrderPart.CANCELED
    assert part_of("new", C.OPEN) is OrderPart.IN_PROGRESS
    assert part_of("awaiting_requester", C.PAUSED) is OrderPart.IN_PROGRESS


def test_ac3_closes_when_the_last_request_is_closed_rejected_or_canceled() -> None:
    assert status_for([C.CLOSED, C.CLOSED, C.CANCELED]) is OrderStatus.CLOSED
    # Fulfilled is not yet closed: the order waits for the request to close.
    assert status_for([C.CLOSED, C.RESOLVED]) is OrderStatus.OPEN
    assert status_for([C.CLOSED, C.OPEN]) is OrderStatus.OPEN


def test_a_reopened_request_opens_the_order_again() -> None:
    assert status_for([C.CLOSED, C.CLOSED]) is OrderStatus.CLOSED
    assert status_for([C.CLOSED, C.OPEN]) is OrderStatus.OPEN  # one reopened


def test_an_order_with_no_requests_never_closes_on_nothing() -> None:
    assert status_for([]) is OrderStatus.OPEN


def test_the_line_limit_is_the_specs() -> None:
    # Spec 02 §limits: items in a cart or a bundle: 20.
    assert MAX_ORDER_LINES == 20
