"""Who may change automation, by area (WP-048a S3; REQ-RUL-031, lane B's blocking review).

`automation.manage` is every area plus the cross-area set-up (routing settings, group
auto-assignment, configuration-item rules, workflows started by a trigger). An area right
(`incidents.manage_automation`, ...) lets its holder change that record type's rules, routing,
triggers and transitions only. Nobody's rights change on upgrade: the area rights are new and
`automation.manage` keeps meaning everything.

The area of an existing definition is always its STORED record type (a request body never
decides it), and a definition's record type never changes once saved.

Rules never run as their author: business rules run inside the saving person's own save,
triggers as the system actor (source `rule`), and a workflow a trigger starts as the workflow's
own identity (`workflows.manage`). So a narrowed admin's older rule needs no re-check at run time.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from app.core.errors import PermissionDenied
from app.modules.identity_access import Subject

MANAGE = "automation.manage"
VIEW = "automation.view"

# The R1 record types with an area right (releases are not R1; CI rules stay MANAGE only).
AREA_RIGHTS: Mapping[str, str] = {
    "incident": "incidents.manage_automation",
    "service_request": "requests.manage_automation",
    "problem": "problems.manage_automation",
    "change": "changes.manage_automation",
}

# Trigger actions that reach beyond the record (a workflow can call out: webhooks, connectors):
# only MANAGE may save them (lane B, #757 S3 condition 3).
NEEDS_MANAGE_ACTIONS = frozenset({"start_workflow"})
ACTION_NEEDS_MANAGE = "automation_action_needs_manage"


def area_right(record_type: str) -> str:
    """The right that covers a record type's automation (MANAGE for any type without one)."""
    return AREA_RIGHTS.get(record_type, MANAGE)


def may_manage(subject: Subject, record_type: str) -> bool:
    """Whether the subject may change this record type's automation."""
    return subject.holds(MANAGE) or subject.holds(area_right(record_type))


def require_area(subject: Subject, record_type: str) -> None:
    """403 naming the area's right when the subject may not change this type's automation."""
    if not may_manage(subject, record_type):
        raise PermissionDenied(params={"permission": area_right(record_type)})


def may_read(subject: Subject, record_type: str) -> bool:
    """Whether the subject may read this record type's automation set-up.

    `automation.view` or `automation.manage` read every type; an area right reads its own.
    """
    return subject.holds(VIEW) or subject.holds(MANAGE) or subject.holds(area_right(record_type))


def require_read(subject: Subject, record_type: str) -> None:
    """403 naming `automation.view` when the subject may not read this type's set-up."""
    if not may_read(subject, record_type):
        raise PermissionDenied(params={"permission": VIEW})


def require_manage(subject: Subject) -> None:
    """403 for the cross-area set-up, which only `automation.manage` changes."""
    if not subject.holds(MANAGE):
        raise PermissionDenied(params={"permission": MANAGE})


def action_problems(
    subject: Subject, actions: Sequence[Mapping[str, Any]] | None
) -> list[tuple[str, str, Mapping[str, Any]]]:
    """Field problems for actions only `automation.manage` may save (refused at save)."""
    if subject.holds(MANAGE):
        return []
    kinds = sorted({str(a.get("kind")) for a in actions or () if isinstance(a, Mapping)})
    return [
        ("actions", ACTION_NEEDS_MANAGE, {"action": kind})
        for kind in kinds
        if kind in NEEDS_MANAGE_ACTIONS
    ]
