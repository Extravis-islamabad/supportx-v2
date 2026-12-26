"""Subtotals, the 90th percentile and "others" (REQ-RPT-031), D-199 withholding included."""

from dataclasses import replace
from typing import Any

from app.modules.analytics.domain.definition import ResultOrder
from app.modules.analytics.domain.measures import measure_problems, measures_of
from app.modules.analytics.service.compiler import (
    _duration_sql,
    compile_report,
    withhold_subtotals,
)
from app.modules.analytics.service.runner import _others
from app.modules.analytics.tests.test_domain import NOW, _definition, _guarded, _source, _sql


def _two(**extra: Any) -> Any:  # noqa: ANN401 - a definition
    return _definition(
        group_by=[{"field": "group_id"}, {"field": "priority"}], measures=["count"], **extra
    )


def test_ac1_two_groupings_get_the_first_one_s_subtotals() -> None:
    compiled = compile_report(_two(), _source(), now=NOW, zone="UTC")
    assert compiled.subtotals is not None
    sql = _sql(compiled.subtotals)
    assert "GROUP BY" in sql
    assert "priority" not in sql.split("GROUP BY")[1]
    one = compile_report(
        _definition(group_by=[{"field": "priority"}], measures=["count"]),
        _source(),
        now=NOW,
        zone="UTC",
    )
    assert one.subtotals is None


def test_d199_a_subtotal_whose_group_was_withheld_is_left_out() -> None:
    compiled = compile_report(_two(), _guarded(5), now=NOW, zone="UTC")
    grouped = [("ga", "p1", 6, 6), ("ga", "p2", 2, 2), ("gb", "p1", 7, 7)]  # ga/p2 is small
    subtotals = [("ga", 8, 8), ("gb", 7, 7), ("gc", 3, 3)]  # gc is small itself
    # ga less its shown p1 would give p2 away; gc is too small on its own.
    assert withhold_subtotals(compiled, grouped, subtotals) == [("gb", 7)]
    plain = compile_report(_two(), _source(), now=NOW, zone="UTC")
    assert withhold_subtotals(plain, [("ga", "p1", 6)], [("ga", 6)]) == [("ga", 6)]


def test_ac2_the_90th_percentile_measure_is_well_formed_and_compiles() -> None:
    spec = measures_of("incident")["p90_time_to_resolve"]
    assert measure_problems(spec) == []
    assert spec.percentile == 0.9
    # The test source has no paused time, so the percentile is compiled without it here; the DB
    # test runs the real measure.
    plain = replace(spec, minus=None)
    sql = str(_duration_sql(plain, _source(), NOW, "measures[0]").compile())
    assert "percentile_cont" in sql
    assert "WITHIN GROUP" in sql


def test_ac3_others_adds_up_to_the_whole_and_never_averages() -> None:
    definition = _definition(
        group_by=[{"field": "priority"}],
        measures=["count", "average_reassignments"],
        order=ResultOrder.VALUE_DESC,
        limit=2,
    )
    compiled = compile_report(definition, _source(), now=NOW, zone="UTC")
    rows = [("p1", 5, 100.0), ("p2", 3, 200.0)]
    assert _others(definition, compiled, rows, (12, 150.0)) == (4, None)
    assert _others(definition, compiled, rows, (None, None)) == (None, None)  # withheld
    in_key_order = _definition(group_by=[{"field": "priority"}], measures=["count"], limit=2)
    assert _others(in_key_order, compiled, rows, (12,)) is None  # a page, not a top N
