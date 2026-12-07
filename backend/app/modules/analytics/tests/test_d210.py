"""D-210: an anonymous survey's report has one grouping and filters on the survey and dates only.

Haider, 2026-12-07 (lane B's item 56, option a). Pure: the test source stands in for a survey
source, `group_id` playing the survey (the one field a filter may name besides dates) and
`priority` an answer value whose part is its first letter.
"""

import uuid
from dataclasses import replace
from typing import Any

import pytest

from app.core.errors import ValidationFailed
from app.modules.analytics.service.compiler import (
    compile_report,
    complement,
    withhold_small_groups,
)
from app.modules.analytics.tests.test_domain import _T, NOW, _definition, _source
from app.shared.reporting import SmallGroups

SURVEY = str(uuid.uuid4())
NAMED = str(uuid.uuid4())


def _protected(*, exempt: frozenset[str] = frozenset()) -> Any:  # noqa: ANN401 - a source
    return replace(
        _source(),
        small_groups=SmallGroups(
            _T.c.technician_id,
            5,
            whole_weeks=True,
            exempt=("group_id", exempt),
            filter_fields=frozenset({"group_id"}),
            partitions={"priority": lambda key: str(key)[:1]},
        ),
    )


def _refused(definition: Any, source: Any) -> str:  # noqa: ANN401 - definition and source
    with pytest.raises(ValidationFailed) as error:
        compile_report(definition, source, now=NOW, zone="UTC")
    return f"{error.value.errors[0].field}:{error.value.errors[0].code}"


def test_one_grouping_only_a_matrix_too() -> None:
    two = _definition(group_by=[{"field": "group_id"}, {"field": "priority"}])
    assert _refused(two, _protected()) == "group_by[1]:survey_one_grouping"
    matrix = _definition(group_by=[{"field": "group_id"}, {"field": "priority"}], chart="matrix")
    assert _refused(matrix, _protected()) == "group_by[1]:survey_one_grouping"
    compile_report(_definition(group_by=[{"field": "priority"}]), _protected(), now=NOW, zone="UTC")


def test_filters_on_the_survey_and_dates_only() -> None:
    by_survey = {"field": "group_id", "op": "eq", "value": SURVEY}
    last_month = {"field": "created_at", "op": "last_month"}
    allowed = _definition(group_by=[{"field": "priority"}], filter={"and": [by_survey, last_month]})
    compile_report(allowed, _protected(), now=NOW, zone="UTC")
    other = _definition(
        group_by=[{"field": "priority"}],
        filter={"and": [last_month, {"field": "priority", "op": "eq", "value": "p1"}]},
    )
    assert _refused(other, _protected()) == "filter:survey_filter_limited"


def test_a_report_pinned_to_named_surveys_keeps_its_freedom() -> None:
    # D-202's own exemption: the filter keeps only surveys that are not anonymous.
    named = _definition(
        group_by=[{"field": "group_id"}, {"field": "priority"}],
        filter={"field": "group_id", "op": "in", "value": [NAMED]},
    )
    compile_report(named, _protected(exempt=frozenset({NAMED})), now=NOW, zone="UTC")


def test_no_part_is_left_with_one_withheld_group() -> None:
    def small(count: Any) -> bool:  # noqa: ANN401 - a COUNT result
        return 0 < int(count or 0) < 5

    # Two parts ("a…" and "b…"): a1 alone is small in part a, so a2 (the next smallest) goes;
    # part b has two small ones already and keeps its big one.
    rows = [("a1", 2), ("a2", 7), ("a3", 9), ("b1", 1), ("b2", 3), ("b3", 8)]
    hidden = complement(rows, small, lambda key: str(key)[:1])
    assert sorted(rows[i][0] for i in hidden) == ["a1", "a2", "b1", "b2"]
    # No partition: the whole result is one part.
    assert sorted(rows[i][0] for i in complement(rows[:3], small, None)) == ["a1", "a2"]


def test_the_partition_reaches_the_run() -> None:
    compiled = compile_report(
        _definition(group_by=[{"field": "priority"}], measures=["count"]),
        _protected(),
        now=NOW,
        zone="UTC",
    )
    assert compiled.partition is not None
    shown = withhold_small_groups(
        compiled,
        [("a1", 2, 2), ("a2", 7, 7), ("b1", 9, 9)],
        (18, 18),
    )
    assert shown.rows == [("b1", 9)]  # a1 small, a2 its complement; part b untouched
    assert shown.totals_withheld
