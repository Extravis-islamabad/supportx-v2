"""A merge moves the duplicate's open loan and bookings (REQ-AST-052, R1): what moves, clashes.

No I/O: the pure decision in domain/batch.py.
"""

import uuid
from datetime import UTC, datetime, timedelta

from app.modules.assets.domain.batch import (
    MERGE_BOOKING_CLASH,
    MERGE_BOTH_ON_LOAN,
    MERGE_LOAN_CLASH,
    Hold,
    HoldKind,
    merge_hold_refusal,
    moving_counts,
    survivor_held_by_another,
)
from app.modules.assets.domain.loans import Period

DAY = datetime(2026, 12, 7, 9, tzinfo=UTC)


def _hold(kind: HoldKind, start_day: int, days: int) -> Hold:
    start = DAY + timedelta(days=start_day)
    return Hold(kind, uuid.uuid4(), Period(start, start + timedelta(days=days)))


def test_nothing_on_either_side_moves_nothing() -> None:
    assert merge_hold_refusal([], []) is None
    assert moving_counts([]) == {"loans": 0, "bookings": 0}


def test_an_open_loan_and_bookings_move_when_the_survivor_is_free() -> None:
    moving = [
        _hold(HoldKind.LOAN, 0, 3),
        _hold(HoldKind.BOOKING, 5, 2),
        _hold(HoldKind.BOOKING, 10, 1),
    ]
    later = _hold(HoldKind.BOOKING, 20, 2)  # the survivor's own booking, well after
    assert merge_hold_refusal(moving, [later]) is None
    assert moving_counts(moving) == {"loans": 1, "bookings": 2}


def test_both_lent_is_refused_whatever_the_dates() -> None:
    mine, theirs = _hold(HoldKind.LOAN, 0, 2), _hold(HoldKind.LOAN, 30, 2)
    found = merge_hold_refusal([mine], [theirs])
    assert found is not None
    assert (found.code, found.moving, found.held) == (MERGE_BOTH_ON_LOAN, mine, theirs)


def test_a_survivor_lent_does_not_refuse_a_duplicate_with_only_later_bookings() -> None:
    survivor_loan = _hold(HoldKind.LOAN, 0, 3)
    assert merge_hold_refusal([_hold(HoldKind.BOOKING, 3, 2)], [survivor_loan]) is None


def test_a_moving_booking_over_the_survivors_booking_names_that_booking() -> None:
    moving = [_hold(HoldKind.BOOKING, 0, 2), _hold(HoldKind.BOOKING, 10, 2)]
    clash = _hold(HoldKind.BOOKING, 11, 1)
    found = merge_hold_refusal(moving, [_hold(HoldKind.BOOKING, 3, 1), clash])
    assert found is not None
    assert (found.code, found.moving, found.held) == (MERGE_BOOKING_CLASH, moving[1], clash)


def test_a_moving_loan_over_the_survivors_booking_is_a_booking_clash() -> None:
    loan = _hold(HoldKind.LOAN, 0, 5)
    booking = _hold(HoldKind.BOOKING, 4, 3)
    found = merge_hold_refusal([loan], [booking])
    assert found is not None
    assert (found.code, found.held) == (MERGE_BOOKING_CLASH, booking)


def test_a_moving_booking_over_the_survivors_open_loan_is_a_loan_clash() -> None:
    loan = _hold(HoldKind.LOAN, 0, 5)
    booking = _hold(HoldKind.BOOKING, 2, 1)
    found = merge_hold_refusal([booking], [loan])
    assert found is not None
    assert (found.code, found.held) == (MERGE_LOAN_CLASH, loan)


def test_touching_ends_do_not_clash() -> None:
    assert (
        merge_hold_refusal([_hold(HoldKind.BOOKING, 0, 2)], [_hold(HoldKind.BOOKING, 2, 2)]) is None
    )


def test_the_earliest_of_the_survivors_holds_in_the_way_is_named() -> None:
    moving = [_hold(HoldKind.BOOKING, 0, 10)]
    late, early = _hold(HoldKind.BOOKING, 6, 1), _hold(HoldKind.BOOKING, 1, 1)
    found = merge_hold_refusal(moving, [late, early])
    assert found is not None
    assert found.held == early


def test_the_survivor_held_by_someone_else_refuses_but_the_same_borrower_does_not() -> None:
    borrower, other, department = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    lent_to = ("user", borrower)
    assert survivor_held_by_another(None, lent_to) is False  # held by no one
    assert survivor_held_by_another(("user", borrower), lent_to) is False  # the same person
    assert survivor_held_by_another(("user", other), lent_to) is True
    assert survivor_held_by_another(("department", department), lent_to) is True
    assert survivor_held_by_another(("asset", other), lent_to) is True  # fitted elsewhere
    # Lent to a department: that department holding it already is fine.
    assert survivor_held_by_another(("department", department), ("department", department)) is False
    # No loan moves: whoever holds the survivor keeps it.
    assert survivor_held_by_another(("user", other), None) is False
