"""Access administration API: permission catalogue, roles, role assignments (WP-016).

Coarse permissions are checked here (`roles.view`, `roles.manage`, `users.view`,
`users.manage`); the protections (system roles, last admin, no privilege escalation, roles in
use) are enforced in service/roles.py.
"""

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, Field

from app.core.authorization import Scope, require_permission
from app.core.database import TenantSession
from app.core.errors import NotFound, PermissionDenied, ProblemDetail, ServiceUnavailable
from app.core.recent_auth import RecentAuth
from app.core.tenancy import ANY_SOURCE, NO_SIGN_IN
from app.modules.audit import AuditNote, ReadCategory, audit_read, audited
from app.modules.identity_access.domain.policy import DropReason, Subject
from app.modules.identity_access.infra.models import Role, User
from app.modules.identity_access.service import duties as duty_service
from app.modules.identity_access.service import roles as role_service
from app.modules.identity_access.service.access_explained import Origin, explain_grants
from app.modules.identity_access.service.directory import user_names
from app.modules.identity_access.service.policy import BlockReason, OriginKind, PolicyService
from app.modules.organization import memberships
from app.shared.api.concurrency import ExpectedVersion, not_modified, set_etag
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.ratelimit import rate_limit

POLICY_STATE = "policy"
# Which access an explanation shows: all a person could hold, or what jobs and mail act with.
ExplainSource = Literal["any", "no_sign_in"]

router = APIRouter(
    tags=["access"],
    dependencies=[Depends(rate_limit("access"))],
    responses={
        401: {"model": ProblemDetail, "description": "Not signed in."},
        403: {"model": ProblemDetail, "description": "Missing permission or privilege escalation."},
        404: {"model": ProblemDetail, "description": "No such role or user."},
        409: {
            "model": ProblemDetail,
            "description": "Stale If-Match, role in use, last tenant admin.",
        },
        422: {"model": ProblemDetail, "description": "Invalid permissions, scopes or conditions."},
    },
)

ViewRoles = Annotated[Subject, Depends(require_permission("roles.view"))]
ManageRoles = Annotated[Subject, Depends(require_permission("roles.manage"))]
ViewUsers = Annotated[Subject, Depends(require_permission("users.view"))]
ManageUsers = Annotated[Subject, Depends(require_permission("users.manage"))]
# Roles, the catalogue and a person's access are "access information" for the audit log.
READ_ACCESS = audit_read(ReadCategory.ACCESS_INFORMATION)


def get_policy(request: Request) -> PolicyService:
    """The running policy service."""
    policy: PolicyService | None = getattr(request.app.state, POLICY_STATE, None)
    if policy is None:
        raise ServiceUnavailable(code="authorization_unavailable")
    return policy


Policy = Annotated[PolicyService, Depends(get_policy)]


class PermissionOut(BaseModel):
    """A catalogue permission. Labels: `permission.<key>` and `permission.<key>.description`."""

    key: str
    module: str
    feature: str | None
    scopes: list[Scope] = Field(description="Scopes a role may grant it with, broadest first.")
    entitled: bool = Field(description="False: the tenant's plan lacks the feature (locked).")
    conditions_supported: bool = Field(description="Attribute rules can be attached.")


class GrantIO(BaseModel):
    """One permission of a role."""

    permission: str = Field(max_length=100)
    scope: Scope
    condition: dict[str, Any] | None = Field(
        default=None, description="Optional attribute rule (filter DSL, FilterExpression)."
    )


class RoleSummary(BaseModel):
    """A role in the list. System roles render their name via `role.<key>` labels."""

    id: uuid.UUID
    key: str
    name: str
    description: str | None
    is_system: bool
    user_count: int
    version: int


class RoleDetailOut(RoleSummary):
    """A role with its permission matrix and the support groups carrying it (WP-042)."""

    permissions: list[GrantIO]
    group_ids: list[uuid.UUID] = Field(default_factory=list)


class RoleCreate(BaseModel):
    """A new custom role."""

    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    permissions: list[GrantIO] = Field(default_factory=list, max_length=300)


class RolePatch(BaseModel):
    """Changes to a custom role; `permissions` replaces the whole matrix when given."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    permissions: list[GrantIO] | None = Field(default=None, max_length=300)


class GroupRoleOut(BaseModel):
    """A role a person holds through one of their support groups (WP-042)."""

    role_id: uuid.UUID
    group_id: uuid.UUID


class UserAccessOut(BaseModel):
    """Roles, sites and support groups of a user, and the roles held through those groups."""

    user_id: uuid.UUID
    role_ids: list[uuid.UUID]
    site_ids: list[uuid.UUID]
    group_ids: list[uuid.UUID]
    group_roles: list[GroupRoleOut] = Field(default_factory=list)


class AccessOriginOut(BaseModel):
    """Where a grant comes from. Labels: `access_origin.<kind>`."""

    kind: OriginKind
    role_id: uuid.UUID | None
    role_key: str | None = Field(description="System roles are labelled `role.<key>`.")
    role_name: str | None
    group_id: uuid.UUID | None
    group_name: str | None
    idp_alias: str | None = Field(description="The sign-in provider whose group gives it.")
    idp_name: str | None = Field(
        default=None, description="That provider's display name, as its admin named it."
    )
    only_via_sign_in: bool = Field(
        description="Counts only when signed in through that provider (D-188): never for jobs, "
        "mail approvals or a password sign-in."
    )
    support_grant_id: uuid.UUID | None


class ExplainedGrantOut(BaseModel):
    """A permission held at a scope, with its condition and every place it comes from."""

    permission: str
    scope: Scope
    condition: dict[str, Any] | None
    origins: list[AccessOriginOut]


class DroppedGrantOut(BaseModel):
    """A grant a role gives that the person does not hold. Labels: `access_dropped.<reason>`."""

    permission: str
    scope: Scope
    condition: dict[str, Any] | None
    origins: list[AccessOriginOut]
    reason: DropReason
    covered_by_scope: Scope | None = Field(
        description="Reason `covered`: the scope of the held grant that already covers it."
    )


class ExplainedFieldOut(BaseModel):
    """A field the person's roles restrict (ADR-047). Labels: `field_mode.<mode>`."""

    record_type: str
    field: str
    mode: str


class AccessExplainedOut(BaseModel):
    """Why a person holds what they hold (ADM-024 (A)): roles, groups and permissions only."""

    user_id: uuid.UUID
    source: ExplainSource
    blocked: BlockReason | None = Field(
        description="Why they hold nothing at all. Labels: `access_blocked.<code>`."
    )
    is_tenant_admin: bool
    grants: list[ExplainedGrantOut]
    dropped: list[DroppedGrantOut]
    narrowed_resources: list[str] = Field(
        description="Resources fine-grained access rules narrow for them (ADR-053)."
    )
    fields: list[ExplainedFieldOut]


def _grants(items: list[GrantIO]) -> list[role_service.PermissionGrant]:
    return [role_service.PermissionGrant(g.permission, g.scope, g.condition) for g in items]


def _detail(detail: role_service.RoleDetail) -> RoleDetailOut:
    role = detail.role
    return RoleDetailOut(
        id=role.id,
        key=role.key,
        name=role.name,
        description=role.description,
        is_system=role.is_system,
        user_count=detail.user_count,
        version=role.version,
        permissions=[
            GrantIO(permission=g.permission, scope=g.scope, condition=g.condition)
            for g in detail.grants
        ],
        group_ids=detail.group_ids,
    )


@router.get("/permissions", summary="Permission catalogue", dependencies=[READ_ACCESS])
async def list_permissions(subject: ViewRoles, policy: Policy) -> list[PermissionOut]:
    """Every permission, with whether the tenant's plan includes it."""
    features = await policy.entitled_features(subject.tenant_id, None)
    return [
        PermissionOut(
            key=spec.key,
            module=spec.module,
            feature=spec.feature,
            scopes=list(spec.scopes),
            entitled=spec.feature is None or spec.feature in features,
            conditions_supported=spec.module in policy.resources,
        )
        for spec in policy.catalogue.permissions.values()
    ]


@router.get("/roles", summary="List roles", dependencies=[READ_ACCESS])
async def list_roles(session: TenantSession, subject: ViewRoles) -> list[RoleSummary]:
    """System roles first, then custom roles by name, with how many users hold each."""
    del subject
    return [
        RoleSummary(
            id=role.id,
            key=role.key,
            name=role.name,
            description=role.description,
            is_system=role.is_system,
            user_count=count,
            version=role.version,
        )
        for role, count in await role_service.list_roles(session)
    ]


@router.get(
    "/roles/{role_id}",
    summary="Get a role",
    dependencies=[
        audit_read(ReadCategory.ACCESS_INFORMATION, object_type="role", object_param="role_id")
    ],
)
async def get_role(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    role_id: uuid.UUID,
    request: Request,
    response: Response,
    session: TenantSession,
    subject: ViewRoles,
    policy: Policy,
) -> RoleDetailOut:
    """One role with its permission matrix and ETag."""
    del subject
    detail = await role_service.get_role(session, policy.catalogue, role_id)
    cached = not_modified(request, detail.role.version)
    if cached is not None:
        return cached  # type: ignore[return-value]  # 304 without a body
    set_etag(response, detail.role.version)
    return _detail(detail)


@router.post(
    "/roles",
    summary="Create a custom role",
    status_code=status.HTTP_201_CREATED,
    response_model=RoleDetailOut,
    responses={201: {"model": RoleDetailOut, "description": "Created (or replayed)."}},
    dependencies=[RecentAuth],
)
async def create_role(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    body: RoleCreate,
    session: TenantSession,
    subject: ManageRoles,
    policy: Policy,
    idempotency: Idempotency,
    note: Annotated[AuditNote, audited("role.created", object_type="role")],
) -> Response:
    """Create a role (Idempotency-Key supported). No permission beyond your own (unless admin)."""
    note.skip = True  # a replayed create changes nothing; the operation below un-skips

    async def operation() -> Created:
        detail = await role_service.create_role(
            session,
            policy,
            subject,
            name=body.name,
            description=body.description,
            grants=_grants(body.permissions),
            resources=dict(policy.resources),
        )
        out = _detail(detail)
        note.skip = False
        note.object_id = str(out.id)
        note.details = {"grants_added": _grant_codes(detail.grants)}
        return Created(out, {"ETag": f'"{out.version}"', "Location": f"/api/v1/roles/{out.id}"})

    return await idempotency.run(body, operation)


@router.patch("/roles/{role_id}", summary="Edit a custom role", dependencies=[RecentAuth])
async def update_role(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    role_id: uuid.UUID,
    body: RolePatch,
    version: ExpectedVersion,
    response: Response,
    session: TenantSession,
    subject: ManageRoles,
    policy: Policy,
    note: Annotated[AuditNote, audited("role.updated", object_type="role", object_param="role_id")],
) -> RoleDetailOut:
    """Edit name, description and/or the permission matrix (If-Match). System roles: 403."""
    before = await role_service.get_role(session, policy.catalogue, role_id)
    # Copied now: the update changes the same ORM object.
    old_version, old_name = before.role.version, before.role.name
    old = set(_grant_codes(before.grants))
    detail = await role_service.update_role(
        session,
        policy,
        subject,
        role_id,
        expected_version=version,
        name=body.name,
        description=body.description,
        grants=None if body.permissions is None else _grants(body.permissions),
        resources=dict(policy.resources),
    )
    new = set(_grant_codes(detail.grants))
    note.details = {
        "grants_added": sorted(new - old),
        "grants_removed": sorted(old - new),
        "renamed": old_name != detail.role.name,
    }
    note.skip = detail.role.version == old_version
    set_etag(response, detail.role.version)
    return _detail(detail)


@router.delete(
    "/roles/{role_id}", summary="Delete a custom role", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_role(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    role_id: uuid.UUID,
    version: ExpectedVersion,
    session: TenantSession,
    subject: ManageRoles,
    policy: Policy,
    note: Annotated[AuditNote, audited("role.deleted", object_type="role", object_param="role_id")],
    reassign_to: Annotated[
        uuid.UUID | None,
        Query(description="Required when users hold the role: they move to this role."),
    ] = None,
) -> Response:
    """Delete (If-Match). A role in use needs `reassign_to`: access is never silently removed."""
    await role_service.delete_role(
        session,
        policy,
        subject,
        role_id,
        expected_version=version,
        reassign_to=reassign_to,
        resources=dict(policy.resources),
    )
    note.details = {"reassigned_to": str(reassign_to) if reassign_to else None}
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/users/{user_id}/access",
    summary="Roles, sites and groups of a user",
    dependencies=[
        audit_read(ReadCategory.ACCESS_INFORMATION, object_type="user", object_param="user_id")
    ],
)
async def get_user_access(
    user_id: uuid.UUID, session: TenantSession, subject: ViewUsers
) -> UserAccessOut:
    """What a user holds (for the admin's user drawer)."""
    del subject
    role_ids = await role_service.user_role_ids(session, user_id)
    units = await memberships(session, user_id)
    through = await role_service.roles_through_groups(session, units.group_ids)
    return UserAccessOut(
        user_id=user_id,
        role_ids=sorted(role_ids),
        site_ids=sorted(units.site_ids),
        group_ids=sorted(units.group_ids),
        group_roles=[GroupRoleOut(role_id=r, group_id=g) for r, g in through],
    )


@router.get(
    "/users/{user_id}/access/explained",
    summary="Why a user holds what they hold",
    dependencies=[audited("user.access_explained", object_type="user", object_param="user_id")],
)
async def get_user_access_explained(
    user_id: uuid.UUID,
    session: TenantSession,
    subject: ManageRoles,
    policy: Policy,
    source: Annotated[
        ExplainSource,
        Query(description="`any`: everything they could hold; `no_sign_in`: jobs and mail."),
    ] = "any",
) -> AccessExplainedOut:
    """Each permission with its scope, condition and origins, and the grants dropped and why.

    For admins who manage roles (ADM-024 (A)); never a vendor support account, whatever its
    level. Audited (the person looked at, never the grants). Names roles, groups and
    permissions only, never record data.
    """
    if subject.support_grant_id is not None:
        raise PermissionDenied(params={"permission": "roles.manage", "reason": "no_permission"})
    explained = await explain_grants(
        session,
        policy,
        subject.tenant_id,
        user_id,
        source=ANY_SOURCE if source == "any" else NO_SIGN_IN,
    )
    if explained.blocked is BlockReason.NOT_FOUND:
        raise NotFound(code="user_not_found")
    person = explained.subject
    return AccessExplainedOut(
        user_id=user_id,
        source=source,
        blocked=explained.blocked,
        is_tenant_admin=person.is_tenant_admin,
        grants=[
            ExplainedGrantOut(
                permission=g.permission,
                scope=g.scope,
                condition=None if g.condition is None else dict(g.condition),
                origins=[_origin_out(o) for o in g.origins],
            )
            for g in explained.grants
        ],
        dropped=[
            DroppedGrantOut(
                permission=d.permission,
                scope=d.scope,
                condition=None if d.condition is None else dict(d.condition),
                origins=[_origin_out(o) for o in d.origins],
                reason=d.reason,
                covered_by_scope=None if d.covered_by is None else d.covered_by.scope,
            )
            for d in explained.dropped
        ],
        narrowed_resources=sorted(person.resource_access),
        fields=[
            ExplainedFieldOut(record_type=record_type, field=name, mode=str(mode))
            for record_type, modes in sorted(person.field_access.items())
            for name, mode in sorted(modes.items())
        ],
    )


def _origin_out(origin: Origin) -> AccessOriginOut:
    return AccessOriginOut(
        kind=origin.kind,
        role_id=origin.role_id,
        role_key=origin.role_key,
        role_name=origin.role_name,
        group_id=origin.group_id,
        group_name=origin.group_name,
        idp_alias=origin.idp_alias,
        idp_name=origin.idp_name,
        only_via_sign_in=origin.only_via_sign_in,
        support_grant_id=origin.support_grant_id,
    )


@router.put(
    "/roles/{role_id}/groups/{group_id}",
    summary="A support group carries a role",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        RecentAuth,
        audited(
            "role.group_added",
            object_type="role",
            object_param="role_id",
            detail_params=("group_id",),
        ),
    ],
)
async def add_group_role(
    role_id: uuid.UUID,
    group_id: uuid.UUID,
    session: TenantSession,
    subject: ManageRoles,
    policy: Policy,
) -> Response:
    """Idempotent. The group's members hold the role while members (WP-042, REQ-ADM-015 AC2).

    Only roles within your own permissions (tenant admins: any), as for a person.
    """
    await role_service.add_group_role(session, policy, subject, group_id, role_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/roles/{role_id}/groups/{group_id}",
    summary="A support group no longer carries a role",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        audited(
            "role.group_removed",
            object_type="role",
            object_param="role_id",
            detail_params=("group_id",),
        )
    ],
)
async def remove_group_role(
    role_id: uuid.UUID,
    group_id: uuid.UUID,
    session: TenantSession,
    subject: ManageRoles,
    policy: Policy,
) -> Response:
    """Idempotent. The tenant never loses its last admin this way (409 last_tenant_admin)."""
    await role_service.remove_group_role(session, policy, subject, group_id, role_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put(
    "/users/{user_id}/roles/{role_id}",
    summary="Assign a role",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        RecentAuth,
        audited(
            "user.role_assigned",
            object_type="user",
            object_param="user_id",
            detail_params=("role_id",),
        ),
    ],
)
async def assign_role(
    user_id: uuid.UUID,
    role_id: uuid.UUID,
    session: TenantSession,
    subject: ManageUsers,
    policy: Policy,
) -> Response:
    """Idempotent. Only roles within your own permissions (tenant admins: any).

    People only: a service identity's roles are given through its own guarded path
    (403 `service_identity_roles_elsewhere`). Removing a role (DELETE) works for both.
    """
    await role_service.assign_role(session, policy, subject, user_id, role_id, people_only=True)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/users/{user_id}/roles/{role_id}",
    summary="Remove a role",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        audited(
            "user.role_removed",
            object_type="user",
            object_param="user_id",
            detail_params=("role_id",),
        )
    ],
)
async def remove_role(
    user_id: uuid.UUID,
    role_id: uuid.UUID,
    session: TenantSession,
    subject: ManageUsers,
    policy: Policy,
) -> Response:
    """Idempotent. The last tenant admin cannot lose the role (409 last_tenant_admin)."""
    await role_service.remove_role(session, policy, subject, user_id, role_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class OpenDutyOut(BaseModel):
    """An open record on which the person holds a duty that needs a permission they'd lose."""

    record_type: str = Field(description="e.g. release; shown through its record-type label.")
    record_id: uuid.UUID
    display_id: str = Field(description="e.g. REL-12, shown as is.")
    duty: str = Field(description="Stable code; shown through the label duty.<code>.")
    permission: str


class AffectedPersonOut(BaseModel):
    """One person who would lose permissions, with the open duties that need them."""

    user_id: uuid.UUID
    name: str
    lost_permissions: list[str]
    duties: list[OpenDutyOut]


class DutyPreviewOut(BaseModel):
    """People who would lose a permission their open duties need (REQ-REL-024 AC2)."""

    affected: list[AffectedPersonOut]
    truncated: bool = Field(description="More duties exist than listed.")


class RoleChangePreviewIn(BaseModel):
    """The role change being considered: permissions taken out, groups no longer carrying it."""

    remove_permissions: list[str] = Field(default_factory=list, max_length=500)
    remove_groups: list[uuid.UUID] = Field(default_factory=list, max_length=500)


class UserRolePreviewIn(BaseModel):
    """The person's own roles being considered for removal."""

    remove_roles: list[uuid.UUID] = Field(min_length=1, max_length=100)


async def _preview_out(
    session: TenantSession, lost: dict[uuid.UUID, frozenset[str]]
) -> DutyPreviewOut:
    preview = await duty_service.open_duties(session, lost)
    names = await user_names(session, [str(user) for user in preview.lost])
    by_user: dict[uuid.UUID, list[OpenDutyOut]] = {user: [] for user in preview.lost}
    for duty in preview.duties:
        by_user[duty.user_id].append(
            OpenDutyOut(
                record_type=duty.record_type,
                record_id=duty.record_id,
                display_id=duty.display_id,
                duty=duty.duty,
                permission=duty.permission,
            )
        )
    return DutyPreviewOut(
        affected=[
            AffectedPersonOut(
                user_id=user,
                name=names.get(str(user), ""),
                lost_permissions=sorted(lost),
                duties=by_user[user],
            )
            for user, lost in preview.lost.items()
        ],
        truncated=preview.truncated,
    )


@router.post(
    "/roles/{role_id}/change-preview",
    summary="Open duties a role change strands",
    dependencies=[Depends(require_permission("roles.manage"))],
)
async def role_change_preview(
    role_id: uuid.UUID, body: RoleChangePreviewIn, session: TenantSession, policy: Policy
) -> DutyPreviewOut:
    """Who would lose a permission their open duties need, before the role change is saved.

    The change: the role loses `remove_permissions` and/or `remove_groups` stop carrying it.
    Changes nothing.
    """
    if await session.get(Role, role_id) is None:
        raise NotFound(code="role_not_found")
    lost = await duty_service.lost_by_role_change(
        session,
        policy.catalogue,
        role_id,
        remove_permissions=frozenset(body.remove_permissions),
        remove_groups=frozenset(body.remove_groups),
    )
    return await _preview_out(session, lost)


@router.post(
    "/users/{user_id}/role-preview",
    summary="Open duties a role removal strands",
    dependencies=[Depends(require_permission("users.manage"))],
)
async def user_role_preview(
    user_id: uuid.UUID, body: UserRolePreviewIn, session: TenantSession, policy: Policy
) -> DutyPreviewOut:
    """The open duties this person could no longer do, before their roles are removed.

    Only their own `remove_roles` go (a role they also hold through a group stays). Changes
    nothing.
    """
    if await session.get(User, user_id) is None:
        raise NotFound(code="user_not_found")
    lost = await duty_service.lost_by_user_roles(
        session, policy.catalogue, user_id, frozenset(body.remove_roles)
    )
    return await _preview_out(session, lost)


def _grant_codes(grants: list[role_service.PermissionGrant]) -> list[str]:
    """`permission:scope` codes for the audit entry (codes only, never names)."""
    return sorted(f"{grant.permission}:{grant.scope}" for grant in grants)
