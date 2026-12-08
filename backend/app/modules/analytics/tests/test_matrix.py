"""The matrix report (RPT-033, reports S4a): its checks, axes, empty cells and D-199 totals."""
# ruff: noqa: DTZ001 - grouping keys are naive wall-clock times in the report's zone, on purpose

from datetime import datetime
from typing import Any

import pytest

from app.core.errors import ValidationFailed
from app.modules.analytics.domain.definition import MAX_MATRIX_COLUMNS, DateBucket
from app.modules.analytics.domain.measures import measures_of
from app.modules.analytics.service.compiler import compile_report
from app.modules.analytics.service.matrix import Axis, matrix_shape, withhold_matrix_totals
from app.modules.analytics.tests.test_domain import NOW, _definition, _guarded, _source, _sql

NO_BOUNDS: tuple[datetime | None, datetime | None] = (None, None)
PLAIN = Axis(None, NO_BOUNDS)


def _matrix(**extra: Any) -> Any:  # noqa: ANN401 - a definition
    values: dict[str, Any] = {
        "group_by": [{"field": "group_id"}, {"field": "priority"}],
        "measures": ["count"],
        "chart": "matrix",
        **extra,
    }
    return _definition(**values)


def _code(error: pytest.ExceptionInfo[ValidationFailed]) -> str:
    return error.value.errors[0].code


def test_a_matrix_has_two_groupings_no_cut_and_no_flow() -> None:
    with pytest.raises(ValidationFailed) as one:
        compile_report(_matrix(group_by=[{"field": "priority"}]), _source(), now=NOW, zone="UTC")
    assert _code(one) == "matrix_needs_two_groupings"
    with pytest.raises(ValidationFailed) as cut:
        compile_report(_matrix(limit=5), _source(), now=NOW, zone="UTC")
    assert _code(cut) == "matrix_no_limit"


def test_a_matrix_compiles_column_totals_and_reads_cells_in_key_order() -> None:
    compiled = compile_report(_matrix(order="value_desc"), _source(), now=NOW, zone="UTC")
    assert compiled.column_totals is not None
    by = _sql(compiled.column_totals).split("GROUP BY")[1]
    assert "priority" in by
    assert "group_id" not in by
    # A ranking is no matrix order: the cells come in key order, whatever the definition says.
    assert "ORDER BY k0 ASC NULLS LAST, k1 ASC NULLS LAST" in _sql(compiled.grouped)
    assert compiled.subtotals is not None  # the row totals, as S3's subtotals
    bar = compile_report(_matrix(chart="bar"), _source(), now=NOW, zone="UTC")
    assert bar.column_totals is None  # only a matrix pays for them


def test_axes_are_in_key_order_with_no_value_last() -> None:
    cells = [("gb", "p2", 1), (None, "p1", 2), ("ga", "p1", 3), ("ga", None, 4)]
    count = [measures_of("incident")["count"]]
    shape = matrix_shape(
        cells, count, row_axis=PLAIN, column_axis=PLAIN, protected=False, week_start="monday"
    )
    assert shape.rows == ["ga", "gb", None]
    assert shape.columns == ["p1", "p2", None]
    assert shape.empty == (0,)  # a count of nothing is 0


def test_a_calendar_axis_gets_its_empty_periods_but_never_when_protected() -> None:
    jan, mar = datetime(2026, 1, 1), datetime(2026, 3, 1)
    cells = [("ga", jan, 1), ("ga", mar, 2)]
    count = [measures_of("incident")["count"]]
    months = Axis(DateBucket.MONTH, (datetime(2026, 1, 1), datetime(2026, 5, 1)))
    shape = matrix_shape(
        cells, count, row_axis=PLAIN, column_axis=months, protected=False, week_start="monday"
    )
    assert shape.columns == [datetime(2026, m, 1) for m in range(1, 5)]  # Feb and Apr filled
    # D-199: no filling on a protected source, and a missing cell is blank, never 0, since it
    # may be a withheld one.
    guarded = matrix_shape(
        cells, count, row_axis=PLAIN, column_axis=months, protected=True, week_start="monday"
    )
    assert guarded.columns == [jan, mar]
    assert guarded.empty == (None,)


def test_a_matrix_too_wide_is_refused_with_the_cap() -> None:
    cells = [("ga", f"c{i:02d}", 1) for i in range(MAX_MATRIX_COLUMNS + 1)]
    count = [measures_of("incident")["count"]]
    with pytest.raises(ValidationFailed) as wide:
        matrix_shape(
            cells, count, row_axis=PLAIN, column_axis=PLAIN, protected=False, week_start="monday"
        )
    assert _code(wide) == "matrix_too_wide"
    assert wide.value.errors[0].params == {
        "max": MAX_MATRIX_COLUMNS,
        "count": MAX_MATRIX_COLUMNS + 1,
    }


def test_d199_one_withheld_cell_hides_every_total() -> None:
    # The coordinator's S4 condition (lane B blocks): rows and columns total each other, so a
    # single withheld cell takes every row, column and grand total with it.
    rows = [("ga", 8, 8), ("gb", 7, 7)]
    columns = [("p1", 9, 9), ("p2", 6, 6)]
    assert withhold_matrix_totals(5, any_withheld=True, subtotals=rows, column_totals=columns) == (
        [],
        [],
    )
    # None withheld: each total that counts enough itself is shown, without the guard column.
    small = [("p1", 9, 9), ("p2", 3, 3)]
    assert withhold_matrix_totals(5, any_withheld=False, subtotals=rows, column_totals=small) == (
        [("ga", 8), ("gb", 7)],
        [("p1", 9)],
    )
    # No rule: every total as it came.
    plain = withhold_matrix_totals(
        None, any_withheld=False, subtotals=[("ga", 2)], column_totals=[("p1", 2)]
    )
    assert plain == ([("ga", 2)], [("p1", 2)])


def test_d199_a_protected_matrix_compiles_its_guard_into_every_total() -> None:
    compiled = compile_report(_matrix(), _guarded(5), now=NOW, zone="UTC")
    assert compiled.minimum_group == 5
    assert compiled.column_totals is not None
    assert compiled.subtotals is not None
    for query in (compiled.grouped, compiled.subtotals, compiled.column_totals, compiled.totals):
        assert "protected" in _sql(query)  # each one carries the guard count
