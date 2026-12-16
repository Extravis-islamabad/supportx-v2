"""Kept drafts of unsent create forms (WP-046a S5c; REQ-INC-019). Pure, no I/O.

Lane B's conditions shape the rules here:

1. Only the forms named in `FORMS` keep a server draft; any other key is refused (422), so no
   client can make up keys and rows.
2. A draft is at most `BODY_MAX` bytes of values, checked before sealing.
3. A draft holds form values only: text, numbers, yes/no, and lists of those. Nothing that names
   a file. What it holds is never trusted input: restored into the form, it is checked again by
   the record's own create when the person sends it.
"""

import json
import uuid
from datetime import timedelta
from typing import Any

# form key -> the work item type it makes. `cart` (WP-047b S4b-2): the portal cart, the lines of
# one order of several catalogue items, kept for its owner until they submit or it expires.
FORMS: dict[str, str] = {"incident-new": "incident", "cart": "service_request"}
CART = "cart"
CART_LINES_MAX = 20  # spec 02 §limits: items in a cart or a bundle (as an order's lines)
_LINE_KEYS = frozenset({"catalog_item_id", "answers", "quantity", "subject"})
BODY_MAX = 64 * 1024
KEPT_FOR = timedelta(days=30)
MAX_KEYS = 200
_FILE_WORDS = frozenset({"file", "attachment"})


class DraftRefused(ValueError):
    """Values a draft may not hold; the code is the field problem."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


NOT_VALUES = "draft_not_values"
TOO_LARGE = "draft_too_large"
# The field codes a refused draft gives (labels: errors.field.*; checked in test_domain).
FIELD_PROBLEMS = frozenset({TOO_LARGE, NOT_VALUES})


def _plain(value: Any) -> bool:  # noqa: ANN401 - JSON
    if value is None or isinstance(value, bool | int | float | str):
        return True
    if isinstance(value, list):
        return all(item is None or isinstance(item, bool | int | float | str) for item in value)
    if isinstance(value, dict):  # custom field values: one level of plain values
        return all(isinstance(k, str) and _plain_scalar_or_list(v) for k, v in value.items())
    return False


def _plain_scalar_or_list(value: Any) -> bool:  # noqa: ANN401 - JSON
    if isinstance(value, list):
        return all(item is None or isinstance(item, bool | int | float | str) for item in value)
    return value is None or isinstance(value, bool | int | float | str)


def checked(values: Any) -> str:  # noqa: ANN401 - the request's JSON
    """The values as the JSON text to seal; DraftRefused when they are not plain form values."""
    if not isinstance(values, dict) or len(values) > MAX_KEYS:
        raise DraftRefused(NOT_VALUES)
    for key, value in values.items():
        if not isinstance(key, str) or any(word in key.lower() for word in _FILE_WORDS):
            raise DraftRefused(NOT_VALUES)
        if not _plain(value):
            raise DraftRefused(NOT_VALUES)
    text = json.dumps(values, ensure_ascii=False, separators=(",", ":"))
    if len(text.encode("utf-8")) > BODY_MAX:
        raise DraftRefused(TOO_LARGE)
    return text


def _cart_value(value: Any, budget: list[int]) -> bool:  # noqa: ANN401 - JSON
    """A cart answer: a plain value, a list of plain values, or table rows of plain values.

    Every key at every level is counted against the cart's one budget (lane A's condition c)
    and refused when it names a file (condition a).
    """
    if _plain_scalar_or_list(value):
        return True
    if not isinstance(value, list):
        return False
    for row in value:  # a table answer: rows of plain cells
        if not isinstance(row, dict) or not _cart_keys(row, budget):
            return False
        if not all(_plain_scalar_or_list(cell) for cell in row.values()):
            return False
    return True


def _cart_keys(mapping: dict[Any, Any], budget: list[int]) -> bool:
    budget[0] -= len(mapping)
    if budget[0] < 0:
        return False
    return all(
        isinstance(k, str) and not any(word in k.lower() for word in _FILE_WORDS) for k in mapping
    )


def _whole(value: Any) -> bool:  # noqa: ANN401 - JSON
    return isinstance(value, int) and not isinstance(value, bool)


def _uuid_text(value: Any) -> bool:  # noqa: ANN401 - JSON
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value.lower()
    except ValueError:
        return False


def cart_checked(values: Any) -> str:  # noqa: ANN401 - the request's JSON
    """A cart's lines as the JSON text to seal (WP-047b S4b-2; lane A's conditions a, c, d).

    `{"lines": [{catalog_item_id, answers, quantity, subject}, ...]}`, at most 20 lines. Each line
    has only those keys, typed: a UUID string, a dict, an int or null, a string or null (d).
    File words are refused in keys at every level: lines, answers and table rows (a). One budget
    of MAX_KEYS counts every key of the whole cart (c), and the same BODY_MAX caps its size. What
    it holds is never trusted: submitting raises each line through create's own checks. Answers
    to attachment questions never get here (the service strips them before sealing).
    """
    if not isinstance(values, dict) or set(values) != {"lines"}:
        raise DraftRefused(NOT_VALUES)
    lines = values["lines"]
    if not isinstance(lines, list) or len(lines) > CART_LINES_MAX:
        raise DraftRefused(NOT_VALUES)
    budget = [MAX_KEYS]
    for line in lines:
        if (
            not isinstance(line, dict)
            or not set(line) <= _LINE_KEYS
            or "catalog_item_id" not in line
        ):
            raise DraftRefused(NOT_VALUES)
        answers = line.get("answers", {})
        quantity = line.get("quantity")
        subject = line.get("subject")
        if (
            not _uuid_text(line["catalog_item_id"])
            or not isinstance(answers, dict)
            or not (
                quantity is None or (isinstance(quantity, int) and not isinstance(quantity, bool))
            )
            or not (subject is None or isinstance(subject, str))
            or not _cart_keys(line, budget)
            or not _cart_keys(answers, budget)
            or not all(_cart_value(v, budget) for v in answers.values())
        ):
            raise DraftRefused(NOT_VALUES)
    text = json.dumps(values, ensure_ascii=False, separators=(",", ":"))
    if len(text.encode("utf-8")) > BODY_MAX:
        raise DraftRefused(TOO_LARGE)
    return text


def checked_for(form_key: str, values: Any) -> str:  # noqa: ANN401 - the request's JSON
    """The values of `form_key`'s draft as the JSON text to seal (the cart has its own shape)."""
    return cart_checked(values) if form_key == CART else checked(values)


def form_type(form_key: str) -> str | None:
    """The work item type a known form makes, or None for a key that keeps no draft."""
    return FORMS.get(form_key)
