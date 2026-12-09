"""Why a person holds what they hold: each permission with where it comes from (ADM-024 (A)).

Built on the very compile the API decides with (`PolicyService.collect`), so the explanation's
subject is the compiled one: it can never show a grant the person does not hold, nor miss one
they do. It names roles, groups and permissions only, never record data. Lane C's per-record
answer (ADM-024 (B)) and the console page (C) build on it.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authorization import Scope
from app.core.tenancy import ANY_SOURCE, NO_SIGN_IN, AccessSource
from app.modules.identity_access.domain.group_mappings import SourceKind
from app.modules.identity_access.domain.policy import DropReason, Grant, Subject
from app.modules.identity_access.infra.models import (
    AccessSource as AccessSourceRow,
)
from app.modules.identity_access.infra.models import (
    GroupRole,
    IdpGroupMapping,
    Role,
    SsoProvider,
    UserRole,
)
from app.modules.identity_access.service.policy import (
    Admitted,
    BlockReason,
    Collected,
    GrantSource,
    OriginKind,
    PolicyService,
    _own_roles,
    admitted_managed,
)
from app.modules.organization import memberships, support_group_names


@dataclass(frozen=True)
class Origin:
    """One place a grant comes from.

    `only_via_sign_in`: it counts only in a session signed in through the provider whose group
    gives it (D-188), never for jobs or a password sign-in.
    """

    kind: OriginKind
    role_id: uuid.UUID | None = None
    role_key: str | None = None
    role_name: str | None = None
    group_id: uuid.UUID | None = None
    group_name: str | None = None
    idp_alias: str | None = None
    # The sign-in provider's display name, as its admin named it (the chip shows this, never
    # the alias, which is a technical key).
    idp_name: str | None = None
    only_via_sign_in: bool = False
    support_grant_id: uuid.UUID | None = None


@dataclass(frozen=True)
class ExplainedGrant:
    """A permission the person holds at a scope (with its attribute condition, if any)."""

    permission: str
    scope: Scope
    condition: Mapping[str, Any] | None
    origins: tuple[Origin, ...]


@dataclass(frozen=True)
class DroppedGrant:
    """A grant a role gives that is not part of the person's access, and why."""

    permission: str
    scope: Scope
    condition: Mapping[str, Any] | None
    origins: tuple[Origin, ...]
    reason: DropReason
    covered_by: Grant | None  # reason `covered`: the kept grant that makes it redundant


@dataclass(frozen=True)
class AccessExplained:
    """A person's access, explained. `blocked`: why they hold nothing at all (None: they may)."""

    subject: Subject
    blocked: BlockReason | None
    grants: tuple[ExplainedGrant, ...]
    dropped: tuple[DroppedGrant, ...]


async def explain_grants(
    session: AsyncSession,
    policy: PolicyService,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    source: AccessSource = ANY_SOURCE,
) -> AccessExplained:
    """The person's access with each grant's origins (ADM-024 (A)).

    `source` as for the compile: by default everything the person could hold (any sign-in), each
    origin marked when it counts only through a sign-in; `NO_SIGN_IN` shows what jobs, mail
    approvals and a password sign-in act with.
    """
    collected = await policy.collect(session, tenant_id, user_id, source=source)
    origins = await _origins(session, user_id, collected)
    explained = collected.explained
    return AccessExplained(
        subject=explained.subject,
        blocked=collected.blocked,
        grants=tuple(
            ExplainedGrant(
                permission=key,
                scope=grant.scope,
                condition=grant.condition,
                origins=_named(found, origins),
            )
            for key, grant, found in explained.kept
        ),
        dropped=tuple(
            DroppedGrant(
                permission=key,
                scope=grant.scope,
                condition=grant.condition,
                origins=_named(found, origins),
                reason=reason,
                covered_by=cover,
            )
            for key, grant, found, reason, cover in explained.dropped
        ),
    )


def _named(
    found: Sequence[GrantSource], origins: Mapping[GrantSource, tuple[Origin, ...]]
) -> tuple[Origin, ...]:
    named: list[Origin] = []
    for source in found:
        for origin in origins.get(source, (Origin(kind=source[0]),)):
            if origin not in named:
                named.append(origin)
    return tuple(named)


async def _origins(
    session: AsyncSession, user_id: uuid.UUID, collected: Collected
) -> dict[GrantSource, tuple[Origin, ...]]:
    """Each role tag's origins.

    The person's own role (hand-made, or from a group mapping), or the active support groups
    carrying it; support grants and department heads name no role.
    """
    held = dict(collected.held)
    if not held:
        return {}
    names = {
        row.id: row.name
        for row in await session.execute(select(Role.id, Role.name).where(Role.id.in_(list(held))))
    }
    strict, strict_groups = await _strict(session, user_id)
    own = await _own(session, user_id, held, collected.admitted)
    managed = await _managed_sources(session, user_id)
    carried = (
        await session.execute(
            select(GroupRole.group_id, GroupRole.role_id).where(
                GroupRole.group_id.in_(collected.carrying), GroupRole.role_id.in_(list(held))
            )
        )
    ).all()
    group_names = await support_group_names(session, sorted({r.group_id for r in carried}))
    found: dict[GrantSource, list[Origin]] = {}
    for role, key in held.items():
        base = Origin(kind=OriginKind.ROLE, role_id=role, role_key=key, role_name=names.get(role))
        listed = found.setdefault((OriginKind.ROLE, role), [])
        if own.get(role) is False:
            listed.append(base)
        elif own.get(role):
            listed += [
                _replace(
                    base,
                    kind=kind,
                    idp_alias=alias,
                    idp_name=provider,
                    only_via_sign_in=role not in strict.roles,
                )
                # A managed role always has a live mapping: deleting one makes what it gave
                # hand-made or removes it in the same transaction (group_mappings). The fallback
                # only names a row written behind the API's back; it is a guess (lane C, #830).
                for kind, alias, provider in managed.get(
                    role, [(OriginKind.DIRECTORY_GROUP, None, None)]
                )
            ]
        listed += [
            _replace(
                base,
                kind=OriginKind.GROUP_ROLE,
                group_id=row.group_id,
                group_name=group_names.get(row.group_id),
                only_via_sign_in=row.group_id not in strict_groups,
            )
            for row in carried
            if row.role_id == role
        ]
        found[OriginKind.DEFAULT_ROLE, role] = [_replace(base, kind=OriginKind.DEFAULT_ROLE)]
    return {source: tuple(origins) for source, origins in found.items()}


def _replace(origin: Origin, **changes: Any) -> Origin:  # noqa: ANN401 - Origin's fields
    return Origin(**{**origin.__dict__, **changes})


async def _strict(
    session: AsyncSession, user_id: uuid.UUID
) -> tuple[Admitted, frozenset[uuid.UUID]]:
    """What counts without a sign-in (jobs, password): managed roles and its groups."""
    strict = await admitted_managed(session, user_id, NO_SIGN_IN)
    assert strict is not None  # noqa: S101 - only ANY_SOURCE admits everything (None)
    groups = await memberships(session, user_id, admitted_managed=strict.groups)
    return strict, groups.group_ids


async def _own(
    session: AsyncSession,
    user_id: uuid.UUID,
    held: Mapping[uuid.UUID, str],
    admitted: Admitted | None,
) -> dict[uuid.UUID, bool]:
    """The person's own held roles that this compile counted: role -> managed (from a mapping)."""
    rows = await session.execute(
        select(UserRole.role_id, UserRole.managed).where(
            UserRole.user_id == user_id,
            UserRole.role_id.in_(list(held)),
            UserRole.role_id.in_(_own_roles(user_id, admitted)),
        )
    )
    return {row.role_id: row.managed for row in rows}


async def _managed_sources(
    session: AsyncSession, user_id: uuid.UUID
) -> dict[uuid.UUID, list[tuple[OriginKind, str | None, str | None]]]:
    """Each managed role's mappings: a directory group, or a sign-in provider's (alias, name)."""
    rows = await session.execute(
        select(
            AccessSourceRow.target_id,
            IdpGroupMapping.source_kind,
            SsoProvider.alias,
            SsoProvider.display_name,
        )
        .join(IdpGroupMapping, IdpGroupMapping.id == AccessSourceRow.mapping_id)
        .outerjoin(
            SsoProvider,
            and_(
                IdpGroupMapping.source_kind == SourceKind.SSO.value,
                SsoProvider.id == IdpGroupMapping.source_id,
            ),
        )
        .where(
            AccessSourceRow.user_id == user_id,
            AccessSourceRow.target_kind == "role",
            IdpGroupMapping.deleted_at.is_(None),
        )
    )
    found: dict[uuid.UUID, list[tuple[OriginKind, str | None, str | None]]] = {}
    for row in rows:
        kind = (
            OriginKind.SSO_GROUP
            if row.source_kind == SourceKind.SSO.value
            else OriginKind.DIRECTORY_GROUP
        )
        sso = kind is OriginKind.SSO_GROUP
        # An empty display name is no name: the console then says "Single sign-on".
        entry = (kind, row.alias if sso else None, (row.display_name or None) if sso else None)
        if entry not in found.setdefault(row.target_id, []):
            found[row.target_id].append(entry)
    return found
