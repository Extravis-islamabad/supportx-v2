"""Who may see and request a catalog item (REQ-CAT-015, 0224).

A rule includes or excludes a site, department, group, role or person, on an item or on a
category (and so on every item under it, at any depth). For one viewer (lane B's conditions):

- an item passes when it has no include rule or one of them names the viewer, and no exclude rule
  names them (any exclude wins); include rules OR across kinds;
- its category passes the same way, and so does every ancestor category: a rule on a grandparent
  hides the item. Worked out in SQL (a recursive query), never per category in Python;
- a rule naming a principal that is gone since (a deactivated person, a deleted group) matches
  nobody: it is inert, never an error.

Staff see every item, as before 0224; a request made for someone else is judged by that person's
audience, not the requester's (the coordinator).
"""

import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import and_, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.modules.identity_access import Subject, audience_profile, department_of
from app.modules.service_catalog.infra.models import (
    CatalogAudienceRule,
    CatalogItem,
    ServiceCategory,
)

ITEM = "item"
CATEGORY = "category"
INCLUDE = "include"
EXCLUDE = "exclude"
PRINCIPALS = ("site", "department", "group", "role", "user")
MAX_RULES = 200  # per target (lane B's condition 8)


@dataclass(frozen=True)
class Viewer:
    """What a person's audience is judged by: who they are and where they belong."""

    user_id: uuid.UUID
    department_id: uuid.UUID | None = None
    site_ids: frozenset[uuid.UUID] = field(default_factory=frozenset)
    group_ids: frozenset[uuid.UUID] = field(default_factory=frozenset)
    role_ids: frozenset[uuid.UUID] = field(default_factory=frozenset)


def _names(rule: Any, viewer: Viewer) -> Any:  # noqa: ANN401 - SQLAlchemy alias and condition
    """The rule names the viewer: one of their sites, their department, groups, roles, or them."""
    named = [and_(rule.principal_kind == "user", rule.principal_id == viewer.user_id)]
    if viewer.department_id is not None:
        named.append(
            and_(rule.principal_kind == "department", rule.principal_id == viewer.department_id)
        )
    for kind, ids in (
        ("site", viewer.site_ids),
        ("group", viewer.group_ids),
        ("role", viewer.role_ids),
    ):
        if ids:
            named.append(and_(rule.principal_kind == kind, rule.principal_id.in_(sorted(ids))))
    return or_(*named)


def _passes(target_kind: str, target_id: Any, viewer: Viewer) -> Any:  # noqa: ANN401 - SQL
    """No exclude names the viewer, and either no include exists or one names them."""
    rule = aliased(CatalogAudienceRule)

    def on(effect: str, *more: Any) -> Any:  # noqa: ANN401 - SQLAlchemy conditions
        return exists().where(
            rule.target_kind == target_kind,
            rule.target_id == target_id,
            rule.effect == effect,
            rule.deleted_at.is_(None),
            *more,
        )

    return and_(
        ~on(EXCLUDE, _names(rule, viewer)),
        or_(~on(INCLUDE), on(INCLUDE, _names(rule, viewer))),
    )


def item_open(viewer: Viewer) -> Any:  # noqa: ANN401 - SQLAlchemy condition on CatalogItem
    """The item's own rules let the viewer in (its categories are `hidden_categories`)."""
    return _passes(ITEM, CatalogItem.id, viewer)


async def hidden_categories(session: AsyncSession, viewer: Viewer) -> frozenset[uuid.UUID]:
    """Categories closed to the viewer: those whose own rules fail, and all their descendants."""
    category = aliased(ServiceCategory)
    failing = select(category.id.label("id")).where(
        category.deleted_at.is_(None), ~_passes(CATEGORY, category.id, viewer)
    )
    closed = failing.cte("closed", recursive=True)
    child = aliased(ServiceCategory)
    closed = closed.union(
        select(child.id).where(child.parent_id == closed.c.id, child.deleted_at.is_(None))
    )
    return frozenset(await session.scalars(select(closed.c.id)))


async def open_to(session: AsyncSession, item: CatalogItem, viewer: Viewer) -> bool:
    """Whether this one item is open to the viewer (its own rules and its category's chain)."""
    if item.category_id is not None and item.category_id in await hidden_categories(
        session, viewer
    ):
        return False
    found = await session.scalar(
        select(CatalogItem.id).where(CatalogItem.id == item.id, item_open(viewer))
    )
    return found is not None


async def viewer_of(session: AsyncSession, subject: Subject) -> Viewer:
    """The signed-in person, as audience rules judge them (REQ-CAT-015).

    Their own sites, groups and roles come from their subject (it knows the session's sign-in
    source, D-188); their department from identity's `department_of` (lane B's #731: the
    signed-in person's own department, without the full profile's checks for someone else).
    """
    return Viewer(
        user_id=subject.user_id,
        department_id=await department_of(session, subject.user_id),
        site_ids=frozenset(subject.site_ids),
        group_ids=frozenset(subject.group_ids),
        role_ids=frozenset(subject.role_ids),
    )


async def person_viewer(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID
) -> Viewer | None:
    """Someone a request is made for, as audience rules judge them; None when they cannot be.

    The strict side (lane B): roles only an SSO group mapping gives are left out, and a person
    who is deactivated, removed or not a person at all is refused (None).
    """
    profile = await audience_profile(session, tenant_id, user_id)
    if profile is None:
        return None
    return Viewer(
        user_id=user_id,
        department_id=profile.department_id,
        site_ids=frozenset(profile.site_ids),
        group_ids=frozenset(profile.group_ids),
        role_ids=frozenset(profile.role_ids),
    )


__all__ = [
    "CATEGORY",
    "EXCLUDE",
    "INCLUDE",
    "ITEM",
    "MAX_RULES",
    "PRINCIPALS",
    "Viewer",
    "hidden_categories",
    "item_open",
    "open_to",
    "person_viewer",
    "viewer_of",
]
