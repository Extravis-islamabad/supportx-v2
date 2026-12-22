"""Who holds a role now: its people, directly or through an active group (WP-065 B2).

For approvals that name a role (a purchase order's approval stage): the role's active people,
each once. Directly assigned (user_roles) or through a group carrying the role (group_roles; a
disabled or deleted group carries nothing, as in the policy, WP-042). Never a disabled, deleted
or erased person, nor a non-person account (NOT_PEOPLE: service and vendor-support accounts).
A deleted role has no one.
"""

import uuid
from collections.abc import Collection

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity_access.domain.identity import NOT_PEOPLE
from app.modules.identity_access.infra.models import GroupRole, Role, User, UserRole
from app.modules.organization import active_groups, users_in_groups


async def role_member_ids(
    session: AsyncSession, role_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, frozenset[uuid.UUID]]:
    """{role: its active people}, for every role asked (a deleted or unknown role: nobody)."""
    wanted = set(role_ids)
    found: dict[uuid.UUID, frozenset[uuid.UUID]] = {r: frozenset() for r in wanted}
    if not wanted:
        return found
    live = set(
        await session.scalars(select(Role.id).where(Role.id.in_(wanted), Role.deleted_at.is_(None)))
    )
    people = (
        User.status == "active",
        User.deleted_at.is_(None),
        User.erased_at.is_(None),
        User.user_type.not_in(sorted(NOT_PEOPLE)),
    )
    for role in live:
        carrying = await active_groups(
            session,
            frozenset(
                await session.scalars(select(GroupRole.group_id).where(GroupRole.role_id == role))
            ),
        )
        found[role] = frozenset(
            await session.scalars(
                select(User.id).where(
                    *people,
                    or_(
                        User.id.in_(select(UserRole.user_id).where(UserRole.role_id == role)),
                        User.id.in_(users_in_groups(carrying)),
                    ),
                )
            )
        )
    return found
