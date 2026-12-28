"""The dashboard widget catalogue (D-114): what "Add widget" offers, grouped by module and section.

Each entry is a widget template: a report definition, a reference to a built-in report, or a
short list of records, with a default size. Every built-in report is in the catalogue too. All
of them run through the same engine (or the entity's own list), so each viewer sees only what
they may see (REQ-DSH-028).

Titles and descriptions are labels: `dashboard_widget.<code>` and
`dashboard_widget.<code>.description`; sections `widget_section.<code>`. Entries whose data
arrives with a later work package (SLA, approvals) are listed under "coming later" with the
package that brings them, and cannot be added yet.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from app.modules.analytics.domain.builtin import (
    ASSETS,
    BUILTIN_REPORTS,
    CHANGES,
    INCIDENTS,
    PROBLEMS,
    RELEASES,
    SERVICE_REQUESTS,
)
from app.modules.analytics.domain.dashboard import ME, MY_GROUPS, DashboardBody, Widget

KEY_NUMBERS = "key_numbers"
WIDGET_ID_MAX = 40  # a dashboard widget's id is its catalogue code (D-114)
OPEN_WORK = "open_work"
QUEUES = "queues"
TRENDS = "trends"
TIME = "time"
REPORTS = "reports"
COMING_LATER = "coming_later"
SECTIONS = (KEY_NUMBERS, OPEN_WORK, QUEUES, TRENDS, TIME, REPORTS, COMING_LATER)

KPI_SIZE = (3, 2)
CHART_SIZE = (6, 4)
LIST_SIZE = (6, 4)

_OPEN = {"field": "status_category", "op": "in", "value": ["open", "paused"]}
_MINE = {"field": "technician_id", "op": "eq", "value": ME}
_MY_GROUPS = {"field": "group_id", "op": "in", "value": MY_GROUPS}
_UNASSIGNED = {
    "and": [
        _OPEN,
        {"field": "group_id", "op": "is_null"},
        {"field": "technician_id", "op": "is_null"},
    ]
}
_OVERDUE = {"and": [_OPEN, {"field": "resolution_due_at", "op": "before_now"}]}
# Not yet due, due today: one that fell due earlier today is overdue only, as in the incident
# list's "Due today" view (D-111).
_DUE_TODAY = {
    "and": [
        _OPEN,
        {"field": "resolution_due_at", "op": "after_now"},
        {"field": "resolution_due_at", "op": "today"},
    ]
}

# Open work whose SLA is breached now, or past its warning threshold (not yet breached): the same
# filters as the built-in SLA reports, so a tile and its report agree (REQ-RPT-016 AC2).
_SLA_BREACHED_OPEN = {
    "and": [
        _OPEN,
        {
            "or": [
                {"field": "resolution_breached", "op": "eq", "value": True},
                {"field": "first_response_breached", "op": "eq", "value": True},
            ]
        },
    ]
}
_SLA_AT_RISK = {
    "and": [
        _OPEN,
        {
            "or": [
                {"field": "resolution_sla_state", "op": "eq", "value": "warning"},
                {"field": "first_response_sla_state", "op": "eq", "value": "warning"},
            ]
        },
    ]
}


@dataclass(frozen=True)
class WidgetTemplate:
    """One catalogue entry."""

    code: str
    module: str  # report folder code: `report_folder.<module>`
    section: str
    size: tuple[int, int]
    source: Mapping[str, Any]  # {"report": ...} | {"report_ref": ...} | {"records": ...}
    coming_with: str | None = None  # the work package that brings its data (not addable yet)
    title_key: str | None = None  # default: dashboard_widget.<code>
    # False: a built-in dashboard's own short entry for a chart the list already offers under its
    # long code (lane C, #850: never the same chart twice in "Add widget"); still resolvable.
    listed: bool = True

    def widget(
        self, widget_id: str, x: int, y: int, w: int | None = None, h: int | None = None
    ) -> Widget:
        """The template as a widget placed on the grid."""
        width, height = self.size
        return Widget.model_validate(
            {
                "id": widget_id,
                "title_key": self.title_key or f"dashboard_widget.{self.code}",
                **self.source,
                "place": {"x": x, "y": y, "w": w or width, "h": h or height},
            }
        )


def _report(**definition: Any) -> dict[str, Any]:  # noqa: ANN401 - definition fields
    return {"report": {"entity": "incident", **definition}}


def _kpi(code: str, measure: str, **definition: Any) -> WidgetTemplate:  # noqa: ANN401 - fields
    return WidgetTemplate(
        code,
        INCIDENTS,
        KEY_NUMBERS,
        KPI_SIZE,
        _report(measures=[measure], chart="kpi", **definition),
    )


def _chart(code: str, section: str, **definition: Any) -> WidgetTemplate:  # noqa: ANN401 - fields
    return WidgetTemplate(code, INCIDENTS, section, CHART_SIZE, _report(**definition))


def _open_by(field: str, chart: str = "bar") -> WidgetTemplate:
    return _chart(
        f"open_by_{field.removesuffix('_id')}",
        OPEN_WORK,
        filter=_OPEN,
        group_by=[{"field": field}],
        order="value_desc" if chart == "bar" else "key",
        chart=chart,
    )


def _records(code: str, sort: str, **records: Any) -> WidgetTemplate:  # noqa: ANN401 - fields
    return WidgetTemplate(
        code,
        INCIDENTS,
        QUEUES,
        LIST_SIZE,
        {"records": {"entity": "incident", "sort": sort, **records}},
    )


def _later(code: str, package: str) -> WidgetTemplate:
    # Its source is a placeholder report so the entry validates; it cannot be added.
    return WidgetTemplate(
        code,
        INCIDENTS,
        COMING_LATER,
        CHART_SIZE,
        _report(measures=["count"], chart="kpi"),
        coming_with=package,
    )


CURATED: tuple[WidgetTemplate, ...] = (
    # Key numbers, each with the previous period beside it (REQ-DSH-008).
    _kpi("open", "open_count"),
    _kpi("unassigned_open", "unassigned_open_count"),
    _kpi("overdue", "overdue_count"),
    _kpi("due_today", "due_today_count"),
    _kpi(
        "received_today", "count", filter={"field": "created_at", "op": "last_n_days", "value": 1}
    ),
    _kpi(
        "resolved_today", "count", filter={"field": "resolved_at", "op": "last_n_days", "value": 1}
    ),
    _kpi("awaiting_response", "awaiting_response_count"),
    _kpi(
        "reopened_30_days",
        "reopened_count",
        filter={"field": "created_at", "op": "last_n_days", "value": 30},
    ),
    _kpi(
        "time_to_resolve_30_days",
        "mean_time_to_resolve",
        filter={"field": "resolved_at", "op": "last_n_days", "value": 30},
    ),
    _kpi("my_open", "open_count", filter=_MINE),
    _kpi("my_overdue", "overdue_count", filter=_MINE),
    _kpi(
        "my_resolved_week",
        "count",
        filter={"and": [_MINE, {"field": "resolved_at", "op": "last_n_days", "value": 7}]},
    ),
    # Open work by ...
    _open_by("status", "doughnut"),
    _open_by("priority", "doughnut"),
    _open_by("group_id"),
    _chart(
        "open_by_technician",
        OPEN_WORK,
        filter=_OPEN,
        group_by=[{"field": "technician_id"}, {"field": "status_category"}],
        order="value_desc",
        chart="stacked_bar",
    ),
    _open_by("category_id"),
    _open_by("channel", "doughnut"),
    _open_by("site_id"),
    _open_by("level"),
    _chart(
        "unassigned_by_site",
        OPEN_WORK,
        filter=_UNASSIGNED,
        group_by=[{"field": "site_id"}],
        order="value_desc",
        chart="bar",
    ),
    # Queues: lists of records and the viewer's own work.
    _records("unassigned_list", "created", filter=_UNASSIGNED),
    _records("overdue_list", "due", filter=_OVERDUE),
    _records("due_today_list", "due", filter=_DUE_TODAY),
    _records(
        "awaiting_response_list",
        "created",
        filter={"and": [_OPEN, {"field": "first_responded_at", "op": "is_null"}]},
    ),
    _records("my_open_list", "priority", filter={"and": [_OPEN, _MINE]}),
    _records("recently_updated", "updated"),
    _chart(
        "my_groups_queue",
        QUEUES,
        filter={"and": [_OPEN, _MY_GROUPS]},
        group_by=[{"field": "group_id"}, {"field": "priority"}],
        chart="stacked_bar",
    ),
    _chart(
        "my_open_by_priority",
        QUEUES,
        filter={"and": [_OPEN, _MINE]},
        group_by=[{"field": "priority"}],
        chart="doughnut",
    ),
    # Trends.
    _chart(
        "created_vs_resolved",
        TRENDS,
        measures=["flow_created", "flow_resolved"],
        flow={"days": 30, "bucket": "day"},
        chart="line",
    ),
    _chart(
        "backlog_trend",
        TRENDS,
        measures=["flow_backlog"],
        flow={"days": 90, "bucket": "week"},
        chart="area",
    ),
    _chart(
        "received_per_day",
        TRENDS,
        filter={"field": "created_at", "op": "last_n_days", "value": 20},
        group_by=[{"field": "created_at", "bucket": "day"}],
        chart="line",
    ),
    _chart(
        "resolved_per_day",
        TRENDS,
        filter={"field": "resolved_at", "op": "last_n_days", "value": 20},
        group_by=[{"field": "resolved_at", "bucket": "day"}],
        chart="line",
    ),
    _chart(
        "reopened_by_group",
        TRENDS,
        filter={
            "and": [
                {"field": "created_at", "op": "last_n_days", "value": 30},
                {"field": "reopen_count", "op": "gt", "value": 0},
            ]
        },
        group_by=[{"field": "group_id"}],
        order="value_desc",
        chart="bar",
    ),
    # Time.
    _chart(
        "open_ageing",
        TIME,
        filter=_OPEN,
        group_by=[{"field": "created_at", "bucket": "age"}],
        chart="bar",
    ),
    _chart(
        "my_open_ageing",
        TIME,
        filter={"and": [_OPEN, _MINE]},
        group_by=[{"field": "created_at", "bucket": "age"}],
        chart="bar",
    ),
    _chart(
        "first_response_by_group",
        TIME,
        filter={"field": "created_at", "op": "last_n_days", "value": 30},
        group_by=[{"field": "group_id"}],
        measures=["mean_time_to_respond"],
        chart="bar",
    ),
    _chart(
        "resolution_by_priority",
        TIME,
        filter={"field": "resolved_at", "op": "last_n_days", "value": 30},
        group_by=[{"field": "priority"}],
        measures=["mean_time_to_resolve"],
        chart="bar",
    ),
    # Busy hours (REQ-RPT-028 AC3, REQ-DSH-044): one time grouped twice, weekday by hour, in the
    # viewer's zone; the dashboard draws this shape as a heatmap.
    _chart(
        "busy_hours",
        TIME,
        filter={"field": "created_at", "op": "last_n_days", "value": 30},
        group_by=[
            {"field": "created_at", "bucket": "day_of_week"},
            {"field": "created_at", "bucket": "hour_of_day"},
        ],
        chart="matrix",
    ),
    # SLA (REQ-RPT-016's measures on REQ-SLA-039's fields; D-114's planned entries made real).
    _kpi("sla_breached", "count", filter=_SLA_BREACHED_OPEN),
    _kpi("sla_at_risk", "count", filter=_SLA_AT_RISK),
    _kpi(
        "first_response_sla",
        "first_response_compliance",
        filter={"field": "created_at", "op": "last_n_days", "value": 30},
    ),
    _chart(
        "sla_breaches_by_technician",
        TIME,
        filter={"field": "resolved_at", "op": "last_n_days", "value": 30},
        group_by=[{"field": "technician_id"}],
        measures=["resolution_breached_count"],
        order="value_desc",
        chart="bar",
    ),
    # The executive dashboard (REQ-DSH-004): SLA results, major incidents, the compliance trend.
    _kpi(
        "resolution_sla",
        "resolution_compliance",
        filter={"field": "resolved_at", "op": "last_n_days", "value": 30},
    ),
    _kpi("major_open", "open_count", filter={"field": "major", "op": "eq", "value": True}),
    _chart(
        "resolution_sla_per_month",
        TRENDS,
        filter={"field": "resolved_at", "op": "last_n_days", "value": 365},
        group_by=[{"field": "resolved_at", "bucket": "month"}],
        measures=["resolution_compliance"],
        chart="line",
    ),
    # Requests waiting for an approval decision (D-114's planned entry made real, REQ-DSH-007).
    WidgetTemplate(
        "pending_approvals",
        SERVICE_REQUESTS,
        KEY_NUMBERS,
        KPI_SIZE,
        {
            "report": {
                "entity": "service_request",
                "measures": ["count"],
                "chart": "kpi",
                "filter": {"field": "approval_status", "op": "eq", "value": "pending"},
            }
        },
    ),
)

# Changes' key numbers (WP-045d S4c, REQ-CHG-116 AC1), over the changes raised in the last 90 days.
_CHANGE_90 = {"field": "created_at", "op": "last_n_days", "value": 90}


def _change_kpi(code: str, measure: str) -> WidgetTemplate:
    return WidgetTemplate(
        code,
        CHANGES,
        KEY_NUMBERS,
        KPI_SIZE,
        {
            "report": {
                "entity": "change",
                "measures": [measure],
                "chart": "kpi",
                "filter": _CHANGE_90,
            }
        },
    )


CHANGE_WIDGETS: tuple[WidgetTemplate, ...] = (
    _change_kpi("change_success_rate", "success_rate"),
    _change_kpi("change_emergency_share", "emergency_share"),
    _change_kpi("change_failed", "failed_count"),
    _change_kpi("change_freeze_overrides", "freeze_override_count"),
)

# Releases' key numbers (WP-058b S5b, REQ-REL-060 AC1): open now, then how the last 90 days went.
_RELEASE_90 = {"field": "created_at", "op": "last_n_days", "value": 90}


def _release_kpi(code: str, measure: str, *, recent: bool = True) -> WidgetTemplate:
    report: dict[str, Any] = {"entity": "release", "measures": [measure], "chart": "kpi"}
    if recent:
        report["filter"] = _RELEASE_90
    return WidgetTemplate(code, RELEASES, KEY_NUMBERS, KPI_SIZE, {"report": report})


RELEASE_WIDGETS: tuple[WidgetTemplate, ...] = (
    _release_kpi("release_open", "open_count", recent=False),
    _release_kpi("release_on_time_rate", "on_time_rate"),
    _release_kpi("release_failed", "failed_count"),
    _release_kpi("release_overdue", "overdue_count", recent=False),
)

# Problems' key numbers (REQ-PRB-074 AC2): open now and known errors now, then how the last 180
# days went (problems move slower than incidents).
_PROBLEM_180 = {"field": "created_at", "op": "last_n_days", "value": 180}
_PROBLEM_OPEN = {"field": "status_category", "op": "in", "value": ["open", "paused"]}


def _problem_kpi(code: str, measure: str, filter_: dict[str, Any]) -> WidgetTemplate:
    report = {"entity": "problem", "measures": [measure], "chart": "kpi", "filter": filter_}
    return WidgetTemplate(code, PROBLEMS, KEY_NUMBERS, KPI_SIZE, {"report": report})


PROBLEM_WIDGETS: tuple[WidgetTemplate, ...] = (
    _problem_kpi("problem_open", "count", _PROBLEM_OPEN),
    _problem_kpi("problem_known_errors_open", "known_error_count", _PROBLEM_OPEN),
    _problem_kpi("problem_time_to_root_cause", "mean_time_to_root_cause", _PROBLEM_180),
    _problem_kpi("problem_time_to_resolve", "mean_time_to_resolve", _PROBLEM_180),
    # A built-in report whose own widget code (`report_<code>`) is over the 40-character widget
    # id: a short entry for the Problems dashboard, so its widget id stays a catalogue code. Not
    # listed: "Add widget" offers the chart once, under its report's own entry.
    WidgetTemplate(
        "problem_time_to_root_cause_chart",
        PROBLEMS,
        REPORTS,
        CHART_SIZE,
        {"report_ref": "builtin:problems_time_to_root_cause_by_category"},
        title_key="report.problems_time_to_root_cause_by_category",
        listed=False,
    ),
)

# Stock and inventory's key numbers (BID-056): consumables below their minimum now, units in
# stock and assets. Each follows the dashboard's site filter (both sources have a site), so one
# stockroom's numbers are the filter bar away.
_BELOW_MINIMUM = {"field": "below_minimum", "op": "eq", "value": True}


def _stock_kpi(code: str, entity: str, measure: str, **definition: Any) -> WidgetTemplate:  # noqa: ANN401 - fields
    report: dict[str, Any] = {"entity": entity, "measures": [measure], "chart": "kpi", **definition}
    return WidgetTemplate(code, ASSETS, KEY_NUMBERS, KPI_SIZE, {"report": report})


STOCK_WIDGETS: tuple[WidgetTemplate, ...] = (
    _stock_kpi("stock_below_minimum_count", "consumable_stock", "count", filter=_BELOW_MINIMUM),
    _stock_kpi("stock_units_total", "consumable_stock", "quantity_total"),
    _stock_kpi("assets_total", "asset", "count"),
)

# Every built-in report, as a chart or table widget (product owner, 2026-10-28).
FROM_REPORTS: tuple[WidgetTemplate, ...] = tuple(
    WidgetTemplate(
        f"report_{r.code}",
        r.folder,
        REPORTS,
        KPI_SIZE if r.definition.chart == "kpi" else CHART_SIZE,
        {"report_ref": f"builtin:{r.code}"},
        title_key=f"report.{r.code}",
    )
    for r in BUILTIN_REPORTS
)

CATALOGUE: Mapping[str, WidgetTemplate] = MappingProxyType(
    {
        t.code: t
        for t in (
            *CURATED,
            *CHANGE_WIDGETS,
            *RELEASE_WIDGETS,
            *PROBLEM_WIDGETS,
            *STOCK_WIDGETS,
            *FROM_REPORTS,
        )
    }
)
# What "Add widget" offers: every entry but a built-in dashboard's own short one.
LISTED: tuple[WidgetTemplate, ...] = tuple(t for t in CATALOGUE.values() if t.listed)


def _place(*rows: tuple[str, int, int, int, int]) -> DashboardBody:
    """A built-in dashboard: catalogue widgets at (x, y, w, h); the widget id is the code."""
    ids = [code for code, *_ in rows]
    # Lane C: an id must fit (40 characters) and be unique on its dashboard (checked at import).
    if any(len(i) > WIDGET_ID_MAX for i in ids) or len(set(ids)) != len(ids):
        msg = f"widget ids too long or repeated: {ids}"
        raise ValueError(msg)
    return DashboardBody(
        widgets=[CATALOGUE[code].widget(code, x, y, w, h) for code, x, y, w, h in rows]
    )


# Built-in ("ready-made") dashboards (REQ-DSH-003), placed from the catalogue (D-114). SLA
# widgets join with SLA (WP-025, lane A).
BUILTIN_DASHBOARDS: Mapping[str, DashboardBody] = MappingProxyType(
    {
        # The service desk: key numbers, flow, where open work sits, and what needs a hand.
        "service_desk": _place(
            ("open", 0, 0, 3, 2),
            ("unassigned_open", 3, 0, 3, 2),
            ("overdue", 6, 0, 3, 2),
            ("due_today", 9, 0, 3, 2),
            ("received_today", 0, 2, 3, 2),
            ("resolved_today", 3, 2, 3, 2),
            ("awaiting_response", 6, 2, 3, 2),
            ("time_to_resolve_30_days", 9, 2, 3, 2),
            ("created_vs_resolved", 0, 4, 6, 4),
            ("backlog_trend", 6, 4, 6, 4),
            ("open_by_technician", 0, 8, 6, 4),
            ("open_by_priority", 6, 8, 3, 4),
            ("open_by_channel", 9, 8, 3, 4),
            ("open_by_group", 0, 12, 6, 4),
            ("open_ageing", 6, 12, 6, 4),
            ("overdue_list", 0, 16, 6, 4),
            ("unassigned_list", 6, 16, 6, 4),
        ),
        # Changes (WP-045d S4c, REQ-CHG-116 AC1): how they go, where they stand, and why.
        "changes": _place(
            ("change_success_rate", 0, 0, 3, 2),
            ("change_emergency_share", 3, 0, 3, 2),
            ("change_failed", 6, 0, 3, 2),
            ("change_freeze_overrides", 9, 0, 3, 2),
            ("report_changes_open_by_stage", 0, 2, 6, 4),
            ("report_changes_by_outcome", 6, 2, 6, 4),
            ("report_changes_by_type", 0, 6, 6, 4),
            ("report_changes_by_risk", 6, 6, 6, 4),
            ("report_changes_success_rate_by_group", 0, 10, 6, 4),
            ("report_changes_emergency_share_per_month", 6, 10, 6, 4),
            ("report_changes_open_by_group", 0, 14, 6, 4),
            ("report_changes_open_by_technician", 6, 14, 6, 4),
            ("report_changes_by_reason", 0, 18, 6, 4),
            ("report_changes_downtime_per_month", 6, 18, 6, 4),
        ),
        # Releases (WP-058b S5b, REQ-REL-060 AC1): open by stage (live as releases move), how
        # deployments went, and where they wait.
        "releases": _place(
            ("release_open", 0, 0, 3, 2),
            ("release_on_time_rate", 3, 0, 3, 2),
            ("release_failed", 6, 0, 3, 2),
            ("release_overdue", 9, 0, 3, 2),
            ("report_releases_open_by_stage", 0, 2, 6, 4),
            ("report_releases_on_time_per_month", 6, 2, 6, 4),
            ("report_releases_by_type", 0, 6, 6, 4),
            ("report_releases_by_risk", 6, 6, 6, 4),
            ("report_releases_failed_by_type", 0, 10, 6, 4),
            ("report_releases_by_closure_code", 6, 10, 6, 4),
            ("report_releases_overdue_by_manager", 0, 14, 6, 4),
            ("report_releases_approval_time_by_type", 6, 14, 6, 4),
        ),
        # Problems (REQ-PRB-074 AC2): what is open, how long finding causes and fixes takes, and
        # where known errors sit; live as problems move (each widget's list channel).
        "problems": _place(
            ("problem_open", 0, 0, 3, 2),
            ("problem_known_errors_open", 3, 0, 3, 2),
            ("problem_time_to_root_cause", 6, 0, 3, 2),
            ("problem_time_to_resolve", 9, 0, 3, 2),
            ("report_problems_open_by_status", 0, 2, 6, 4),
            ("report_problems_found_per_month", 6, 2, 6, 4),
            ("problem_time_to_root_cause_chart", 0, 6, 6, 4),
            ("report_problems_steps_by_priority", 6, 6, 6, 4),
            ("report_problems_known_errors_by_category", 0, 10, 6, 4),
            ("report_problems_open_ageing", 6, 10, 6, 4),
            ("report_problems_accepted_ageing", 0, 14, 6, 4),
            ("report_problems_open_by_technician", 6, 14, 6, 4),
        ),
        # Stock and inventory (BID-056): what is short, what is held where, and the assets; one
        # stockroom by the filter bar's site (every widget's source has a site).
        "stock": _place(
            ("stock_below_minimum_count", 0, 0, 4, 2),
            ("stock_units_total", 4, 0, 4, 2),
            ("assets_total", 8, 0, 4, 2),
            ("report_stock_below_minimum", 0, 2, 6, 4),
            ("report_stock_by_product_and_site", 6, 2, 6, 4),
            ("report_assets_by_product_and_state", 0, 6, 12, 4),
        ),
        # The executive view (REQ-DSH-004): service health, SLA, satisfaction, major incidents and
        # changes, in measures only: no record lists (AC2); drill-down shows what each may list.
        "executive": _place(
            ("resolution_sla", 0, 0, 3, 2),
            ("first_response_sla", 3, 0, 3, 2),
            ("major_open", 6, 0, 3, 2),
            ("change_success_rate", 9, 0, 3, 2),
            ("resolution_sla_per_month", 0, 2, 6, 4),
            ("report_survey_responses_by_level", 6, 2, 6, 4),
            ("open_by_category", 0, 6, 6, 4),
            ("open_by_site", 6, 6, 6, 4),
            ("report_changes_success_rate_by_group", 0, 10, 6, 4),
            ("report_incidents_resolution_sla_by_group", 6, 10, 6, 4),
        ),
        # "My work": a technician's own queue (the technician role's home, REQ-DSH-002).
        "my_work": _place(
            ("my_open", 0, 0, 3, 2),
            ("my_overdue", 3, 0, 3, 2),
            ("my_resolved_week", 6, 0, 3, 2),
            ("unassigned_open", 9, 0, 3, 2),
            ("my_open_list", 0, 2, 6, 4),
            ("my_groups_queue", 6, 2, 6, 4),
            ("my_open_by_priority", 0, 6, 6, 4),
            ("my_open_ageing", 6, 6, 6, 4),
            ("recently_updated", 0, 10, 12, 4),
        ),
    }
)


def entities_of(body: DashboardBody) -> frozenset[str]:
    """The entities a dashboard's widgets report on (a built-in report by its own entity)."""
    found: set[str] = set()
    for widget in body.widgets:
        if widget.report is not None:
            found.add(widget.report.entity)
        elif widget.records is not None:
            found.add(widget.records.entity)
        elif (ref := (widget.report_ref or "").removeprefix("builtin:")) in BUILTIN_BY_CODE:
            found.add(BUILTIN_BY_CODE[ref].definition.entity)
    return frozenset(found)


BUILTIN_BY_CODE = MappingProxyType({r.code: r for r in BUILTIN_REPORTS})
# What each built-in dashboard needs (WP-045d S4c): the list offers it only to a viewer who may
# report on every one of them, so a technician without changes never gets a page of failing tiles.
BUILTIN_ENTITIES: Mapping[str, frozenset[str]] = MappingProxyType(
    {code: entities_of(body) for code, body in BUILTIN_DASHBOARDS.items()}
)

# Home dashboards of the built-in roles until an admin sets others (REQ-DSH-002 AC1).
ROLE_HOMES: Mapping[str, str] = MappingProxyType(
    {"tenant_admin": "service_desk", "technician": "my_work", "report_viewer": "executive"}
)
FALLBACK_HOME = "my_work"
