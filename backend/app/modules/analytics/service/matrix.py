"""A matrix report's shape (RPT-033; WP reports S4a): its axes, totals and empty cells. Pure.

Rows are the first grouping's values and columns the second's, each in key order. A calendar
axis gets its empty periods across the filter's range, as a one-grouping chart does (S2a's
fill), but never on a protected source (D-199: filling is off there). Cells the query did not
return are empty: 0 for measures that count, blank for the rest, and blank for every measure on
a protected source, where a missing cell may be a withheld one and must never read as 0.

D-199 (the coordinator's S4 condition, lane B blocks): on a protected source, a single withheld
cell hides every row, column and grand total. A total less the cells shown would give the
withheld cell away, and a matrix's totals cross-check each other. Totals rebuilt by combining
several reports are the open item with Haider (cross-report differencing); the matrix inherits
his answer.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.core.errors import FieldError, ValidationFailed
from app.modules.analytics.domain.definition import CYCLIC_BUCKETS, MAX_MATRIX_COLUMNS, DateBucket
from app.modules.analytics.domain.measures import MeasureSpec
from app.modules.analytics.service.fill import CALENDAR, cycle, empty_values, fill_periods


@dataclass(frozen=True)
class Axis:
    """One grouping of a matrix: its bucket, and the [low, high) its filter puts on it."""

    bucket: DateBucket | None
    bounds: tuple[datetime | None, datetime | None]


@dataclass(frozen=True)
class MatrixShape:
    """The row and column keys in order, and what an empty cell shows per measure."""

    rows: list[Any]
    columns: list[Any]
    empty: tuple[int | None, ...]
    periods_capped: bool


def _ordered(keys: Sequence[Any]) -> list[Any]:
    """Distinct keys in their natural order, no value last (as a grouping's KEY order)."""
    unique = list(dict.fromkeys(keys))
    present = sorted(k for k in unique if k is not None)
    return [*present, *([None] if None in unique else [])]


def _axis_keys(
    keys: Sequence[Any], axis: Axis, *, fill: bool, week_start: str
) -> tuple[list[Any], bool]:
    ordered = _ordered(keys)
    if axis.bucket in CYCLIC_BUCKETS:
        assert axis.bucket is not None  # noqa: S101 - CYCLIC_BUCKETS holds no None
        values = cycle(axis.bucket, week_start)
        found = [k for k in values if k in ordered] if not fill else values
        return [*found, *([None] if None in ordered else [])], False
    if not fill or axis.bucket not in CALENDAR:
        return ordered, False
    assert axis.bucket is not None  # noqa: S101 - CALENDAR holds no None
    dated = [(k,) for k in ordered if isinstance(k, datetime)]
    filled = fill_periods(
        dated, bucket=axis.bucket, measures=(), bounds=axis.bounds, week_start=week_start
    )
    rest = [k for k in ordered if not isinstance(k, datetime)]  # no value, last
    return [r[0] for r in filled.rows] + rest, filled.capped


def matrix_shape(  # noqa: PLR0913 - the cells, both axes and how to fill them
    cells: Sequence[Sequence[Any]],
    measures: Sequence[MeasureSpec],
    *,
    row_axis: Axis,
    column_axis: Axis,
    protected: bool,
    week_start: str,
) -> MatrixShape:
    """The axes of `cells` (k0, k1, measures...), filled when allowed; 422 when too wide."""
    rows, rows_capped = _axis_keys(
        [c[0] for c in cells], row_axis, fill=not protected, week_start=week_start
    )
    columns, columns_capped = _axis_keys(
        [c[1] for c in cells], column_axis, fill=not protected, week_start=week_start
    )
    if len(columns) > MAX_MATRIX_COLUMNS:
        raise ValidationFailed(
            code="invalid_report",
            errors=[
                FieldError(
                    field="group_by[1]",
                    code="matrix_too_wide",
                    message_key="errors.field.matrix_too_wide",
                    params={"max": MAX_MATRIX_COLUMNS, "count": len(columns)},
                )
            ],
        )
    empty = tuple(None for _ in measures) if protected else empty_values(measures)
    return MatrixShape(rows, columns, empty, rows_capped or columns_capped)


def withhold_matrix_totals(
    minimum: int | None,
    *,
    any_withheld: bool,
    subtotals: Sequence[Sequence[Any]],
    column_totals: Sequence[Sequence[Any]],
) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    """The row and column totals shown, without the guard column (D-199).

    No rule (`minimum` None): all of them. On a protected source: none at all when any cell or
    the grand total was withheld; otherwise each one that counts enough itself.
    """
    if minimum is None:
        return [tuple(r) for r in subtotals], [tuple(r) for r in column_totals]
    if any_withheld:
        return [], []

    def kept(totals: Sequence[Sequence[Any]]) -> list[tuple[Any, ...]]:
        return [tuple(r)[:-1] for r in totals if not 0 < int(r[-1] or 0) < minimum]

    return kept(subtotals), kept(column_totals)
