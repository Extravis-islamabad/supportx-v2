"""A preview's missing-value marks (WP-056 S2b, REQ-NTF-012 AC3; lane C's #842 review)."""

from app.modules.notifications.service.engine import _mark_missing

MARK = "\u2064"


def test_empty_offered_values_are_marked_and_a_pasted_mark_is_removed() -> None:
    values: dict[str, str | None] = {
        "record.title": f"Printer {MARK}down",  # someone pasted the mark into the record
        "assignee.name": None,
        "requester.name": "",
    }
    _mark_missing(values, frozenset(values), MARK)
    assert values == {
        "record.title": "Printer down",
        "assignee.name": f"{MARK}assignee.name{MARK}",
        "requester.name": f"{MARK}requester.name{MARK}",
    }


def test_a_real_send_marks_nothing() -> None:
    values: dict[str, str | None] = {"assignee.name": None}
    _mark_missing(values, frozenset(values), None)
    assert values == {"assignee.name": None}
