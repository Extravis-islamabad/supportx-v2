"""Installations and allocation rules (WP-065 L4; REQ-SAM-013). Pure, no I/O."""

import uuid
from datetime import date

from app.modules.assets.domain.allocation import (
    FULL,
    NOT_IN_FORCE,
    OTHER_TITLE,
    WRONG_TARGET,
    AllocationTarget,
    Candidate,
    Unlicensed,
    allocation_problem,
    fits,
    plan_auto_allocation,
    seats_left,
)
from app.modules.assets.domain.licences import TrackedBy

TODAY = date(2026, 12, 21)
SITE, DEPT = uuid.uuid4(), uuid.uuid4()


def _problem(**changes: object) -> str | None:
    facts: dict[str, object] = {
        "tracked_by": TrackedBy.COMPUTER,
        "target": AllocationTarget.INSTALLATION,
        "allowed": 2,
        "live": 1,
        "expires_on": None,
        "on": TODAY,
        "same_title": True,
        **changes,
    }
    return allocation_problem(**facts)  # type: ignore[arg-type]  # a test's dict of facts


def test_seats_left_never_negative_and_none_when_unlimited() -> None:
    assert (seats_left(3, 1), seats_left(1, 4), seats_left(None, 999)) == (2, 0, None)


def test_tracked_by_decides_who_a_licence_may_go_to() -> None:
    assert fits(TrackedBy.COMPUTER, AllocationTarget.INSTALLATION)
    assert not fits(TrackedBy.COMPUTER, AllocationTarget.USER)
    assert fits(TrackedBy.USER, AllocationTarget.USER)
    assert not fits(TrackedBy.USER, AllocationTarget.INSTALLATION)
    assert fits(TrackedBy.USER_OR_DEVICE, AllocationTarget.USER)
    assert fits(TrackedBy.USER_OR_DEVICE, AllocationTarget.INSTALLATION)


def test_the_cap_refuses_the_seat_after_the_last_and_unlimited_has_none() -> None:
    """REQ-SAM-013 AC2."""
    assert _problem() is None
    assert _problem(live=2) == FULL
    assert _problem(allowed=None, live=10_000) is None


def test_other_reasons_a_licence_cant_take_an_allocation() -> None:
    assert _problem(same_title=False) == OTHER_TITLE
    assert _problem(target=AllocationTarget.USER) == WRONG_TARGET
    assert _problem(expires_on=date(2026, 12, 20)) == NOT_IN_FORCE
    assert _problem(expires_on=TODAY) is None  # in force through its last day


def _licence(**changes: object) -> Candidate:
    facts: dict[str, object] = {
        "id": uuid.uuid4(),
        "site_id": None,
        "department_id": None,
        "org_wide": True,
        "expires_on": None,
        "created_at": date(2026, 1, 1),
        "tracked_by": TrackedBy.COMPUTER,
        "left": 1,
        **changes,
    }
    return Candidate(**facts)  # type: ignore[arg-type]  # a test's dict of facts


def test_auto_allocate_takes_the_most_specific_licence_first() -> None:
    """REQ-SAM-013 AC1: the site's licence before the department's before the organisation's."""
    org = _licence()
    dept = _licence(department_id=DEPT, org_wide=False)
    site = _licence(site_id=SITE, org_wide=False)
    here = Unlicensed(uuid.uuid4(), SITE, DEPT)
    assert plan_auto_allocation([here], [org, dept, site], TODAY) == [(here.id, site.id)]
    no_site = Unlicensed(uuid.uuid4(), None, DEPT)
    assert plan_auto_allocation([no_site], [org, dept], TODAY) == [(no_site.id, dept.id)]


def test_auto_allocate_stops_at_each_cap_and_leaves_the_rest_unlicensed() -> None:
    one = _licence(left=1)
    first, second = Unlicensed(uuid.uuid4(), None, None), Unlicensed(uuid.uuid4(), None, None)
    assert plan_auto_allocation([first, second], [one], TODAY) == [(first.id, one.id)]


def test_auto_allocate_prefers_the_licence_ending_soonest_and_skips_expired_or_user_ones() -> None:
    later = _licence(expires_on=date(2028, 1, 1))
    sooner = _licence(expires_on=date(2027, 1, 1))
    expired = _licence(expires_on=date(2026, 1, 1))
    per_user = _licence(tracked_by=TrackedBy.USER)
    wanted = Unlicensed(uuid.uuid4(), None, None)
    plan = plan_auto_allocation([wanted], [later, expired, per_user, sooner], TODAY)
    assert plan == [(wanted.id, sooner.id)]


def test_an_unlimited_licence_covers_every_installation() -> None:
    unlimited = _licence(left=None)
    many = [Unlicensed(uuid.uuid4(), None, None) for _ in range(5)]
    assert len(plan_auto_allocation(many, [unlimited], TODAY)) == 5
