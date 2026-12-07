"""Hour and weekday buckets, and the typed cell of a records drill (reports S4b). Pure."""

from typing import Any

import pytest

from app.core.errors import ValidationFailed
from app.modules.analytics.domain.definition import DateBucket
from app.modules.analytics.domain.measures import measures_of
from app.modules.analytics.service.cells import CellKey, cell_condition
from app.modules.analytics.service.compiler import compile_report, drill_filter
from app.modules.analytics.service.fill import cycle, fill_cycle
from app.modules.analytics.service.matrix import Axis, matrix_shape
from app.modules.analytics.tests.test_domain import NOW, _definition, _source, _sql


def _by(*groups: dict[str, Any], **extra: Any) -> Any:  # noqa: ANN401 - a definition
    return _definition(group_by=list(groups), measures=["count"], **extra)


HOUR = {"field": "created_at", "bucket": "hour_of_day"}
WEEKDAY = {"field": "created_at", "bucket": "day_of_week"}


def _literal(query: Any) -> str:  # noqa: ANN401 - a SQLAlchemy statement
    return str(query.compile(compile_kwargs={"literal_binds": True}))


def _cell(definition: Any, cell: list[CellKey], week_start: str = "monday") -> str:  # noqa: ANN401
    where = cell_condition(
        definition, _source(), cell, now=NOW, zone="Asia/Karachi", week_start=week_start
    )
    return str(where.compile(compile_kwargs={"literal_binds": True}))


def _refused(definition: Any, cell: list[CellKey]) -> str:  # noqa: ANN401 - a definition
    with pytest.raises(ValidationFailed) as error:
        _cell(definition, cell)
    return f"{error.value.errors[0].field}:{error.value.errors[0].code}"


def test_hours_and_weekdays_are_read_on_the_viewer_s_clock() -> None:
    compiled = compile_report(_by(HOUR), _source(), now=NOW, zone="Asia/Karachi")
    sql = _sql(compiled.grouped)
    assert "EXTRACT(hour FROM timezone(" in sql
    weekly = compile_report(
        _by(WEEKDAY), _source(), now=NOW, zone="Asia/Karachi", week_start="saturday"
    )
    sql = _literal(weekly.grouped)
    assert "EXTRACT(isodow FROM timezone(" in sql
    # Ordered from the tenant's first day (Saturday: ISO 6 first), not from Monday.
    assert "% 7" in sql.split("ORDER BY")[1]


def test_their_rows_drill_by_cell_never_by_a_list_filter() -> None:
    compiled = compile_report(_by(HOUR), _source(), now=NOW, zone="UTC")
    assert drill_filter(_by(HOUR), compiled.groups, (9,), bucket_bounds={}) is None


def test_every_hour_and_weekday_is_shown_from_the_first_day_of_the_week() -> None:
    assert cycle(DateBucket.HOUR_OF_DAY, "monday") == list(range(24))
    assert cycle(DateBucket.DAY_OF_WEEK, "saturday") == [6, 7, 1, 2, 3, 4, 5]
    count = [measures_of("incident")["count"]]
    rows = fill_cycle(
        [(3, 2), (None, 1)], bucket=DateBucket.DAY_OF_WEEK, measures=count, week_start="sunday"
    )
    assert [r[0] for r in rows] == [7, 1, 2, 3, 4, 5, 6, None]
    assert {r[0]: r[1] for r in rows}[3] == 2
    assert {r[0]: r[1] for r in rows}[1] == 0
    # The busy-hours heatmap: weekdays by hours, every one of both.
    shape = matrix_shape(
        [(2, 9, 4)],
        count,
        row_axis=Axis(DateBucket.DAY_OF_WEEK, (None, None)),
        column_axis=Axis(DateBucket.HOUR_OF_DAY, (None, None)),
        protected=False,
        week_start="monday",
    )
    assert shape.rows == [1, 2, 3, 4, 5, 6, 7]
    assert shape.columns == list(range(24))


def test_a_cell_matches_as_the_run_groups_and_no_value_is_null() -> None:
    sql = _cell(_by(WEEKDAY, {"field": "priority"}), [3, "p1"])
    assert "EXTRACT(isodow FROM timezone('Asia/Karachi'" in sql
    assert "= 3" in sql
    assert "= 'p1'" in sql
    nothing = _cell(_by({"field": "priority"}), [None])
    assert "IS NULL" in nothing
    assert "= NULL" not in nothing


def test_a_calendar_key_must_be_its_own_period_start() -> None:
    month = {"field": "created_at", "bucket": "month"}
    assert "2026-03-01" in _cell(_by(month), ["2026-03-01T00:00:00"])
    assert _refused(_by(month), ["2026-03-15T00:00:00"]) == "cell[0]:invalid_cell_key"
    assert _refused(_by(month), ["2026-03-01T00:00:00+00:00"]) == "cell[0]:invalid_cell_key"
    week = {"field": "created_at", "bucket": "week"}
    # 2026-12-05 is a Saturday: a week's start only where weeks start on Saturday.
    assert _refused(_by(week), ["2026-12-05T00:00:00"]) == "cell[0]:invalid_cell_key"
    saturday = cell_condition(
        _by(week), _source(), ["2026-12-05T00:00:00"], now=NOW, zone="UTC", week_start="saturday"
    )
    assert saturday is not None


@pytest.mark.parametrize(
    ("group", "key"),
    [
        (HOUR, 24),
        (HOUR, -1),
        (HOUR, True),  # JSON true is no hour
        (HOUR, "9"),
        (WEEKDAY, 0),
        (WEEKDAY, 8),
        ({"field": "created_at", "bucket": "age"}, "next_year"),
        ({"field": "group_id"}, "not-a-uuid"),
        ({"field": "priority"}, 3),
        ({"field": "priority"}, "x" * 600),
    ],
)
def test_anything_else_is_refused(group: dict[str, Any], key: CellKey) -> None:
    assert _refused(_by(group), [key]) == "cell[0]:invalid_cell_key"


def test_a_removed_code_matches_nothing_and_a_wrong_length_is_refused() -> None:
    # Lane B: a drill link saved before a code was removed opens an empty page, never a 422.
    assert "= 'p9'" in _cell(_by({"field": "priority"}), ["p9"])
    assert _refused(_by({"field": "priority"}), []) == "cell:cell_does_not_match"
    assert _refused(_by({"field": "priority"}), ["p1", "p2"]) == "cell:cell_does_not_match"


def test_hours_are_read_in_the_viewer_s_own_zone() -> None:
    # The zone is the viewer's: the same instant is another hour elsewhere (condition 4).
    utc = _literal(compile_report(_by(HOUR), _source(), now=NOW, zone="UTC").grouped)
    karachi = _literal(compile_report(_by(HOUR), _source(), now=NOW, zone="Asia/Karachi").grouped)
    assert "'UTC'" in utc
    assert "'Asia/Karachi'" in karachi
