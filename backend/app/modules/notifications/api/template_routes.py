"""Admin > Notifications > Templates (WP-056 S1; REQ-NTF-011, REQ-NTF-013).

Every event's template per language, the shared header and footer, and each template's versions.
Saving, restoring and resetting use the version read (If-Match: "0" while the shipped template
applies) and are audited; restoring records who did it (REQ-NTF-013 AC2).
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from app.core.authorization import require_permission
from app.core.database import TenantSession
from app.core.errors import ProblemDetail
from app.modules.audit import audited
from app.modules.identity_access import Subject
from app.modules.notifications.service import admin
from app.modules.notifications.service import templates as service
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.ratelimit import rate_limit
from app.shared.notifications.ports import NotificationCategory

Responses = dict[int | str, dict[str, object]]
CONFLICT: Responses = {
    409: {"model": ProblemDetail, "description": "Changed by someone else, or a locked event."}
}
NOT_FOUND: Responses = {404: {"model": ProblemDetail, "description": "No such event or version."}}

router = APIRouter(
    prefix="/notifications",
    tags=["notifications"],
    dependencies=[Depends(rate_limit("notifications"))],
)

Manage = Annotated[Subject, Depends(require_permission(admin.MANAGE))]


class NotificationTemplateVariableOut(BaseModel):
    """A variable the picker offers (REQ-NTF-011 AC1): the name and its label key."""

    name: str
    label: str


class NotificationTemplateTexts(BaseModel):
    """A template's parts: e-mail subject and body, and the short in-app text."""

    subject: str = Field(max_length=1000)
    body: str = Field(max_length=20000)
    in_app: str = Field(max_length=1000)


class NotificationTemplateSummaryOut(BaseModel):
    """One event's template in one language, for the list."""

    event_code: str
    record_type: str
    category: NotificationCategory
    language: str
    version: int = Field(description="0: the shipped template applies.")
    is_default: bool
    new_default_available: bool = Field(
        description="An upgrade improved the shipped template since this one was saved."
    )
    locked: bool = Field(description="A security notice: its shipped text always applies.")
    updated_at: datetime | None
    updated_by: uuid.UUID | None


class NotificationTemplateOut(NotificationTemplateSummaryOut):
    """One event's template with its texts, the shipped ones, and the picker's variables."""

    texts: NotificationTemplateTexts
    shipped: NotificationTemplateTexts
    variables: list[NotificationTemplateVariableOut]


class NotificationTemplateVersionOut(BaseModel):
    """One saved version."""

    number: int
    texts: NotificationTemplateTexts
    restored_from: int | None
    created_at: datetime
    created_by: uuid.UUID | None


class NotificationLayoutIn(BaseModel):
    """The shared header and footer (plain text; may use {{ recipient.name }})."""

    header: str = Field(default="", max_length=4000)
    footer: str = Field(default="", max_length=4000)


class NotificationLayoutOut(NotificationLayoutIn):
    """The shared header and footer in one language."""

    language: str
    version: int = Field(description="0: none saved.")


def _summary(view: service.TemplateView) -> dict[str, object]:
    return {
        "event_code": view.event.code,
        "record_type": view.source.record_type,
        "category": view.event.category,
        "language": view.language,
        "version": view.version,
        "is_default": view.version == 0,
        "new_default_available": view.new_default_available,
        "locked": view.event.locked,
        "updated_at": view.updated_at,
        "updated_by": view.updated_by,
    }


def _template_out(view: service.TemplateView) -> NotificationTemplateOut:
    return NotificationTemplateOut(
        **_summary(view),  # type: ignore[arg-type]  # the summary's own fields, typed above
        texts=NotificationTemplateTexts(**view.texts),
        shipped=NotificationTemplateTexts(**service.shipped(view.event.code, view.language)),
        variables=[
            NotificationTemplateVariableOut(name=v.name, label=v.label) for v in view.variables
        ],
    )


@router.get("/templates", summary="Every event's template in one language")
async def list_templates(
    language: str, session: TenantSession, subject: Manage
) -> list[NotificationTemplateSummaryOut]:
    """Every registered event, shipped or the tenant's own (no set-up step, REQ-NTF-013 AC1)."""
    del subject
    return [
        NotificationTemplateSummaryOut(**_summary(v))  # type: ignore[arg-type]  # the summary's own fields
        for v in await service.templates(session, language)
    ]


@router.get(
    "/templates/{event_code}/{language}", summary="One event's template", responses=NOT_FOUND
)
async def get_template(
    event_code: str, language: str, session: TenantSession, subject: Manage, response: Response
) -> NotificationTemplateOut:
    """With the shipped texts beside it and the picker's variables."""
    del subject
    view = await service.template(session, event_code, language)
    set_etag(response, view.version)
    return _template_out(view)


@router.put(
    "/templates/{event_code}/{language}",
    summary="Save an event's template",
    responses=CONFLICT | NOT_FOUND,
    dependencies=[
        audited(
            "notification.template_changed",
            object_type="notification_template",
            detail_params=("event_code", "language"),
        )
    ],
)
async def put_template(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    event_code: str,
    language: str,
    body: NotificationTemplateTexts,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
) -> NotificationTemplateOut:
    """If-Match: the version you read ("0" while the shipped template applies)."""
    view = await service.save(
        session, subject, event_code, language, body.model_dump(), expected_version=version
    )
    set_etag(response, view.version)
    return _template_out(view)


@router.delete(
    "/templates/{event_code}/{language}",
    summary="Reset an event's template to the shipped one",
    responses=CONFLICT | NOT_FOUND,
    dependencies=[
        audited(
            "notification.template_reset",
            object_type="notification_template",
            detail_params=("event_code", "language"),
        )
    ],
)
async def reset_template(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    event_code: str,
    language: str,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
) -> NotificationTemplateOut:
    """If-Match: the version of the saved template. Its versions stay."""
    view = await service.reset(session, subject, event_code, language, expected_version=version)
    set_etag(response, view.version)
    return _template_out(view)


@router.get(
    "/templates/{event_code}/{language}/versions",
    summary="A template's versions",
    responses=NOT_FOUND,
)
async def list_versions(
    event_code: str, language: str, session: TenantSession, subject: Manage
) -> list[NotificationTemplateVersionOut]:
    """Newest first; compare any two in the editor."""
    del subject
    return [
        NotificationTemplateVersionOut(
            number=v.number,
            texts=NotificationTemplateTexts(**v.texts),
            restored_from=v.restored_from,
            created_at=v.created_at,
            created_by=v.created_by,
        )
        for v in await service.versions(session, event_code, language)
    ]


@router.post(
    "/templates/{event_code}/{language}/versions/{number}/restore",
    summary="Restore a version",
    responses=CONFLICT | NOT_FOUND,
    dependencies=[
        audited(
            "notification.template_restored",
            object_type="notification_template",
            detail_params=("event_code", "language", "number"),
        )
    ],
)
async def restore_version(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    event_code: str,
    language: str,
    number: int,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
) -> NotificationTemplateOut:
    """Makes it active again as a new version naming it; the audit records who (AC2)."""
    view = await service.restore(
        session, subject, event_code, language, number, expected_version=version
    )
    set_etag(response, view.version)
    return _template_out(view)


@router.get("/layout/{language}", summary="The shared header and footer", responses=NOT_FOUND)
async def get_layout(
    language: str, session: TenantSession, subject: Manage, response: Response
) -> NotificationLayoutOut:
    """Empty until saved."""
    del subject
    view = await service.layout(session, language)
    set_etag(response, view.version)
    return NotificationLayoutOut(
        language=view.language, header=view.header, footer=view.footer, version=view.version
    )


@router.put(
    "/layout/{language}",
    summary="Save the shared header and footer",
    responses=CONFLICT | NOT_FOUND,
    dependencies=[
        audited(
            "notification.layout_changed",
            object_type="notification_layout",
            detail_params=("language",),
        )
    ],
)
async def put_layout(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    language: str,
    body: NotificationLayoutIn,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
) -> NotificationLayoutOut:
    """Every e-mail in that language uses it at once (REQ-NTF-011 AC4)."""
    view = await service.save_layout(
        session, subject, language, body.header, body.footer, expected_version=version
    )
    set_etag(response, view.version)
    return NotificationLayoutOut(
        language=view.language, header=view.header, footer=view.footer, version=view.version
    )
