"""An empty group in a report's files reads as on screen (BID-055, lane C's #1131 note).

Exports, the printable page and scheduled e-mails name groups on the server (naming.py). An
asset with no department or cost centre reads "No department" / "No cost centre" there too, as
the console's names.ts does; any other field's empty group stays "Not set".
"""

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
    """names.ts holds the same two keys; keep them in step."""
    assert NOT_SET_BY_FIELD == {
        "department_id": "reports.not_set_department",
        "cost_centre_id": "reports.not_set_cost_centre",
    }
