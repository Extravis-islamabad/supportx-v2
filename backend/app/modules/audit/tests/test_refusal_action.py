"""A refused attempt is ONE entry, under the route's action or the one its note names (ADR-060 §5).

The decision route names a money kind's own refusal action (purchase_order.approval_own_side) on
its note; the error observer logs the attempt under it, keeping the route's action as a detail.
"""

import uuid

from app.modules.audit.service.recording import AuditNote, AuditRouteSpec, _refusal_action

SPEC = AuditRouteSpec("approval.decided", "approval", "approval_id")


def test_no_note_or_no_refusal_action_keeps_the_routes_entry() -> None:
    assert _refusal_action(SPEC, None) == ("approval.decided", {})
    assert _refusal_action(SPEC, AuditNote()) == ("approval.decided", {})
    assert _refusal_action(SPEC, object()) == ("approval.decided", {})


def test_a_named_refusal_action_replaces_the_routes_and_keeps_it_as_a_detail() -> None:
    subject = str(uuid.uuid4())
    note = AuditNote(
        refusal_action="purchase_order.approval_own_side",
        refusal_details={"subject_kind": "purchase_order", "subject_id": subject},
    )
    assert _refusal_action(SPEC, note) == (
        "purchase_order.approval_own_side",
        {
            "subject_kind": "purchase_order",
            "subject_id": subject,
            "route_action": "approval.decided",
        },
    )


def test_an_action_missing_from_the_catalogue_never_loses_the_entry() -> None:
    note = AuditNote(refusal_action="nothing.registered", refusal_details={"subject_kind": "x"})
    assert _refusal_action(SPEC, note) == (
        "approval.decided",
        {"subject_kind": "x", "kind_action": "nothing.registered"},
    )


def test_an_own_side_refusal_is_a_policy_refusal() -> None:
    """Lane C's #1136 review: `approval_own_side` reads as refused (and counts toward the probing
    alert, as every policy refusal does), never as a failure, for money and other kinds alike."""
    from app.modules.audit.service.recording import REFUSED_CODES  # noqa: PLC0415 - the one constant

    assert "approval_own_side" in REFUSED_CODES
