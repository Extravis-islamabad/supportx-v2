"""Send a notification by hand from a problem or a change (REQ-NTF-025, Release 1 scope).

    POST /{type}/{id}/notify/preview  who it would go to: the counts to confirm (edit right)
    POST /{type}/{id}/notify          send it, naming the count confirmed (edit right)

Only SupportX users from the record's sets, never a typed address; at most 500 people; a few
sends per person per 10 minutes (closed when the limiter is down: a send mails other people);
the audit log keeps the counts, never an address (the coordinator, 2026-12-09).
"""

import uuid
from typing import Annotated

import valkey
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_permission
from app.core.database import TenantSession
from app.core.errors import RateLimited
from app.core.logging import get_logger
from app.modules.audit import RequestFacts
from app.modules.audit import record as record_audit
from app.modules.identity_access import PolicyService, Subject, get_policy
from app.modules.work_items.domain.types import WorkItemType
from app.modules.work_items.service import manual_notify
from app.modules.work_items.service import work_items as items
from app.shared.api.ratelimit import RATE_LIMITER_STATE, RateLimiter
from app.shared.history import source_of

log = get_logger(__name__)

SENDS, WINDOW = 10, 600  # per person per 10 minutes


class NotifySetsIn(BaseModel):
    """The sets the message goes to."""

    model_config = ConfigDict(extra="forbid")

    sets: list[manual_notify.NotifySet] = Field(min_length=1, max_length=2)


class NotifyPreviewOut(BaseModel):
    """How many people it would reach (each once); confirm this count when sending."""

    requesters: int
    technicians: int
    count: int
    left_out: int = Field(description="People whose only linked incidents are closed.")
    cap: int


class NotifyIn(NotifySetsIn):
    """The message: a reply template, or free text (rich text, sanitised like a reply)."""

    # Lane B: no line breaks (the mail layer refuses such a subject, so every delivery would fail).
    title: str = Field(min_length=1, max_length=manual_notify.SUBJECT_MAX, pattern=r"^[^\r\n]+$")
    body: str | None = Field(default=None, max_length=20000)
    template_id: uuid.UUID | None = None
    expected_count: int = Field(ge=1, le=manual_notify.CAP)


class NotifyOut(BaseModel):
    """What went (counts only)."""

    requesters: int
    technicians: int
    left_out: int
    skipped: int = Field(description="Incidents you may not reply on, left out.")


async def _budget(request: Request, subject: Subject) -> None:
    limiter: RateLimiter | None = getattr(request.app.state, RATE_LIMITER_STATE, None)
    if limiter is None:
        return  # no limiter configured (tests, a single-node dev stack)
    try:
        decision = await limiter.hit_address(
            "manual_notify", f"{subject.tenant_id}:{subject.user_id}", SENDS, WINDOW
        )
    except (valkey.exceptions.ValkeyError, OSError):
        log.warning("rate_limit_unavailable", group="manual_notify")
        raise RateLimited(params={"retry_after_seconds": 60}) from None
    if not decision.allowed:
        raise RateLimited(
            params={"retry_after_seconds": decision.reset_seconds}, headers=decision.headers()
        )


def add_notify_routes(router: APIRouter, wtype: WorkItemType) -> None:
    """Send a notification by hand (problems and changes)."""
    Edit = Annotated[Subject, Depends(require_permission(wtype.permission("edit")))]  # noqa: N806 - type alias
    Policy = Annotated[PolicyService, Depends(get_policy)]  # noqa: N806 - type alias

    @router.post("/{record_id}/notify/preview", summary="Who a notification would reach")
    async def notify_preview(
        record_id: uuid.UUID, body: NotifySetsIn, session: TenantSession, subject: Edit
    ) -> NotifyPreviewOut:
        """Each person once, from the linked incidents you may see; nothing is sent."""
        found = await manual_notify.plan(session, subject, wtype, record_id, body.sets)
        return NotifyPreviewOut(
            requesters=len(found.requesters),
            technicians=len(found.technicians),
            count=found.count,
            left_out=found.left_out,
            cap=manual_notify.CAP,
        )

    @router.post("/{record_id}/notify", summary="Send a notification by hand")
    async def notify(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
        record_id: uuid.UUID,
        body: NotifyIn,
        session: TenantSession,
        subject: Edit,
        request: Request,
        policy: Policy,
    ) -> NotifyOut:
        """To the people the preview counted (409 when the count moved), once each."""
        if (body.body is None or not body.body.strip()) and body.template_id is None:
            raise items.field_errors([("body", "required")])
        await _budget(request, subject)
        sent = await manual_notify.send(
            session,
            subject,
            wtype,
            record_id,
            sets=body.sets,
            title=body.title,
            body=body.body,
            template_id=body.template_id,
            expected=body.expected_count,
            source=source_of(request),
            policy=policy,
        )
        await record_audit(
            session,
            action_code="work_item.notified",
            facts=RequestFacts.of(request),
            object_type="work_item",
            object_id=record_id,
            details={
                "sets": sorted(s.value for s in body.sets),
                "requesters": sent.requesters,
                "technicians": sent.technicians,
                "skipped": sent.skipped,
            },
        )
        return NotifyOut(
            requesters=sent.requesters,
            technicians=sent.technicians,
            left_out=sent.left_out,
            skipped=sent.skipped,
        )
