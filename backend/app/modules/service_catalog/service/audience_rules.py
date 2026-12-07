"""Changing who may see and request an item or a category (REQ-CAT-015): the admin side.

The whole list is replaced at once (`catalog_items.manage`): removed rules soft-deleted, new ones
added; at most 200 per target. Each new principal must exist now (live sites, departments and
groups, live roles, active people, requesters included) or the change is refused (422); a kept
rule whose principal went since stays, inert, and the editor shows it as no longer available.
Every change is in the target's field history (before and after) and goes out as the target's
changed event, which refreshes every open catalog (IDs only).
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, FieldError, NotFound, PermissionDenied, ValidationFailed
from app.modules.identity_access import Subject, active_user_ids, existing_role_ids
from app.modules.organization import existing_departments, existing_unit_ids
from app.modules.service_catalog.infra.models import (
    CatalogAudienceRule,
    CatalogItem,
    ServiceCategory,
)
from app.modules.service_catalog.service import audiences, categories
from app.modules.service_catalog.service.catalog import record_item_change
from app.modules.service_catalog.service.common import MANAGE
from app.shared.history import Change, Source


@dataclass(frozen=True)
class RuleSpec:
    """One rule as asked for."""

    effect: str
    principal_kind: str
    principal_id: uuid.UUID

    @property
    def key(self) -> tuple[str, str, uuid.UUID]:
        """A rule appears once per target."""
        return (self.effect, self.principal_kind, self.principal_id)


async def rules_of(
    session: AsyncSession, target_kind: str, target_id: uuid.UUID
) -> list[CatalogAudienceRule]:
    """A target's live rules, in a stable order."""
    rows = await session.scalars(
        select(CatalogAudienceRule)
        .where(
            CatalogAudienceRule.target_kind == target_kind,
            CatalogAudienceRule.target_id == target_id,
            CatalogAudienceRule.deleted_at.is_(None),
        )
        .order_by(
            CatalogAudienceRule.effect,
            CatalogAudienceRule.principal_kind,
            CatalogAudienceRule.principal_id,
        )
    )
    return list(rows)


async def live_principals(
    session: AsyncSession, rules: Sequence[CatalogAudienceRule | RuleSpec]
) -> set[tuple[str, uuid.UUID]]:
    """Which named principals still exist (the editor marks the others no longer available)."""
    wanted: dict[str, list[uuid.UUID]] = {k: [] for k in audiences.PRINCIPALS}
    for rule in rules:
        wanted[rule.principal_kind].append(rule.principal_id)
    found: dict[str, frozenset[uuid.UUID]] = {
        "site": await existing_unit_ids(session, "site", wanted["site"]),
        "department": frozenset(await existing_departments(session, wanted["department"])),
        "group": await existing_unit_ids(session, "group", wanted["group"]),
        "role": await existing_role_ids(session, wanted["role"]),
        "user": await active_user_ids(session, wanted["user"]),
    }
    return {(kind, i) for kind, ids in found.items() for i in ids}


def _problem(field: str, code: str, **params: Any) -> FieldError:  # noqa: ANN401 - label params
    return FieldError(field=field, code=code, message_key=f"errors.field.{code}", params=params)


async def _check(
    session: AsyncSession, specs: Sequence[RuleSpec], before: Sequence[CatalogAudienceRule]
) -> None:
    problems: list[FieldError] = []
    if len(specs) > audiences.MAX_RULES:
        problems.append(_problem("body.rules", "too_many_rules", max=audiences.MAX_RULES))
    seen: set[tuple[str, str, uuid.UUID]] = set()
    for i, spec in enumerate(specs):
        if spec.effect not in (audiences.INCLUDE, audiences.EXCLUDE):
            problems.append(_problem(f"body.rules.{i}.effect", "invalid_choice"))
        if spec.principal_kind not in audiences.PRINCIPALS:
            problems.append(_problem(f"body.rules.{i}.principal_kind", "invalid_choice"))
        if spec.key in seen:
            problems.append(_problem(f"body.rules.{i}.principal_id", "audience_rule_duplicate"))
        seen.add(spec.key)
    if not problems:
        kept = {(r.effect, r.principal_kind, r.principal_id) for r in before}
        fresh = [s for s in specs if s.key not in kept]
        live = await live_principals(session, fresh)
        problems += [
            _problem(f"body.rules.{i}.principal_id", "audience_principal_unknown")
            for i, spec in enumerate(specs)
            if spec in fresh and (spec.principal_kind, spec.principal_id) not in live
        ]
    if problems:
        raise ValidationFailed(errors=problems)


def _listed(rules: Sequence[CatalogAudienceRule | RuleSpec]) -> list[dict[str, str]]:
    return sorted(
        ({"effect": r.effect, "kind": r.principal_kind, "id": str(r.principal_id)} for r in rules),
        key=lambda x: (x["effect"], x["kind"], x["id"]),
    )


async def _target(
    session: AsyncSession,
    subject: Subject,
    target_kind: str,
    target_id: uuid.UUID,
    expected_version: int,
) -> CatalogItem | ServiceCategory:
    """The item or category to change: 403 without the right, 404 unknown, 409 stale."""
    if not subject.holds(MANAGE):
        raise PermissionDenied(params={"permission": MANAGE})
    target: CatalogItem | ServiceCategory | None = (
        await session.get(CatalogItem, target_id)
        if target_kind == audiences.ITEM
        else await session.get(ServiceCategory, target_id)
    )
    if target is None or target.deleted_at is not None:
        code = "catalog_item_not_found" if target_kind == audiences.ITEM else "category_not_found"
        raise NotFound(code=code)
    if target.version != expected_version:
        raise Conflict(
            code="version_conflict",
            params={"expected_version": expected_version, "current_version": target.version},
        )
    return target


async def set_rules(  # noqa: PLR0913 - the target, the new list and the change's source, explicit
    session: AsyncSession,
    subject: Subject,
    target_kind: str,
    target_id: uuid.UUID,
    specs: Sequence[RuleSpec],
    *,
    expected_version: int,
    source: Source,
) -> tuple[list[CatalogAudienceRule], int]:
    """Replace a target's rules (REQ-CAT-015), with If-Match on the item or category.

    404 for an unknown target, 403 without the right, 409 on a stale version. Returns the rules
    and the target's new version (a change moves it, as any edit of the item does).
    """
    target = await _target(session, subject, target_kind, target_id, expected_version)
    model = type(target)
    before = await rules_of(session, target_kind, target_id)
    await _check(session, specs, before)
    old = {(r.effect, r.principal_kind, r.principal_id): r for r in before}
    new = {s.key: s for s in specs}
    if old.keys() == new.keys():
        return before, target.version
    for key, row in old.items():
        if key not in new:
            await session.execute(
                update(CatalogAudienceRule)
                .where(CatalogAudienceRule.id == row.id)
                .values(deleted_at=datetime.now(UTC), version=CatalogAudienceRule.version + 1)
            )
    for key, spec in new.items():
        if key not in old:
            session.add(
                CatalogAudienceRule(
                    tenant_id=target.tenant_id,
                    target_kind=target_kind,
                    target_id=target_id,
                    effect=spec.effect,
                    principal_kind=spec.principal_kind,
                    principal_id=spec.principal_id,
                )
            )
    await session.execute(
        update(model).where(model.id == target_id).values(version=model.version + 1)
    )
    await session.flush()
    await session.refresh(target)
    change = [Change("audience", _listed(before), _listed(list(new.values())))]
    if isinstance(target, CatalogItem):
        await record_item_change(session, target, change, kind="updated", source=source)
    elif isinstance(target, ServiceCategory):
        await categories.record_category_change(session, target, change, source=source)
    return await rules_of(session, target_kind, target_id), target.version
