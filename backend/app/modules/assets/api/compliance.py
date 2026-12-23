"""Licence compliance and downgrade rights over HTTP (WP-065 L5; REQ-SAM-014, -015).

`software.view` reads compliance and rights; `software.manage` replaces a licence's rights
(If-Match on the licence's version, which the change bumps).
"""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_permission
from app.core.database import TenantSession
from app.core.errors import ProblemDetail
from app.modules.assets.domain.compliance import Standing, Status
from app.modules.assets.service import compliance as service
from app.modules.assets.service import licence_rights as rights
from app.modules.assets.service.installations import title_names
from app.modules.assets.service.software import MANAGE, VIEW
from app.modules.audit import audited
from app.modules.identity_access import Subject
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.ratelimit import rate_limit
from app.shared.history import source_of

Responses = dict[int | str, dict[str, object]]
RESPONSES: Responses = {
    401: {"model": ProblemDetail, "description": "Not signed in."},
    403: {"model": ProblemDetail, "description": "Missing permission or licence feature."},
}
router = APIRouter(
    prefix="/software",
    tags=["software"],
    dependencies=[Depends(rate_limit("assets"))],
    responses=RESPONSES,
)
View = Annotated[Subject, Depends(require_permission(VIEW))]
Manage = Annotated[Subject, Depends(require_permission(MANAGE))]
ComplianceStatus = Literal["compliant", "under_licensed", "over_licensed"]


class ComplianceOut(BaseModel):
    """A standing: installed against allowed (null: an unlimited licence), and the gap."""

    status: ComplianceStatus
    installed: int
    allowed: int | None
    gap: int

    @classmethod
    def of(cls, found: Standing) -> "ComplianceOut":
        """As the API shows it."""
        return cls(
            status=found.status.value, installed=found.installed, allowed=found.allowed,
            gap=found.gap,
        )  # fmt: skip


class TitleComplianceOut(ComplianceOut):
    """One managed title's standing, named."""

    title_id: uuid.UUID
    name: str


class CompliancePageOut(BaseModel):
    """A page of the overview, alphabetical; send `after` back for the next."""

    items: list[TitleComplianceOut]
    after: str | None


class RightTitleOut(BaseModel):
    """A title a licence may also cover, named for the screen."""

    id: uuid.UUID
    name: str


class LicenceRightsOut(BaseModel):
    """The titles a licence may also cover, and the seats it gave them (REQ-SAM-014 AC2)."""

    title_ids: list[uuid.UUID]
    titles: list[RightTitleOut]
    allocated_to_downgrades: int
    version: int = Field(description="The licence's version now (its ETag), for the next save.")


class LicenceRightsIn(BaseModel):
    """The whole set of titles the licence may also cover (its own title is ignored)."""

    model_config = ConfigDict(extra="forbid")

    title_ids: list[uuid.UUID] = Field(max_length=rights.RIGHTS_MAX)


@router.get("/compliance", summary="Licence compliance for every managed title")
async def compliance_overview(
    session: TenantSession,
    subject: View,
    site_id: uuid.UUID | None = None,
    status: ComplianceStatus | None = None,
    after: str | None = None,
) -> CompliancePageOut:
    """Compliant, under- or over-licensed, with the gap; a site counts its own and the org's."""
    page = await service.overview(
        session, subject, site_id=site_id, status=None if status is None else Status(status),
        after=after,
    )  # fmt: skip
    return CompliancePageOut(
        items=[
            TitleComplianceOut(
                title_id=i.title_id, name=i.name, **ComplianceOut.of(i.standing).model_dump()
            )
            for i in page.items
        ],
        after=page.after,
    )


@router.get("/titles/{title_id}/compliance", summary="A title's licence compliance")
async def title_compliance(
    title_id: uuid.UUID, session: TenantSession, subject: View, site_id: uuid.UUID | None = None
) -> ComplianceOut:
    """For the whole organisation, or one site (REQ-SAM-015 AC3)."""
    return ComplianceOut.of(await service.title_compliance(session, subject, title_id, site_id))


@router.get("/licences/{licence_id}/rights", summary="A licence's downgrade rights")
async def licence_rights(
    licence_id: uuid.UUID, session: TenantSession, subject: View
) -> LicenceRightsOut:
    """The titles it may also cover, and how many of its seats went to them."""
    return await _rights_out(session, subject, licence_id)


async def _rights_out(
    session: TenantSession, subject: Subject, licence_id: uuid.UUID
) -> LicenceRightsOut:
    titles, given, version = await rights.rights_of(session, subject, licence_id)
    named = await title_names(session, titles)
    return LicenceRightsOut(
        title_ids=titles,
        titles=[RightTitleOut(id=t, name=named.get(t, "")) for t in titles],
        allocated_to_downgrades=given,
        version=version,
    )


@router.put(
    "/licences/{licence_id}/rights",
    summary="Replace a licence's downgrade rights",
    responses={
        404: {"model": ProblemDetail, "description": "No such licence."},
        409: {"model": ProblemDetail, "description": "version_conflict, or a right in use."},
    },
    dependencies=[
        audited("software.licence_saved", object_type="software_licence", object_param="licence_id")
    ],
)
async def replace_licence_rights(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    licence_id: uuid.UUID,
    body: LicenceRightsIn,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> LicenceRightsOut:
    """If-Match on the licence; a right a live allocation uses can't be removed."""
    licence = await rights.set_rights(
        session, subject, licence_id, body.title_ids, expected_version=version,
        source=source_of(request),
    )  # fmt: skip
    set_etag(response, licence.version)
    return await _rights_out(session, subject, licence_id)
