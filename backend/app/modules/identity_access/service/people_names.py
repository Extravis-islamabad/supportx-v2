"""People a requester may name on a request (the D-237 person picker; lane B's spec, 12-17).

A requester-safe lookup, apart from the directory (which needs users.view and searches e-mails
too, an oracle for "does x@corp exist?"). Lane B reviews and blocks on its exposure:

- NAMES only, matched on display, first and last name (person_search.name_only_match), never
  e-mail, username, phone or employee number; the answer is the id (to submit, never shown) and
  the display name, nothing else (D-180/181);
- live, active PEOPLE of the viewer's tenant: never deleted or erased (ADR-052 keeps a row), never
  disabled, never a non-person (NOT_PEOPLE: service and vendor-support accounts, D-173); the
  viewer included; people who never signed in (imported, AD-synced) are findable;
- within the viewer's scope, decided here on the server from the viewer's own site or department
  (the setting is the portal's and arrives as a parameter): no site under "site" gives nobody;
- at least MIN_CHARS typed (fewer: nobody, never an error), at most LIMIT, ordered by name then
  id, with no total (no enumeration by count).

`may_name` re-checks one person at create with the SAME predicate, so the search and the check
can't drift; a miss and a hidden person are alike (False).
"""

import uuid
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import ColumnElement, and_, false, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity_access.domain.identity import NOT_PEOPLE
from app.modules.identity_access.domain.policy import Subject
from app.modules.identity_access.infra.models import User
from app.modules.identity_access.service.person_search import name_only_match, typed_name

NameScope = Literal["site", "department", "everyone"]
MIN_CHARS = 2
LIMIT = 20


@dataclass(frozen=True)
class PersonName:
    """Someone a requester may name: the id to submit and the name to show."""

    id: uuid.UUID
    display_name: str


async def _viewer_unit(
    session: AsyncSession, viewer: Subject
) -> tuple[uuid.UUID | None, uuid.UUID | None]:
    row = (
        await session.execute(
            select(User.site_id, User.department_id).where(User.id == viewer.user_id)
        )
    ).one_or_none()
    return (row.site_id, row.department_id) if row is not None else (None, None)


async def _nameable(
    session: AsyncSession, viewer: Subject, scope: NameScope
) -> ColumnElement[bool]:
    """Who the viewer may name at all: live, active people in their scope (one predicate)."""
    alive = and_(
        User.deleted_at.is_(None),
        User.erased_at.is_(None),
        User.status == "active",
        User.user_type.not_in(sorted(NOT_PEOPLE)),
    )
    if scope == "everyone":
        return alive
    site, department = await _viewer_unit(session, viewer)
    unit = site if scope == "site" else department
    if unit is None:
        return false()  # no site (or department): nobody, never everyone (lane B, point 4)
    column = User.site_id if scope == "site" else User.department_id
    return and_(alive, column == unit)


async def search_people_names(
    session: AsyncSession, viewer: Subject, text: str, scope: NameScope, limit: int = LIMIT
) -> list[PersonName]:
    """Up to `limit` (never more than LIMIT) people whose name matches, by name then id."""
    typed = typed_name(text)
    if len(typed) < MIN_CHARS:
        return []
    found = name_only_match(typed)
    if found is None:
        return []
    rows = await session.execute(
        select(User.id, User.display_name)
        .where(await _nameable(session, viewer, scope), found.predicate)
        .order_by(User.display_name, User.id)
        .limit(max(1, min(limit, LIMIT)))
    )
    return [PersonName(r.id, r.display_name) for r in rows]


async def may_name(
    session: AsyncSession, viewer: Subject, user_id: uuid.UUID, scope: NameScope
) -> bool:
    """Whether the viewer may name this person on a request (the re-check at create)."""
    found = await session.scalar(
        select(User.id).where(User.id == user_id, await _nameable(session, viewer, scope))
    )
    return found is not None


__all__ = ["LIMIT", "MIN_CHARS", "NameScope", "PersonName", "may_name", "search_people_names"]
