"""Every report source's rows open the right records, or say they can't (lane B's find, 12-28).

The console's drill drawer once fell back to the incident list for any list it did not know, so a
CMDB or consumable-stock row opened incidents. Each source's `list_path` must now be one of:
a list the drawer opens with the row's filter (DrillDrawer.tsx `LISTS`, or "incidents"), a list
marked as never drilled (names.ts `NO_DRILL_LISTS`), or a source that drills by cell
(`drills_by_cell=True`: the report's own records). Read from the code, no database needed.
"""

import re
from datetime import UTC, datetime
from pathlib import Path

from app.modules.analytics.api.routes import ReportResultOut
from app.modules.analytics.service.runner import ReportResult
from app.modules.work_items.domain.types import TYPES

ROOT = Path(__file__).resolve().parents[2]
MODULES = ROOT / "backend" / "app" / "modules"
REPORTS = ROOT / "frontend" / "apps" / "console" / "src" / "pages" / "reports"

# A source's list path, as each source file writes it: a LIST_PATH constant or a literal.
_PATH = re.compile(r'(?:LIST_PATH\s*=\s*|list_path\s*=\s*)"([\w/-]+)"')


def _source_paths() -> dict[str, Path]:
    """Every literal list path in a module's reporting code, with its file."""
    found: dict[str, Path] = {}
    for path in MODULES.glob("*/service/*reporting*.py"):
        for match in _PATH.finditer(path.read_text(encoding="utf-8")):
            found[match.group(1)] = path
    return found


def _drawer_lists() -> set[str]:
    """The lists the drawer opens with a row's filter (its LISTS keys), and incidents."""
    text = (REPORTS / "DrillDrawer.tsx").read_text(encoding="utf-8")
    block = text.split("const LISTS", 1)[1].split("};", 1)[0]
    keys = re.findall(r"^\s+'?([\w/-]+)'?: \{ useRows", block, flags=re.MULTILINE)
    return {*keys, "incidents"}


def _no_drill_lists() -> set[str]:
    text = (REPORTS / "names.ts").read_text(encoding="utf-8")
    block = re.search(r"NO_DRILL_LISTS[^=]*=\s*new Set\(\[(.*?)\]\)", text, flags=re.DOTALL)
    assert block is not None, "names.ts no longer declares NO_DRILL_LISTS as a Set literal"
    return set(re.findall(r"'([\w/-]+)'", block.group(1)))


def test_the_reader_finds_the_known_sources() -> None:
    # A guard that reads nothing proves nothing: the sources known today must be found.
    paths = _source_paths()
    assert {"cmdb", "assets", "assets/consumables", "survey_results", "worklogs"} <= set(paths)
    assert {"changes", "service-requests"} <= _drawer_lists()


def test_every_source_drills_to_its_own_records_or_says_it_cannot() -> None:
    drawer, never = _drawer_lists(), _no_drill_lists()
    by_cell = {
        path
        for path, file in _source_paths().items()
        if "drills_by_cell=True" in file.read_text(encoding="utf-8")
    }
    wanted = {t.path for t in TYPES.values()} | set(_source_paths())
    missing = sorted(wanted - drawer - never - by_cell)
    assert not missing, (
        f"report sources whose rows have nowhere to open: {missing}. Add the list to "
        "DrillDrawer.tsx LISTS, to names.ts NO_DRILL_LISTS, or set drills_by_cell on the source."
    )


def test_a_source_that_drills_by_cell_says_so_with_no_cyclic_grouping() -> None:
    # Consumable stock's list takes no report filter: its rows must open the report's own
    # records by cell, even when grouped by an ordinary field (or not grouped at all).
    def result(*, by_cell: bool) -> ReportResultOut:
        return ReportResultOut.of(
            ReportResult(
                entity="asset_stock",
                list_path="assets/consumables",
                as_of=datetime.now(UTC),
                time_zone="UTC",
                groups=(),
                measures=(),
                rows=(),
                totals=(),
                truncated=False,
                drill_all=None,
                drills_by_cell=by_cell,
            )
        )

    assert result(by_cell=True).drill_by_cell is True
    assert result(by_cell=False).drill_by_cell is False
