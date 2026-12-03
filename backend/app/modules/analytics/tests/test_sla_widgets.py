"""The SLA dashboard tiles count what their built-in SLA reports count (WP-061b; lane C)."""

from app.modules.analytics.domain.builtin import BUILTIN
from app.modules.analytics.domain.definition import ReportDefinition
from app.modules.analytics.domain.widgets import CATALOGUE

# Each tile beside the built-in report it summarises: the same records, so they cannot drift.
SAME_RECORDS = {
    "sla_breached": "incidents_sla_breached_open",
    "sla_at_risk": "incidents_sla_approaching_breach",
}


def test_each_sla_tile_filters_as_its_builtin_report() -> None:
    for widget, report in SAME_RECORDS.items():
        source = CATALOGUE[widget].source["report"]
        shown = ReportDefinition.model_validate(source)
        assert shown.filter == BUILTIN[report].definition.filter, widget


def test_the_sla_widgets_are_real_not_planned() -> None:
    for code in ("sla_breached", "sla_at_risk", "first_response_sla", "sla_breaches_by_technician"):
        assert CATALOGUE[code].coming_with is None, code
