"""Disposal approval's pure rules (WP-065 B9; D-232): scope, stages, request statuses. No I/O."""

import uuid

import pytest

from app.modules.assets.domain import disposal_approval as d
from app.modules.assets.domain.catalogue import Problem
from app.modules.assets.domain.disposal_approval import (
    DisposalApprovalMode,
    DisposalRequestStatus,
    DisposalStage,
    DisposalStageRule,
)

ROOT, LAPTOPS, GAMING, PRINTERS, ORPHAN = (uuid.uuid4() for _ in range(5))
# ROOT ─┬─ LAPTOPS ── GAMING
#       └─ PRINTERS          ORPHAN (another root)
TREE: dict[uuid.UUID, uuid.UUID | None] = {
    ROOT: None,
    LAPTOPS: ROOT,
    GAMING: LAPTOPS,
    PRINTERS: ROOT,
    ORPHAN: None,
}


def test_a_listed_type_covers_itself_and_every_type_under_it() -> None:
    assert d.in_subtree(LAPTOPS, TREE, {LAPTOPS})
    assert d.in_subtree(GAMING, TREE, {LAPTOPS})  # a child type inherits (lane A's item 2)
    assert not d.in_subtree(PRINTERS, TREE, {LAPTOPS})  # a sibling does not
    assert not d.in_subtree(ROOT, TREE, {LAPTOPS})  # nor the parent
    assert d.in_subtree(PRINTERS, TREE, {ROOT})  # the root covers the whole tree under it
    assert not d.in_subtree(ORPHAN, TREE, {ROOT})


def test_covered_types_lists_the_subtrees() -> None:
    assert d.covered_types(TREE, [LAPTOPS]) == {LAPTOPS, GAMING}
    assert d.covered_types(TREE, [ROOT]) == {ROOT, LAPTOPS, GAMING, PRINTERS}
    assert d.covered_types(TREE, []) == frozenset()


def test_a_loop_in_the_tree_ends_the_walk() -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    looped: dict[uuid.UUID, uuid.UUID | None] = {a: b, b: a}
    assert not d.in_subtree(a, looped, {LAPTOPS})
    assert d.in_subtree(a, looped, {b})


def test_an_unknown_type_is_only_covered_when_listed_itself() -> None:
    stray = uuid.uuid4()
    assert not d.in_subtree(stray, TREE, {ROOT})
    assert d.in_subtree(stray, TREE, {stray})


@pytest.mark.parametrize(
    ("mode", "type_id", "expected"),
    [
        (DisposalApprovalMode.OFF, GAMING, False),  # off: today's one step, always
        (DisposalApprovalMode.ALL, ORPHAN, True),
        (DisposalApprovalMode.PRODUCT_TYPES, GAMING, True),
        (DisposalApprovalMode.PRODUCT_TYPES, PRINTERS, False),
    ],
)
def test_the_setting_applies_by_mode(
    mode: DisposalApprovalMode, type_id: uuid.UUID, *, expected: bool
) -> None:
    assert d.applies(mode, type_id, TREE, {LAPTOPS}) is expected


def test_stages_round_trip_as_stored() -> None:
    person, group, role = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    stages = (
        DisposalStage(people=(person,), rule=DisposalStageRule.ALL),
        DisposalStage(groups=(group,), roles=(role,)),
    )
    stored = d.stages_json(stages)
    assert stored[0] == {"people": [str(person)], "groups": [], "roles": [], "rule": "all"}
    assert d.stages_of(stored) == stages
    # Sent twice, a person counts once; a missing rule is "any".
    assert d.stages_of([{"people": [str(person), str(person)]}]) == (
        DisposalStage(people=(person,)),
    )
    assert d.stages_of(None) == ()


def _codes(problems: list[Problem]) -> set[tuple[str, str]]:
    return {(p.field, p.code) for p in problems}


def test_a_stage_naming_nobody_cannot_be_saved() -> None:
    found = d.settings_problems(
        DisposalApprovalMode.ALL, (DisposalStage(people=(uuid.uuid4(),)), DisposalStage()), ()
    )
    assert _codes(found) == {("stages.1", "asset_disposal_stage_no_approvers")}


def test_switched_on_needs_stages_and_per_type_needs_types() -> None:
    assert _codes(d.settings_problems(DisposalApprovalMode.ALL, (), ())) == {
        ("stages", "asset_disposal_no_stages")
    }
    one = (DisposalStage(roles=(uuid.uuid4(),)),)
    assert _codes(d.settings_problems(DisposalApprovalMode.PRODUCT_TYPES, one, ())) == {
        ("product_type_ids", "asset_disposal_no_product_types")
    }
    assert d.settings_problems(DisposalApprovalMode.PRODUCT_TYPES, one, (LAPTOPS,)) == []
    # Off may keep its stages (an admin preparing them) or have none.
    assert d.settings_problems(DisposalApprovalMode.OFF, (), ()) == []


def test_the_limits() -> None:
    many = tuple(DisposalStage(people=(uuid.uuid4(),)) for _ in range(d.STAGES_MAX + 1))
    assert ("stages", "out_of_range") in _codes(
        d.settings_problems(DisposalApprovalMode.ALL, many, ())
    )
    crowded = (DisposalStage(people=tuple(uuid.uuid4() for _ in range(d.APPROVERS_MAX + 1))),)
    assert _codes(d.settings_problems(DisposalApprovalMode.ALL, crowded, ())) == {
        ("stages.0", "out_of_range")
    }


@pytest.mark.parametrize(
    ("current", "target", "allowed"),
    [
        (DisposalRequestStatus.PENDING, DisposalRequestStatus.APPROVED, True),
        (DisposalRequestStatus.PENDING, DisposalRequestStatus.REJECTED, True),
        (DisposalRequestStatus.PENDING, DisposalRequestStatus.WITHDRAWN, True),
        (DisposalRequestStatus.PENDING, DisposalRequestStatus.VOIDED, True),
        (DisposalRequestStatus.PENDING, DisposalRequestStatus.COMPLETED, False),  # approve first
        (DisposalRequestStatus.APPROVED, DisposalRequestStatus.COMPLETED, True),
        (DisposalRequestStatus.APPROVED, DisposalRequestStatus.WITHDRAWN, True),
        (DisposalRequestStatus.APPROVED, DisposalRequestStatus.VOIDED, True),
        (DisposalRequestStatus.APPROVED, DisposalRequestStatus.REJECTED, False),
        (DisposalRequestStatus.REJECTED, DisposalRequestStatus.APPROVED, False),  # closed
        (DisposalRequestStatus.WITHDRAWN, DisposalRequestStatus.PENDING, False),
        (DisposalRequestStatus.COMPLETED, DisposalRequestStatus.VOIDED, False),
        (DisposalRequestStatus.VOIDED, DisposalRequestStatus.APPROVED, False),
    ],
)
def test_request_status_moves(
    current: DisposalRequestStatus, target: DisposalRequestStatus, *, allowed: bool
) -> None:
    assert d.can_move(current, target) is allowed


def test_open_statuses_are_pending_and_approved() -> None:
    assert {
        DisposalRequestStatus.PENDING,
        DisposalRequestStatus.APPROVED,
    } == d.OPEN_STATUSES
