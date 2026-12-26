"""REQ-DSH-040: measures about one named person (domain rule, no I/O)."""

import uuid
from typing import Any

from app.core.modules import discover_modules
from app.modules.analytics.domain.builtin import BUILTIN_REPORTS, PERSON_GROUPINGS
from app.modules.analytics.domain.people import (
    NOT_ABOUT_PEOPLE,
    PROTECTED,
    Verdict,
    is_per_person,
    verdict,
)
from app.shared.reporting import Dimension, DimensionKind, registered_entities

ME = uuid.uuid4()
OTHER = uuid.uuid4()
PERSONS = frozenset({"technician_id", "requester_id"})
BREACHED = {"field": "resolution_breached", "op": "eq", "value": True}


def _verdict(
    *,
    measures: tuple[str, ...] = ("resolution_breached_count",),
    group: tuple[str, ...] = ("technician_id",),
    tree: Any = None,  # noqa: ANN401 - filter DSL JSON tree
    scope: str | None = None,
    entity: str = "incident",
) -> Verdict:
    return verdict(
        entity=entity,
        persons=PERSONS,
        measures=list(measures),
        group_fields=list(group),
        filter_tree=tree,
        viewer=ME,
        scope=scope,
    )


def test_every_user_reference_is_a_person_unless_opted_out() -> None:
    assert Dimension(DimensionKind.REFERENCE, reference="user").is_person
    assert not Dimension(DimensionKind.REFERENCE, reference="user", person=False).is_person
    assert not Dimension(DimensionKind.REFERENCE, reference="group").is_person


def test_a_protected_measure_by_person_needs_the_right() -> None:
    assert _verdict() is Verdict.REFUSED
    assert _verdict(scope="group") is Verdict.OWN_GROUPS
    assert _verdict(scope="all") is Verdict.ALLOWED


def test_workload_by_person_stays_open_until_haider_rules() -> None:
    assert _verdict(measures=("open_count",)) is Verdict.ALLOWED
    assert _verdict(measures=("count",), group=("technician_id", "priority")) is Verdict.ALLOWED


def test_a_protected_field_gives_the_measure_back_so_it_counts_too() -> None:
    """Lane B: "count where breached" by technician, or grouped by breached x technician."""
    assert _verdict(measures=("count",), tree=BREACHED) is Verdict.REFUSED
    grouped = _verdict(measures=("count",), group=("technician_id", "resolution_breached"))
    assert grouped is Verdict.REFUSED
    assert _verdict(measures=("count",), tree={"or": [BREACHED]}) is Verdict.REFUSED


def test_a_person_filter_counts_like_a_grouping() -> None:
    one = {"field": "technician_id", "op": "eq", "value": str(OTHER)}
    assert _verdict(group=(), tree=one) is Verdict.REFUSED
    assert _verdict(group=("priority",), tree={"and": [one, BREACHED]}) is Verdict.REFUSED


def test_their_own_figures_only_with_an_and_ed_eq_on_themselves() -> None:
    mine = {"field": "technician_id", "op": "eq", "value": str(ME)}
    assert _verdict(group=(), tree=mine) is Verdict.ALLOWED
    assert _verdict(tree={"and": [mine, BREACHED]}) is Verdict.ALLOWED  # grouped, but only them
    # Never an OR, an `in` list (even with themselves), a `ne` or an empty test (lane B).
    assert _verdict(group=(), tree={"or": [mine, BREACHED]}) is Verdict.REFUSED
    both = {"field": "technician_id", "op": "in", "value": [str(ME), str(OTHER)]}
    assert _verdict(group=(), tree=both) is Verdict.REFUSED
    for op in ("ne", "is_empty", "is_not_empty"):
        node = {"field": "technician_id", "op": op, "value": str(ME)}
        assert _verdict(group=(), tree=node) is Verdict.REFUSED, op
    # Pinned on one person field, grouped by another: still someone else's figures.
    assert _verdict(group=("requester_id",), tree=mine) is Verdict.REFUSED


def test_entities_without_protected_figures_are_never_per_person() -> None:
    assert _verdict(entity="asset", measures=("count",)) is Verdict.ALLOWED


def test_survey_scores_by_person_are_always_protected() -> None:
    """The coordinator: survey scores per person, whatever the measure (today no person field)."""
    for entity in ("survey_invite", "survey_response", "survey_answer"):
        assert _verdict(entity=entity, measures=("count",)) is Verdict.REFUSED, entity
        assert _verdict(entity=entity, measures=("count",), group=()) is Verdict.ALLOWED, entity


def test_every_reportable_entity_is_decided() -> None:
    """Lane B: a new entity is protected or named as not about people, never open by accident."""
    discover_modules()
    undecided = set(registered_entities()) - set(PROTECTED) - set(NOT_ABOUT_PEOPLE)
    assert undecided == set(), "add it to PROTECTED or NOT_ABOUT_PEOPLE in domain/people.py"
    assert not set(PROTECTED) & set(NOT_ABOUT_PEOPLE)


def test_vmqa_55_the_open_workload_reports_stay_open_to_everyone() -> None:
    """VMQA-55 added overdue and age to "Open incidents by …". By a named person, overdue is a
    performance figure, and so is open age: those two groupings keep the count only, so the
    workload report never becomes per-person (and never drops out of a technician's widget
    catalogue)."""
    # The built-ins' own set, held to the incident source's people by
    # tests/test_builtin_person_groupings.py (this module may not read work_items' source).
    persons = PERSON_GROUPINGS
    open_by = [r for r in BUILTIN_REPORTS if r.code.startswith("incidents_open_by_")]
    assert {r.code for r in open_by} >= {
        "incidents_open_by_technician",
        "incidents_open_by_requester",
        "incidents_open_by_priority",
    }
    for report in open_by:
        d = report.definition
        per_person, _ = is_per_person(
            entity="incident",
            persons=persons,
            measures=list(d.measures),
            group_fields=[g.field for g in d.group_by],
            filter_tree=d.filter,
        )
        assert not per_person, report.code
    for code in ("incidents_open_by_technician", "incidents_open_by_requester"):
        person = next(r for r in open_by if r.code == code)
        assert list(person.definition.measures) == ["count"], code  # workload only (lane B)
    by_priority = next(r for r in open_by if r.code == "incidents_open_by_priority")
    assert "overdue_count" in by_priority.definition.measures  # kept where it names nobody
