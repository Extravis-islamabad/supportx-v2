"""REQ-WF-006: a draft life cycle names the status nothing reaches, the missing way to finish
and a move through a turned-off status (WP-048a S4), without I/O."""

import pytest

from app.modules.work_items.domain.lifecycle import (
    DEFAULT_STATUSES,
    DEFAULT_TRANSITIONS,
    StatusCategory,
    StatusDef,
    TransitionDef,
    WorkItemAction,
)
from app.modules.work_items.domain.types import TYPES, WorkItemTypeCode
from app.modules.work_items.domain.versions import Move, Problem, VersionProblem, validate

A = WorkItemAction
NEW_CHECKS = frozenset({Problem.UNREACHABLE, Problem.NO_FINAL_STATUS, Problem.DISABLED_STATUS})


def _check(
    moves: list[Move],
    statuses: tuple[StatusDef, ...] = DEFAULT_STATUSES,
    disabled: tuple[str, ...] = (),
) -> list[VersionProblem]:
    return validate(
        statuses, moves, custom_keys=[], allowed_permissions=frozenset(), disabled=disabled
    )


def _shipped() -> list[Move]:
    return [Move(t) for t in DEFAULT_TRANSITIONS]


def test_ac1_a_status_no_move_leads_to_is_named() -> None:
    """Every move into "awaiting a third party" removed: that status is named, nothing else."""
    cut = [m for m in _shipped() if m.transition.to_status != "awaiting_third_party"]
    problems = _check(cut)
    assert VersionProblem(Problem.UNREACHABLE, {"status": "awaiting_third_party"}) in problems
    assert [p for p in problems if p.code is Problem.UNREACHABLE] == [
        VersionProblem(Problem.UNREACHABLE, {"status": "awaiting_third_party"})
    ]


def test_the_first_status_is_where_a_record_starts_and_needs_no_move_into_it() -> None:
    """A record starts on the first status a person can set (record creation's rule)."""
    into_new = [m for m in _shipped() if m.transition.to_status != "new"]
    assert all(p.code is not Problem.UNREACHABLE for p in _check(into_new))


def test_a_status_set_by_the_system_is_never_unreachable() -> None:
    statuses = (
        *DEFAULT_STATUSES,
        StatusDef("absorbed", StatusCategory.CLOSED, "#999", system=True),
    )
    moves = [*_shipped(), Move(TransitionDef("absorbed", A.REOPEN, "new"))]
    assert all(p.code is not Problem.UNREACHABLE for p in _check(moves, statuses))


def test_a_life_cycle_that_cannot_finish_says_so() -> None:
    """Only opening and pausing moves: neither resolved nor closed is ever reached."""
    moves = [
        Move(TransitionDef("new", A.ASSIGN, "assigned")),
        Move(TransitionDef("assigned", A.UNASSIGN, "new")),
        Move(TransitionDef("assigned", A.CANCEL, "canceled")),
    ]
    assert VersionProblem(Problem.NO_FINAL_STATUS) in _check(moves)


def test_a_move_through_a_turned_off_status_names_it_as_turned_off() -> None:
    """Not "unknown": the status exists, it is turned off (REQ-WF-006, the spec's last check)."""
    enabled = tuple(s for s in DEFAULT_STATUSES if s.code != "awaiting_third_party")
    problems = _check(_shipped(), enabled, disabled=("awaiting_third_party",))
    assert VersionProblem(Problem.DISABLED_STATUS, {"status": "awaiting_third_party"}) in problems
    assert all(p.code is not Problem.UNKNOWN_STATUS for p in problems)


def test_an_empty_life_cycle_is_only_no_moves() -> None:
    assert [p.code for p in _check([])] == [Problem.NO_MOVES]


@pytest.mark.parametrize(
    ("type_code", "lifecycle"),
    [(code, name) for code, t in TYPES.items() for name in t.lifecycles if t.stages is None],
)
def test_every_built_in_life_cycle_passes_the_new_checks(
    type_code: WorkItemTypeCode, lifecycle: str
) -> None:
    """The coordinator's condition: what tenants are seeded with (and so the showcase, which
    seeds no life cycle of its own) never trips the new checks."""
    wtype = TYPES[type_code]
    moves = [Move(t) for t in wtype.lifecycles[lifecycle]]
    problems = _check(moves, tuple(wtype.statuses))
    assert [p for p in problems if p.code in NEW_CHECKS] == []
