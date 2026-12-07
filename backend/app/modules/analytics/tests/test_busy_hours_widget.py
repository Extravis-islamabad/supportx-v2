"""The busy-hours widget (REQ-RPT-028 AC3, REQ-DSH-044; lane A): the catalogue entry is a valid
weekday-by-hour matrix on one time, the shape the dashboard draws as a heatmap."""

from app.modules.analytics.domain.definition import ChartType, ReportDefinition
from app.modules.analytics.domain.widgets import CATALOGUE, TIME


def test_busy_hours_is_a_weekday_by_hour_matrix_of_one_time() -> None:
    template = CATALOGUE["busy_hours"]
    assert template.section == TIME
    assert template.coming_with is None  # addable now: S4b's buckets are on main
    definition = ReportDefinition.model_validate(template.source["report"])
    assert definition.chart == ChartType.MATRIX
    groups = [(g.field, g.bucket) for g in definition.group_by]
    # Rows by weekday, columns by hour, both of the same time: what Widget.tsx draws as a heatmap.
    assert [bucket for _, bucket in groups] == ["day_of_week", "hour_of_day"]
    assert {field for field, _ in groups} == {"created_at"}
    # The same window as the other 30-day widgets, so a quiet hour is a real one.
    assert template.source["report"]["filter"] == {
        "field": "created_at",
        "op": "last_n_days",
        "value": 30,
    }
