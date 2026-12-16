"""The portal home's summary over HTTP (WP-032 D1; REQ-PRT-002).

GET /api/v1/portal/summary   your open requests by status, approvals waiting, open tasks
"""

import uuid
from typing import Annotated, Literal, get_args

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authorization import require_signed_in
from app.core.config import get_settings
from app.core.database import TenantSession
from app.modules import organization
from app.modules.audit import AuditNote, audited
from app.modules.identity_access import Subject, user_contacts
from app.modules.work_items.api.approval_routes import MyApprovalsOut, pending_out
from app.modules.work_items.api.people import people_out
from app.modules.work_items.api.subject_approval_routes import (
    MySubjectApprovalsOut,
    subjects_out,
)
from app.modules.work_items.domain.portal import PortalStatus
from app.modules.work_items.infra.models import WorkItemPortalSettings
from app.modules.work_items.service import portal_home as service
from app.modules.work_items.service import portal_settings
from app.modules.work_items.service.approvals import PendingApproval
from app.modules.work_items.service.portal_inbox import portal_inbox
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.ratelimit import rate_limit
from app.shared.history import source_of

SearchSource = Literal["items", "articles", "announcements", "requests"]
PeopleScope = Literal["site", "department", "everyone"]
# The "My requests" tabs with a home tile, in the tiles' order (G1).
TabType = Literal["incident", "service_request"]
TAB_TYPES: tuple[TabType, ...] = get_args(TabType)

router = APIRouter(
    prefix="/portal", tags=["portal"], dependencies=[Depends(rate_limit("work_items"))]
)
SignedIn = Annotated[Subject, Depends(require_signed_in())]


class PortalStatusCount(BaseModel):
    """How many of your open requests are in one status."""

    status: PortalStatus
    count: int


class PortalTypeCount(BaseModel):
    """How many open records of one type, in one status, its "My requests" tab lists."""

    type: TabType
    status: PortalStatus
    count: int


class PortalSummaryOut(BaseModel):
    """The home page's counts: your own records; open_by_type as the tabs list them."""

    open_by_status: list[PortalStatusCount] = Field(
        description="Your open incidents and service requests by the status you are told."
    )
    approvals: int = Field(description="Approvals waiting for your decision.")
    approvals_capped: bool = Field(
        default=False,
        description='True when `approvals` is a lower bound (show it as "200+").',
    )
    tasks: int = Field(description="Tasks you own that are not done.")
    open_by_type: list[PortalTypeCount] = Field(
        description='Per "My requests" tab (incident, service_request): its open records by '
        "status, counted as that tab lists them (your own and any wider reach you hold).",
    )
    may_approve: bool = Field(
        description="You approve: something waits for you, you may decide approvals, or you "
        "could be asked (a catalogue item, workflow or stage names you, your group or your role "
        "as a manager). The portal shows Approvals for it; never which rule matched."
    )
    decided_recently: int = Field(description="Approvals you decided in the last 30 days.")


class PortalInboxOut(BaseModel):
    """Everything waiting for your decision: ONE list (Haider 12-16).

    `count` is the same number the summary's `approvals` gives, from the same service call.
    """

    service_requests: MyApprovalsOut
    changes: MyApprovalsOut
    subjects: MySubjectApprovalsOut = Field(
        description="Approvals of other records (ADR-060: purchase orders, later disposals)."
    )
    count: int
    capped: bool = Field(description='True when `count` is a lower bound (show "200+").')


async def _work_items_out(session: TenantSession, found: list[PendingApproval]) -> MyApprovalsOut:
    names = {p for f in found for p in (f.record.requester_id, f.record.on_behalf_of_id) if p}
    return MyApprovalsOut(
        items=await pending_out(session, found, decided=False),
        people=people_out(await user_contacts(session, sorted(str(n) for n in names))),
    )


@router.get("/approvals", summary="Everything waiting for your decision")
async def portal_approvals(session: TenantSession, subject: SignedIn) -> PortalInboxOut:
    """The portal inbox: service requests, changes and other records, oldest first each."""
    found = await portal_inbox(session, subject)
    return PortalInboxOut(
        service_requests=await _work_items_out(session, found.service_requests),
        changes=await _work_items_out(session, found.changes),
        subjects=await subjects_out(session, found.subjects),
        count=found.count,
        capped=found.capped,
    )


@router.get("/summary", summary="Your requests, approvals and tasks at a glance")
async def portal_summary(session: TenantSession, subject: SignedIn) -> PortalSummaryOut:
    """Counts for the portal home; refetch on your channels to keep it live (REQ-PRT-002)."""
    found = await service.summary(session, subject)
    return PortalSummaryOut(
        open_by_status=[
            PortalStatusCount(status=s, count=n)
            for s in PortalStatus
            if (n := found.open_by_status.get(s, 0))
        ],
        approvals=found.approvals,
        approvals_capped=found.approvals_capped,
        tasks=found.tasks,
        may_approve=found.may_approve,
        decided_recently=found.decided_recently,
        open_by_type=[
            PortalTypeCount(type=kind, status=s, count=n)
            for kind in TAB_TYPES
            for s in PortalStatus
            if (n := found.open_by_type.get(kind, {}).get(s, 0))
        ],
    )


class PortalSettingsOut(BaseModel):
    """The portal's own settings (D-143 defaults until the first change)."""

    search_sources: list[SearchSource] = Field(
        description="What the one search box looks through, in this order (REQ-PRT-003)."
    )
    profile_editing: bool = Field(description="Requesters may edit their own profile.")
    requester_reminders: bool = Field(description="Requesters get reminders of what waits.")
    people_search_scope: PeopleScope = Field(
        description="Whom a requester may find and name on a request form: their own site, "
        "their department, or everyone (D-237; decided on the server)."
    )
    portal_url: str = Field(
        description="The tenant's portal address, for the settings page's preview links "
        "(REQ-PRT-031); ends with a slash."
    )
    version: int


class PortalSettingsPatch(BaseModel):
    """What to change (only what is sent)."""

    model_config = ConfigDict(extra="forbid")

    search_sources: list[SearchSource] | None = Field(default=None, min_length=1, max_length=4)
    profile_editing: bool | None = None
    requester_reminders: bool | None = None
    people_search_scope: PeopleScope | None = None


async def _settings_out(
    session: AsyncSession, tenant_id: uuid.UUID, row: WorkItemPortalSettings
) -> PortalSettingsOut:
    # The same address the tenant's e-mails link to: its subdomain and the portal's base path.
    brand = await organization.email_branding(session, get_settings(), tenant_id, "en")
    return PortalSettingsOut(
        portal_url=brand.portal_url,
        search_sources=list(row.search_sources),  # type: ignore[arg-type]  # checked codes
        profile_editing=row.profile_editing,
        requester_reminders=row.requester_reminders,
        people_search_scope=row.people_search_scope,  # type: ignore[arg-type]  # checked codes
        version=row.version,
    )


@router.get("/settings", summary="The portal's settings")
async def get_portal_settings(
    session: TenantSession, subject: SignedIn, response: Response
) -> PortalSettingsOut:
    """Anyone signed in: the portal reads its search order and switches (no secrets here)."""
    row = await portal_settings.read(session)
    set_etag(response, row.version)
    return await _settings_out(session, subject.tenant_id, row)


@router.patch("/settings", summary="Change the portal's settings")
async def patch_portal_settings(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    body: PortalSettingsPatch,
    session: TenantSession,
    subject: SignedIn,
    version: ExpectedVersion,
    request: Request,
    response: Response,
    note: Annotated[AuditNote, audited("portal.settings_changed", object_type="portal_settings")],
) -> PortalSettingsOut:
    """Takes effect in open portals at once; every change is audited with old and new value."""
    before = await portal_settings.read(session)
    old = {k: getattr(before, k) for k in body.model_fields_set}
    row = await portal_settings.update(
        session,
        subject,
        expected_version=version,
        values={
            k: v for k, v in body.model_dump(include=body.model_fields_set).items() if v is not None
        },
        source=source_of(request),
    )
    changed = {
        k: (old[k], getattr(row, k)) for k in body.model_fields_set if old[k] != getattr(row, k)
    }
    note.details = {
        "changed_fields": sorted(changed),
        "old": {k: v[0] for k, v in changed.items()},
        "new": {k: v[1] for k, v in changed.items()},
    }
    set_etag(response, row.version)
    return await _settings_out(session, subject.tenant_id, row)


__all__ = ["router"]
