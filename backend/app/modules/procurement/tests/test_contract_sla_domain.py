"""Contract service targets, pure (B8, D-229; lane B's contract-SLA plan §3 and §6)."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.modules.procurement.domain.contract_sla import (
    Basis,
    Measure,
    Outcome,
    Targets,
    TicketClock,
    contract_outcome,
    measure,
    policy_outcome,
    stricter,
    tally,
    target_problems,
)

T0 = datetime(2027, 1, 4, 9, 0, tzinfo=UTC)
H = timedelta(hours=1)
S = timedelta(seconds=1)
RESPONSE, RESOLUTION = Measure.RESPONSE, Measure.RESOLUTION


def Ticket(  # noqa: N802 - reads as the record it builds
    *,
    id: int = 1,  # noqa: A002 - the field's own name
    type: str = "incident",  # noqa: A002 - the field's own name
    first_responded_at: datetime | None = None,
    resolved_at: datetime | None = None,
    ended_at: datetime | None = None,
    ended_unresolved: bool = False,
    response_sla_state: str | None = None,
    resolution_sla_state: str | None = None,
    response_breached: bool = False,
    resolution_breached: bool = False,
) -> TicketClock:
    """A ticket created at T0, with only the times a test names."""
    return TicketClock(
        id=uuid.UUID(int=id),
        type=type,
        created_at=T0,
        first_responded_at=first_responded_at,
        resolved_at=resolved_at,
        ended_at=ended_at,
        ended_unresolved=ended_unresolved,
        response_sla_state=response_sla_state,
        resolution_sla_state=resolution_sla_state,
        response_breached=response_breached,
        resolution_breached=resolution_breached,
    )


def closed_unresolved(at: datetime, first_responded_at: datetime | None = None) -> TicketClock:
    """Closing an unresolved ticket stamps resolved_at with the closing instant."""
    return Ticket(
        first_responded_at=first_responded_at, resolved_at=at, ended_at=at, ended_unresolved=True
    )


# --- targets -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("response", "resolution", "codes"),
    [
        (None, None, []),
        (1, 8760, []),
        (4, 4, []),
        (0, None, ["contract_target_range"]),
        (None, 8761, ["contract_target_range"]),
        (8, 4, ["contract_targets_order"]),
        (8, None, []),
    ],
)
def test_targets_are_whole_hours_one_to_a_year_and_response_first(
    response: int | None, resolution: int | None, codes: list[str]
) -> None:
    assert [code for _, code, _ in target_problems(response, resolution)] == codes


# --- contract basis, calendar hours ----------------------------------------------------------


def test_resolved_exactly_on_target_is_met_and_one_second_over_is_missed() -> None:
    on = Ticket(resolved_at=T0 + 4 * H)
    assert contract_outcome(on, RESOLUTION, 4, T0 + 10 * H) is Outcome.MET
    late = Ticket(resolved_at=T0 + 4 * H + S)
    assert contract_outcome(late, RESOLUTION, 4, T0 + 10 * H) is Outcome.MISSED


def test_an_unresolved_ticket_is_open_until_its_target_passes_then_missed_at_once() -> None:
    ticket = Ticket()
    assert contract_outcome(ticket, RESOLUTION, 4, T0 + 4 * H) is Outcome.OPEN
    assert contract_outcome(ticket, RESOLUTION, 4, T0 + 4 * H + S) is Outcome.MISSED


def test_a_response_is_judged_by_the_first_response() -> None:
    ticket = Ticket(first_responded_at=T0 + H, resolved_at=T0 + 9 * H)
    assert contract_outcome(ticket, RESPONSE, 1, T0 + 10 * H) is Outcome.MET
    assert contract_outcome(ticket, RESPONSE, 1, T0) is Outcome.MET  # done is done
    slow = replace(ticket, first_responded_at=T0 + H + S)
    assert contract_outcome(slow, RESPONSE, 1, T0 + 10 * H) is Outcome.MISSED


def test_resolved_with_no_response_counts_as_responded_at_resolution() -> None:
    assert contract_outcome(Ticket(resolved_at=T0 + H), RESPONSE, 2, T0 + 9 * H) is Outcome.MET
    assert contract_outcome(Ticket(resolved_at=T0 + 3 * H), RESPONSE, 2, T0) is Outcome.MISSED


@pytest.mark.parametrize("ended", [T0 + 3 * H, T0 + 4 * H])
def test_ended_unresolved_within_target_is_left_out(ended: datetime) -> None:
    canceled = Ticket(ended_at=ended, ended_unresolved=True)
    for what in Measure:
        assert contract_outcome(canceled, what, 4, T0 + 99 * H) is None
        assert contract_outcome(closed_unresolved(ended), what, 4, T0 + 99 * H) is None


def test_ended_unresolved_past_target_is_missed() -> None:
    late = closed_unresolved(T0 + 4 * H + S)
    assert contract_outcome(late, RESOLUTION, 4, T0 + 99 * H) is Outcome.MISSED
    assert contract_outcome(late, RESPONSE, 4, T0 + 99 * H) is Outcome.MISSED


def test_a_response_before_the_end_still_counts_by_its_own_time() -> None:
    answered = closed_unresolved(T0 + 2 * H, first_responded_at=T0 + H)
    assert contract_outcome(answered, RESPONSE, 1, T0 + 99 * H) is Outcome.MET
    assert contract_outcome(answered, RESOLUTION, 4, T0 + 99 * H) is None
    slow = closed_unresolved(T0 + 9 * H, first_responded_at=T0 + 2 * H)
    assert contract_outcome(slow, RESPONSE, 1, T0 + 99 * H) is Outcome.MISSED


# --- policy basis ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("state", "breached", "outcome"),
    [
        ("met", False, Outcome.MET),
        ("met", True, Outcome.MISSED),  # met late: the sticky flag decides
        ("breached", True, Outcome.MISSED),
        ("running", False, Outcome.OPEN),
        ("warning", False, Outcome.OPEN),
        ("paused", False, Outcome.OPEN),
        ("running", True, Outcome.MISSED),
        ("stopped", False, None),
        ("stopped", True, Outcome.MISSED),  # breached before it stopped
        (None, False, None),
    ],
)
def test_every_policy_state_maps(
    state: str | None, breached: bool, outcome: Outcome | None
) -> None:
    assert policy_outcome(state, breached=breached) is outcome


def test_each_measure_uses_the_contract_target_when_set_else_the_policy() -> None:
    ticket = Ticket(
        resolved_at=T0 + 2 * H,
        response_sla_state="met",
        resolution_sla_state="met",
        resolution_breached=True,
    )
    only_resolution = Targets(response_hours=None, resolution_hours=4)
    now = T0 + 9 * H
    response = measure(ticket, RESPONSE, only_resolution.hours(RESPONSE), now)
    resolution = measure(ticket, RESOLUTION, only_resolution.hours(RESOLUTION), now)
    assert response == (Outcome.MET, Basis.POLICY)
    assert resolution == (Outcome.MET, Basis.CONTRACT)  # the contract wins over the policy
    assert measure(Ticket(), RESPONSE, None, now) is None  # neither: left out


# --- counting --------------------------------------------------------------------------------


def test_the_stricter_target_is_taken_per_measure() -> None:
    assert stricter([Targets(2, None), Targets(4, 24), Targets(None, 48)]) == Targets(2, 24)
    assert stricter([Targets(), Targets()]) == Targets()
    assert stricter([]) == Targets()


def test_a_ticket_under_two_contracts_counts_once_against_the_stricter_target() -> None:
    ticket = Ticket(first_responded_at=T0 + 3 * H, resolved_at=T0 + 10 * H)
    result = tally([(ticket, Targets(4, 24)), (ticket, Targets(2, 8))], T0 + 99 * H)
    assert result[RESPONSE].missed[Basis.CONTRACT] == 1  # 3 h against the 2 h target
    assert result[RESOLUTION].missed[Basis.CONTRACT] == 1  # 10 h against the 8 h target
    assert sum(result[RESPONSE].met.values()) + sum(result[RESPONSE].missed.values()) == 1


def test_tally_splits_by_basis_keeps_open_out_of_the_share_and_counts_left_out() -> None:
    now = T0 + 99 * H
    met = Ticket(id=1, resolved_at=T0 + H)
    missed = Ticket(id=2, resolved_at=T0 + 9 * H)
    by_policy = Ticket(id=3, resolution_sla_state="met")
    still_open = Ticket(id=4, resolution_sla_state="running")
    no_sla = Ticket(id=5)
    change = Ticket(id=6, type="change", resolved_at=T0 + H)
    contract = Targets(response_hours=None, resolution_hours=4)
    result = tally(
        [
            (met, contract),
            (missed, contract),
            (by_policy, Targets()),
            (still_open, Targets()),
            (no_sla, Targets()),
            (change, contract),
        ],
        now,
    )[RESOLUTION]
    assert result.measured(Basis.CONTRACT) == 2
    assert result.measured(Basis.POLICY) == 1
    assert result.open[Basis.POLICY] == 1
    assert result.left_out == 1  # the change is skipped, not left out
    assert result.share == Decimal("66.7")


def test_nothing_measured_has_no_share_never_zero_or_a_hundred() -> None:
    result = tally([(Ticket(resolution_sla_state="running"), Targets())], T0)
    assert result[RESOLUTION].share is None
    assert tally([], T0)[RESPONSE].share is None
