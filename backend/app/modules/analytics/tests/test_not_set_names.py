"""An empty group in a report's files reads as on screen (BID-055, lane C's #1131 note).

Exports, the printable page and scheduled e-mails name groups on the server (naming.py). An
asset with no department or cost centre reads "No department" / "No cost centre" there too, as
the console's names.ts does; any other field's empty group stays "Not set".
"""

import re
from pathlib import Path
from typing import Any, cast

import pytest

from app.modules.analytics.service.naming import NOT_SET_BY_FIELD, Namer
from app.shared.labels import plain_label
from app.shared.reporting import Dimension, DimensionKind

REFERENCE = Dimension(DimensionKind.REFERENCE, reference="department")


def _namer(language: str) -> Namer:
    return Namer(cast("Any", None), "asset", language)  # Any: no session, nothing is looked up


@pytest.mark.parametrize("language", ["en", "ar", "ur"])
@pytest.mark.parametrize(
    ("field", "key"),
    [
        ("department_id", "reports.not_set_department"),
        ("cost_centre_id", "reports.not_set_cost_centre"),
    ],
)
def test_an_empty_department_or_cost_centre_is_named_in_its_own_words(
    language: str, field: str, key: str
) -> None:
    named = _namer(language).name(field, REFERENCE, None, None)
    assert named == plain_label(key, language)
    assert named != plain_label("reports.not_set", language)
    assert named != key  # a label, never the key itself


def test_any_other_empty_group_stays_not_set() -> None:
    assert _namer("en").name("site_id", REFERENCE, None, None) == plain_label(
        "reports.not_set", "en"
    )


def test_the_map_matches_the_console() -> None:
    """names.ts holds the same map: read from the file, so either side drifting fails here."""
    names_ts = Path(__file__).resolve().parents[5] / (
        "frontend/apps/console/src/pages/reports/names.ts"
    )
    body = re.search(r"NOT_SET_BY_FIELD[^=]*=\s*\{(.*?)\};", names_ts.read_text(), re.DOTALL)
    assert body is not None, "NOT_SET_BY_FIELD is no longer in names.ts"
    console = dict(re.findall(r"(\w+):\s*'([^']+)'", body.group(1)))
    assert console == NOT_SET_BY_FIELD
