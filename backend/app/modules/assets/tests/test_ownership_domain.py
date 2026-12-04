"""Fitting an asset to another never nests it in itself (REQ-AST-018 AC3), without I/O."""

import pytest

from app.modules.assets.domain.catalogue import AssetStateCategory as Cat
from app.modules.assets.domain.ownership import state_after_holder_change, would_nest_in_itself


def test_an_asset_cannot_be_its_own_parent_or_inside_its_children() -> None:
    parents = {"monitor": "workstation", "workstation": "rack", "rack": None}
    assert would_nest_in_itself("monitor", "monitor", parents)
    assert would_nest_in_itself("rack", "monitor", parents)  # the rack inside its own monitor
    assert not would_nest_in_itself("monitor", "rack", parents)
    assert not would_nest_in_itself("printer", "workstation", parents)


def test_a_stored_loop_is_refused_rather_than_walked_forever() -> None:
    assert would_nest_in_itself("x", "a", {"a": "b", "b": "a"})


def _after(category: str, before: str | None, after: str | None, *, system: bool = False) -> object:
    return state_after_holder_change(
        category=category, system_state=system, before=before, after=after
    )


@pytest.mark.parametrize("kind", ["user", "department"])
def test_giving_an_in_stock_asset_puts_it_in_use(kind: str) -> None:
    """REQ-AST-015 AC1: in stock, given to a person or a department: in use."""
    assert _after(Cat.IN_STOCK, None, kind) == Cat.IN_USE


@pytest.mark.parametrize("kind", ["user", "department"])
def test_taking_it_back_returns_it_to_stock(kind: str) -> None:
    """REQ-AST-015 AC2: in use, its last person or department gone: in stock."""
    assert _after(Cat.IN_USE, kind, None) == Cat.IN_STOCK


@pytest.mark.parametrize("category", [Cat.IN_REPAIR, Cat.RETIRED, Cat.DISPOSED])
def test_repair_retired_and_disposed_never_move(category: str) -> None:
    """REQ-AST-015 AC3: an asset in repair (or at the end of its life) keeps its state."""
    assert _after(category, None, "user") is None
    assert _after(category, "user", None) is None


def test_a_system_in_use_state_such_as_on_loan_stays() -> None:
    assert _after(Cat.IN_USE, "user", None, system=True) is None


def test_swaps_and_fitted_parts_leave_the_state_alone() -> None:
    assert _after(Cat.IN_USE, "user", "department") is None  # still in use
    assert _after(Cat.IN_STOCK, None, "asset") is None  # a part fitted into a machine
    assert _after(Cat.IN_USE, "asset", None) is None  # a part taken out
    assert _after(Cat.IN_STOCK, "user", None) is None  # already in stock
