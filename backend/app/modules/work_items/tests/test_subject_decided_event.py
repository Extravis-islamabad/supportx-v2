"""The decided event's `decided_by` and the own-side refusal's audit action (ADR-060), no I/O.

`decided_by` is additive with a default: an event written before it (in the outbox, or replayed)
still validates, read as None. A money kind's own-side refusal carries the kind's audit action;
a non-money kind's carries none (the route's generic entry stays).
"""

import uuid
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest

from app.modules.work_items.domain.approval_subjects import SubjectPolicy
from app.modules.work_items.events import ApprovalDecided
from app.modules.work_items.service.subject_approvals import (
    OwnSideRefused,
    register_subject_kind,
    unregister_subject_kind,
)

MONEY, PLAIN = "unit_money", "unit_plain"


def test_an_event_without_decided_by_reads_as_none() -> None:
    subject = uuid.uuid4()
    old = {"subject_kind": "purchase_order", "subject_id": str(subject), "outcome": "approved",
           "round": 1}  # fmt: skip
    assert ApprovalDecided.model_validate(old).decided_by is None
    person = uuid.uuid4()
    new = ApprovalDecided.model_validate({**old, "decided_by": str(person)})
    assert new.decided_by == person
    assert new.model_dump(mode="json")["decided_by"] == str(person)  # an ID only, rule c


@pytest.fixture
def kinds() -> Iterator[None]:
    register_subject_kind(MONEY, SubjectPolicy(money=True, audit_action="money.own_side"))
    register_subject_kind(PLAIN, SubjectPolicy(money=False, audit_action="plain.own_side"))
    yield
    unregister_subject_kind(MONEY)
    unregister_subject_kind(PLAIN)


def _row(kind: str) -> Any:  # noqa: ANN401 - a stand-in for the WorkItemApproval fields read
    return SimpleNamespace(subject_kind=kind, subject_id=uuid.uuid4())


@pytest.mark.usefixtures("kinds")
def test_a_money_kinds_refusal_names_its_own_audit_action() -> None:
    row = _row(MONEY)
    refused = OwnSideRefused(row)
    assert (refused.status, refused.instance_code) == (403, "approval_own_side")
    assert refused.params == {"kind": MONEY}  # the UI sees the kind only, never the action
    assert (refused.audit_action, refused.subject_kind, refused.subject_id) == (
        "money.own_side",
        MONEY,
        row.subject_id,
    )


@pytest.mark.usefixtures("kinds")
def test_a_non_money_kinds_refusal_keeps_the_generic_entry() -> None:
    assert OwnSideRefused(_row(PLAIN)).audit_action is None
