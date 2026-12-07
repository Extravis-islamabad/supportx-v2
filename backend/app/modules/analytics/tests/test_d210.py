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
    with_default_survey,
    withhold_small_groups,
)
from app.modules.analytics.tests.test_domain import _T, NOW, _definition, _source
from app.shared.reporting import SmallGroups

SURVEY = str(uuid.uuid4())
NAMED = str(uuid.uuid4())


PIN = {"field": "group_id", "op": "eq", "value": SURVEY}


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
            default_pin=SURVEY,
        ),
    )


def _refused(definition: Any, source: Any) -> str:  # noqa: ANN401 - definition and source
    with pytest.raises(ValidationFailed) as error:
        compile_report(definition, source, now=NOW, zone="UTC")
    return f"{error.value.errors[0].field}:{error.value.errors[0].code}"


def test_one_grouping_only_a_matrix_too() -> None:
    two = _definition(group_by=[{"field": "group_id"}, {"field": "priority"}], filter=PIN)
    assert _refused(two, _protected()) == "group_by[1]:survey_one_grouping"
    matrix = _definition(
        group_by=[{"field": "group_id"}, {"field": "priority"}], chart="matrix", filter=PIN
    )
    assert _refused(matrix, _protected()) == "group_by[1]:survey_one_grouping"
    one = _definition(group_by=[{"field": "priority"}], filter=PIN)
    compile_report(one, _protected(), now=NOW, zone="UTC")


def test_exactly_one_survey_by_eq() -> None:
    # Lane B's #800 review: "all surveys" less "survey A" would give the others' withheld groups.
    by = [{"field": "priority"}]
    none = _definition(group_by=by)
    assert _refused(none, _protected()) == "filter:survey_one_required"
    dates_only = _definition(group_by=by, filter={"field": "created_at", "op": "last_month"})
    assert _refused(dates_only, _protected()) == "filter:survey_one_required"
    several = _definition(group_by=by, filter={"field": "group_id", "op": "in", "value": [SURVEY]})
    assert _refused(several, _protected()) == "filter:survey_filter_limited"
    either = _definition(
        group_by=by, filter={"or": [PIN, {"field": "group_id", "op": "eq", "value": NAMED}]}
    )
    assert _refused(either, _protected()) == "filter:survey_filter_limited"
    # Lane B's re-check: under an `or` the pin leaves every survey's answers in week W in.
    last_month = {"field": "created_at", "op": "last_month"}
    loose = _definition(group_by=by, filter={"or": [PIN, last_month]})
    assert _refused(loose, _protected()) == "filter:survey_filter_limited"
    deep = _definition(group_by=by, filter={"and": [{"or": [PIN, last_month]}, PIN]})
    assert _refused(deep, _protected()) == "filter:survey_filter_limited"
    # A pin in a nested AND still binds the whole filter, and an OR of dates is only dates.
    nested = _definition(group_by=by, filter={"and": [{"and": [PIN, last_month]}]})
    compile_report(nested, _protected(), now=NOW, zone="UTC")
    this_month = {"field": "created_at", "op": "this_month"}
    dates = _definition(group_by=by, filter={"and": [PIN, {"or": [last_month, this_month]}]})
    compile_report(dates, _protected(), now=NOW, zone="UTC")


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
        _definition(group_by=[{"field": "priority"}], measures=["count"], filter=PIN),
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


def test_a_built_in_opens_on_the_latest_survey_and_keeps_its_own_filter() -> None:
    last_month = {"field": "created_at", "op": "last_month"}
    opened = with_default_survey(
        _definition(group_by=[{"field": "priority"}], filter=last_month), _protected()
    )
    as_json = opened.model_dump(mode="json", by_alias=True, exclude_none=True)["filter"]
    assert as_json == {"and": [last_month, PIN]}
    compile_report(opened, _protected(), now=NOW, zone="UTC")  # it runs as it opens
    # A survey already chosen, or a report kept to named surveys: left as it is.
    chosen = _definition(group_by=[{"field": "priority"}], filter=PIN)
    assert with_default_survey(chosen, _protected()) == chosen
    unprotected = _definition(group_by=[{"field": "priority"}], filter=last_month)
    assert with_default_survey(unprotected, _source()) == unprotected
