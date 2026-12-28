"""Built-in reports (REQ-RPT-014, REQ-RPT-015): definitions shipped in code, read-only, copyable.

Each is a `ReportDefinition` in the same JSON format as saved reports (REQ-RPT-011). Names and
descriptions are labels: `report.<code>` and `report.<code>.description` (en, ar, ur), checked by
the tests. A built-in report whose fields or measures its entity does not offer yet (their data
arrives with a later work package) is left out of the catalogue until it does.

Default range: the last 30 days (parity file 09, Appendix A), shown in the filter bar.
Report set A of the WP-035 plan; SLA, worklog, reopen and service request reports follow their
work packages (WP-025, WP-020e, WP-020f, WP-030). UI pass 3 P6 (D-147) adds a starter set for
every other reportable module (service requests, problems, releases) so the library shows each
module's reports; they use the shared work item fields and the count measure only, as those
entities have no measures of their own yet.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from app.modules.analytics.domain.definition import ReportDefinition

INCIDENTS = "incidents"  # folder code; label `report_folder.incidents`
SERVICE_REQUESTS = "service_requests"
PROBLEMS = "problems"
RELEASES = "releases"
CHANGES = "changes"
ASSETS = "assets"
CMDB = "cmdb"
SURVEYS = "surveys"

_OPEN = {"field": "status_category", "op": "in", "value": ["open", "paused"]}
_LAST_30 = {"field": "created_at", "op": "last_n_days", "value": 30}


@dataclass(frozen=True)
class BuiltinReport:
    """One shipped report."""

    code: str
    folder: str
    definition: ReportDefinition


def _report(code: str, **definition: Any) -> BuiltinReport:  # noqa: ANN401 - definition fields
    return _of("incident", INCIDENTS, code, **definition)


def _of(entity: str, folder: str, code: str, **definition: Any) -> BuiltinReport:  # noqa: ANN401
    return BuiltinReport(
        code, folder, ReportDefinition.model_validate({"entity": entity, **definition})
    )


def _starter_set(entity: str, folder: str, prefix: str) -> tuple[BuiltinReport, ...]:
    """The reports every work item module gets: what is open, what came in, what got done."""

    def open_by(field: str, chart: str = "bar") -> BuiltinReport:
        return _of(
            entity,
            folder,
            f"{prefix}_open_by_{field.removesuffix('_id')}",
            filter=_OPEN,
            group_by=[{"field": field}],
            order="value_desc",
            chart=chart,
        )

    return (
        _of(entity, folder, f"{prefix}_by_status", filter=_LAST_30, group_by=[{"field": "status"}]),
        _of(
            entity,
            folder,
            f"{prefix}_open_by_status",
            filter=_OPEN,
            group_by=[{"field": "status"}],
            chart="doughnut",
        ),
        open_by("priority", "doughnut"),
        open_by("group_id"),
        open_by("technician_id"),
        _of(
            entity,
            folder,
            f"{prefix}_received_per_week",
            filter={"field": "created_at", "op": "last_n_days", "value": 182},
            group_by=[{"field": "created_at", "bucket": "week"}],
            chart="line",
        ),
        _of(
            entity,
            folder,
            f"{prefix}_resolved_per_week",
            filter={"field": "resolved_at", "op": "last_n_days", "value": 182},
            group_by=[{"field": "resolved_at", "bucket": "week"}],
            chart="line",
        ),
        _of(
            entity,
            folder,
            f"{prefix}_open_ageing",
            filter=_OPEN,
            group_by=[{"field": "created_at", "bucket": "age"}],
            chart="bar",
        ),
    )


# VMQA-55 (Haider 12-25): what the open queue looks like, by each grouping: how many, how many
# overdue, the oldest and the average age (the PDF adds "% of total" after the count).
OPEN_MEASURES = ["count", "overdue_count", "oldest_open_age", "average_open_age"]
# By a named person, overdue and open age are performance (REQ-DSH-040; open age is resolution
# time still running, lane B's review): they would make the plain workload report per-person and
# hide it from those without reports.view_people_measures. Those groupings stay a count. Whether
# open age per person is performance or workload is Haider's call (D-204); until then, count only.
PERSON_GROUPINGS = frozenset({"technician_id", "requester_id"})
OPEN_MEASURES_BY_PERSON = ["count"]


def _open_by(field: str, chart: str = "bar") -> BuiltinReport:
    return _report(
        f"incidents_open_by_{field.removesuffix('_id')}",
        filter=_OPEN,
        group_by=[{"field": field}],
        measures=OPEN_MEASURES_BY_PERSON if field in PERSON_GROUPINGS else OPEN_MEASURES,
        order="value_desc",
        chart=chart,
    )


BUILTIN_REPORTS: tuple[BuiltinReport, ...] = (
    _report(
        "incidents_all",
        filter=_LAST_30,
        group_by=[{"field": "status_category"}],
        chart="table",
    ),
    _report("incidents_by_status", filter=_LAST_30, group_by=[{"field": "status"}]),
    _report(
        "incidents_open_by_status",
        filter=_OPEN,
        group_by=[{"field": "status"}],
        chart="doughnut",
    ),
    _open_by("priority", "doughnut"),
    _open_by("category_id"),
    _open_by("group_id"),
    _open_by("technician_id"),
    _open_by("site_id"),
    _open_by("department_id"),
    _open_by("requester_id"),
    _open_by("channel", "doughnut"),
    _open_by("level"),
    _report(
        "incidents_received_per_day",
        filter=_LAST_30,
        group_by=[{"field": "created_at", "bucket": "day"}],
        chart="line",
    ),
    _report(
        "incidents_received_per_week",
        filter={"field": "created_at", "op": "last_n_days", "value": 182},
        group_by=[{"field": "created_at", "bucket": "week"}],
        chart="line",
    ),
    _report(
        "incidents_received_per_month",
        filter={"field": "created_at", "op": "last_n_days", "value": 365},
        group_by=[{"field": "created_at", "bucket": "month"}],
        chart="bar",
    ),
    _report(
        "incidents_resolved_per_day",
        filter={"field": "resolved_at", "op": "last_n_days", "value": 30},
        group_by=[{"field": "resolved_at", "bucket": "day"}],
        chart="line",
    ),
    _report(
        "incidents_open_ageing",
        filter=_OPEN,
        group_by=[{"field": "created_at", "bucket": "age"}],
        chart="bar",
    ),
    _report(
        "incidents_unassigned_by_site",
        filter={
            "and": [
                _OPEN,
                {"field": "group_id", "op": "is_null"},
                {"field": "technician_id", "op": "is_null"},
            ]
        },
        group_by=[{"field": "site_id"}],
        order="value_desc",
    ),
    _report(
        "incidents_reassignments_by_group",
        filter=_LAST_30,
        group_by=[{"field": "group_id"}],
        measures=["count", "reassigned_count", "average_reassignments"],
        order="value_desc",
        chart="table",
    ),
    _report(
        "incidents_reassignments_by_technician",
        filter=_LAST_30,
        group_by=[{"field": "technician_id"}],
        measures=["count", "reassigned_count", "average_reassignments"],
        order="value_desc",
        chart="table",
    ),
    _report(
        "incidents_response_time_by_group",
        filter=_LAST_30,
        group_by=[{"field": "group_id"}],
        measures=["mean_time_to_respond", "count"],
        chart="bar",
    ),
    _report(
        "incidents_response_time_by_priority",
        filter=_LAST_30,
        group_by=[{"field": "priority"}],
        measures=["mean_time_to_respond", "count"],
        chart="bar",
    ),
    _report(
        "incidents_resolution_time_by_priority",
        filter={"field": "resolved_at", "op": "last_n_days", "value": 30},
        group_by=[{"field": "priority"}],
        measures=["mean_time_to_resolve", "resolved_count"],
        chart="bar",
    ),
)

BUILTIN_REPORTS += (
    *_starter_set("service_request", SERVICE_REQUESTS, "requests"),
    *_starter_set("problem", PROBLEMS, "problems"),
    *_starter_set("release", RELEASES, "releases"),
)

# Problems (REQ-PRB-073, REQ-RPT-020): how long finding the cause, the known error and the fix
# take, over the problems raised in the last 180 days (problems move slower than incidents).
_PROBLEM_180 = {"field": "created_at", "op": "last_n_days", "value": 180}


def _problem(code: str, **definition: Any) -> BuiltinReport:  # noqa: ANN401 - definition fields
    return _of("problem", PROBLEMS, code, **definition)


BUILTIN_REPORTS += (
    _problem(
        "problems_time_to_root_cause_by_category",
        filter={"and": [_PROBLEM_180, {"field": "root_cause_found_at", "op": "is_not_null"}]},
        group_by=[{"field": "root_cause_category"}],
        measures=["mean_time_to_root_cause", "count"],
        chart="bar",
    ),
    _problem(
        "problems_steps_by_priority",
        filter=_PROBLEM_180,
        group_by=[{"field": "priority"}],
        measures=["mean_time_to_root_cause", "mean_time_to_known_error", "mean_time_to_resolve"],
        chart="table",
    ),
    _problem(
        "problems_known_errors_by_category",
        filter={"field": "known_error_at", "op": "is_not_null"},
        group_by=[{"field": "root_cause_category"}],
        measures=["known_error_count", "accepted_count"],
        order="value_desc",
        chart="bar",
    ),
    # REQ-PRB-073: how long accepted known errors (accepted without a fix) have stayed open.
    _problem(
        "problems_accepted_ageing",
        filter={"and": [_OPEN, {"field": "accepted_at", "op": "is_not_null"}]},
        group_by=[{"field": "accepted_at", "bucket": "age"}],
        chart="bar",
    ),
    _problem(
        "problems_found_per_month",
        filter={"field": "created_at", "op": "last_n_days", "value": 365},
        group_by=[{"field": "created_at", "bucket": "month"}],
        measures=["count", "resolved_count"],
        chart="line",
    ),
)

# Changes (WP-045d S4c, REQ-CHG-116): the starter set, then where changes stand and how they went,
# over the changes raised in the last 90 days (a year for the monthly trends).
_CHANGE_90 = {"field": "created_at", "op": "last_n_days", "value": 90}


def _change(code: str, **definition: Any) -> BuiltinReport:  # noqa: ANN401 - definition fields
    return _of("change", CHANGES, code, **definition)


BUILTIN_REPORTS += (
    *_starter_set("change", CHANGES, "changes"),
    _change(
        "changes_open_by_stage",
        filter=_OPEN,
        group_by=[{"field": "stage"}],
        order="key",
        chart="bar",
    ),
    _change("changes_by_type", filter=_CHANGE_90, group_by=[{"field": "change_type"}]),
    _change("changes_by_risk", filter=_CHANGE_90, group_by=[{"field": "risk"}], chart="doughnut"),
    _change(
        "changes_by_reason",
        filter=_CHANGE_90,
        group_by=[{"field": "change_reason"}],
        order="value_desc",
    ),
    _change(
        "changes_by_outcome",
        filter={"and": [_CHANGE_90, {"field": "implementation_outcome", "op": "is_not_null"}]},
        group_by=[{"field": "implementation_outcome"}],
        chart="doughnut",
    ),
    _change(
        "changes_success_rate_by_type",
        filter=_CHANGE_90,
        group_by=[{"field": "change_type"}],
        measures=["success_rate", "count"],
        chart="bar",
    ),
    _change(
        "changes_success_rate_by_group",
        filter=_CHANGE_90,
        group_by=[{"field": "group_id"}],
        measures=["success_rate", "count"],
        order="value_desc",
        chart="bar",
    ),
    _change(
        "changes_emergency_share_per_month",
        filter={"field": "created_at", "op": "last_n_days", "value": 365},
        group_by=[{"field": "created_at", "bucket": "month"}],
        measures=["emergency_share"],
        chart="line",
    ),
    _change(
        "changes_downtime_per_month",
        filter={"field": "created_at", "op": "last_n_days", "value": 365},
        group_by=[{"field": "created_at", "bucket": "month"}],
        measures=["planned_downtime_total", "actual_downtime_total"],
        chart="bar",
    ),
    _change(
        "changes_implementation_time_by_type",
        filter=_CHANGE_90,
        group_by=[{"field": "change_type"}],
        measures=["average_implementation_time"],
        chart="bar",
    ),
    _change(
        "changes_freeze_overrides_by_group",
        filter={"and": [_CHANGE_90, {"field": "freeze_overridden", "op": "eq", "value": True}]},
        group_by=[{"field": "group_id"}],
        order="value_desc",
        chart="bar",
    ),
)

# Releases (WP-058b S5b, REQ-REL-060): beside the starter set, where releases stand and how they
# went, over the releases raised in the last 90 days (a year for the monthly trends).
_RELEASE_90 = {"field": "created_at", "op": "last_n_days", "value": 90}


def _release(code: str, **definition: Any) -> BuiltinReport:  # noqa: ANN401 - definition fields
    return _of("release", RELEASES, code, **definition)


BUILTIN_REPORTS += (
    _release(
        "releases_open_by_stage",
        filter=_OPEN,
        group_by=[{"field": "stage"}],
        order="key",
        chart="bar",
    ),
    _release("releases_by_type", filter=_RELEASE_90, group_by=[{"field": "release_type"}]),
    _release(
        "releases_by_risk", filter=_RELEASE_90, group_by=[{"field": "risk"}], chart="doughnut"
    ),
    _release(
        "releases_by_closure_code",
        filter={"and": [_RELEASE_90, {"field": "closure_code", "op": "is_not_null"}]},
        group_by=[{"field": "closure_code"}],
        chart="doughnut",
    ),
    _release(
        "releases_on_time_per_month",
        filter={"field": "created_at", "op": "last_n_days", "value": 365},
        group_by=[{"field": "created_at", "bucket": "month"}],
        measures=["on_time_rate"],
        chart="line",
    ),
    _release(
        "releases_failed_by_type",
        filter=_RELEASE_90,
        group_by=[{"field": "release_type"}],
        measures=["failed_count", "count"],
        chart="bar",
    ),
    _release(
        "releases_overdue_by_manager",
        filter=_OPEN,
        group_by=[{"field": "release_manager_id"}],
        measures=["overdue_count"],
        order="value_desc",
        chart="bar",
    ),
    _release(
        "releases_approval_time_by_type",
        filter=_RELEASE_90,
        group_by=[{"field": "release_type"}],
        measures=["average_approval_turnaround"],
        chart="bar",
    ),
)

# How far ahead the warranty report looks.
WARRANTY_DAYS = 90

# Assets (lane B's reporting source, #310): what is held, of what kind, its warranty and its age.
BUILTIN_REPORTS += (
    _of("asset", ASSETS, "assets_by_state", group_by=[{"field": "state_id"}], chart="doughnut"),
    _of(
        "asset",
        ASSETS,
        "assets_by_product_type",
        group_by=[{"field": "product_type_id"}],
        order="value_desc",
    ),
    _of(
        "asset",
        ASSETS,
        "assets_warranty_ending",
        # The warranties ending in the next 90 days (calendar dates take relative ranges since
        # lane B's #352), by the month they end, so the coming months read at a glance.
        filter={"field": "warranty_expires_on", "op": "next_n_days", "value": WARRANTY_DAYS},
        group_by=[{"field": "warranty_expires_on", "bucket": "month"}],
        chart="bar",
    ),
    _of(
        "asset",
        ASSETS,
        "assets_by_age",
        group_by=[{"field": "acquired_on", "bucket": "age"}],
        chart="bar",
    ),
)

# Software licences (BID-058): what ends soon, seats by title, and how they are licensed.
BUILTIN_REPORTS += (
    _of(
        "software_licence",
        ASSETS,
        "licences_expiring_90_days",
        filter={"field": "expires_on", "op": "next_n_days", "value": 90},
        group_by=[{"field": "expires_on", "bucket": "month"}],
        chart="bar",
    ),
    _of(
        "software_licence",
        ASSETS,
        "seats_allocated_by_title",
        group_by=[{"field": "title_id"}],
        measures=["seats_bought_total", "seats_allocated_total", "seats_free_total"],
        order="value_desc",
        chart="bar",
    ),
    _of(
        "software_licence",
        ASSETS,
        "licences_by_type_and_kind",
        group_by=[{"field": "licence_type_id"}, {"field": "kind"}],
        order="value_desc",
        chart="bar",
    ),
)

# Stock (VMQA-87; REQ-AST-033, 035): what is below its minimum, and what is kept where. Plus
# the hardware in each state by product (in stock among them), on the asset source.
BUILTIN_REPORTS += (
    _of(
        "consumable_stock",
        ASSETS,
        "stock_below_minimum",
        filter={"field": "below_minimum", "op": "eq", "value": True},
        group_by=[{"field": "product_id"}, {"field": "site_id"}],
        measures=["quantity_total"],
        order="value_desc",
        chart="bar",
    ),
    _of(
        "consumable_stock",
        ASSETS,
        "stock_by_product_and_site",
        group_by=[{"field": "product_id"}, {"field": "site_id"}],
        measures=["quantity_total"],
        order="value_desc",
        chart="bar",
    ),
    _of(
        "asset",
        ASSETS,
        "assets_by_product_and_state",
        group_by=[{"field": "product_id"}, {"field": "state_id"}],
        order="value_desc",
        chart="bar",
    ),
)

# Assets' money (lane B's #375, WP-049b S2; the coordinator, 2026-11-11): listed only for those
# who may see money, as their fields exist only for them (the library compiles each built-in for
# the viewer and leaves out one that does not compile).
BUILTIN_REPORTS += (
    _of(
        "asset",
        ASSETS,
        "assets_book_value_by_cost_centre",
        # WP-065 B7 (D-231): the organization's cost centre, named, no longer the typed text.
        group_by=[{"field": "cost_centre_id"}],
        measures=["book_value_total", "count"],
        order="value_desc",
        chart="bar",
    ),
    # BID-055: whose budget and which department assets sit with, as counts only, so everyone
    # who may list assets may run them (money stays behind view_financials: the owner's report
    # below). An empty department or cost centre reads "No department" / "No cost centre".
    _of(
        "asset",
        ASSETS,
        "assets_by_department",
        group_by=[{"field": "department_id"}],
        measures=["count"],
        order="value_desc",
        chart="bar",
    ),
    _of(
        "asset",
        ASSETS,
        "assets_by_cost_centre",
        group_by=[{"field": "cost_centre_id"}],
        measures=["count"],
        order="value_desc",
        chart="bar",
    ),
    # WP-065 B7 (D-231): assets by their cost centre's financial owner, with their book value.
    _of(
        "asset",
        ASSETS,
        "assets_by_financial_owner",
        group_by=[{"field": "financial_owner_id"}],
        measures=["book_value_total", "count"],
        order="value_desc",
        chart="bar",
    ),
    _of(
        "asset",
        ASSETS,
        "assets_total_cost_of_ownership",
        group_by=[{"field": "product_type_id"}],
        measures=["total_cost_total", "book_value_total"],
        order="value_desc",
        chart="bar",
    ),
)

# The CMDB (lane B's sources, #606, WP-053 S5a; REQ-CMDB-032): what is configured, by kind and
# state, and how it hangs together. Both read the CMDB list's own narrowed rows (ADR-053), and a
# relationship counts only when the reader may see both of its CIs.
BUILTIN_REPORTS += (
    _of(
        "cmdb_ci",
        CMDB,
        "cmdb_cis_by_type_and_state",
        group_by=[{"field": "type_id"}, {"field": "state_id"}],
        chart="stacked_bar",
    ),
    _of(
        "cmdb_relationship",
        CMDB,
        "cmdb_relationships_by_type",
        group_by=[{"field": "type_id"}],
        order="value_desc",
        chart="bar",
    ),
)

# Survey results (lane C, D-195; lane A's survey engine): who answered, how satisfied, what they
# said, by survey. Never by person or record: the sources have no such field (migration 0218).
# Last calendar month: anonymous survey results take whole weeks or wider (D-202) and count only
# closed weeks (D-203), so "this month" would be empty in its first week.
_SENT_MONTH = {"field": "sent_at", "op": "last_month"}
_ANSWERED_MONTH = {"field": "answered_at", "op": "last_month"}
BUILTIN_REPORTS += (
    _of(
        "survey_invite",
        SURVEYS,
        "survey_response_rate",
        filter=_SENT_MONTH,
        # REQ-RPT-018 AC1: answered over sent, per survey.
        measures=["response_rate", "count"],
        group_by=[{"field": "survey"}],
        chart="bar",
    ),
    _of(
        "survey_response",
        SURVEYS,
        "survey_responses_by_level",
        filter=_ANSWERED_MONTH,
        group_by=[{"field": "survey_level"}],
        chart="bar",
    ),
    _of(
        "survey_answer",
        SURVEYS,
        "survey_answers_by_question",
        filter=_ANSWERED_MONTH,
        # D-210: one grouping on an anonymous survey's results. The answer value names its
        # survey and question too ("<survey>:<question>:<code>"), so nothing is lost.
        group_by=[{"field": "survey_answer_value"}],
        chart="bar",
    ),
)

# SLA reports (REQ-RPT-016): compliance and breaches, and the work at risk now, on the SLA result
# fields the record's own SLA panel shows (REQ-SLA-039). Compliance is of the records whose target
# was decided, last 30 days by when they were resolved (or, for first response, created).
_RESOLVED_30 = {"field": "resolved_at", "op": "last_n_days", "value": 30}
BUILTIN_REPORTS += (
    _report(
        "incidents_resolution_sla_by_group",
        filter=_RESOLVED_30,
        group_by=[{"field": "group_id"}],
        measures=["resolution_compliance", "resolution_breached_count", "count"],
        order="value_desc",
        chart="bar",
    ),
    _report(
        "incidents_resolution_sla_by_priority",
        filter=_RESOLVED_30,
        group_by=[{"field": "priority"}],
        measures=["resolution_compliance", "resolution_breached_count", "count"],
        chart="bar",
    ),
    _report(
        "incidents_first_response_sla_by_group",
        filter=_LAST_30,
        group_by=[{"field": "group_id"}],
        measures=["first_response_compliance", "first_response_breached_count", "count"],
        order="value_desc",
        chart="bar",
    ),
    # Open work past its warning threshold now (AC2): the list behind it is the drill-down.
    _report(
        "incidents_sla_approaching_breach",
        filter={
            "and": [
                _OPEN,
                {
                    "or": [
                        {"field": "resolution_sla_state", "op": "eq", "value": "warning"},
                        {"field": "first_response_sla_state", "op": "eq", "value": "warning"},
                    ]
                },
            ]
        },
        group_by=[{"field": "technician_id"}],
        order="value_desc",
        chart="table",
    ),
    _report(
        "incidents_sla_breached_open",
        filter={
            "and": [
                _OPEN,
                {
                    "or": [
                        {"field": "resolution_breached", "op": "eq", "value": True},
                        {"field": "first_response_breached", "op": "eq", "value": True},
                    ]
                },
            ]
        },
        group_by=[{"field": "group_id"}],
        order="value_desc",
        chart="bar",
    ),
)

# Worklogs (REQ-RPT-017; 0237): time spent per technician per week, per group, and how much of it
# is billable, over the last 12 weeks, on incidents and on service requests. Per-person figures
# follow the people rules (D-204): someone without the right sees their own hours only.
_LAST_12_WEEKS = {"field": "started_at", "op": "last_n_days", "value": 84}


def _worklog_reports(entity: str, folder: str, prefix: str) -> tuple[BuiltinReport, ...]:
    return (
        _of(
            entity,
            folder,
            f"{prefix}_hours_by_technician_per_week",
            filter=_LAST_12_WEEKS,
            group_by=[{"field": "owner_id"}, {"field": "started_at", "bucket": "week"}],
            measures=["hours"],
            chart="table",
        ),
        _of(
            entity,
            folder,
            f"{prefix}_hours_by_group",
            filter=_LAST_12_WEEKS,
            group_by=[{"field": "group_id"}],
            measures=["hours", "billable_hours"],
            order="value_desc",
            chart="bar",
        ),
        _of(
            entity,
            folder,
            f"{prefix}_billable_hours_per_week",
            filter=_LAST_12_WEEKS,
            group_by=[{"field": "started_at", "bucket": "week"}],
            measures=["hours", "billable_hours"],
            chart="line",
        ),
    )


BUILTIN_REPORTS += (
    *_worklog_reports("incident_worklog", INCIDENTS, "incident_worklogs"),
    *_worklog_reports("service_request_worklog", SERVICE_REQUESTS, "request_worklogs"),
)


# REQ-CHG-116 "time per stage": the average first visit of each stage, by change type, over the
# changes raised in the last 90 days; two reports, as one holds at most four measures.
BUILTIN_REPORTS += (
    _change(
        "changes_time_in_stages_to_implementation",
        filter=_CHANGE_90,
        group_by=[{"field": "change_type"}],
        measures=[
            "average_time_in_submission",
            "average_time_in_planning",
            "average_time_in_cab_review",
            "average_time_in_implementation",
        ],
        chart="table",
    ),
    _change(
        "changes_time_in_stages_after_implementation",
        filter=_CHANGE_90,
        group_by=[{"field": "change_type"}],
        measures=[
            "average_time_in_acceptance_testing",
            "average_time_in_deployment",
            "average_time_in_review",
            "average_time_in_closure",
        ],
        chart="table",
    ),
)


BUILTIN: Mapping[str, BuiltinReport] = MappingProxyType({r.code: r for r in BUILTIN_REPORTS})
BUILTIN_PREFIX = "builtin:"


def builtin_ref(code: str) -> str:
    """The favourite / copy reference of a built-in report."""
    return f"{BUILTIN_PREFIX}{code}"
