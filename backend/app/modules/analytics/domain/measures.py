"""Standard measures: one definition each, used by every report, widget and counter (REQ-RPT-004).

A measure is declared over field *names* of an entity's reporting source, never over columns, so
the owning module keeps its tables to itself and the meaning of "mean time to resolve" lives in
exactly one place. Filters inside a measure use the shared filter DSL. Labels:
`measure.<entity>.<code>` (name) and `measure.<entity>.<code>.help` (what it counts, shown next
to the number), in en, ar and ur.

Choices from parity file 09 Appendix A: response and resolution times are calendar time with
paused time excluded; SLA measures (business time) arrive with WP-025.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Any


class MeasureKind(StrEnum):
    """How the number is worked out over the visible records."""

    COUNT = "count"  # records
    COUNT_WHERE = "count_where"  # records matching `where`
    RATE = "rate"  # share of records matching `where`, 0-100
    AVERAGE = "average"  # mean of a number field
    TOTAL = "total"  # sum of a number field
    AVERAGE_DURATION = "average_duration"  # mean seconds from `start` to `end`, minus `minus`
    # The `percentile` (0-1) of those seconds, interpolated (REQ-RPT-031 AC2: the 90th).
    PERCENTILE_DURATION = "percentile_duration"
    # VMQA-55: how long the matching records have been open by now: the oldest, and the mean.
    OLDEST_AGE = "oldest_age"
    AVERAGE_AGE = "average_age"


class Unit(StrEnum):
    """What the number means, so the UI formats it (count, duration, percent, money)."""

    COUNT = "count"
    SECONDS = "seconds"
    PERCENT = "percent"
    NUMBER = "number"
    # An amount in the tenant's base currency (VMQA-77): shown as its code and amount, "PKR
    # 391,720" (D-251), and on its own axis beside a count.
    MONEY = "money"


class Better(StrEnum):
    """Which direction is good, for trend colours on KPI tiles (REQ-DSH-008 AC2)."""

    UP = "up"
    DOWN = "down"
    NEUTRAL = "neutral"


@dataclass(frozen=True)
class MeasureSpec:
    """A named measure of one entity."""

    code: str
    kind: MeasureKind
    unit: Unit
    better: Better = Better.NEUTRAL
    field: str | None = None  # AVERAGE, TOTAL
    start: str | None = None  # AVERAGE_DURATION
    end: str | None = None  # AVERAGE_DURATION (records without an end are not averaged)
    minus: str | None = None  # AVERAGE_DURATION: a seconds field to subtract (paused time)
    percentile: float | None = None  # PERCENTILE_DURATION: 0.9 for the 90th
    where: Any = None  # COUNT_WHERE, RATE: a filter DSL tree over the same fields
    # RATE only: the records the share is of (default: all). A group with none of them has no
    # rate (shown as no data), never 0% (WP-045d S4c: success rate is of changes with an outcome).
    of: Any = None
    # D-253, MONEY only: the field that is empty on a record with no amount at all (an asset
    # with no purchase price); the run counts those so the screen says so. Default: `field`.
    priced_by: str | None = None


_OPEN = {"field": "status_category", "op": "in", "value": ["open", "paused"]}

INCIDENT_MEASURES: tuple[MeasureSpec, ...] = (
    MeasureSpec("count", MeasureKind.COUNT, Unit.COUNT),
    MeasureSpec("open_count", MeasureKind.COUNT_WHERE, Unit.COUNT, Better.DOWN, where=_OPEN),
    MeasureSpec(
        "unassigned_open_count",
        MeasureKind.COUNT_WHERE,
        Unit.COUNT,
        Better.DOWN,
        where={
            "and": [
                _OPEN,
                {"field": "group_id", "op": "is_null"},
                {"field": "technician_id", "op": "is_null"},
            ]
        },
    ),
    # VMQA-55 (Haider's report page): how long open incidents have waited, by now.
    MeasureSpec(
        "oldest_open_age",
        MeasureKind.OLDEST_AGE,
        Unit.SECONDS,
        Better.DOWN,
        start="created_at",
        where=_OPEN,
    ),
    MeasureSpec(
        "average_open_age",
        MeasureKind.AVERAGE_AGE,
        Unit.SECONDS,
        Better.DOWN,
        start="created_at",
        where=_OPEN,
    ),
    # D-114 key numbers for dashboards (open records only, like the queue they describe).
    MeasureSpec(
        "overdue_count",
        MeasureKind.COUNT_WHERE,
        Unit.COUNT,
        Better.DOWN,
        where={"and": [_OPEN, {"field": "resolution_due_at", "op": "before_now"}]},
    ),
    MeasureSpec(
        "due_today_count",
        MeasureKind.COUNT_WHERE,
        Unit.COUNT,
        Better.DOWN,
        # Not yet due (after_now): never counted in both overdue_count and this (D-111).
        where={
            "and": [
                _OPEN,
                {"field": "resolution_due_at", "op": "after_now"},
                {"field": "resolution_due_at", "op": "today"},
            ]
        },
    ),
    MeasureSpec(
        "awaiting_response_count",
        MeasureKind.COUNT_WHERE,
        Unit.COUNT,
        Better.DOWN,
        where={"and": [_OPEN, {"field": "first_responded_at", "op": "is_null"}]},
    ),
    MeasureSpec(
        "reopened_count",
        MeasureKind.COUNT_WHERE,
        Unit.COUNT,
        Better.DOWN,
        where={"field": "reopen_count", "op": "gt", "value": 0},
    ),
    MeasureSpec(
        "resolved_count",
        MeasureKind.COUNT_WHERE,
        Unit.COUNT,
        Better.UP,
        where={"field": "resolved_at", "op": "is_not_null"},
    ),
    MeasureSpec(
        "mean_time_to_assign",
        MeasureKind.AVERAGE_DURATION,
        Unit.SECONDS,
        Better.DOWN,
        start="created_at",
        end="first_assigned_at",
    ),
    MeasureSpec(
        "mean_time_to_respond",
        MeasureKind.AVERAGE_DURATION,
        Unit.SECONDS,
        Better.DOWN,
        start="created_at",
        end="first_responded_at",
        minus="paused_seconds",
    ),
    MeasureSpec(
        "mean_time_to_resolve",
        MeasureKind.AVERAGE_DURATION,
        Unit.SECONDS,
        Better.DOWN,
        start="created_at",
        end="resolved_at",
        minus="paused_seconds",
    ),
    MeasureSpec(
        "p90_time_to_resolve",
        MeasureKind.PERCENTILE_DURATION,
        Unit.SECONDS,
        Better.DOWN,
        start="created_at",
        end="resolved_at",
        minus="paused_seconds",
        percentile=0.9,
    ),
    MeasureSpec(
        "reopen_rate",
        MeasureKind.RATE,
        Unit.PERCENT,
        Better.DOWN,
        where={"field": "reopen_count", "op": "gt", "value": 0},
    ),
    MeasureSpec(
        "reassigned_count",
        MeasureKind.COUNT_WHERE,
        Unit.COUNT,
        Better.DOWN,
        where={"field": "reassignment_count", "op": "gt", "value": 0},
    ),
    MeasureSpec(
        "average_reassignments",
        MeasureKind.AVERAGE,
        Unit.NUMBER,
        Better.DOWN,
        field="reassignment_count",
    ),
    # SLA results (REQ-RPT-016, on REQ-SLA-039's fields): compliance is of the records whose
    # target was decided (met or breached), so a group with none shows no rate, never 100%. A
    # record breached and then reopened stays breached once (the flag is per record, AC3).
    MeasureSpec(
        "resolution_compliance",
        MeasureKind.RATE,
        Unit.PERCENT,
        Better.UP,
        where={"field": "resolution_breached", "op": "eq", "value": False},
        of={"field": "resolution_sla_state", "op": "in", "value": ["met", "breached"]},
    ),
    MeasureSpec(
        "resolution_breached_count",
        MeasureKind.COUNT_WHERE,
        Unit.COUNT,
        Better.DOWN,
        where={"field": "resolution_breached", "op": "eq", "value": True},
    ),
    MeasureSpec(
        "first_response_compliance",
        MeasureKind.RATE,
        Unit.PERCENT,
        Better.UP,
        where={"field": "first_response_breached", "op": "eq", "value": False},
        of={"field": "first_response_sla_state", "op": "in", "value": ["met", "breached"]},
    ),
    MeasureSpec(
        "first_response_breached_count",
        MeasureKind.COUNT_WHERE,
        Unit.COUNT,
        Better.DOWN,
        where={"field": "first_response_breached", "op": "eq", "value": True},
    ),
)

# Flow measures (D-114): only in a flow report, which counts per bucket over three timestamps.
FLOW_MEASURES: tuple[MeasureSpec, ...] = (
    MeasureSpec("flow_created", MeasureKind.COUNT, Unit.COUNT),
    MeasureSpec("flow_resolved", MeasureKind.COUNT, Unit.COUNT, Better.UP),
    MeasureSpec("flow_backlog", MeasureKind.COUNT, Unit.COUNT, Better.DOWN),
)
FLOW: Mapping[str, MeasureSpec] = MappingProxyType({m.code: m for m in FLOW_MEASURES})

# The other work item modules count their records (UI pass 3 P6, D-147: each module's built-in
# reports); their own measures (fulfilment time, change success ...) come with their modules.
COUNT_ONLY: tuple[MeasureSpec, ...] = (MeasureSpec("count", MeasureKind.COUNT, Unit.COUNT),)

# Survey sendings (REQ-RPT-018 AC1): the response rate is the sendings answered over the sendings
# made, per group (per survey, say), so several surveys in one report each get their own rate.
SURVEY_INVITE_MEASURES: tuple[MeasureSpec, ...] = (
    *COUNT_ONLY,
    MeasureSpec(
        "response_rate",
        MeasureKind.RATE,
        Unit.PERCENT,
        Better.UP,
        where={"field": "answered", "op": "eq", "value": True},
    ),
)

# Assets' money (WP-049b S2, REQ-AST-036..038): the sum of each asset's book value today and of
# its total cost of ownership. Their fields exist only for those who may see money
# (assets.view_financials), so the measures, and the reports using them, are offered to them
# alone: `available_measures` drops a measure whose field the source does not have.
ASSET_MEASURES: tuple[MeasureSpec, ...] = (
    *COUNT_ONLY,
    # Both are kept in the tenant's base currency (WP-049b S2), so they read as money.
    # An asset with no purchase price is left out of both (its cost lines alone are no total).
    MeasureSpec(
        "book_value_total",
        MeasureKind.TOTAL,
        Unit.MONEY,
        field="book_value",
        priced_by="purchase_price",
    ),
    MeasureSpec(
        "total_cost_total",
        MeasureKind.TOTAL,
        Unit.MONEY,
        field="total_cost",
        priced_by="purchase_price",
    ),
)

# Changes (WP-045d S4c, REQ-CHG-116): how they went. Every field is part of what a viewer of the
# change already sees on its record, and the source holds only the changes they may list, so no
# measure needs a permission of its own. Rates are of a stated set: success of the changes whose
# implementation has an outcome; emergency and retrospective shares of all changes counted.
_OUTCOME_SET = {"field": "implementation_outcome", "op": "is_not_null"}
CHANGE_MEASURES: tuple[MeasureSpec, ...] = (
    *COUNT_ONLY,
    MeasureSpec(
        "success_rate",
        MeasureKind.RATE,
        Unit.PERCENT,
        Better.UP,
        where={
            "field": "implementation_outcome",
            "op": "in",
            "value": ["successful", "successful_with_issues"],
        },
        of=_OUTCOME_SET,
    ),
    MeasureSpec(
        "failed_count",
        MeasureKind.COUNT_WHERE,
        Unit.COUNT,
        Better.DOWN,
        where={"field": "implementation_outcome", "op": "in", "value": ["failed", "backed_out"]},
    ),
    MeasureSpec(
        "emergency_share",
        MeasureKind.RATE,
        Unit.PERCENT,
        Better.DOWN,
        where={"field": "stage_path", "op": "eq", "value": "emergency"},
    ),
    MeasureSpec(
        "retrospective_share",
        MeasureKind.RATE,
        Unit.PERCENT,
        Better.DOWN,
        where={"field": "retrospective", "op": "eq", "value": True},
    ),
    MeasureSpec(
        "freeze_override_count",
        MeasureKind.COUNT_WHERE,
        Unit.COUNT,
        Better.DOWN,
        where={"field": "freeze_overridden", "op": "eq", "value": True},
    ),
    # Actual implementation time only: changes without both actual times are not averaged.
    MeasureSpec(
        "average_implementation_time",
        MeasureKind.AVERAGE,
        Unit.SECONDS,
        Better.DOWN,
        field="implementation_seconds",
    ),
    # REQ-CHG-116 "time per stage": the average first visit of each stage (rework not added).
    MeasureSpec(
        "average_time_in_submission",
        MeasureKind.AVERAGE,
        Unit.SECONDS,
        Better.DOWN,
        field="time_in_submission_seconds",
    ),
    MeasureSpec(
        "average_time_in_planning",
        MeasureKind.AVERAGE,
        Unit.SECONDS,
        Better.DOWN,
        field="time_in_planning_seconds",
    ),
    MeasureSpec(
        "average_time_in_cab_review",
        MeasureKind.AVERAGE,
        Unit.SECONDS,
        Better.DOWN,
        field="time_in_cab_review_seconds",
    ),
    MeasureSpec(
        "average_time_in_implementation",
        MeasureKind.AVERAGE,
        Unit.SECONDS,
        Better.DOWN,
        field="time_in_implementation_seconds",
    ),
    MeasureSpec(
        "average_time_in_acceptance_testing",
        MeasureKind.AVERAGE,
        Unit.SECONDS,
        Better.DOWN,
        field="time_in_acceptance_testing_seconds",
    ),
    MeasureSpec(
        "average_time_in_deployment",
        MeasureKind.AVERAGE,
        Unit.SECONDS,
        Better.DOWN,
        field="time_in_deployment_seconds",
    ),
    MeasureSpec(
        "average_time_in_review",
        MeasureKind.AVERAGE,
        Unit.SECONDS,
        Better.DOWN,
        field="time_in_review_seconds",
    ),
    MeasureSpec(
        "average_time_in_closure",
        MeasureKind.AVERAGE,
        Unit.SECONDS,
        Better.DOWN,
        field="time_in_closure_seconds",
    ),
    MeasureSpec(
        "planned_downtime_total",
        MeasureKind.TOTAL,
        Unit.SECONDS,
        field="planned_downtime_seconds",
    ),
    MeasureSpec(
        "actual_downtime_total",
        MeasureKind.TOTAL,
        Unit.SECONDS,
        Better.DOWN,
        field="actual_downtime_seconds",
    ),
)

# Releases (WP-058b S5b, REQ-REL-060): how they went. As for changes, every field is something a
# viewer of the release already sees, and the source holds only the releases they may list. The
# on-time rate is of the releases whose deployment ended (AC2: ended before its stage's
# scheduled end); a release still deploying is neither on time nor late.
RELEASE_MEASURES: tuple[MeasureSpec, ...] = (
    *COUNT_ONLY,
    MeasureSpec("open_count", MeasureKind.COUNT_WHERE, Unit.COUNT, Better.DOWN, where=_OPEN),
    MeasureSpec(
        "on_time_rate",
        MeasureKind.RATE,
        Unit.PERCENT,
        Better.UP,
        where={"field": "deployed_on_time", "op": "eq", "value": True},
        # Of the deployments that can be judged: ended with a planned end. One with no
        # scheduled end is neither on time nor late (QA 12-14 R4-20: unplanned ones read as 0%).
        of={
            "or": [
                {"field": "deployed_on_time", "op": "eq", "value": True},
                {"field": "deployed_late", "op": "eq", "value": True},
            ]
        },
    ),
    MeasureSpec(
        "overdue_count",
        MeasureKind.COUNT_WHERE,
        Unit.COUNT,
        Better.DOWN,
        where={"and": [_OPEN, {"field": "stage_overdue", "op": "eq", "value": True}]},
    ),
    MeasureSpec(
        "failed_count",
        MeasureKind.COUNT_WHERE,
        Unit.COUNT,
        Better.DOWN,
        where={
            "field": "status",
            "op": "in",
            "value": ["deployment_failed", "deployment_rolled_back"],
        },
    ),
    MeasureSpec(
        "average_approval_turnaround",
        MeasureKind.AVERAGE,
        Unit.SECONDS,
        Better.DOWN,
        field="approval_turnaround_seconds",
    ),
)

# Worklogs (REQ-RPT-017; 0237): the time logged, the billable part, and the technicians' time
# cost (minutes x rate at logging time). Only the technicians' cost: a record's whole cost also
# has its other costs and task costs, so it is never named "cost" alone (lane B).
WORKLOG_MEASURES: tuple[MeasureSpec, ...] = (
    MeasureSpec("count", MeasureKind.COUNT, Unit.COUNT),
    MeasureSpec("hours", MeasureKind.TOTAL, Unit.NUMBER, field="hours"),
    MeasureSpec("billable_hours", MeasureKind.TOTAL, Unit.NUMBER, field="billable_hours"),
    MeasureSpec("technician_cost", MeasureKind.TOTAL, Unit.NUMBER, field="technician_cost"),
)
WORKLOG_ENTITIES = tuple(
    f"{code}_worklog" for code in ("incident", "service_request", "problem", "change", "release")
)

# Problems (REQ-PRB-073, REQ-RPT-020): how many are open and found, and how long each step takes
# from the problem's creation: to the root cause (its first move into "root cause found", AC1),
# to a known error, and to resolution (paused time left out, as for incidents).
PROBLEM_MEASURES: tuple[MeasureSpec, ...] = (
    *COUNT_ONLY,
    MeasureSpec("open_count", MeasureKind.COUNT_WHERE, Unit.COUNT, Better.DOWN, where=_OPEN),
    MeasureSpec(
        "known_error_count",
        MeasureKind.COUNT_WHERE,
        Unit.COUNT,
        Better.NEUTRAL,
        where={"field": "known_error_at", "op": "is_not_null"},
    ),
    MeasureSpec(
        "accepted_count",
        MeasureKind.COUNT_WHERE,
        Unit.COUNT,
        Better.NEUTRAL,
        where={"field": "accepted_at", "op": "is_not_null"},
    ),
    MeasureSpec(
        "resolved_count",
        MeasureKind.COUNT_WHERE,
        Unit.COUNT,
        Better.UP,
        where={"field": "resolved_at", "op": "is_not_null"},
    ),
    MeasureSpec(
        "mean_time_to_root_cause",
        MeasureKind.AVERAGE_DURATION,
        Unit.SECONDS,
        Better.DOWN,
        start="created_at",
        end="root_cause_found_at",
    ),
    MeasureSpec(
        "mean_time_to_known_error",
        MeasureKind.AVERAGE_DURATION,
        Unit.SECONDS,
        Better.DOWN,
        start="created_at",
        end="known_error_at",
    ),
    MeasureSpec(
        "mean_time_to_resolve",
        MeasureKind.AVERAGE_DURATION,
        Unit.SECONDS,
        Better.DOWN,
        start="created_at",
        end="resolved_at",
        minus="paused_seconds",
    ),
)

# Consumable stock levels (VMQA-87): how many stock rows, and how many units in them.
STOCK_MEASURES: tuple[MeasureSpec, ...] = (
    *COUNT_ONLY,
    MeasureSpec("quantity_total", MeasureKind.TOTAL, Unit.NUMBER, field="quantity"),
)

# Software licences (BID-058): seats bought and allocated per group, and (assets.view_financials
# only: the field exists for them alone) the purchase cost in the tenant's base currency. A
# licence priced in another currency or not priced is left out of the sum, and counted.
LICENCE_MEASURES: tuple[MeasureSpec, ...] = (
    *COUNT_ONLY,
    MeasureSpec("seats_bought_total", MeasureKind.TOTAL, Unit.NUMBER, field="quantity"),
    MeasureSpec("seats_allocated_total", MeasureKind.TOTAL, Unit.NUMBER, field="seats_allocated"),
    MeasureSpec("seats_free_total", MeasureKind.TOTAL, Unit.NUMBER, field="seats_free"),
    MeasureSpec(
        "licence_cost_total",
        MeasureKind.TOTAL,
        Unit.MONEY,
        field="purchase_cost",
        priced_by="purchase_cost",
    ),
)

MEASURES: Mapping[str, Mapping[str, MeasureSpec]] = MappingProxyType(
    {
        "incident": MappingProxyType({m.code: m for m in INCIDENT_MEASURES}),
        "asset": MappingProxyType({m.code: m for m in ASSET_MEASURES}),
        "software_licence": MappingProxyType({m.code: m for m in LICENCE_MEASURES}),
        "consumable_stock": MappingProxyType({m.code: m for m in STOCK_MEASURES}),
        "change": MappingProxyType({m.code: m for m in CHANGE_MEASURES}),
        "release": MappingProxyType({m.code: m for m in RELEASE_MEASURES}),
        "problem": MappingProxyType({m.code: m for m in PROBLEM_MEASURES}),
        "survey_invite": MappingProxyType({m.code: m for m in SURVEY_INVITE_MEASURES}),
        **{e: MappingProxyType({m.code: m for m in WORKLOG_MEASURES}) for e in WORKLOG_ENTITIES},
        **{
            entity: MappingProxyType({m.code: m for m in COUNT_ONLY})
            # The CMDB's two sources (lane B's #606): how many, by what; no measure of their own.
            # Survey results (lane C, D-195): sendings, responses and answers, counted.
            for entity in (
                "service_request",
                "cmdb_ci",
                "cmdb_relationship",
                "survey_response",
                "survey_answer",
            )
        },
    }
)


def measures_of(entity: str) -> Mapping[str, MeasureSpec]:
    """The standard measures of `entity` (empty when it has none yet)."""
    return MEASURES.get(entity, MappingProxyType({}))


def measure_problems(spec: MeasureSpec) -> list[str]:
    """Shape errors in a declaration (programming errors; checked by the domain tests)."""
    needs = {
        MeasureKind.COUNT: (),
        MeasureKind.COUNT_WHERE: ("where",),
        MeasureKind.RATE: ("where",),
        MeasureKind.AVERAGE: ("field",),
        MeasureKind.TOTAL: ("field",),
        MeasureKind.AVERAGE_DURATION: ("start", "end"),
        MeasureKind.PERCENTILE_DURATION: ("start", "end", "percentile"),
        MeasureKind.OLDEST_AGE: ("start",),
        MeasureKind.AVERAGE_AGE: ("start",),
    }[spec.kind]
    return [f"{spec.code}: {name} missing" for name in needs if getattr(spec, name) is None]
