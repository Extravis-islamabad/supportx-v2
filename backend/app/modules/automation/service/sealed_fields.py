"""Automation never names a sealed field (lane B's confirmed finding, 2026-12-06; option A).

A definition keeps its conditions and actions in clear (JSONB), so a sealed (ADR-050) or
sensitive custom field's value named there would be stored, read and audited unsealed. Three
guards, here and at each save:

- **At save** (`field_refs.sealed_problems`): rules, triggers, routing and transitions refuse a
  sealed field with `automation_field_sealed` `{field}`.
- **When sealing** (`field_users`, registered with metadata): a field still named by a live
  definition is never switched to sensitive; the refusal names the definitions.
- **On read** (`masked`): the values a reader may not see in clear are replaced by None in the
  conditions and actions they are shown, never the stored definition.

`report` counts existing definitions naming a sealed field, by tenant and ID only (the one-off
report for the product owner); nothing is edited.
"""

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.automation.domain.field_refs import named_fields, withheld, workflow_fields
from app.modules.automation.infra.models import (
    AutomationTrigger,
    BusinessRule,
    RoutingRule,
    TransitionSetting,
    Workflow,
    WorkflowVersion,
)
from app.modules.automation.service.registry import record_type as registered
from app.modules.identity_access import Subject

VALUE_KEYS = frozenset({"value", "values"})


def _custom(key: str) -> str:
    return f"custom.{key}"


def _sources() -> list[tuple[str, Any, tuple[Any, ...]]]:
    """Each kind of definition, its model and the columns that name fields."""
    return [
        ("business_rule", BusinessRule, (BusinessRule.conditions, BusinessRule.actions)),
        ("trigger", AutomationTrigger, (AutomationTrigger.conditions, AutomationTrigger.actions)),
        ("routing_rule", RoutingRule, (RoutingRule.conditions,)),
    ]


async def field_users(session: AsyncSession, entity: str, key: str) -> list[str]:
    """The live definitions of this record type naming `custom.<key>`, by name (metadata asks)."""
    field = _custom(key)
    names: list[str] = []
    for _kind, model, columns in _sources():
        rows = await session.execute(
            select(model.name, *columns).where(
                model.record_type == entity, model.deleted_at.is_(None)
            )
        )
        names += [str(row[0]) for row in rows if field in named_fields(*row[1:])]
    transitions = await session.execute(
        select(
            TransitionSetting.action, TransitionSetting.conditions, TransitionSetting.after_actions
        ).where(TransitionSetting.record_type == entity)
    )
    names += [
        str(action)
        for action, conditions, after in transitions
        if field in named_fields(conditions, after)
    ]
    names += [
        name
        for name, definitions in await _workflows(session, entity)
        if any(field in workflow_fields(d) for d in definitions)
    ]
    return names


async def _workflows(session: AsyncSession, record_type: str) -> list[tuple[str, list[Any]]]:
    """Each live workflow's name with its draft and published definitions (lane C, 12-06)."""
    rows = list(
        await session.execute(
            select(Workflow.id, Workflow.name, Workflow.draft).where(
                Workflow.deleted_at.is_(None), Workflow.record_type == record_type
            )
        )
    )
    definitions: dict[Any, list[Any]] = {row.id: [row.draft or {}] for row in rows}
    if definitions:
        for workflow_id, definition in await session.execute(
            select(WorkflowVersion.workflow_id, WorkflowVersion.definition).where(
                WorkflowVersion.workflow_id.in_(list(definitions))
            )
        ):
            definitions[workflow_id].append(definition or {})
    return [(str(row.name), definitions[row.id]) for row in rows]


def masked(tree: Any, hidden: Iterable[str]) -> Any:  # noqa: ANN401 - JSON definitions
    """`tree` with the value of every node naming a hidden field replaced by None.

    A condition `{field, op, value}` or a set action `{field, value}` naming one keeps its field
    and operator (the reader sees what the rule tests) but never the value.
    """
    names = frozenset(hidden)
    if not names:
        return tree

    def walk(node: Any) -> Any:  # noqa: ANN401 - JSON
        if isinstance(node, Mapping):
            out = {k: walk(v) for k, v in node.items()}
            if node.get("field") in names:
                for key in VALUE_KEYS & set(out):
                    out[key] = None
            return out
        if isinstance(node, list):
            return [walk(item) for item in node]
        return node

    return walk(tree)


async def hidden_for(session: AsyncSession, subject: Subject, record_type: str) -> frozenset[str]:
    """Fields of this type whose values the reader never sees in automation's definitions.

    Those their role withholds or masks (ADR-047) and every sealed or sensitive one (ADR-050).
    """
    kind = registered(record_type)
    sealed = (
        frozenset(n for n, f in (await kind.fields(session)).items() if f.sealed)
        if kind is not None
        else frozenset()
    )
    return sealed | withheld(subject.field_access, record_type)


@dataclass(frozen=True)
class SealedReference:
    """One existing definition naming a sealed field: where it is, never its values."""

    tenant_id: uuid.UUID
    kind: str  # business_rule | trigger | routing_rule | transition | workflow
    definition: str  # its ID (a transition: its action)
    record_type: str
    fields: tuple[str, ...]


async def report(
    session: AsyncSession, tenant_id: uuid.UUID, sealed: Mapping[str, frozenset[str]]
) -> list[SealedReference]:
    """The tenant's definitions naming a sealed field (`sealed`: record type → field names)."""
    found: list[SealedReference] = []
    for kind, model, columns in _sources():
        rows = await session.execute(
            select(model.id, model.record_type, *columns).where(model.deleted_at.is_(None))
        )
        for row in rows:
            named = named_fields(*row[2:]) & sealed.get(row.record_type, frozenset())
            if named:
                found.append(
                    SealedReference(
                        tenant_id, kind, str(row.id), row.record_type, tuple(sorted(named))
                    )
                )
    for row in await session.execute(
        select(Workflow.id, Workflow.record_type, Workflow.draft).where(
            Workflow.deleted_at.is_(None)
        )
    ):
        definitions = [row.draft or {}] + [
            d or {}
            for d in await session.scalars(
                select(WorkflowVersion.definition).where(WorkflowVersion.workflow_id == row.id)
            )
        ]
        named = set().union(*(workflow_fields(d) for d in definitions)) & sealed.get(
            row.record_type, frozenset()
        )
        if named:
            found.append(
                SealedReference(
                    tenant_id, "workflow", str(row.id), row.record_type, tuple(sorted(named))
                )
            )
    rows = await session.execute(
        select(
            TransitionSetting.action,
            TransitionSetting.record_type,
            TransitionSetting.conditions,
            TransitionSetting.after_actions,
        )
    )
    for row in rows:
        named = named_fields(row.conditions, row.after_actions) & sealed.get(
            row.record_type, frozenset()
        )
        if named:
            found.append(
                SealedReference(
                    tenant_id, "transition", row.action, row.record_type, tuple(sorted(named))
                )
            )
    return found
