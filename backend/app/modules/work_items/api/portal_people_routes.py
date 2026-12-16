"""Find someone to name on a request, from the portal (the D-237 person picker).

GET /api/v1/portal/people?search=   up to 20 people by name: id and display name only

Lane B's spec (identity_access blocks on exposure): names only, never contacts (D-180/181); the
scope is the tenant's portal setting, read here on the server, never a request parameter, so a
requester can't widen it; fewer than two characters finds nobody (200, no error); no total, so
nobody can be counted. Its own rate bucket ("portal_people").
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict

from app.core.authorization import require_signed_in
from app.core.database import TenantSession
from app.modules.identity_access import NameScope, Subject, search_people_names
from app.modules.work_items.service import portal_settings
from app.shared.api.ratelimit import rate_limit

router = APIRouter(
    prefix="/portal", tags=["portal"], dependencies=[Depends(rate_limit("portal_people"))]
)
SignedIn = Annotated[Subject, Depends(require_signed_in())]


class PortalNameOut(BaseModel):
    """Someone you may name: the id to send (never shown) and the name to show."""

    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    display_name: str


class PortalPeopleOut(BaseModel):
    """People whose name matches, by name (at most 20; no total, by design)."""

    items: list[PortalNameOut]


async def people_scope(session: TenantSession) -> NameScope:
    """The tenant's scope for naming people (the portal setting; "site" by default)."""
    row = await portal_settings.read(session)
    return row.people_search_scope  # type: ignore[return-value]  # a CHECK keeps the codes


@router.get("/people", summary="Find someone to name on a request")
async def find_people(
    session: TenantSession,
    subject: SignedIn,
    search: Annotated[str, Query(max_length=100, description="Part of a name.")] = "",
) -> PortalPeopleOut:
    """Signed-in people only. The scope comes from the portal setting, never from the request."""
    found = await search_people_names(session, subject, search, await people_scope(session))
    return PortalPeopleOut(
        items=[PortalNameOut(id=p.id, display_name=p.display_name) for p in found]
    )


__all__ = ["people_scope", "router"]
