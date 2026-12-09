"""A support group's own notification subscriptions (WP-056 S2c; REQ-NTF-026).

Shown in the group's section of Admin > Organisation (lane B's drawer). Saving uses the version
read (If-Match: "0" before the first save) and is audited.
"""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_permission
from app.core.database import TenantSession
from app.core.errors import ProblemDetail
from app.modules.audit import audited
from app.modules.identity_access import Subject
from app.modules.notifications.service import admin
from app.modules.notifications.service import group_subscriptions as service
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.ratelimit import rate_limit
from app.shared.notifications.ports import NotificationCategory

Responses = dict[int | str, dict[str, object]]
NOT_FOUND: Responses = {404: {"model": ProblemDetail, "description": "No such group."}}
CONFLICT: Responses = {409: {"model": ProblemDetail, "description": "Changed by someone else."}}

router = APIRouter(
    prefix="/notifications",
    tags=["notifications"],
    dependencies=[Depends(rate_limit("notifications"))],
)

Manage = Annotated[Subject, Depends(require_permission(admin.MANAGE))]
Audience = Literal["members", "head"]


class NotificationGroupEventOut(BaseModel):
    """One group event as the group chose it."""

    event_code: str
    record_type: str
    category: NotificationCategory
    audience: Audience | None = Field(description="None: off for this group.")
    turned_off: bool = Field(
        description="A tenant rule turned the event off: it stops every group's subscription."
    )


class NotificationGroupSubscriptionsOut(BaseModel):
    """A group's subscriptions, every group event listed."""

    group_id: uuid.UUID
    version: int = Field(description="0: never saved.")
    events: list[NotificationGroupEventOut]


class NotificationGroupSubscriptionsIn(BaseModel):
    """The group's choices: an audience per event, or null for off."""

    model_config = ConfigDict(extra="forbid")

    events: dict[str, Audience | None] = Field(max_length=50)


def _out(found: service.GroupSubscriptionsView) -> NotificationGroupSubscriptionsOut:
    return NotificationGroupSubscriptionsOut(
        group_id=found.group_id,
        version=found.version,
        events=[
            NotificationGroupEventOut(
                event_code=e.event.code,
                record_type=e.record_type,
                category=e.event.category,
                audience=e.audience,  # type: ignore[arg-type]  # checked against AUDIENCES on save
                turned_off=e.turned_off,
            )
            for e in found.events
        ],
    )


@router.get(
    "/groups/{group_id}/subscriptions",
    summary="A support group's notification subscriptions",
    responses=NOT_FOUND,
)
async def get_group_subscriptions(
    group_id: uuid.UUID, session: TenantSession, subject: Manage, response: Response
) -> NotificationGroupSubscriptionsOut:
    """Every group event, what the group chose, and which the organisation turned off (AC2)."""
    del subject
    found = await service.view(session, group_id)
    set_etag(response, found.version)
    return _out(found)


@router.put(
    "/groups/{group_id}/subscriptions",
    summary="Save a support group's notification subscriptions",
    responses=NOT_FOUND | CONFLICT,
    dependencies=[
        audited(
            "notification.group_subscriptions_changed",
            object_type="support_group",
            object_param="group_id",
        )
    ],
)
async def put_group_subscriptions(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    group_id: uuid.UUID,
    body: NotificationGroupSubscriptionsIn,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
) -> NotificationGroupSubscriptionsOut:
    """If-Match: the version you read ("0" before the first save)."""
    found = await service.save(session, subject, group_id, body.events, expected_version=version)
    set_etag(response, found.version)
    return _out(found)
