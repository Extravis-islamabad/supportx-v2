"""Why a person may or may not view or edit one record (ADM-024 (B), REQ-ADM-024 AC1-AC3).

Every answer comes from the checks the API itself runs, never a second reading of the rules:

- the verdict is `work_items._reason_for` (the same `authorize_stored`, scope filter and stage
  access rule that a GET or a save as that person would meet), so the explanation and the record
  can never disagree (AC3);
- each of the person's grants of the permission is judged by `grant_predicates`, the very
  predicates `scope_filter` ORs, so "which grant lets them in" is the SQL that lets them in (AC1);
- where each grant comes from, and the grants a role gives that do not count, come from
  identity_access's `explain_access` (ADM-024 (A)), the compile the API uses (AC2).

It names roles, groups, permissions and fields only, never a record value (coordinator's
condition 1): a field the person asking may not see themselves is counted, never named.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authorization import Scope
from app.core.errors import NotFound
from app.core.tenancy import AccessSource
from app.modules.identity_access import (
    BlockReason,
    DroppedGrant,
    Origin,
    RuleExplained,
    Subject,
    explain_access,
    explain_rule,
    grant_predicates,
    user_names,
)
from app.modules.organization import support_group_names
from app.modules.work_items.domain import field_access as field_rules
from app.modules.work_items.domain.types import WorkItemType
from app.modules.work_items.infra.models import WorkItem
from app.modules.work_items.service import stages as stage_service
from app.modules.work_items.service.access import RESOURCE
from app.modules.work_items.service.lists import withheld_from

# The record's own checks, deliberately the private ones the routes run (ADM-024 (B), AC3): an
# explanation built on anything else could drift from what a GET or a save as that person meets.
from app.modules.work_items.service.work_items import _reason_for, _visible

Action = Literal["view", "edit"]


@dataclass(frozen=True)
class GrantVerdict:
    """One of the person's grants of the permission, and whether it reaches this record."""

    scope: Scope
    condition: Mapping[str, Any] | None
    origins: tuple[Origin, ...]
    admits: bool


@dataclass(frozen=True)
class StageRule:
    """The record's stage access rule for edits (REQ-REL-019), named, and how it is met."""

    met_by: str | None
    groups: tuple[str, ...]
    people: tuple[str, ...]
    permissions: tuple[str, ...]


@dataclass(frozen=True)
class FieldState:
    """A field withheld from the person on this type (ADR-047), by name, with how."""

    field: str
    mode: Literal["hidden", "masked"]


@dataclass(frozen=True)
class RecordAccess:
    """The answer: may they, why (the API's own reason), and what it is made of."""

    user_id: uuid.UUID
    action: Action
    permission: str
    allowed: bool
    # None when allowed; else no_permission / out_of_scope / stage_access, as the API refuses.
    reason: str | None
    # An edit also needs the record to be visible: refused there, `reason` is the view's.
    refused_at: Action | None
    blocked: BlockReason | None
    is_tenant_admin: bool
    grants: tuple[GrantVerdict, ...]
    dropped: tuple[DroppedGrant, ...]
    stage_rule: StageRule | None
    narrowed: bool
    fields: tuple[FieldState, ...]
    # Fields withheld from them that the person asking may not see either: counted, never named.
    unnamed_fields: int


async def explain_record(  # noqa: PLR0913 - the question, explicit
    session: AsyncSession,
    asker: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    action: Action,
    source: AccessSource,
) -> RecordAccess:
    """Why `user_id` may or may not `action` the record, as `asker` may see it explained.

    The asker must see the record themselves (else 404, as a GET: no existence leak). A person
    of another tenant, or no one, is 404 `user_not_found` (RLS: the session is the asker's tenant).
    """
    record = await _visible(session, asker, wtype, record_id)
    explained = await explain_access(session, asker.tenant_id, user_id, source=source)
    if explained.blocked is BlockReason.NOT_FOUND:
        raise NotFound(code="user_not_found")
    person = explained.subject
    permission = wtype.permission(action)

    refused_at: Action | None = None
    reason = await _reason_for(session, person, wtype, "view", record_id)
    if reason is not None:
        refused_at = "view"
    rule = None
    if action == "edit":
        rule = await stage_service.access_rule(session, record, stage_service.EDIT)
        if reason is None:
            reason = await _reason_for(session, person, wtype, "edit", record_id, rule=rule)
            refused_at = None if reason is None else "edit"

    grants = await _verdicts(session, person, permission, record_id, explained.grants)
    unseen_by_person = field_rules.unseen(person.field_access, wtype.code.value)
    hidden_from_asker = await withheld_from(session, asker, wtype)
    by_mode: tuple[tuple[Literal["hidden", "masked"], frozenset[str]], ...] = (
        ("hidden", unseen_by_person.hidden),
        ("masked", unseen_by_person.masked),
    )
    named = [
        FieldState(name, mode)
        for mode, names in by_mode
        for name in sorted(names)
        if name not in hidden_from_asker
    ]
    return RecordAccess(
        user_id=user_id,
        action=action,
        permission=permission,
        allowed=reason is None,
        reason=reason,
        refused_at=refused_at,
        blocked=explained.blocked,
        is_tenant_admin=person.is_tenant_admin,
        grants=grants,
        dropped=tuple(d for d in explained.dropped if d.permission == permission),
        stage_rule=None if rule is None else await _named_rule(session, explain_rule(person, rule)),
        narrowed=RESOURCE.name in person.resource_access,
        fields=tuple(named),
        unnamed_fields=len(unseen_by_person.all) - len(named),
    )


async def _verdicts(
    session: AsyncSession,
    person: Subject,
    permission: str,
    record_id: uuid.UUID,
    explained: Sequence[Any],
) -> tuple[GrantVerdict, ...]:
    """Each grant of `permission` the person holds, judged on this record by its own predicate."""
    held = [g for g in explained if g.permission == permission]
    verdicts: list[GrantVerdict] = []
    for grant, predicate in grant_predicates(person, permission, RESOURCE):
        found = await session.scalar(select(WorkItem.id).where(WorkItem.id == record_id, predicate))
        verdicts.append(
            GrantVerdict(
                scope=grant.scope,
                condition=grant.condition,
                origins=next(
                    (
                        g.origins
                        for g in held
                        if g.scope == grant.scope and g.condition == grant.condition
                    ),
                    (),
                ),
                admits=found is not None,
            )
        )
    return tuple(verdicts)


async def _named_rule(session: AsyncSession, rule: RuleExplained) -> StageRule:
    groups = await support_group_names(session, sorted(rule.allowed_groups))
    people = await user_names(session, [str(p) for p in sorted(rule.allowed_people)])
    return StageRule(
        met_by=None if rule.met_by is None else rule.met_by.value,
        groups=tuple(sorted(groups.values())),
        people=tuple(sorted(people.values())),
        permissions=tuple(sorted(rule.allowed_permissions)),
    )
