"""Purchase order approval limits, pure (WP-065 B2): routing by total and currency."""

import uuid
from decimal import Decimal

from app.modules.procurement.domain.approval_limits import (
    ApproverKind,
    ApproverRef,
    Band,
    NoBand,
    Stage,
    StageRule,
    band_problems,
    overlaps,
    route,
    stages_json,
    stages_of,
)

LEAD = Stage((ApproverRef(ApproverKind.PERSON, uuid.uuid4()),))
CFO = Stage((ApproverRef(ApproverKind.ROLE, uuid.uuid4()),), StageRule.ALL)


def _band(position: int, low: str, high: str | None, currency: str = "PKR") -> Band:
    return Band(
        id=uuid.uuid4(),
        position=position,
        currency=currency,
        min_total=Decimal(low),
        max_total=None if high is None else Decimal(high),
        stages=(LEAD,) if position == 1 else (LEAD, CFO),
    )


SMALL, LARGE = _band(1, "100000", "1000000"), _band(2, "1000000", None)


def test_no_limits_at_all_approves_at_once() -> None:
    assert route([], Decimal(5000000), "PKR") is None


def test_the_band_holding_the_total_with_its_edges() -> None:
    assert route([SMALL, LARGE], Decimal(100000), "PKR") is SMALL  # min is inside
    assert route([SMALL, LARGE], Decimal("999999.99"), "PKR") is SMALL
    assert route([SMALL, LARGE], Decimal(1000000), "PKR") is LARGE  # max is outside
    assert route([SMALL, LARGE], Decimal(90000000), "PKR") is LARGE  # open-ended top


def test_below_every_band_is_approved_at_once_the_admins_threshold() -> None:
    assert route([SMALL, LARGE], Decimal("99999.99"), "PKR") is None


def test_another_currency_is_refused_never_converted() -> None:
    assert route([SMALL, LARGE], Decimal(10), "USD") is NoBand.NO_CURRENCY


def test_a_gap_or_past_the_top_is_refused() -> None:
    gap = [_band(1, "0", "1000"), _band(2, "2000", "3000")]
    assert route(gap, Decimal(1500), "PKR") is NoBand.NO_BAND
    assert route(gap, Decimal(3000), "PKR") is NoBand.NO_BAND


def test_stages_round_trip_and_bands_are_checked() -> None:
    assert stages_of(stages_json((LEAD, CFO))) == (LEAD, CFO)
    assert band_problems(Decimal(10), Decimal(10), (LEAD,)) == [
        ("max_total", "approval_limit_range")
    ]
    assert band_problems(Decimal(0), None, ()) == [("stages", "approval_limit_no_stages")]
    assert band_problems(Decimal(0), None, (Stage(()),)) == [
        ("stages.0.approvers", "approval_limit_no_approvers")
    ]
    assert overlaps([SMALL, _band(3, "500000", "2000000")])
    assert not overlaps([SMALL, LARGE, _band(3, "0", None, "USD")])
