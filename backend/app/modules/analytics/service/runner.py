"""Run a report for one viewer (WP-035, ADR-033).

1. The entity's provider must exist, its licence feature must be on (checked by the caller
   through the entitlement gate) and the viewer must hold `reports.view` and the entity's list
   permission (REQ-RPT-048).
2. The provider gives the entity as the viewer may see it; the compiler wraps it.
3. The queries run in a read-only transaction as supportx_report on the reporting pool, with the
   interactive time limit; a cancelled query becomes 422 `report_timeout` (REQ-RPT-009 AC1).
4. Each row carries the list filter behind it, so a click opens exactly those records
   (REQ-RPT-037).
"""

import asyncio
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import Database
from app.core.errors import NotFound, PermissionDenied, RateLimited, ValidationFailed
from app.core.tenancy import TenantContext
from app.modules.analytics.domain.definition import (
    AGE_BUCKETS,
    CYCLIC_BUCKETS,
    ChartType,
    DateBucket,
    ReportDefinition,
    ResultOrder,
)
from app.modules.analytics.domain.measures import MeasureKind, MeasureSpec
from app.modules.analytics.domain.people import VIEW_PEOPLE_MEASURES
from app.modules.analytics.service import related
from app.modules.analytics.service.compiler import (
    CompiledGroup,
    CompiledReport,
    Withheld,
    compile_report,
    cut_and_withhold,
    drill_all,
    drill_filter,
    withhold_subtotals,
)
from app.modules.analytics.service.fill import fill_cycle, fill_periods, fills, filter_bounds
from app.modules.analytics.service.matrix import (
    Axis,
    MatrixShape,
    matrix_shape,
    withhold_matrix_totals,
)
from app.modules.identity_access import Subject
from app.shared.api.filters import FieldType
from app.shared.reporting import (
    PeopleAccess,
    ReportingSource,
    SourceProvider,
    UnknownEntityError,
    provider_for,
)

RUN = "reports.view"
# Time to wait for a free slot before telling the user the tenant's report queue is full.
SLOT_WAIT_SECONDS = 5.0
_QUERY_CANCELED = "57014"  # PostgreSQL: canceling statement due to statement timeout


@dataclass(frozen=True)
class ResultRow:
    """One group: its keys (codes, ids, bucket starts), measure values and drill-down filter."""

    keys: tuple[Any, ...]
    values: tuple[float | int | None, ...]
    drill: Any


@dataclass(frozen=True)
class ReportResult:
    """What the viewer sees; labels are applied by the UI from the group and measure metadata."""

    entity: str
    list_path: str
    as_of: datetime
    time_zone: str
    groups: tuple[CompiledGroup, ...]
    measures: tuple[MeasureSpec, ...]
    rows: tuple[ResultRow, ...]
    totals: tuple[float | int | None, ...]
    truncated: bool
    drill_all: Any  # the list filter behind the totals
    # D-199: the fewest protected contributions a shown group holds (None: no such rule), and
    # how many groups, and whether the totals, were withheld for holding fewer.
    minimum_group: int | None = None
    withheld_groups: int = 0
    totals_withheld: bool = False
    # REQ-RPT-031 AC1: with two groupings, the first one's subtotals (D-199 withheld as groups).
    subtotals: tuple[ResultRow, ...] = ()
    # REQ-RPT-031 AC3: a top-N report's "others": the totals less the groups shown, for measures
    # that add up (counts and sums); None for the rest, and when the totals are withheld.
    others: tuple[float | int | None, ...] | None = None
    # REQ-RPT-028 AC1: empty periods were filled only up to fill.MAX_PERIODS (the screen says so).
    periods_capped: bool = False
    # RPT-033 (S4a), a matrix only: its column totals (the second grouping's, D-199 as the row
    # totals), its row and column keys in order (calendar axes with their empty periods), and
    # what a cell the query did not return shows per measure.
    column_totals: tuple[ResultRow, ...] = ()
    matrix_rows: tuple[Any, ...] = ()
    matrix_columns: tuple[Any, ...] = ()
    matrix_empty: tuple[int | None, ...] = ()
    # D-253: how many records behind a money measure have no amount (an asset with no price,
    # left out of the sum); None when the report has no money measure.
    unpriced: int | None = None
    # The source's list takes no report filter: every row drills by its cell (ports.py).
    drills_by_cell: bool = False


class TenantSlots:
    """Concurrent report queries per tenant in this process (REQ-RPT-009 AC3).

    The reporting pool already bounds the process; this keeps one tenant from holding all of it.
    A cross-replica limit (Valkey) comes with background report jobs.
    """

    def __init__(self, per_tenant: int) -> None:
        self._per_tenant = per_tenant
        self._slots: dict[uuid.UUID, asyncio.Semaphore] = {}

    def of(self, tenant_id: uuid.UUID) -> asyncio.Semaphore:
        """The tenant's semaphore."""
        slot = self._slots.get(tenant_id)
        if slot is None:
            slot = self._slots[tenant_id] = asyncio.Semaphore(self._per_tenant)
        return slot


def resolve_provider(entity: str, subject: Subject) -> SourceProvider:
    """The provider of `entity`, if the viewer may report on it (404 / 403 otherwise)."""
    try:
        provider = provider_for(entity)
    except UnknownEntityError:
        raise NotFound(code="report_entity_not_found") from None
    if not subject.holds(RUN) or not subject.holds(provider.permission):
        raise PermissionDenied(code="report_not_allowed")
    return _WithPeople(provider, subject)


@dataclass(frozen=True)
class _WithPeople:
    """The provider, with the viewer's right to per-person measures on every source (DSH-040).

    Every report path asks for its provider here, so no caller can hand the compiler a source
    without it; the compiler refuses a per-person report when it is missing.
    """

    inner: SourceProvider
    subject: Subject

    @property
    def entity(self) -> str:
        return self.inner.entity

    @property
    def feature(self) -> str:
        return self.inner.feature

    @property
    def permission(self) -> str:
        return self.inner.permission

    async def source(self, session: AsyncSession, subject: Any) -> ReportingSource:  # noqa: ANN401 - identity_access.Subject, as the port
        found = await self.inner.source(session, subject)
        # ADR-056: the related records' fields this subject may see, on every report path.
        return await related.widen(session, subject, replace(found, people=people_access(subject)))


def people_access(subject: Subject) -> PeopleAccess:
    """The subject's `reports.view_people_measures` reach (REQ-DSH-040)."""
    return PeopleAccess(
        viewer_id=subject.user_id,
        scope=subject.broadest_scope(VIEW_PEOPLE_MEASURES),
        group_ids=frozenset(subject.group_ids),
    )


def _number(value: Any) -> float | int | None:  # noqa: ANN401 - a database aggregate
    if value is None:
        return None
    if isinstance(value, Decimal | float):
        return round(float(value), 4)
    return int(value)


def _key(value: Any) -> Any:  # noqa: ANN401 - a grouping value from the database
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    return value


def _next_start(start: datetime, bucket: DateBucket) -> datetime:
    match bucket:
        case DateBucket.DAY:
            return start + timedelta(days=1)
        case DateBucket.WEEK:
            return start + timedelta(days=7)
        case DateBucket.AGE | DateBucket.HOUR_OF_DAY | DateBucket.DAY_OF_WEEK:  # pragma: no cover
            return start  # ageing uses age_bounds(); an hour or a weekday is no range of time
        case DateBucket.MONTH | DateBucket.QUARTER | DateBucket.YEAR:
            months = {DateBucket.MONTH: 1, DateBucket.QUARTER: 3, DateBucket.YEAR: 12}[bucket]
            index = start.year * 12 + start.month - 1 + months
            return start.replace(year=index // 12, month=index % 12 + 1)


def age_bounds(index: int, now: datetime) -> tuple[str, str]:
    """[from, to) of creation instants for the ageing bucket `index` (oldest bucket: from 2000)."""
    _code, low, high = AGE_BUCKETS[index]
    start = now - timedelta(days=high) if high is not None else datetime(2000, 1, 1, tzinfo=UTC)
    return start.astimezone(UTC).isoformat(), (now - timedelta(days=low)).astimezone(
        UTC
    ).isoformat()


def bucket_bounds(local_start: datetime, bucket: DateBucket, zone: ZoneInfo) -> tuple[str, str]:
    """[from, to) of a bucket as UTC instants; `local_start` is the zone's wall-clock start.

    Computed on the wall clock, so a daylight-saving change gives a 23- or 25-hour day rather
    than a missing or doubled one (REQ-DSH-044 AC3).
    """
    low = local_start.replace(tzinfo=zone)
    high = _next_start(local_start, bucket).replace(tzinfo=zone)
    return low.astimezone(UTC).isoformat(), high.astimezone(UTC).isoformat()


def _date_fields(source: ReportingSource) -> frozenset[str]:
    """The source's calendar DATE fields (no time): their drills take plain dates."""
    return frozenset(
        name for name, spec in source.fields.fields.items() if spec.type == FieldType.DATE
    )


def date_bounds(local_start: datetime, bucket: DateBucket) -> tuple[str, str]:
    """[from, to) of a bucket of a calendar DATE field as plain dates (lane B's #S5b check).

    A date field (an asset's acquired-on, a custom date) has no time or zone: its list refuses
    instants, so its drill names the bucket's first day and the next bucket's.
    """
    return local_start.date().isoformat(), _next_start(local_start, bucket).date().isoformat()


_ADDING_UP = frozenset({MeasureKind.COUNT, MeasureKind.COUNT_WHERE, MeasureKind.TOTAL})


def _others(
    definition: ReportDefinition,
    compiled: CompiledReport,
    rows: Sequence[Any],
    totals: Sequence[Any],
) -> tuple[float | int | None, ...] | None:
    """What the groups left out of a top-N cut add up to (REQ-RPT-031 AC3)."""
    if definition.order == ResultOrder.KEY:
        return None  # a cut in key order is a page, not a top N: there is no "others"
    width = len(compiled.groups)
    out: list[float | int | None] = []
    for index, spec in enumerate(compiled.measures):
        total = totals[index] if index < len(totals) else None
        if spec.kind not in _ADDING_UP or total is None:
            out.append(None)
            continue
        whole = _number(total) or 0
        shown = sum(_number(tuple(r)[width + index]) or 0 for r in rows)
        out.append(_number(whole - shown))
    return tuple(out)


def _rows(  # noqa: PLR0913 - the report, its groups, the records and how to read their keys
    definition: ReportDefinition,
    groups: Sequence[CompiledGroup],
    records: Sequence[Any],
    zone: ZoneInfo,
    now: datetime,
    *,
    date_fields: frozenset[str] = frozenset(),
) -> list[ResultRow]:
    rows: list[ResultRow] = []
    width = len(groups)
    for record in records:
        raw_keys = tuple(record[:width])
        bounds: dict[int, tuple[str, str]] = {}
        keys_out: list[Any] = []
        for i, group in enumerate(groups):
            raw = raw_keys[i]
            if group.bucket == DateBucket.AGE:
                bounds[i] = age_bounds(raw, now)
                keys_out.append(AGE_BUCKETS[raw][0])
                continue
            if group.bucket in CYCLIC_BUCKETS:
                keys_out.append(raw)  # an hour 0 to 23, an ISO weekday 1 to 7: no bounds
                continue
            if group.bucket is not None and raw is not None:
                bounds[i] = (
                    date_bounds(raw, group.bucket)
                    if group.field in date_fields
                    else bucket_bounds(raw, group.bucket, zone)
                )
            keys_out.append(_key(raw))
        keys = tuple(keys_out)
        drill = drill_filter(definition, groups, keys, bucket_bounds=bounds)
        rows.append(ResultRow(keys, tuple(_number(v) for v in record[width:]), drill))
    return rows


async def run_report(  # noqa: PLR0913 - the run's inputs, explicit
    session: AsyncSession,
    reporting: Database,
    context: TenantContext,
    subject: Subject,
    definition: ReportDefinition,
    *,
    source: ReportingSource,
    zone: ZoneInfo,
    timeout_seconds: float,
    week_start: str = "monday",
    slots: TenantSlots,
) -> ReportResult:
    """Compile and run `definition` over `source` (the viewer's view of the entity)."""
    del session, subject  # the source already carries the viewer's scope
    now = datetime.now(zone)
    compiled = compile_report(definition, source, now=now, zone=zone.key, week_start=week_start)
    if compiled.zone is not None and compiled.zone != zone.key:  # anonymous results: the tenant's
        zone = ZoneInfo(compiled.zone)
        now = now.astimezone(zone)
    slot = slots.of(context.tenant_id)
    try:
        await asyncio.wait_for(slot.acquire(), timeout=SLOT_WAIT_SECONDS)
    except TimeoutError:
        raise RateLimited(code="report_queue_full", headers={"Retry-After": "5"}) from None
    try:
        async with reporting.reporting_session(context, timeout_seconds=timeout_seconds) as rs:
            grouped = (await rs.execute(compiled.grouped)).all() if compiled.groups else []
            totals = (await rs.execute(compiled.totals)).one()
            subtotals = (
                (await rs.execute(compiled.subtotals)).all()
                if compiled.subtotals is not None
                else []
            )
            column_totals = (
                (await rs.execute(compiled.column_totals)).all()
                if compiled.column_totals is not None
                else []
            )
            unpriced = (
                int((await rs.execute(compiled.missing)).scalar_one() or 0)
                if compiled.missing is not None
                else None
            )
    except DBAPIError as error:
        if getattr(error.orig, "sqlstate", None) == _QUERY_CANCELED:
            raise ValidationFailed(
                code="report_timeout", params={"seconds": int(timeout_seconds)}
            ) from None
        raise
    finally:
        slot.release()
    shown, truncated = cut_and_withhold(compiled, definition.limit, grouped, totals)
    if truncated and compiled.minimum_group is not None:
        # D-199: cut_and_withhold withheld the totals; a subtotal less its shown groups could
        # name a cut one the same way, so none are shown either.
        subtotals = []
    matrix = _matrix(
        definition,
        compiled,
        shown,
        subtotals=subtotals,
        column_totals=column_totals,
        now=now,
        week_start=week_start,
    )
    subtotal_rows = (
        matrix.subtotals if matrix is not None else withhold_subtotals(compiled, grouped, subtotals)
    )
    records: Sequence[Any] = shown.rows
    periods_capped = False
    bucket = compiled.groups[0].bucket if compiled.groups else None
    if bucket in CYCLIC_BUCKETS and fills(
        definition, compiled.groups, protected=compiled.minimum_group is not None
    ):
        records = fill_cycle(
            [tuple(r) for r in shown.rows],
            bucket=bucket,
            measures=compiled.measures,
            week_start=week_start,
        )
    elif bucket is not None and fills(
        definition, compiled.groups, protected=compiled.minimum_group is not None
    ):
        filled = fill_periods(
            [tuple(r) for r in shown.rows],
            bucket=bucket,
            measures=compiled.measures,
            bounds=filter_bounds(definition, compiled.groups[0].field, now),
            week_start=week_start,
        )
        records, periods_capped = filled.rows, filled.capped
    return ReportResult(
        unpriced=unpriced,
        drills_by_cell=source.drills_by_cell,
        entity=source.entity,
        list_path=source.list_path,
        as_of=datetime.now(UTC),
        time_zone=zone.key,
        groups=compiled.groups,
        measures=compiled.measures,
        rows=tuple(
            _rows(
                definition,
                compiled.groups,
                records,
                zone,
                now,
                date_fields=_date_fields(source),
            )
        ),
        totals=tuple(_number(v) for v in shown.totals),
        truncated=truncated,
        drill_all=drill_all(definition),
        minimum_group=compiled.minimum_group,
        withheld_groups=shown.groups,
        totals_withheld=shown.totals_withheld,
        subtotals=tuple(
            _rows(
                definition,
                compiled.groups[:1],
                subtotal_rows,
                zone,
                now,
                date_fields=_date_fields(source),
            )
        ),
        others=_others(definition, compiled, shown.rows, shown.totals) if truncated else None,
        periods_capped=periods_capped or (matrix is not None and matrix.shape.periods_capped),
        **(
            _matrix_fields(
                definition,
                compiled,
                matrix,
                zone=zone,
                now=now,
                date_fields=_date_fields(source),
            )
            if matrix is not None
            else {}
        ),
    )


@dataclass(frozen=True)
class _Matrix:
    shape: MatrixShape
    subtotals: list[tuple[Any, ...]]
    column_totals: list[tuple[Any, ...]]


def _matrix(  # noqa: PLR0913 - the run's parts a matrix reads
    definition: ReportDefinition,
    compiled: CompiledReport,
    shown: Withheld,
    *,
    subtotals: Sequence[Any],
    column_totals: Sequence[Any],
    now: datetime,
    week_start: str,
) -> _Matrix | None:
    """A matrix's axes and its totals after D-199 (RPT-033); None for any other chart."""
    if definition.chart != ChartType.MATRIX or len(compiled.groups) != 2:  # noqa: PLR2004
        return None
    rows_total, columns_total = withhold_matrix_totals(
        compiled.minimum_group,
        any_withheld=shown.groups > 0 or shown.totals_withheld,
        subtotals=subtotals,
        column_totals=column_totals,
    )
    first, second = compiled.groups
    shape = matrix_shape(
        shown.rows,
        compiled.measures,
        row_axis=Axis(first.bucket, filter_bounds(definition, first.field, now)),
        column_axis=Axis(second.bucket, filter_bounds(definition, second.field, now)),
        protected=compiled.minimum_group is not None,
        week_start=week_start,
    )
    return _Matrix(shape, rows_total, columns_total)


def _axis_key(group: CompiledGroup, raw: Any) -> Any:  # noqa: ANN401 - a grouping value
    """An axis key as the rows' keys read (an age bucket's code, an ISO time, a UUID string)."""
    if group.bucket == DateBucket.AGE and raw is not None:
        return AGE_BUCKETS[raw][0]
    return _key(raw)


def _matrix_fields(  # noqa: PLR0913 - the matrix and how its keys and drills read
    definition: ReportDefinition,
    compiled: CompiledReport,
    matrix: _Matrix,
    *,
    zone: ZoneInfo,
    now: datetime,
    date_fields: frozenset[str],
) -> dict[str, Any]:
    first, second = compiled.groups
    return {
        "column_totals": tuple(
            _rows(definition, [second], matrix.column_totals, zone, now, date_fields=date_fields)
        ),
        "matrix_rows": tuple(_axis_key(first, k) for k in matrix.shape.rows),
        "matrix_columns": tuple(_axis_key(second, k) for k in matrix.shape.columns),
        "matrix_empty": matrix.shape.empty,
    }
