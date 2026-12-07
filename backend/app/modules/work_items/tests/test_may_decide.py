"""Who may decide an approval (approvals._may_decide), without I/O.

A named approver of a staged or workflow approval decides by being named, but only while active:
the subject of a deactivated person keeps their id (lane B's finding, 2026-12-07).
"""

import uuid
from types import MappingProxyType, SimpleNamespace
from typing import Any

import pytest

from app.modules.identity_access import Subject
from app.modules.identity_access.domain.policy import Grant
from app.modules.work_items.domain import approvals as rules
from app.modules.work_items.domain.types import SERVICE_REQUEST
from app.modules.work_items.service.access import APPROVE
from app.modules.work_items.service.approvals import _may_decide

TENANT = uuid.uuid4()
ME = uuid.uuid4()


def _subject(*, active: bool = True, permissions: tuple[str, ...] = ()) -> Subject:
    grants = {key: (Grant("all"),) for key in permissions}
    return Subject(
        tenant_id=TENANT,
        user_id=ME,
        role_keys=frozenset(),
        is_tenant_admin=False,
        grants=MappingProxyType(grants),
        active=active,
    )


def _row(**kind: Any) -> Any:  # noqa: ANN401 - a stand-in for WorkItemApproval's fields read here
    fields = {
        "state": rules.ApprovalState.PENDING,
        "record_stage": None,
        "purpose": rules.ApprovalPurpose.RECORD,
        "approver_id": ME,
        "on_behalf_of_id": None,
    }
    return SimpleNamespace(**(fields | kind))


STAGED = {"record_stage": "cab"}
WORKFLOW = {"purpose": rules.ApprovalPurpose.WORKFLOW}


@pytest.mark.parametrize("kind", [STAGED, WORKFLOW], ids=["staged", "workflow"])
def test_a_named_approver_decides_by_being_named_only_while_active(kind: dict[str, Any]) -> None:
    assert _may_decide(_subject(), SERVICE_REQUEST, _row(**kind)) is True
    assert _may_decide(_subject(active=False), SERVICE_REQUEST, _row(**kind)) is False


@pytest.mark.parametrize("kind", [STAGED, WORKFLOW], ids=["staged", "workflow"])
def test_someone_not_named_still_needs_the_approve_permission(kind: dict[str, Any]) -> None:
    other = _row(**kind, approver_id=uuid.uuid4())
    assert _may_decide(_subject(), SERVICE_REQUEST, other) is False
    allowed = _subject(permissions=(SERVICE_REQUEST.permission(APPROVE),))
    assert _may_decide(allowed, SERVICE_REQUEST, other) is True


def test_a_plain_request_approval_needs_the_permission_named_or_not() -> None:
    assert _may_decide(_subject(), SERVICE_REQUEST, _row()) is False
    allowed = _subject(permissions=(SERVICE_REQUEST.permission(APPROVE),))
    assert _may_decide(allowed, SERVICE_REQUEST, _row()) is True


def test_a_decided_approval_is_decided_by_no_one() -> None:
    done = _row(**WORKFLOW, state=rules.ApprovalState.APPROVED)
    assert _may_decide(_subject(), SERVICE_REQUEST, done) is False
