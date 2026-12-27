"""Report definition + reporting source → one SELECT (architecture.md §6.10, ADR-033).

The SELECT is the source's own scope-filtered list query with its columns replaced by groupings
and aggregates, the report's filter added, and nothing removed. Every name in the definition is
resolved against the source; user input becomes bound parameters through the filter DSL, never
SQL text. PostgreSQL dialect only for now; ClickHouse comes as a second dialect at V1 (ADR-008).
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from typing import Any, NoReturn
from zoneinfo import ZoneInfo

from sqlalchemy import (
    BigInteger,
    ColumnElement,
    DateTime,
    Float,
    Integer,
    Select,
    and_,
    case,
    cast,
    column,
    distinct,
    func,
    literal,
    or_,
    select,
    true,
    values,
)
from sqlalchemy.dialects.postgresql import aggregate_order_by

from app.core.errors import FieldError, PermissionDenied, ValidationFailed
from app.modules.analytics.domain import people
from app.modules.analytics.domain.definition import (
    AGE_BUCKETS,
    CYCLIC_BUCKETS,
    ChartType,
    DateBucket,
    FlowSpec,
    ReportDefinition,
    ResultOrder,
)
from app.modules.analytics.domain.measures import FLOW, MeasureKind, MeasureSpec, Unit, measures_of
from app.modules.analytics.service.related import relation_of, with_joins
from app.shared.api.filters import FieldType, compile_filter
from app.shared.reporting import Dimension, DimensionKind, ReportingSource


@dataclass(frozen=True)
class CompiledGroup:
    """One grouping of the compiled query."""

    field: str
    dimension: Dimension
    bucket: DateBucket | None


@dataclass(frozen=True)
class CompiledReport:
    """What the runner executes and how to read its rows."""

    grouped: Select[Any]  # one row per group: keys..., measures...
    where: ColumnElement[bool]  # the report's filter (records exports reuse it)
    totals: Select[Any]  # one row: measures over every visible record
    groups: tuple[CompiledGroup, ...]
    measures: tuple[MeasureSpec, ...]
    # The rows the report was compiled over: the source's, narrowed by `check_people` to the
    # viewer's own groups when DSH-040 says so. A reader of the records behind the report (a
    # records export, the records view) reads these, never the caller's un-narrowed source
    # (lane B's review of #777 and #779). Required, so no compile path can leave it out.
    rows: Select[Any]
    # D-199: grouped and totals end with one more column, the protected contributions counted;
    # `withhold_small_groups` reads and drops it. None: the source has no such rule.
    minimum_group: int | None = None
    # The zone the dates were read in: the caller's, or the tenant's for anonymous results.
    zone: str | None = None
    # REQ-RPT-031 AC1: with two groupings, one row per first-grouping value over all of its
    # second ones (k0, measures..., and the D-199 guard column when the source has one).
    subtotals: Select[Any] | None = None
    # D-210: the part of the result a group's first key adds up within (an answer value: its
    # question); None: the whole result is one part. Read by withhold_small_groups.
    partition: Callable[[Any], Any] | None = None
    # RPT-033 (S4a): a matrix's column totals, one row per second-grouping value over all of the
    # first ones (k1, measures..., and the D-199 guard column when the source has one).
    column_totals: Select[Any] | None = None
    # D-253: one row, how many of the records behind a money measure have no amount (an asset
    # with no price), so the screen says so instead of a silent zero. None: no money measure.
    missing: Select[Any] | None = None


@dataclass(frozen=True)
class Withheld:
    """A run's rows and totals after D-199's rule, and how many groups it withheld."""

    rows: list[Any]
    totals: tuple[Any, ...]
    groups: int
    totals_withheld: bool


def withhold_small_groups(compiled: CompiledReport, rows: Sequence[Any], totals: Any) -> Withheld:  # noqa: ANN401 - a result row
    """Drop each group counting 1 to minimum - 1 protected contributions, and the guard column.

    The totals are withheld (None) when they count too few themselves, or when any group was
    withheld: the totals less the groups shown would give that group away. D-210: no part of
    the result (all of it, or an answer value's question) is left with exactly one withheld
    group, or that part's total, known from another report, less its groups shown would name
    it; its next smallest group goes too.
    """
    minimum = compiled.minimum_group
    if minimum is None:
        return Withheld(list(rows), tuple(totals), 0, totals_withheld=False)

    def small(count: Any) -> bool:  # noqa: ANN401 - a COUNT result
        return 0 < int(count or 0) < minimum

    hidden = complement([tuple(r) for r in rows], small, compiled.partition)
    kept = [tuple(r)[:-1] for i, r in enumerate(rows) if i not in hidden]
    withheld = len(rows) - len(kept)
    hide_totals = withheld > 0 or small(totals[-1])
    shown = tuple(None for _ in compiled.measures) if hide_totals else tuple(totals)[:-1]
    return Withheld(kept, shown, withheld, totals_withheld=hide_totals)


def complement(
    rows: Sequence[tuple[Any, ...]],
    small: Callable[[Any], bool],
    partition: Callable[[Any], Any] | None,
) -> set[int]:
    """The indexes of the rows to withhold: the small ones, and D-210's complements.

    Rows are (key, ..., guard). Within each part (by `partition` of the first key; None: one
    part), exactly one small row would be worked out from the part's total, so the part's next
    smallest row by its guard count is withheld with it (lane B's item 56; the coordinator's
    condition on the one-grouping answers report).
    """
    hidden = {i for i, r in enumerate(rows) if small(r[-1])}
    parts: dict[Any, list[int]] = {}
    for index, row in enumerate(rows):
        parts.setdefault(partition(row[0]) if partition is not None else None, []).append(index)
    for members in parts.values():
        if sum(1 for i in members if i in hidden) != 1:
            continue
        shown = [i for i in members if i not in hidden]
        if shown:
            hidden.add(min(shown, key=lambda i: (int(rows[i][-1] or 0), i)))
    return hidden


def cut_and_withhold(
    compiled: CompiledReport,
    limit: int | None,
    grouped: Sequence[Any],
    totals: Any,  # noqa: ANN401 - a result row
) -> tuple[Withheld, bool]:
    """The rows shown after a top-N cut and D-199's rule, and whether the result was cut.

    `grouped` is the grouped query's rows, one more than `limit` when there are more. Every
    caller (the run, exports, scheduled copies) goes through here, so none shows more than
    `limit` rows. On a protected source a cut result shows no totals at all, whatever the cut
    groups hold: only the groups shown were checked against the floor, and the totals less them
    would give a cut group away (lane B's reading of the leak, 2026-12-06).
    """
    truncated = limit is not None and len(grouped) > limit
    shown = withhold_small_groups(compiled, grouped[:limit] if truncated else grouped, totals)
    if truncated and compiled.minimum_group is not None:
        shown = replace(shown, totals=tuple(None for _ in compiled.measures), totals_withheld=True)
    return shown, truncated


def withhold_subtotals(
    compiled: CompiledReport, grouped: Sequence[Any], subtotals: Sequence[Any]
) -> list[tuple[Any, ...]]:
    """The subtotals shown, without the guard column (D-199, the coordinator's S3 condition).

    A subtotal is left out when it counts too few itself, or when any of its own groups was
    withheld: the subtotal less its groups shown would give that group away.
    """
    minimum = compiled.minimum_group
    if minimum is None:
        return [tuple(r) for r in subtotals]

    def small(count: Any) -> bool:  # noqa: ANN401 - a COUNT result
        return 0 < int(count or 0) < minimum

    rows = [tuple(r) for r in grouped]
    totals = [tuple(r) for r in subtotals]
    hiding = {r[0] for r in rows if small(r[-1])}
    return [r[:-1] for r in totals if not small(r[-1]) and r[0] not in hiding]


# D-202: the date conditions and groupings a whole-weeks source allows. "This week" went with
# D-203: only closed weeks count, so it would always be empty.
WHOLE_WEEK_OPS = frozenset({"last_week", "this_month", "last_month"})
NOT_A_RANGE = frozenset({"is_null", "is_not_null"})
WHOLE_WEEK_BUCKETS = frozenset(
    {DateBucket.WEEK, DateBucket.MONTH, DateBucket.QUARTER, DateBucket.YEAR}
)
WHOLE_WEEKS = "survey_dates_whole_weeks"


def filter_conditions(node: Any) -> list[dict[str, Any]]:  # noqa: ANN401 - filter DSL JSON tree
    """Every `{field, op, value}` condition in a filter tree."""
    if not isinstance(node, dict):
        return []
    for key in ("and", "or"):
        if key in node:
            return [c for child in node[key] for c in filter_conditions(child)]
    return [node]


def pinned_to(node: Any, exempt: tuple[str, frozenset[str]] | None) -> bool:  # noqa: ANN401 - filter DSL JSON tree
    """Whether the filter as a whole keeps only `exempt`'s values (its top level, or an AND)."""
    if exempt is None or not isinstance(node, dict):
        return False
    field, values = exempt
    if "and" in node:
        return any(pinned_to(child, exempt) for child in node["and"])
    if node.get("field") != field:
        return False
    op, value = node.get("op"), node.get("value")
    if op == "eq":
        return str(value) in values
    if op == "in" and isinstance(value, list) and value:
        return all(str(v) in values for v in value)
    return False


def _conjuncts(node: Any) -> list[dict[str, Any]]:  # noqa: ANN401 - filter DSL JSON tree
    """The parts a filter's rows must all meet: its top level, through nested ANDs only."""
    if not isinstance(node, dict):
        return []
    if "and" in node:
        return [c for child in node["and"] for c in _conjuncts(child)]
    return [node]


ONE_GROUPING = "survey_one_grouping"
FILTER_LIMITED = "survey_filter_limited"
ONE_SURVEY = "survey_one_required"


def check_anonymous_shape(definition: ReportDefinition, source: ReportingSource) -> None:
    """D-210: where D-202 holds, ONE survey, ONE grouping and only date filters besides (422).

    Haider, 2026-12-07 (lane B's item 56): two reports set side by side could work out a group
    one of them withholds (a report by priority less one by group and priority). A single
    grouping takes away the finer report; pinning exactly one survey (`eq`, lane B's #800
    review) takes away "all surveys" less "survey A", which would give the other surveys'
    withheld groups. It narrows the comparison, it does not end it: two date ranges that
    overlap (a quarter and two of its months) still differ by one period, which is with Haider.
    A saved report or widget built before is never changed: it is refused with this reason
    when it runs.
    """
    small = source.small_groups
    if small is None or not whole_weeks_apply(definition, source):
        return
    if len(definition.group_by) > 1:
        _invalid("group_by[1]", ONE_GROUPING)
    survey_field = next(iter(sorted(small.filter_fields)), None)  # the survey (one field)
    dated = {FieldType.DATETIME, FieldType.DATE}
    surveys = 0
    for part in _conjuncts(definition.filter_json()):
        # Only a survey `eq` the whole filter must meet pins it: under an `or` ("survey A, or
        # any survey's answers in week W") it would leave every survey in, so it is refused
        # (lane B's #800 re-check). Dates may sit anywhere, an `or` of dates too.
        if part.get("field") == survey_field and part.get("op") == "eq":
            surveys += 1
            continue
        for condition in filter_conditions(part):
            found = source.fields.fields.get(str(condition.get("field")))
            if found is None or found.type not in dated:
                _invalid("filter", FILTER_LIMITED)  # another field, or a survey by in / not / or
    if survey_field is not None and surveys != 1:
        _invalid("filter", ONE_SURVEY if surveys == 0 else FILTER_LIMITED)


def with_default_survey(definition: ReportDefinition, source: ReportingSource) -> ReportDefinition:
    """A built-in report as it opens where D-210 asks for one survey: on the latest one.

    The coordinator (#800): a pinned `eq` the user can change, so the rule still holds and the
    built-ins stay usable. Unchanged where D-210 does not apply, where a survey is already
    pinned, or when the tenant has no published survey (the report then asks for one).
    """
    small = source.small_groups
    if small is None or small.default_pin is None or not whole_weeks_apply(definition, source):
        return definition
    field = next(iter(sorted(small.filter_fields)), None)
    if field is None:
        return definition
    tree = definition.filter_json()
    if any(c.get("field") == field for c in filter_conditions(tree)):
        return definition
    pin = {"field": field, "op": "eq", "value": small.default_pin}
    pinned = pin if tree is None else {"and": [tree, pin]}
    return ReportDefinition.model_validate(
        {**definition.model_dump(by_alias=True), "filter": pinned}
    )


def check_whole_weeks(definition: ReportDefinition, source: ReportingSource) -> None:
    """D-202: on a whole-weeks source, dates only in whole calendar weeks or wider (422)."""
    small = source.small_groups
    if small is None or not small.whole_weeks:
        return
    tree = definition.filter_json()
    if pinned_to(tree, small.exempt):
        return
    if definition.flow is not None:  # a created-vs-resolved flow counts by day
        _invalid("flow", WHOLE_WEEKS)
    dated = {FieldType.DATETIME, FieldType.DATE}
    for condition in filter_conditions(tree):
        found = source.fields.fields.get(str(condition.get("field")))
        if found is None or found.type not in dated:
            continue
        if condition.get("op") not in WHOLE_WEEK_OPS | NOT_A_RANGE:
            _invalid("filter", WHOLE_WEEKS)
    for index, group in enumerate(definition.group_by):
        dimension = source.dimensions.get(group.field)
        dated_group = dimension is not None and dimension.kind == DimensionKind.DATETIME
        if dated_group and group.bucket not in WHOLE_WEEK_BUCKETS:
            _invalid(f"group_by[{index}]", WHOLE_WEEKS)


# Python's weekday() of each first day of the week (Monday 0). Saturday is the users' setting
# already (0067); a tenant's report setting may name it too (REQ-RPT-028 AC2).
FIRST_WEEKDAY = {"monday": 0, "saturday": 5, "sunday": 6}


def days_into_week(day: date, week_start: str) -> int:
    """How many days `day` is past its week's first day (0 on that day)."""
    return (day.weekday() - FIRST_WEEKDAY.get(week_start, 0)) % 7


def current_week_start(now: datetime, zone: str, week_start: str) -> datetime:
    """The start of the current week in `zone`, by the tenant's first day of the week."""
    local = now.astimezone(ZoneInfo(zone))
    today = local.date()
    offset = days_into_week(today, week_start)
    return datetime.combine(today - timedelta(days=offset), time(0), tzinfo=ZoneInfo(zone))


def whole_weeks_apply(definition: ReportDefinition, source: ReportingSource) -> bool:
    """Whether D-202 and D-203 hold for this run (an anonymous survey may be in it)."""
    small = source.small_groups
    if small is None or not small.whole_weeks:
        return False
    return not pinned_to(definition.filter_json(), small.exempt)


def date_zone(definition: ReportDefinition, source: ReportingSource, zone: str) -> str:
    """The zone a run reads dates in: the tenant's where whole weeks apply, else `zone`.

    Lane B's #725 review: the request's zone is the caller's to choose, so stepping it from
    +14 to -12 would move every boundary by a day and let two runs isolate an answer.
    """
    if not whole_weeks_apply(definition, source):
        return zone
    small = source.small_groups
    return (small.zone if small is not None else None) or "UTC"


def closed_weeks_only(
    definition: ReportDefinition, source: ReportingSource, now: datetime, zone: str, week_start: str
) -> ColumnElement[bool] | None:
    """D-203: on a whole-weeks source, only what falls before the current week counts.

    None when it does not apply (no anonymous survey, or the report keeps to surveys that are
    not anonymous, as for D-202).
    """
    small = source.small_groups
    if small is None or small.closed_on is None or not whole_weeks_apply(definition, source):
        return None
    cut: ColumnElement[bool] = small.closed_on < current_week_start(now, zone, week_start)
    return cut


def _invalid(field: str, code: str) -> NoReturn:
    raise ValidationFailed(
        code="invalid_report",
        errors=[FieldError(field=field, code=code, message_key=f"errors.field.{code}")],
    )


def _check_records(definition: ReportDefinition, source: ReportingSource) -> None:
    """Chosen record columns and sort keys must be fields of the entity, each once."""
    fields = source.fields.fields
    for index, name in enumerate(definition.columns or []):
        if name not in fields:
            _invalid(f"columns[{index}]", "unknown_column")
    if definition.columns is not None and len(set(definition.columns)) != len(definition.columns):
        _invalid("columns", "duplicate_column")
    for index, key in enumerate(definition.sort):
        if key.field not in fields:
            _invalid(f"sort[{index}].field", "unknown_column")
        elif fields[key.field].array:
            # A multiple choice has no one value to order by, nor a keyset to page on (lane B).
            _invalid(f"sort[{index}].field", "column_not_sortable")


def named_fields(definition: ReportDefinition) -> list[str]:
    """Every field name a definition uses: filter, groupings, columns and sort."""
    names = _filter_fields(definition.filter_json()) if definition.filter is not None else []
    names += [group.field for group in definition.group_by]
    names += list(definition.columns or [])
    names += [key.field for key in definition.sort]
    return names


def check_withheld(definition: ReportDefinition, source: ReportingSource) -> None:
    """A field the viewer's roles hide or mask is refused as such (ADR-047 §5), never unknown.

    The source already leaves it out, so without this the definition would read as invalid;
    the viewer is told the field is not available to them, and nothing about its values.
    """
    if source.withheld and any(name in source.withheld for name in named_fields(definition)):
        raise PermissionDenied(code="field_not_permitted")
    # A measure over a withheld field is refused the same way (the worklogs' technician cost
    # without view_costs, lane B): never an unknown measure, never a total of nothing.
    specs = measures_of(source.entity)
    for code in definition.measures:
        spec = specs.get(code)
        used = (spec.field, spec.start, spec.end, spec.minus) if spec is not None else ()
        if source.withheld and any(name in source.withheld for name in used if name):
            raise PermissionDenied(code="field_not_permitted")


def check_people(definition: ReportDefinition, source: ReportingSource) -> ReportingSource:
    """REQ-DSH-040: measures about one person only for those who may see them.

    Returns the source to compile against: as it is, or narrowed to the viewer's own support
    groups' records (`reports.view_people_measures` at "group"; none when they have no group).
    Raises 403 `people_measures_not_permitted` otherwise, which the report library and the
    widget catalogue read as "not available to you" and leave the report out.
    """
    persons = source.persons | frozenset(
        name for name, dim in source.dimensions.items() if dim.is_person
    )
    access = source.people
    found = people.verdict(
        entity=source.entity,
        persons=persons,
        measures=list(definition.measures),
        group_fields=[group.field for group in definition.group_by],
        filter_tree=definition.filter_json() if definition.filter is not None else None,
        viewer=access.viewer_id if access is not None else None,
        scope=access.scope if access is not None else None,
    )
    if found is people.Verdict.ALLOWED:
        return source
    group = source.fields.fields.get("group_id")
    if found is people.Verdict.OWN_GROUPS and access is not None and group is not None:
        # The record's group, not the person's (see domain/people.py).
        return replace(source, rows=source.rows.where(group.column.in_(list(access.group_ids))))
    raise PermissionDenied(code=people.NOT_PERMITTED)


def _filter_fields(tree: Any) -> list[str]:  # noqa: ANN401 - filter DSL JSON tree
    if isinstance(tree, dict):
        if "field" in tree:
            return [str(tree["field"])]
        nodes = tree.get("and") or tree.get("or") or []
        return [name for node in nodes for name in _filter_fields(node)]
    return []


def available_measures(source: ReportingSource) -> dict[str, MeasureSpec]:
    """Standard measures whose fields this source offers (others wait for their module's data)."""
    out: dict[str, MeasureSpec] = {}
    for code, spec in measures_of(source.entity).items():
        names = [n for n in (spec.field, spec.start, spec.end, spec.minus) if n is not None]
        names += _filter_fields(spec.where) + _filter_fields(spec.of)
        if all(source.fields.get(n) is not None for n in names):
            out[code] = spec
    return out


def _aged(column: Any, now: datetime) -> ColumnElement[Any]:  # noqa: ANN401 - SQLAlchemy column
    # Index into AGE_BUCKETS (0 = youngest), so the natural order is the age order.
    whens = [
        (column > now - timedelta(days=high), index)
        for index, (_code, _low, high) in enumerate(AGE_BUCKETS)
        if high is not None
    ]
    return case(*whens, else_=len(AGE_BUCKETS) - 1)


def _bucketed(column: Any, bucket: DateBucket, zone: str, week_start: str) -> ColumnElement[Any]:  # noqa: ANN401 - SQLAlchemy column
    # The day, week... of the viewer's zone: `timezone(zone, t)` turns the UTC instant into the
    # zone's wall-clock time, which date_trunc then cuts (REQ-DSH-044 AC1, AC3). PostgreSQL weeks
    # start on Monday; a week starting on another day (the tenant setting, Appendix A) is the
    # Monday week of the day that many days later, moved back by them (Sunday: 1, Saturday: 2).
    local = func.timezone(zone, column)
    if bucket == DateBucket.HOUR_OF_DAY:  # 0 to 23 on the zone's clock (S4b)
        return cast(func.extract("hour", local), Integer)
    if bucket == DateBucket.DAY_OF_WEEK:  # ISO: 1 Monday to 7 Sunday, on the zone's calendar
        return cast(func.extract("isodow", local), Integer)
    shift = (7 - FIRST_WEEKDAY.get(week_start, 0)) % 7
    if bucket == DateBucket.WEEK and shift:
        days = timedelta(days=shift)
        return func.date_trunc("week", local + days) - days
    return func.date_trunc(bucket.value, local)


def key_expression(
    source: ReportingSource, group: "CompiledGroup", *, now: datetime, zone: str, week_start: str
) -> ColumnElement[Any]:
    """A grouping's value per record, as the run groups by it (and a cell drill matches it)."""
    column = source.fields.fields[group.field].column
    if group.bucket == DateBucket.AGE:
        return _aged(column, now)
    if group.bucket is not None:
        return _bucketed(column, group.bucket, zone, week_start)
    expression: ColumnElement[Any] = column  # an ORM column attribute
    return expression


def week_position(weekday: ColumnElement[Any], week_start: str) -> ColumnElement[Any]:
    """0 for the tenant's first day of the week, 6 for its last (from an ISO weekday 1 to 7)."""
    return (weekday - 1 - FIRST_WEEKDAY.get(week_start, 0) + 7) % 7


def _column(source: ReportingSource, name: str | None, path: str) -> Any:  # noqa: ANN401 - SQLAlchemy column
    field = source.fields.get(name or "")
    if field is None:  # available_measures() keeps these out; a guard for programming errors
        _invalid(path, "measure_not_available")
    return field.column


def _measure_sql(
    spec: MeasureSpec, source: ReportingSource, now: datetime, path: str
) -> ColumnElement[Any]:
    if spec.kind in {MeasureKind.COUNT_WHERE, MeasureKind.RATE}:
        where = compile_filter(spec.where, source.fields, now=now, path=f"{path}.where")
        if spec.kind == MeasureKind.COUNT_WHERE:
            return func.count().filter(where)
        # The share is of `of` when given (success of changes with an outcome), else of all; a
        # group with none of them has no rate, never 0% and never a division by zero.
        base: ColumnElement[Any] = func.count()
        if spec.of is not None:
            of = compile_filter(spec.of, source.fields, now=now, path=f"{path}.of")
            base = func.count().filter(of)
            where = and_(where, of)
        matched = func.count().filter(where)
        return case((base == 0, None), else_=100.0 * cast(matched, Float) / base)
    if spec.kind == MeasureKind.AVERAGE:
        return func.avg(_column(source, spec.field, path))
    if spec.kind == MeasureKind.TOTAL:
        return func.sum(_column(source, spec.field, path))
    if spec.kind in DURATIONS:
        return _duration_sql(spec, source, now, path)
    return func.count()


DURATIONS = frozenset(
    {
        MeasureKind.AVERAGE_DURATION,
        MeasureKind.PERCENTILE_DURATION,
        MeasureKind.OLDEST_AGE,
        MeasureKind.AVERAGE_AGE,
    }
)


def _duration_sql(
    spec: MeasureSpec, source: ReportingSource, now: datetime, path: str
) -> ColumnElement[Any]:
    """Seconds from `start` to `end` less `minus` (their mean or percentile), or ages by now."""
    if spec.kind in {MeasureKind.OLDEST_AGE, MeasureKind.AVERAGE_AGE}:
        # Seconds each matching record has been open by `now` (VMQA-55): the oldest, or the mean.
        age = func.extract("epoch", literal(now) - _column(source, spec.start, path))
        aggregate = func.max(age) if spec.kind == MeasureKind.OLDEST_AGE else func.avg(age)
        if spec.where is None:
            return aggregate
        return aggregate.filter(
            compile_filter(spec.where, source.fields, now=now, path=f"{path}.where")
        )
    end = _column(source, spec.end, path)
    seconds: ColumnElement[Any] = func.extract("epoch", end - _column(source, spec.start, path))
    if spec.minus is not None:
        minus = _column(source, spec.minus, path)
        seconds = seconds - func.coalesce(minus, literal(0, BigInteger))
    if spec.kind == MeasureKind.PERCENTILE_DURATION and spec.percentile is not None:
        # Records without an end are left out, as from the mean (REQ-RPT-031 AC2).
        return func.percentile_cont(spec.percentile).within_group(seconds).filter(end.is_not(None))
    return func.avg(seconds).filter(end.is_not(None))


def _groups(definition: ReportDefinition, source: ReportingSource) -> list[CompiledGroup]:
    groups: list[CompiledGroup] = []
    # One field twice only with two different buckets: a weekday by hour of the same time is the
    # busy-hours heatmap (S4b); the same grouping twice is no second axis.
    seen: set[tuple[str, DateBucket | None]] = set()
    for index, group in enumerate(definition.group_by):
        path = f"group_by[{index}]"
        field = source.fields.get(group.field)
        dimension = source.dimensions.get(group.field)
        if field is None or dimension is None:
            _invalid(f"{path}.field", "unknown_dimension")
        if (group.field, group.bucket) in seen:
            _invalid(f"{path}.field", "duplicate_dimension")
        seen.add((group.field, group.bucket))
        if field.array:
            # Multiple choice counts a record once per chosen value; grouping by it needs the
            # report to say so on screen. Not at MVP (REQ-RPT-013 covers single choice).
            _invalid(f"{path}.field", "dimension_not_groupable")
        is_date = dimension.kind == DimensionKind.DATETIME or field.type in {
            FieldType.DATETIME,
            FieldType.DATE,
        }
        if is_date and group.bucket is None:
            _invalid(f"{path}.bucket", "bucket_required")
        if not is_date and group.bucket is not None:
            _invalid(f"{path}.bucket", "bucket_not_allowed")
        groups.append(CompiledGroup(group.field, dimension, group.bucket))
    return groups


# A flow report reads these fields; an entity without them has no flow report (D-114).
FLOW_FIELDS = ("created_at", "resolved_at", "closed_at", "status_category", "status_changed_at")


def flow_buckets(flow: FlowSpec, now: datetime, week_start: str) -> list[tuple[datetime, datetime]]:
    """Wall-clock starts of the flow's buckets in `now`'s zone, oldest first, with their ends.

    The current (unfinished) bucket is the last; a bucket ends where the next one starts, so a
    daylight-saving change gives a 23- or 25-hour day (REQ-DSH-044 AC3).
    """
    local = now.replace(tzinfo=None)
    today = local.replace(hour=0, minute=0, second=0, microsecond=0)
    first_day = today - timedelta(days=flow.days - 1)
    if flow.bucket == "day":
        start, step = first_day, "day"
    elif flow.bucket == "week":
        weekday = days_into_week(first_day.date(), week_start)
        start, step = first_day - timedelta(days=weekday), "week"
    else:
        start, step = first_day.replace(day=1), "month"
    out: list[tuple[datetime, datetime]] = []
    while start <= local:
        if step == "day":
            end = start + timedelta(days=1)
        elif step == "week":
            end = start + timedelta(days=7)
        else:
            index = start.year * 12 + start.month
            end = start.replace(year=index // 12, month=index % 12 + 1)
        out.append((start, end))
        start = end
    return out


def compile_flow(
    definition: ReportDefinition,
    source: ReportingSource,
    *,
    now: datetime,
    week_start: str = "monday",
) -> CompiledReport:
    """Per bucket: created, resolved and the backlog at its end, over the viewer's own rows."""
    flow = definition.flow
    if flow is None:  # pragma: no cover - compile_report() routes only flow reports here
        _invalid("flow", "flow_required")
    if definition.group_by:
        _invalid("group_by", "flow_without_groupings")
    for index, code in enumerate(definition.measures):
        if code not in FLOW:
            _invalid(f"measures[{index}]", "unknown_measure")
    if len(set(definition.measures)) != len(definition.measures):
        _invalid("measures", "duplicate_measure")
    fields = source.fields.fields
    if any(name not in fields for name in FLOW_FIELDS):
        _invalid("flow", "flow_not_available")
    zone = now.tzinfo
    buckets = flow_buckets(flow, now, week_start)
    # Wall-clock start (the grouping key the UI shows and drills by) and the bucket's UTC bounds.
    bounds = values(
        column("k", DateTime()),
        column("s", DateTime(timezone=True)),
        column("e", DateTime(timezone=True)),
        name="flow_buckets",
    ).data([(k, k.replace(tzinfo=zone), e.replace(tzinfo=zone)) for k, e in buckets])
    created = fields["created_at"].column
    resolved = fields["resolved_at"].column
    left = func.least(
        resolved,
        fields["closed_at"].column,
        case(
            (fields["status_category"].column == "canceled", fields["status_changed_at"].column),
            else_=None,
        ),
    )
    first, last = buckets[0][0].replace(tzinfo=zone), buckets[-1][1].replace(tzinfo=zone)
    where = (
        compile_filter(definition.filter_json(), source.fields, now=now)
        if definition.filter is not None
        else true()
    )
    rows = (
        source.rows.where(where, created < last, or_(left.is_(None), left >= first))
        .with_only_columns(
            created.label("c"), resolved.label("r"), left.label("l"), maintain_column_froms=True
        )
        .subquery("flow_rows")
    )
    measure_sql = {
        "flow_created": func.count(rows.c.c).filter(
            and_(rows.c.c >= bounds.c.s, rows.c.c < bounds.c.e)
        ),
        "flow_resolved": func.count(rows.c.r).filter(
            and_(rows.c.r >= bounds.c.s, rows.c.r < bounds.c.e)
        ),
        "flow_backlog": func.count(rows.c.c).filter(
            and_(rows.c.c < bounds.c.e, or_(rows.c.l.is_(None), rows.c.l >= bounds.c.e))
        ),
    }
    grouped = (
        select(
            bounds.c.k.label("k0"),
            *[measure_sql[code].label(f"m{i}") for i, code in enumerate(definition.measures)],
        )
        .select_from(bounds)
        .outerjoin(rows, true())
        .group_by(bounds.c.k)
        .order_by(bounds.c.k)
    )
    # Totals: created and resolved over the whole range; the backlog as it is at the end.
    per_bucket = grouped.subquery("flow_per_bucket")
    totals = select(
        *[
            (
                func.array_agg(aggregate_order_by(per_bucket.c[f"m{i}"], per_bucket.c.k0.desc()))[1]
                if code == "flow_backlog"
                else func.sum(per_bucket.c[f"m{i}"])
            )
            for i, code in enumerate(definition.measures)
        ]
    )
    group = CompiledGroup("created_at", source.dimensions["created_at"], DateBucket(flow.bucket))
    specs = tuple(FLOW[code] for code in definition.measures)
    return CompiledReport(grouped, where, totals, (group,), specs, source.rows)


def _specs(definition: ReportDefinition, source: ReportingSource) -> list[MeasureSpec]:
    available = available_measures(source)
    specs: list[MeasureSpec] = []
    for index, code in enumerate(definition.measures):
        spec = available.get(code)
        if spec is None and code in measures_of(source.entity):
            # The measure exists, but its data is not this viewer's to see (assets' money without
            # assets.view_financials): said as such, never as an unknown measure.
            raise PermissionDenied(code="measure_not_permitted", params={"measure": code})
        if spec is None:
            _invalid(f"measures[{index}]", "unknown_measure")
        specs.append(spec)
    if len(set(definition.measures)) != len(definition.measures):
        _invalid("measures", "duplicate_measure")
    return specs


def compile_report(
    definition: ReportDefinition,
    source: ReportingSource,
    *,
    now: datetime,
    zone: str,
    week_start: str = "monday",
) -> CompiledReport:
    """Validate `definition` against `source` and build its queries (422 invalid_report)."""
    if definition.entity != source.entity:  # the caller picked the source by entity
        _invalid("entity", "unknown_entity")
    check_withheld(definition, source)
    # D-202's dates first (a day filter is refused for its dates), then D-210's shape: before
    # anything else is built, as approved (the coordinator, #803's merge with #800).
    check_whole_weeks(definition, source)
    check_anonymous_shape(definition, source)
    # ADR-056: the relations this definition names, LEFT-joined on the owner's visible rows.
    source = with_joins(source, named_fields(definition))
    check_matrix(definition)
    source = check_people(definition, source)
    chosen = date_zone(definition, source, zone)
    if chosen != zone:  # anonymous results: every boundary in the tenant's zone
        zone, now = chosen, now.astimezone(ZoneInfo(chosen))
    if definition.flow is not None:
        return compile_flow(definition, source, now=now, week_start=week_start)
    specs = _specs(definition, source)
    groups = _groups(definition, source)
    _check_records(definition, source)

    where = (
        compile_filter(definition.filter_json(), source.fields, now=now)
        if definition.filter is not None
        else true()
    )
    closed = closed_weeks_only(definition, source, now, zone, week_start)
    if closed is not None:
        where = and_(where, closed)
    keys: list[ColumnElement[Any]] = []
    in_order: list[ColumnElement[Any]] = []
    for index, group in enumerate(groups):
        expression = key_expression(source, group, now=now, zone=zone, week_start=week_start)
        keys.append(expression.label(f"k{index}"))
        # Weekdays run from the tenant's first day of the week (Appendix A), not from Monday.
        in_order.append(
            week_position(expression, week_start)
            if group.bucket == DateBucket.DAY_OF_WEEK
            else keys[-1]
        )
    values = [
        _measure_sql(spec, source, now, f"measures[{i}]").label(f"m{i}")
        for i, spec in enumerate(specs)
    ]
    small = source.small_groups
    # D-199: the protected contributions, counted last and dropped by withhold_small_groups.
    guard = [] if small is None else [func.count(distinct(small.counted)).label("protected")]
    base = source.rows.where(where)
    totals = base.with_only_columns(*values, *guard, maintain_column_froms=True)
    grouped = totals
    if keys:
        grouped = base.with_only_columns(
            *keys, *values, *guard, maintain_column_froms=True
        ).group_by(*[k.element for k in keys])
        # A matrix reads its cells in key order: its axes are the groupings' values, not a ranking.
        order = ResultOrder.KEY if definition.chart == ChartType.MATRIX else definition.order
        grouped = grouped.order_by(*_order(order, in_order, values))
        limit = definition.limit
        if limit is not None:
            grouped = grouped.limit(limit + 1)  # one extra row tells the caller it was cut
    return CompiledReport(
        grouped,
        where,
        totals,
        tuple(groups),
        tuple(specs),
        source.rows,
        minimum_group=small.minimum if small is not None else None,
        zone=zone,
        subtotals=_subtotals(base, keys, [*values, *guard]),
        partition=(
            small.partitions.get(groups[0].field)
            if small is not None and len(groups) == 1
            else None
        ),
        column_totals=(
            _column_totals(base, keys, [*values, *guard])
            if definition.chart == ChartType.MATRIX
            else None
        ),
        missing=_missing(base, source, specs),
    )


def _missing(
    base: Select[Any], source: ReportingSource, specs: Sequence[MeasureSpec]
) -> Select[Any] | None:
    """D-253: the records with no amount in any money measure's field (one row, one count)."""
    fields = [
        _column(source, spec.priced_by or spec.field, f"measures[{i}]")
        for i, spec in enumerate(specs)
        if spec.unit == Unit.MONEY and (spec.priced_by or spec.field) is not None
    ]
    if not fields:
        return None
    return base.with_only_columns(
        func.count().filter(or_(*[f.is_(None) for f in fields])), maintain_column_froms=True
    )


def _subtotals(
    base: Select[Any], keys: Sequence[ColumnElement[Any]], columns: Sequence[ColumnElement[Any]]
) -> Select[Any] | None:
    """With two groupings, the first one's subtotals (REQ-RPT-031 AC1); otherwise none."""
    if len(keys) != 2:  # noqa: PLR2004 - a first and a second grouping
        return None
    return (
        base.with_only_columns(keys[0], *columns, maintain_column_froms=True)
        .group_by(keys[0].element)
        .order_by(keys[0].asc().nulls_last())
    )


def _column_totals(
    base: Select[Any], keys: Sequence[ColumnElement[Any]], columns: Sequence[ColumnElement[Any]]
) -> Select[Any] | None:
    """A matrix's column totals: the second grouping's own totals (RPT-033)."""
    if len(keys) != 2:  # noqa: PLR2004 - check_matrix makes a matrix's groupings two
        return None
    return (
        base.with_only_columns(keys[1], *columns, maintain_column_froms=True)
        .group_by(keys[1].element)
        .order_by(keys[1].asc().nulls_last())
    )


def check_matrix(definition: ReportDefinition) -> None:
    """A matrix has exactly two groupings and no top-N cut (RPT-033; 422 before any query).

    A cut would leave rows and columns half there and their totals meaningless; a flow report has
    its own shape.
    """
    if definition.chart != ChartType.MATRIX:
        return
    if definition.flow is not None:
        _invalid("chart", "matrix_not_for_flow")
    if len(definition.group_by) != 2:  # noqa: PLR2004 - rows and columns
        _invalid("group_by", "matrix_needs_two_groupings")
    if definition.limit is not None:
        _invalid("limit", "matrix_no_limit")


def records_of(compiled: CompiledReport) -> Select[Any]:
    """The rows behind a compiled report: as narrowed when it was compiled (DSH-040)."""
    return compiled.rows


def _order(
    order: ResultOrder, keys: Sequence[ColumnElement[Any]], values: Sequence[ColumnElement[Any]]
) -> list[ColumnElement[Any]]:
    natural: list[ColumnElement[Any]] = [k.asc().nulls_last() for k in keys]
    if order == ResultOrder.KEY:
        return natural
    first = values[0]
    by_value = first.desc().nulls_last() if order == ResultOrder.VALUE_DESC else first.asc()
    return [by_value, *natural]


def counted_where(definition: ReportDefinition) -> Any:  # noqa: ANN401 - filter DSL JSON tree
    """The condition of the first measure when it counts only some records, else None."""
    if not definition.measures:
        return None
    spec = measures_of(definition.entity).get(definition.measures[0])
    if spec is None or spec.kind != MeasureKind.COUNT_WHERE:
        return None
    return spec.where


def drill_all(definition: ReportDefinition) -> Any:  # noqa: ANN401 - filter DSL JSON tree
    """The list filter behind the totals: the report's filter AND what the first measure counts."""
    parts = [p for p in (definition.filter_json(), counted_where(definition)) if p is not None]
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else {"and": parts}


def drills_by_cell(groups: Sequence[CompiledGroup]) -> bool:
    """Whether a row's records are reached by its cell, as the entity's list has no filter for it.

    An hour of any day or a weekday of any week (S4 option B), or a related record's field
    (ADR-056, lane B's B3). The result says so (`drill_by_cell`), so every screen that drills
    decides from the server, never from its own list of kinds (lane A's #803 review).
    """
    return any(
        group.bucket in CYCLIC_BUCKETS or relation_of(group.field) is not None for group in groups
    )


def drill_filter(
    definition: ReportDefinition,
    groups: Sequence[CompiledGroup],
    keys: Sequence[Any],
    *,
    bucket_bounds: Mapping[int, tuple[str, str]],
) -> Any:  # noqa: ANN401 - filter DSL JSON tree
    """The list filter behind one row (REQ-RPT-037): the report's filter AND each group's value.

    Opening the entity's list with it shows exactly the records counted in that row, because the
    list applies the same scope and the same DSL. `bucket_bounds[i]` is the [from, to) of a date
    bucket as ISO instants. A first measure that counts only some records ("open incidents")
    adds its condition too, so the list holds what the number counts (QA10-P4-22).
    """
    if drills_by_cell(groups):
        return None
    parts: list[Any] = []
    base = drill_all(definition)
    if base is not None:
        parts.append(base)
    for index, (group, key) in enumerate(zip(groups, keys, strict=True)):
        if group.bucket is not None:
            low, high = bucket_bounds[index]
            parts.extend(
                [
                    {"field": group.field, "op": "gte", "value": low},
                    {"field": group.field, "op": "lt", "value": high},
                ]
            )
        elif key is None:
            parts.append({"field": group.field, "op": "is_null"})
        else:
            parts.append({"field": group.field, "op": "eq", "value": key})
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else {"and": parts}
