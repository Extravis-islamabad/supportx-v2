"""Table variables in notifications (WP-047b S2b; REQ-CAT-010 AC2), lane B's seven conditions.

A TableValue shows as an escaped, mail-safe HTML table in the e-mail's HTML part, as "Column:
value" lines in its text part, and as a one-line "N rows" in the subject and the in-app text.
Capped (rows, columns, cell length), one level of nesting, right to left for Arabic and Urdu,
never logged, and no value can pose as a table's place.
"""

import uuid
from typing import Literal
from zoneinfo import ZoneInfo

import pytest
from structlog.testing import capture_logs

from app.modules.identity_access import NotifiablePerson
from app.modules.notifications.domain import templates
from app.modules.notifications.service import engine
from app.modules.notifications.service.engine import Message, compose
from app.shared.notifications.ports import (
    LabelRef,
    Localised,
    RecordAccess,
    RecordContext,
    TableValue,
)

Language = Literal["en", "ar", "ur"]
RECORD = uuid.uuid4()
HOSTILE = "<script>alert(1)</script> & \"quoted\" 'single'"
PEOPLE = TableValue(
    columns=(Localised({"en": "Name", "ar": "الاسم"}), "Access"),
    rows=(("Sara", LabelRef("history.yes")), (HOSTILE, None)),
)


def _template(code: str, part: str, language: str) -> str:
    del code, language
    return {
        "in_app": "Answers: {{ request.answers }}",
        "subject": "Request {{ request.answers }}",
        "body": "Here they are:\n\n{{ request.answers }}\n\nThanks",
    }[part]


@pytest.fixture(autouse=True)
def _templates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine, "_template", _template)


def _message(value: TableValue, language: Language = "en", extra: str = "x") -> Message:
    context = RecordContext(
        record_id=RECORD,
        display_id="SR-7",
        link=f"/service-requests/{RECORD}",
        variables={"request.answers": value, "record.title": extra},
        public_variables={},
        relatives={},
        conditions={},
    )
    return compose(
        "service_request.received",
        context=context,
        access=RecordAccess.FULL,
        person=NotifiablePerson("Sam", "sam@acme.example", language, None),
        language=language,
        zone=ZoneInfo("UTC"),
        origin=lambda _access: "https://acme.example/",
        offered=frozenset({"request.answers", "record.title"}),
    )


def _html(message: Message) -> str:
    return str(
        templates.html_body(
            engine._inline_tables(message),  # noqa: SLF001 - the mail's own step, tested
            link="https://acme.example/x",
            link_text="Open",
            colour="#123456",
            tables=engine._html_tables(message),  # noqa: SLF001 - as above
        )
    )


def test_every_surface_without_a_crash() -> None:
    """Condition 5: e-mail HTML and text; subject and in-app (and so push) as one line."""
    message = _message(PEOPLE)
    assert message.in_app == "Answers: 2 rows"
    assert message.email.subject == "Request 2 rows"
    text = engine._text_with_link(message, "Open")  # noqa: SLF001 - the text part
    assert "Name: Sara\nAccess: Yes" in text
    assert "sx-table" not in text
    html = _html(message)
    assert "<table" in html
    assert "sx-table" not in html


def test_cells_and_headers_are_escaped_and_labels_resolved() -> None:
    """Condition 1: no raw HTML from any cell; a label shows its words, never its key."""
    html = _html(_message(PEOPLE))
    assert "<script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; &#34;quoted&#34; &#39;single&#39;" in html
    assert "history.yes" not in html
    assert ">Yes<" in html
    hostile_header = TableValue(columns=("<b>x</b>",), rows=(("a",),))
    assert "<b>x</b>" not in _html(_message(hostile_header))


def test_rows_columns_and_cells_are_capped() -> None:
    """Condition 2: 50 rows and the rest in words; 20 columns; long cells cut with an ellipsis."""
    many = TableValue(columns=("N",), rows=tuple((str(n),) for n in range(53)))
    message = _message(many)
    html = _html(message)
    assert html.count("<tr>") == 1 + 50  # the header row and 50 rows
    assert "and 3 more rows, not shown here" in html
    assert "and 3 more rows, not shown here" in engine._text_with_link(message, "Open")  # noqa: SLF001
    wide = TableValue(columns=tuple(f"C{n}" for n in range(25)), rows=(tuple("v" * 25),))
    assert _html(_message(wide)).count("<th ") == 20
    long = TableValue(columns=("T",), rows=(("x" * 2000,),))
    table = engine.local_table(long, "en")
    cell = table.rows[0][0]
    assert isinstance(cell, str)
    assert len(cell) == templates.TABLE_CELL_MAX
    assert cell.endswith(templates.ELLIPSIS)


def test_one_level_of_nesting_only() -> None:
    """Condition 3: a table in a cell is laid out; a table inside that is refused."""
    inner = TableValue(columns=("Name",), rows=(("Sara",),))
    outer = TableValue(columns=("Question", "Answer"), rows=(("People", inner),))
    html = _html(_message(outer))
    assert html.count("<table") == 2
    with pytest.raises(ValueError, match="another table"):
        TableValue(columns=("Q",), rows=((outer,),))
    with pytest.raises(ValueError, match="one cell per column"):
        TableValue(columns=("A", "B"), rows=(("only one",),))


@pytest.mark.parametrize("language", ["ar", "ur"])
def test_right_to_left_and_mail_safe(language: Language) -> None:
    """Condition 4: the table's direction follows the language, each cell dir=auto, inline only."""
    html = _html(_message(PEOPLE, language))
    assert 'dir="rtl"' in html
    assert html.count('dir="auto"') >= 2 + 4  # every header and cell
    assert "class=" not in html
    assert "<style" not in html
    assert "<link" not in html
    if language == "ar":
        assert "الاسم" in html  # the header in the recipient's language


def test_english_is_left_to_right() -> None:
    assert 'dir="ltr"' in _html(_message(PEOPLE))


def test_a_value_cannot_pose_as_a_table() -> None:
    """A value holding the marker's text is cleaned, so it never becomes a table's place."""
    spoof = f"before {templates.marker(0)} after"
    cleaned = engine._no_marks(spoof)  # noqa: SLF001 - the step every value goes through
    assert cleaned is not None
    assert templates.MARK not in cleaned
    assert templates.marker(0) not in cleaned


def test_values_are_never_logged() -> None:
    """Condition 7: composing and laying out a message logs none of its values."""
    with capture_logs() as logs:
        message = _message(PEOPLE)
        _html(message)
        engine._text_with_link(message, "Open")  # noqa: SLF001
    assert "Sara" not in str(logs)
    assert "script" not in str(logs)


def test_a_total_cap_across_inner_tables() -> None:
    """Lane B's required change: nested tables never exceed the whole variable's caps."""
    inner = TableValue(
        columns=tuple(f"C{n}" for n in range(20)),
        rows=tuple(tuple("x" * 500 for _ in range(20)) for _ in range(50)),
    )
    outer = TableValue(columns=("Q", "A"), rows=tuple((f"q{n}", inner) for n in range(50)))
    message = _message(outer)
    html = _html(message)
    assert len(html) < 400_000  # 100,000 characters of cells, escaped and laid out
    table = engine.local_table(outer, "en")

    def cells(t: templates.LocalTable) -> int:
        return len(t.headers) + sum(
            cells(c) if isinstance(c, templates.LocalTable) else 1 for r in t.rows for c in r
        )

    assert cells(table) <= templates.TABLE_TOTAL_CELLS
    assert table.more_rows > 0  # said in words, never dropped silently
    assert "more rows, not shown here" in html
