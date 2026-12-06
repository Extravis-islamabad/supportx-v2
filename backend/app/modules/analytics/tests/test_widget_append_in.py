"""The "add a report to a dashboard" request (REQ-RPT-040): its title is never blank. No I/O."""

import pytest
from pydantic import ValidationError

from app.modules.analytics.api.dashboards import WidgetAppendIn


def test_a_title_of_spaces_is_refused_and_a_title_is_stripped() -> None:
    with pytest.raises(ValidationError):
        WidgetAppendIn.model_validate({"report_ref": "builtin:x", "title": "   "})
    given = WidgetAppendIn.model_validate({"report_ref": "builtin:x", "title": "  Open  "})
    assert (given.title, given.size) == ("Open", "m")
