"""Who running automation could ask to approve (Haider's portal pass G2, 12-15; lane A's OK).

The portal shows its Approvals entry only to people who can approve. Besides the catalogue's
stages, approvals come from enabled workflows' approval nodes (their published version, read
through the workflow parser) and from enabled triggers' "start approval" actions; both name
people, groups and roles. IDs and role codes only.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.automation.domain.rules import RuleState
from app.modules.automation.domain.triggers import TriggerActionKind
from app.modules.automation.domain.workflows import NodeType, parse
from app.modules.automation.infra.models import AutomationTrigger, Workflow, WorkflowVersion


@dataclass(frozen=True)
class WorkflowApproverReach:
    """The people, groups and roles running workflows and triggers name as approvers."""

    user_ids: frozenset[uuid.UUID]
    group_ids: frozenset[uuid.UUID]
    roles: frozenset[str]


def _add(approvers: Any, users: set[uuid.UUID], groups: set[uuid.UUID], roles: set[str]) -> None:  # noqa: ANN401 - stored JSON, checked when saved
    if not isinstance(approvers, Mapping):
        return
    for key, into in (("user_ids", users), ("group_ids", groups)):
        for value in approvers.get(key) or []:
            try:
                into.add(uuid.UUID(str(value)))
            except ValueError:
                continue  # never stored (approvers_problem refuses it); skipped, not trusted
    roles.update(str(r) for r in approvers.get("roles") or [])


async def workflow_approver_reach(session: AsyncSession) -> WorkflowApproverReach:
    """The approvers enabled workflows (their published version) and triggers name."""
    users: set[uuid.UUID] = set()
    groups: set[uuid.UUID] = set()
    roles: set[str] = set()
    definitions = await session.scalars(
        select(WorkflowVersion.definition)
        .join(
            Workflow,
            and_(
                Workflow.id == WorkflowVersion.workflow_id,
                Workflow.published_version == WorkflowVersion.number,
            ),
        )
        .where(Workflow.enabled.is_(True), Workflow.deleted_at.is_(None))
    )
    for raw in definitions:
        definition = parse(raw).definition
        if definition is None:
            continue
        for node in definition.nodes:
            if node.type is NodeType.APPROVAL:
                _add(node.config.get("approvers"), users, groups, roles)
    actions = await session.scalars(
        select(AutomationTrigger.actions).where(
            AutomationTrigger.state == RuleState.ENABLED.value,
            AutomationTrigger.deleted_at.is_(None),
        )
    )
    for listed in actions:
        for action in listed or []:
            if action.get("kind") == TriggerActionKind.START_APPROVAL.value:
                _add(action.get("approvers"), users, groups, roles)
    return WorkflowApproverReach(frozenset(users), frozenset(groups), frozenset(roles))


__all__ = ["WorkflowApproverReach", "workflow_approver_reach"]
