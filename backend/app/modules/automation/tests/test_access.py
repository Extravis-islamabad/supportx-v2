"""Automation rights by area (WP-048a S3; REQ-RUL-031, lane B's blocking review). Pure, no I/O."""

import uuid

import pytest

from app.core.errors import PermissionDenied
from app.modules.automation.service.access import (
    ACTION_NEEDS_MANAGE,
    AREA_RIGHTS,
    MANAGE,
    action_problems,
    area_right,
    may_manage,
    require_area,
    require_manage,
)
from app.modules.identity_access import Subject


def _subject(*grants: str) -> Subject:
    return Subject.from_dict(
        {
            "tenant_id": str(uuid.uuid4()),
            "user_id": str(uuid.uuid4()),
            "role_keys": [],
            "is_tenant_admin": False,
            "grants": {p: [{"scope": "all", "condition": None}] for p in grants},
            "site_ids": [],
            "group_ids": [],
            "not_entitled": [],
        }
    )


def test_automation_manage_is_every_area_and_the_cross_area_set_up() -> None:
    everyone = _subject(MANAGE)
    for record_type in (*AREA_RIGHTS, "ci", "release"):
        assert may_manage(everyone, record_type)
    require_manage(everyone)  # no refusal


def test_an_area_right_reaches_its_own_record_type_only() -> None:
    incidents = _subject("incidents.manage_automation")
    assert may_manage(incidents, "incident")
    for other in ("service_request", "problem", "change", "ci", "release"):
        assert not may_manage(incidents, other), other
        with pytest.raises(PermissionDenied) as refused:
            require_area(incidents, other)
        assert refused.value.params == {"permission": area_right(other)}
    # The cross-area set-up (routing settings, group auto-assignment) is never an area's.
    with pytest.raises(PermissionDenied) as cross:
        require_manage(incidents)
    assert cross.value.params == {"permission": MANAGE}


def test_each_r1_area_has_its_own_right_and_other_types_fall_back_to_manage() -> None:
    assert AREA_RIGHTS == {
        "incident": "incidents.manage_automation",
        "service_request": "requests.manage_automation",
        "problem": "problems.manage_automation",
        "change": "changes.manage_automation",
    }
    assert area_right("ci") == MANAGE  # CI rules stay automation.manage only
    assert area_right("release") == MANAGE  # releases are not R1


def test_view_alone_changes_nothing() -> None:
    reader = _subject("automation.view")
    for record_type in (*AREA_RIGHTS, "ci"):
        assert not may_manage(reader, record_type)
    with pytest.raises(PermissionDenied):
        require_manage(reader)


def test_starting_a_workflow_needs_automation_manage() -> None:
    """A workflow can call out (webhooks, connectors): an area right never saves that step."""
    actions = [
        {"kind": "set", "field": "priority", "value": "p1"},
        {"kind": "note", "text": "Escalated"},
        {"kind": "start_approval", "role": "manager"},
        {"kind": "start_workflow", "workflow_id": str(uuid.uuid4())},
    ]
    area = _subject("incidents.manage_automation")
    assert action_problems(area, actions) == [
        ("actions", ACTION_NEEDS_MANAGE, {"action": "start_workflow"})
    ]
    assert action_problems(area, actions[:3]) == []  # the area-local actions are fine
    assert action_problems(_subject(MANAGE), actions) == []
    assert action_problems(area, None) == []


def test_reading_a_types_set_up() -> None:
    """View or manage read every type; an area right reads its own type only."""
    from app.modules.automation.service.access import may_read, require_read  # noqa: PLC0415

    for everyone in (_subject("automation.view"), _subject(MANAGE)):
        for record_type in (*AREA_RIGHTS, "ci"):
            assert may_read(everyone, record_type)
    area = _subject("changes.manage_automation")
    assert may_read(area, "change")
    assert not may_read(area, "incident")
    with pytest.raises(PermissionDenied) as refused:
        require_read(area, "incident")
    assert refused.value.params == {"permission": "automation.view"}
    assert not may_read(_subject("incidents.view"), "incident")  # seeing records is not enough
