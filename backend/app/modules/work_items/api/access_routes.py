"""Why a person may or may not view or edit one record (ADM-024 (B), REQ-ADM-024).

For admins who manage roles, as identity_access's person-level explanation (ADM-024 (A)) is:
never a vendor support account, audited (the record and the person looked at, never the
answer). It names roles, groups, permissions and fields only, never a record value.
"""

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.core.authorization import Scope, require_permission
from app.core.database import TenantSession
from app.core.errors import PermissionDenied
from app.core.tenancy import ANY_SOURCE, NO_SIGN_IN
from app.modules.audit import audited
from app.modules.identity_access import BlockReason, Origin, Subject
from app.modules.work_items.api.routes import RESPONSES
from app.modules.work_items.domain.types import WorkItemType
from app.modules.work_items.service import access_explained as service
from app.shared.api.ratelimit import rate_limit

ManageRoles = Annotated[Subject, Depends(require_permission("roles.manage"))]
ExplainSource = Literal["any", "no_sign_in"]


class OriginOut(BaseModel):
    """Where a grant comes from. Labels: `access_origin.<kind>`."""

    kind: str
    role_key: str | None = Field(description="System roles are labelled `role.<key>`.")
    role_name: str | None
    group_name: str | None
    idp_alias: str | None
    # The provider's display name (ADM-024 (A)); null: the console says "Single sign-on".
    idp_name: str | None = None
    only_via_sign_in: bool

    @classmethod
    def of(cls, origin: Origin) -> "OriginOut":
        """From the identity explanation's origin (names, never IDs of other records)."""
        return cls(
            kind=origin.kind.value,
            role_key=origin.role_key,
            role_name=origin.role_name,
            group_name=origin.group_name,
            idp_alias=origin.idp_alias,
            idp_name=origin.idp_name,
            only_via_sign_in=origin.only_via_sign_in,
        )


class GrantVerdictOut(BaseModel):
    """One grant of the permission and whether it reaches this record (its own predicate)."""

    scope: Scope
    condition: dict[str, Any] | None
    origins: list[OriginOut]
    admits: bool


class DroppedOut(BaseModel):
    """A grant of the permission a role gives that does not count. Labels: `access_dropped.*`."""

    scope: Scope
    reason: str
    origins: list[OriginOut]


class StageRuleOut(BaseModel):
    """The record's stage edit rule (REQ-REL-019), named. Labels: `access_rule_met.<met_by>`."""

    met_by: str | None
    groups: list[str]
    people: list[str]
    permissions: list[str]


class FieldStateOut(BaseModel):
    """A field withheld from them on this type (ADR-047). Labels: `field_mode.<mode>`."""

    field: str
    mode: Literal["hidden", "masked"]


class RecordAccessOut(BaseModel):
    """May the person view or edit this record, and why (ADM-024 (B))."""

    user_id: uuid.UUID
    action: Literal["view", "edit"]
    permission: str
    source: ExplainSource
    allowed: bool
    reason: str | None = Field(
        description="The API's own refusal: no_permission, out_of_scope or stage_access."
    )
    refused_at: Literal["view", "edit"] | None = Field(
        description="An edit needs the record visible first: `view` when refused there."
    )
    blocked: BlockReason | None = Field(
        description="Why they hold nothing at all. Labels: `access_blocked.<code>`."
    )
    is_tenant_admin: bool
    grants: list[GrantVerdictOut]
    dropped: list[DroppedOut]
    stage_rule: StageRuleOut | None
    narrowed: bool = Field(description="Fine-grained access rules narrow this resource (ADR-053).")
    fields: list[FieldStateOut]
    unnamed_fields: int = Field(
        description="Fields withheld from them that you may not see either: counted, not named."
    )


def build_access_router(wtype: WorkItemType) -> APIRouter:
    """`GET /<type>/{record_id}/access/{user_id}` for one work item type."""
    router = APIRouter(
        prefix=f"/{wtype.path}",
        tags=[wtype.path],
        dependencies=[Depends(rate_limit("work_items"))],
        responses=RESPONSES,
    )

    @router.get(
        "/{record_id}/access/{user_id}",
        summary="Why a person may or may not open this record",
        dependencies=[
            audited(
                "work_item.access_explained",
                object_type="work_item",
                object_param="record_id",
                detail_params=("user_id",),
            )
        ],
    )
    async def explain(  # noqa: PLR0913, PLR0917 - FastAPI dependencies and query options
        record_id: uuid.UUID,
        user_id: uuid.UUID,
        session: TenantSession,
        subject: ManageRoles,
        action: Annotated[Literal["view", "edit"], Query()] = "view",
        source: Annotated[
            ExplainSource,
            Query(description="`any`: everything they could hold; `no_sign_in`: jobs and mail."),
        ] = "any",
    ) -> RecordAccessOut:
        """The verdict the API itself would give, each grant judged on this record, and why.

        You must be able to see the record yourself (else 404). A person of another tenant is
        404 `user_not_found`. Never for a vendor support account, whatever its level.
        """
        if subject.support_grant_id is not None:
            raise PermissionDenied(params={"permission": "roles.manage", "reason": "no_permission"})
        found = await service.explain_record(
            session,
            subject,
            wtype,
            record_id,
            user_id,
            action=action,
            source=ANY_SOURCE if source == "any" else NO_SIGN_IN,
        )
        return RecordAccessOut(
            user_id=found.user_id,
            action=found.action,
            permission=found.permission,
            source=source,
            allowed=found.allowed,
            reason=found.reason,
            refused_at=found.refused_at,
            blocked=found.blocked,
            is_tenant_admin=found.is_tenant_admin,
            grants=[
                GrantVerdictOut(
                    scope=g.scope,
                    condition=None if g.condition is None else dict(g.condition),
                    origins=[OriginOut.of(o) for o in g.origins],
                    admits=g.admits,
                )
                for g in found.grants
            ],
            dropped=[
                DroppedOut(
                    scope=d.scope,
                    reason=d.reason.value,
                    origins=[OriginOut.of(o) for o in d.origins],
                )
                for d in found.dropped
            ],
            stage_rule=None
            if found.stage_rule is None
            else StageRuleOut(
                met_by=found.stage_rule.met_by,
                groups=list(found.stage_rule.groups),
                people=list(found.stage_rule.people),
                permissions=list(found.stage_rule.permissions),
            ),
            narrowed=found.narrowed,
            fields=[FieldStateOut(field=f.field, mode=f.mode) for f in found.fields],
            unnamed_fields=found.unnamed_fields,
        )

    return router
