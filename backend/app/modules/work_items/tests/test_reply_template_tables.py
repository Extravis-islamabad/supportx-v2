"""Reply templates show a table variable as its one line (WP-047b S2b; lane B's condition 5)."""

from app.modules.work_items.service import text_templates
from app.shared.notifications.ports import TableValue


def test_a_table_is_its_row_count() -> None:
    table = TableValue(columns=("Name",), rows=(("Sara",), ("Ali",)))
    assert text_templates._localise(table, "en") == "2 rows"  # noqa: SLF001 - the renderer's step
