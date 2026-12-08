"""A tenant's notification template is refused at save when it could reach beyond its event's
variables (WP-056 S1; REQ-NTF-011 AC2, AC3; the coordinator's condition 2). Pure."""

import pytest

from app.modules.notifications.domain.template_checks import (
    ARITHMETIC,
    CALL,
    DYNAMIC_KEY,
    FILTER,
    FORMAT,
    LOOP_DEPTH,
    PRIVATE,
    TAG,
    UNKNOWN,
    TemplateProblem,
    problems,
)
from app.modules.notifications.domain.templates import SYNTAX

OFFERED = {"record.title", "record.display_id", "requester.name", "record.asset.name"}


def _codes(source: str) -> set[str]:
    return {p.code for p in problems(source, OFFERED)}


def test_a_template_of_offered_variables_conditions_and_lists_saves() -> None:
    source = (
        "Hello {{ requester.name | default('there') | title }},\n"
        "{{ record.display_id }}: {{ record.title | truncate(60) }}\n"
        "{% if record.asset %}Asset: {{ record.asset.name | upper }}{% endif %}"
    )
    assert problems(source, OFFERED) == []


def test_ac3_an_unknown_variable_is_named() -> None:
    assert problems("{{ record.secret_note }}", OFFERED) == [
        TemplateProblem(UNKNOWN, {"variable": "record.secret_note"})
    ]


@pytest.mark.parametrize(
    "source",
    [
        "{{ record.__class__ }}",
        "{{ record.title.__class__.__mro__ }}",
        "{{ record['__class__'] }}",
        "{{ record._sa_instance_state }}",
        "{{ __builtins__ }}",
    ],
)
def test_ac2_dunder_and_private_names_are_refused_at_save(source: str) -> None:
    assert PRIVATE in _codes(source)


@pytest.mark.parametrize(
    "source",
    [
        "{{ cycler('a', 'b').next() }}",
        "{% for x in range(3) %}{{ loop.cycle('a', 'b') }}{% endfor %}",
        "{{ record.title.format(record) }}",
        "{{ '{0.__class__}'.format(record) }}",
        "{{ joiner() }}",
        "{{ namespace(a=1) }}",
        "{{ lipsum() }}",
    ],
)
def test_ac2_calls_loop_and_cycler_tricks_are_refused_at_save(source: str) -> None:
    assert CALL in _codes(source)


@pytest.mark.parametrize(
    "source",
    ["{{ '%s' % record.title }}", "{{ '%(x)s' % {'x': record.title} }}"],
)
def test_ac2_percent_format_strings_are_refused_at_save(source: str) -> None:
    assert FORMAT in _codes(source)


@pytest.mark.parametrize(
    ("source", "name"),
    [
        ("{{ record | attr('__class__') }}", "attr"),
        ("{{ '%s' | format(record) }}", "format"),
        ("{{ record | map(attribute='title') | join }}", "map"),
        ("{{ record | xmlattr }}", "xmlattr"),
    ],
)
def test_ac2_filters_that_reach_into_objects_are_refused(source: str, name: str) -> None:
    assert TemplateProblem(FILTER, {"filter": name}) in problems(source, OFFERED)


@pytest.mark.parametrize(
    ("source", "tag"),
    [
        ("{% include 'x' %}", "include"),
        ("{% import 'x' as y %}", "import"),
        ("{% from 'x' import y %}", "import"),
        ("{% extends 'x' %}", "extends"),
        ("{% macro m() %}x{% endmacro %}", "macro"),
        ("{% filter upper %}x{% endfilter %}", "filter"),
    ],
)
def test_ac2_blocks_that_load_or_define_code_are_refused(source: str, tag: str) -> None:
    assert TemplateProblem(TAG, {"tag": tag}) in problems(source, OFFERED)


def test_names_the_event_does_not_offer_are_refused_including_loop_and_self() -> None:
    codes = _codes("{% for x in record.title %}{{ loop.index }}{{ self }}{% endfor %}")
    assert UNKNOWN in codes


def test_a_syntax_error_names_the_line() -> None:
    assert problems("line one\n{{ record.title ", OFFERED) == [
        TemplateProblem(SYNTAX, {"line": "2"})
    ]


@pytest.mark.parametrize(
    "source",
    [
        "{{ record.title * 1000000000 }}",
        "{{ 9 ** 9 ** 9 }}",
        "{{ record.title / 0 }}",
        "{{ 10 // 0 }}",
    ],
)
def test_lane_b_resource_heavy_arithmetic_is_refused_at_save(source: str) -> None:
    assert ARITHMETIC in _codes(source)


@pytest.mark.parametrize(
    "source",
    ["{{ record['_' ~ 'class'] }}", "{% set k = 'title' %}{{ record[k] }}"],
)
def test_lane_b_a_key_built_at_render_is_refused(source: str) -> None:
    assert DYNAMIC_KEY in _codes(source)


def test_a_literal_key_is_still_fine() -> None:
    assert DYNAMIC_KEY not in _codes("{{ record['title'] }}")


def test_lane_b_loops_nest_two_deep_at_most() -> None:
    two = "{% for a in record.title %}{% for b in record.title %}x{% endfor %}{% endfor %}"
    three = "{% for c in record.title %}" + two + "{% endfor %}"
    assert LOOP_DEPTH not in _codes(two)
    assert TemplateProblem(LOOP_DEPTH, {"max": "2"}) in problems(three, OFFERED)
