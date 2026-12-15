"""The contract rules without I/O (WP-054 S1; REQ-CON-001 AC1, REQ-CON-003 AC1)."""

from datetime import date

import pytest

from app.modules.procurement.domain import contracts as rules
from app.modules.procurement.domain.contracts import (
    ContractAction,
    ContractStatus,
    ContractTerm,
    Period,
)
from app.shared.domain import InvalidTransition

START = date(2027, 1, 1)


@pytest.mark.parametrize(
    ("term", "ends_on", "problems"),
    [
        (ContractTerm.FIXED, date(2027, 12, 31), []),
        (ContractTerm.FIXED, None, ["contract_end_required"]),
        (ContractTerm.FIXED, START, ["contract_end_before_start"]),
        (ContractTerm.FIXED, date(2026, 12, 31), ["contract_end_before_start"]),
        (ContractTerm.OPEN, None, []),
        (ContractTerm.OPEN, date(2027, 6, 1), ["contract_open_term_has_end"]),
    ],
)
def test_a_fixed_term_ends_after_it_starts_and_an_open_one_never_ends(
    term: str, ends_on: date | None, problems: list[str]
) -> None:
    assert Period(term, START, ends_on).problems() == problems


def test_the_status_machine_and_its_fixed_action_order() -> None:
    assert rules.MACHINE.actions == (ContractAction.ACTIVATE, ContractAction.CANCEL)
    assert rules.MACHINE.apply(ContractStatus.DRAFT, ContractAction.ACTIVATE) == "active"
    assert rules.MACHINE.apply(ContractStatus.ACTIVE, ContractAction.CANCEL) == "canceled"
    assert rules.MACHINE.apply(ContractStatus.EXPIRED, ContractAction.CANCEL) == "canceled"
    for closed in (ContractStatus.RENEWED, ContractStatus.CANCELED):
        assert rules.MACHINE.actions_from(closed) == []
        with pytest.raises(InvalidTransition):
            rules.MACHINE.apply(closed, ContractAction.CANCEL)
    with pytest.raises(InvalidTransition):
        rules.MACHINE.apply(ContractStatus.ACTIVE, ContractAction.ACTIVATE)


def test_an_active_fixed_contract_expires_the_day_after_its_end() -> None:
    period = Period(ContractTerm.FIXED, START, date(2027, 3, 31))
    assert not rules.expires(ContractStatus.ACTIVE, period, date(2027, 3, 31))  # its last day
    assert rules.expires(ContractStatus.ACTIVE, period, date(2027, 4, 1))  # the next midnight
    assert not rules.expires(ContractStatus.DRAFT, period, date(2027, 4, 1))  # a draft waits
    assert not rules.expires(ContractStatus.CANCELED, period, date(2027, 4, 1))
    open_ended = Period(ContractTerm.OPEN, START, None)
    assert not rules.expires(ContractStatus.ACTIVE, open_ended, date(2099, 1, 1))


def test_expiring_soon_is_active_fixed_and_within_the_days() -> None:
    period = Period(ContractTerm.FIXED, START, date(2027, 3, 31))
    assert rules.expiring_soon(ContractStatus.ACTIVE, period, date(2027, 3, 1))
    assert rules.expiring_soon(ContractStatus.ACTIVE, period, date(2027, 3, 31))
    assert not rules.expiring_soon(ContractStatus.ACTIVE, period, date(2027, 2, 28))  # 31 days
    assert not rules.expiring_soon(ContractStatus.ACTIVE, period, date(2027, 4, 1))  # past
    assert not rules.expiring_soon(ContractStatus.DRAFT, period, date(2027, 3, 1))


def test_activation_needs_a_valid_period_and_an_active_vendor() -> None:
    good = Period(ContractTerm.FIXED, START, date(2027, 12, 31))
    assert rules.activate_problems(good, vendor_active=True) == []
    assert rules.activate_problems(good, vendor_active=False) == ["vendor_inactive"]
    bad = Period(ContractTerm.FIXED, START, None)
    assert rules.activate_problems(bad, vendor_active=True) == ["contract_end_required"]
