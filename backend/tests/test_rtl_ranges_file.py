"""A fresh `make labels-json` leaves the committed RTL ranges file unchanged (LBL-TOOL-1).

test_label_isolation.py checks the ranges match Python's Unicode data; this checks the generator
writes them in the committed (Prettier) layout, so running it never produces a layout-only diff.
"""

from pathlib import Path

from tooling.rtl_ranges import document, render

COMMITTED = Path(__file__).parents[2] / "frontend/packages/labels/src/rtl-ranges.json"


def test_a_fresh_run_writes_the_committed_file_byte_for_byte() -> None:
    assert render(document()) == COMMITTED.read_text(encoding="utf-8")
