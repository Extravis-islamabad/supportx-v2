"""D-192: which changes after submission send a request back for approval, and from where."""

import uuid
from collections.abc import Sequence
from types import SimpleNamespace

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


def _stage(
    condition: dict[str, object] | None = None,
    approvers: Sequence[tuple[str, str | None]] = (),
    rules: Sequence[dict[str, object]] = (),
) -> SimpleNamespace:
    """A snapshot stage stand-in: only what the restart rule reads."""
    return SimpleNamespace(
        condition=condition,
        auto_rules=tuple(SimpleNamespace(condition=c) for c in rules),
        approvers=tuple(SimpleNamespace(kind=k, question_key=q) for k, q in approvers),
    )


def test_a_price_moving_change_opens_at_stage_1_even_when_only_stage_3_reads_cost() -> None:
    from app.modules.work_items.domain.delegations import Material, first_affected_stage  # noqa: PLC0415

    stages = [
        _stage(approvers=[("person", None)]),
        _stage(approvers=[("group", None)]),
        _stage(condition={"field": "estimated_cost", "op": "gt", "value": 100}),
    ]
    assert first_affected_stage(stages, Material(("ram",), price_moving=True)) == 1


def test_a_marked_answer_opens_at_the_first_stage_that_reads_it() -> None:
    from app.modules.work_items.domain.delegations import Material, first_affected_stage  # noqa: PLC0415

    stages = [
        _stage(approvers=[("person", None)]),
        _stage(condition={"field": "model", "op": "eq", "value": "pro"}),
        _stage(approvers=[("person_answer", "model")]),
    ]
    assert first_affected_stage(stages, Material(("model",), price_moving=False)) == 2
    assert (
        first_affected_stage(stages, Material(("colour",), price_moving=False)) == 1
    )  # nobody reads it
    person = [
        _stage(approvers=[("person", None)]),
        _stage(approvers=[("requested_for_manager", None)]),
    ]
    assert first_affected_stage(person, Material((REQUESTED_FOR,), price_moving=False)) == 2
    unknown = [_stage(approvers=[("person", None)]), _stage(approvers=[("someone_new", None)])]
    assert first_affected_stage(unknown, Material(("model",), price_moving=False)) == 1
