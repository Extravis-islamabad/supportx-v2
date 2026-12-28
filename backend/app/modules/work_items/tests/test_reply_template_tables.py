"""Reply templates show a table variable as its one line (WP-047b S2b; lane B's condition 5).

And a calendar day written out, a due phrase with its plural form (lane B's 12-24 notes).
"""

from datetime import date

from app.modules.work_items.service import text_templates
from app.shared.labels import strip_isolates
from app.shared.notifications.ports import TableValue, days_value


def test_a_table_is_its_row_count() -> None:
    table = TableValue(columns=("Name",), rows=(("Sara",), ("Ali",)))
    assert text_templates._localise(table, "en") == "2 rows"  # noqa: SLF001 - the renderer's step


def test_a_day_is_written_out_and_a_count_takes_its_plural() -> None:
    localise = text_templates._localise  # noqa: SLF001 - the renderer's step
    assert localise(date(2026, 12, 31), "ar") == "31 ديسمبر 2026"
    assert strip_isolates(localise(days_value(1), "en") or "") == "in 1 day"
    assert strip_isolates(localise(days_value(3), "ar") or "") == "بعد 3 أيام"
