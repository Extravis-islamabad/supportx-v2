"""D-223: no approving one's own request through a group one belongs to (pure domain)."""

import uuid

from app.modules.work_items.domain.approvals import ApproverOrigin, Assignment, RouteReason
from app.modules.work_items.domain.request_stages import (
    Candidate,
    assign,
    escalate_own_group,
    own_group_refusals,
)

REQUESTER, FOR, PEER, LEAD, OTHER = (uuid.uuid4() for _ in range(5))
GROUP, SECOND = uuid.uuid4(), uuid.uuid4()
NAMED = ApproverOrigin.NAMED


def test_the_own_side_reached_through_a_group_is_refused_and_the_peers_kept() -> None:
    candidates = [
        Candidate(REQUESTER, NAMED, GROUP),
        Candidate(PEER, NAMED, GROUP),
        Candidate(FOR, NAMED, SECOND),
    ]
    kept, refused, empty = own_group_refusals(candidates, {REQUESTER, FOR})
    assert [c.user_id for c in kept] == [PEER]
    assert {(r.user_id, r.group_id) for r in refused} == {(REQUESTER, GROUP), (FOR, SECOND)}
    assert empty == [SECOND]  # GROUP still has PEER; SECOND had only the requested-for person


def test_named_directly_is_not_a_group_path() -> None:
    """Being named in person is the existing self-approval rule's business, not D-223's."""
    kept, refused, empty = own_group_refusals([Candidate(REQUESTER, NAMED)], {REQUESTER})
    assert (kept, refused, empty) == ([Candidate(REQUESTER, NAMED)], [], [])


def test_a_sole_member_escalates_to_the_lead_never_approved_automatically() -> None:
    fallback = [Assignment(None, ApproverOrigin.ADMINISTRATORS, RouteReason.NO_APPROVER)]
    asked = escalate_own_group(fallback, [GROUP], {GROUP: LEAD}, {LEAD: True}, {REQUESTER})
    assert asked == [Assignment(LEAD, NAMED, RouteReason.OWN_REQUEST_VIA_GROUP)]


def test_no_usable_lead_keeps_the_fallback_with_the_d223_reason() -> None:
    fallback = [Assignment(None, ApproverOrigin.ADMINISTRATORS, RouteReason.NO_APPROVER)]
    for leads, eligible in (
        ({GROUP: None}, {}),  # no lead
        ({GROUP: LEAD}, {LEAD: False}),  # inactive lead
        ({GROUP: REQUESTER}, {REQUESTER: True}),  # the requester leads the group
    ):
        asked = escalate_own_group(fallback, [GROUP], leads, eligible, {REQUESTER})
        assert asked == [
            Assignment(None, ApproverOrigin.ADMINISTRATORS, RouteReason.OWN_REQUEST_VIA_GROUP)
        ]


def test_others_on_the_step_keep_it_and_the_lead_joins_them() -> None:
    others = [Assignment(OTHER, NAMED)]
    asked = escalate_own_group(others, [GROUP], {GROUP: LEAD}, {LEAD: True}, {REQUESTER})
    assert asked == [
        Assignment(OTHER, NAMED),
        Assignment(LEAD, NAMED, RouteReason.OWN_REQUEST_VIA_GROUP),
    ]
    # The lead already asked on the step is not asked twice.
    same = escalate_own_group(
        [Assignment(LEAD, NAMED)], [GROUP], {GROUP: LEAD}, {LEAD: True}, set()
    )
    assert same == [Assignment(LEAD, NAMED)]


def test_nothing_refused_changes_nothing() -> None:
    others = [Assignment(OTHER, NAMED)]
    assert escalate_own_group(others, [], {}, {}, {REQUESTER}) == others


def test_the_item_flag_keeps_the_requester_as_an_approver() -> None:
    """The D-223 answer (Haider, 2026-12-15): with self-approval allowed, the flag wins."""
    candidates = [Candidate(REQUESTER, NAMED, GROUP), Candidate(PEER, NAMED, GROUP)]
    eligible = {REQUESTER: True, PEER: True}
    allowed, dropped = assign(
        candidates, eligible, requester=REQUESTER, backup_id=None, self_approval=True
    )
    assert [a.approver_id for a in allowed] == [REQUESTER, PEER]
    assert dropped is False
    refused, dropped = assign(candidates, eligible, requester=REQUESTER, backup_id=None)
    assert [a.approver_id for a in refused] == [PEER]
    assert dropped is True
