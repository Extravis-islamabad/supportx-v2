"""The cart's kept draft (WP-047b S4b-2), lane A's conditions a, c and d. Pure, no I/O."""

import json
import uuid
from typing import Any

import pytest

from app.modules.work_items.domain import drafts as rules

ITEM = str(uuid.uuid4())


def _line(**over: Any) -> dict[str, Any]:  # noqa: ANN401 - JSON
    return {"catalog_item_id": ITEM, "answers": {"model": "air"}, "quantity": 1, **over}


def _refused(values: Any) -> str:  # noqa: ANN401 - JSON
    with pytest.raises(rules.DraftRefused) as refused:
        rules.checked_for(rules.CART, values)
    return refused.value.code


def test_a_cart_of_lines_with_tables_is_kept_as_sent() -> None:
    table = [{"name": "Sara", "laptop": "pro"}, {"name": "Omar", "laptop": "air"}]
    values = {"lines": [_line(), _line(answers={"people": table}, quantity=None, subject="Team")]}
    assert json.loads(rules.checked_for(rules.CART, values)) == values


def test_the_cart_is_its_own_form_and_incident_drafts_are_unchanged() -> None:
    assert rules.form_type("cart") == "service_request"
    assert rules.form_type("incident-new") == "incident"
    # An incident draft still refuses nested values; the cart shape is the cart's alone.
    with pytest.raises(rules.DraftRefused):
        rules.checked_for("incident-new", {"lines": [_line()]})


def test_a_file_word_is_refused_in_keys_at_every_level() -> None:
    """Condition a: line keys, answer keys and table-row keys."""
    assert _refused({"lines": [_line(attachment=["x"])]}) == rules.NOT_VALUES
    assert _refused({"lines": [_line(answers={"File_1": "x"})]}) == rules.NOT_VALUES
    rows = [{"name": "Sara", "scan_file": "x"}]
    assert _refused({"lines": [_line(answers={"people": rows})]}) == rules.NOT_VALUES


def test_one_key_budget_counts_every_key_of_the_whole_cart() -> None:
    """Condition c: not per table: 20 lines of tables under 64 KB can't pass by depth."""
    rows = [{f"c{i}": 1 for i in range(4)} for _ in range(10)]  # 40 keys of cells per line
    lines = [_line(answers={"t": rows}) for _ in range(4)]  # 4 * (3 + 1 + 40) = 176 keys
    assert rules.checked_for(rules.CART, {"lines": lines})
    many = [_line(answers={"t": rows}) for _ in range(rules.CART_LINES_MAX)]
    assert _refused({"lines": many}) == rules.NOT_VALUES  # over MAX_KEYS in all


@pytest.mark.parametrize(
    "line",
    [
        {"catalog_item_id": "not-a-uuid", "answers": {}},
        {"catalog_item_id": 7, "answers": {}},
        {"catalog_item_id": ITEM, "answers": []},
        {"catalog_item_id": ITEM, "answers": {}, "quantity": "2"},
        {"catalog_item_id": ITEM, "answers": {}, "quantity": True},
        {"catalog_item_id": ITEM, "answers": {}, "subject": 5},
        {"catalog_item_id": ITEM, "answers": {}, "colour": "red"},
        {"answers": {}},
    ],
)
def test_the_four_line_keys_are_typed_and_nothing_else_is_kept(line: dict[str, Any]) -> None:
    """Condition d."""
    assert _refused({"lines": [line]}) == rules.NOT_VALUES


def test_at_most_twenty_lines_and_only_lines() -> None:
    assert _refused({"lines": [_line()] * (rules.CART_LINES_MAX + 1)}) == rules.NOT_VALUES
    assert _refused({"lines": [], "extra": 1}) == rules.NOT_VALUES
    assert _refused([_line()]) == rules.NOT_VALUES
