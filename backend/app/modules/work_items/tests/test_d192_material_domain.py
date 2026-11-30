"""D-192: which changes after submission send a request back for approval, and from where."""

import uuid

from app.modules.work_items.domain.delegations import QUANTITY, REQUESTED_FOR, material


def test_a_note_or_a_phone_is_never_material() -> None:
    found = material({"phone": "1", "note": "a"}, {"phone": "2", "note": "b"}, [], [])
    assert found.keys == ()
    assert not found.price_moving


def test_a_marked_answer_is_material_but_moves_no_price() -> None:
    found = material({"model": "air"}, {"model": "pro"}, ["model"], [])
    assert (found.keys, found.price_moving) == (("model",), False)


def test_a_priced_answer_and_the_quantity_always_count_and_move_the_price() -> None:
    priced = material({"ram": "8"}, {"ram": "16"}, [], ["ram"])
    assert (priced.keys, priced.price_moving) == (("ram",), True)
    more = material({}, {}, [], [], quantity=(1, 3))
    assert (more.keys, more.price_moving) == ((QUANTITY,), True)


def test_the_requested_for_person_always_counts_without_moving_the_price() -> None:
    found = material({}, {}, [], [], requested_for=(uuid.uuid4(), uuid.uuid4()))
    assert (found.keys, found.price_moving) == ((REQUESTED_FOR,), False)
