"""Answering surveys (survey engine SV2; PRT-012, ADM-076; D-191).

One `answer` for every channel (the portal, the one-click mail link, mobile): it locks the
invite, refuses one already answered or expired, checks the answers against the invite's own
version, stores the level, the coded answers and free text apart, and clears the link token.
So answering anywhere closes the survey everywhere, and a link works once.

The mail link carries only a token, stored as its hash: `invite_for_token` finds the invite;
a GET of the link page records nothing (the route only shows it), a POST answers.

Anonymous surveys (lane B's #705 note): a response stays linkable in the data, through its
invite and `work_item_id`, to the requester (erasure needs it), and only the events and the
reports leave the person out. Any later screen that shows responses per record must hide an
anonymous survey's, never just its name.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.core.errors import Conflict, FieldError, NotFound, ValidationFailed
from app.modules.work_items.domain import survey_sending as sending
from app.modules.work_items.domain import surveys as rules
from app.modules.work_items.events import SurveyAnswered
from app.modules.work_items.infra.models import (
    SurveyAnswer,
    SurveyDefinition,
    SurveyFreeText,
    SurveyInvite,
    SurveyResponse,
    SurveyVersion,
)
from app.shared.events import record_event

Channel = Literal["portal", "mail", "mobile"]
NOT_FOUND = "survey_invite_not_found"
ANSWERED = "survey_already_answered"
EXPIRED = "survey_expired"


@dataclass(frozen=True)
class OpenSurvey:
    """An invite as its requester answers it: the survey rendered in their language."""

    invite: SurveyInvite
    survey: Mapping[str, Any]


def _tenant(session: AsyncSession) -> uuid.UUID:
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    return tenant


async def _version(session: AsyncSession, invite: SurveyInvite) -> SurveyVersion:
    version = await session.scalar(
        select(SurveyVersion).where(
            SurveyVersion.definition_id == invite.definition_id,
            SurveyVersion.number == invite.version_number,
        )
    )
    if version is None:  # pragma: no cover - versions are never deleted
        raise NotFound(code=NOT_FOUND)
    return version


async def open_for(
    session: AsyncSession, requester_id: uuid.UUID, language: str
) -> list[OpenSurvey]:
    """The person's pending surveys (PRT-012): not answered, not expired, newest first.

    Never a test send (REQ-ADM-074): it has no record, so it stays out of every record-scoped
    place; its sender answers it through its mail link.
    """
    now = datetime.now(UTC)
    invites = await session.scalars(
        select(SurveyInvite)
        .where(
            SurveyInvite.requester_id == requester_id,
            SurveyInvite.answered_at.is_(None),
            SurveyInvite.expires_at > now,
            SurveyInvite.deleted_at.is_(None),
            SurveyInvite.is_test.is_(False),
            SurveyInvite.work_item_id.is_not(None),
        )
        .order_by(SurveyInvite.sent_at.desc(), SurveyInvite.id)
    )
    found: list[OpenSurvey] = []
    for invite in invites:
        version = await _version(session, invite)
        found.append(OpenSurvey(invite, rules.render(version.content, language)))
    return found


async def render_invite(session: AsyncSession, invite: SurveyInvite, language: str) -> OpenSurvey:
    """One invite's survey in `language`; an expired one is refused (D-191) in its own words."""
    version = await _version(session, invite)
    if invite.expires_at <= datetime.now(UTC):
        raise Conflict(
            code=EXPIRED, params=rules.closed_message(version.content, "expired", language)
        )
    return OpenSurvey(invite, rules.render(version.content, language))


async def refuse_answered(session: AsyncSession, invite: SurveyInvite, language: str) -> None:
    """An answered invite's refusal (409), in the survey's own words when it has some (ADM-072)."""
    version = await _version(session, invite)
    raise Conflict(
        code=ANSWERED, params=rules.closed_message(version.content, "answered", language)
    )


async def invite_for_token(session: AsyncSession, token: str) -> SurveyInvite:
    """The invite a mail link names; a used, unknown or foreign token reads as not found."""
    invite = await session.scalar(
        select(SurveyInvite).where(SurveyInvite.token_hash == sending.token_hash(token))
    )
    if invite is None or invite.deleted_at is not None:
        raise NotFound(code=NOT_FOUND)
    return invite


async def answer(  # noqa: PLR0913 - the answer and its context, explicit
    session: AsyncSession,
    invite_id: uuid.UUID,
    answers: Mapping[str, Any],
    *,
    channel: Channel,
    requester_id: uuid.UUID | None,
    language: str = "en",
) -> SurveyResponse:
    """Record an answer, once.

    `requester_id`: the signed-in person; None for a mail link, which the token already bound
    to its invite.
    """
    invite = await session.scalar(
        select(SurveyInvite).where(SurveyInvite.id == invite_id).with_for_update()
    )
    if invite is None or invite.deleted_at is not None:
        raise NotFound(code=NOT_FOUND)
    if requester_id is not None and invite.requester_id != requester_id:
        raise NotFound(code=NOT_FOUND)  # someone else's survey reads as none
    version = await _version(session, invite)
    if invite.answered_at is not None:
        raise Conflict(
            code=ANSWERED, params=rules.closed_message(version.content, "answered", language)
        )
    now = datetime.now(UTC)
    if invite.expires_at <= now:
        raise Conflict(
            code=EXPIRED, params=rules.closed_message(version.content, "expired", language)
        )
    problems = sending.answer_problems(version.content, answers)
    if problems:
        raise ValidationFailed(
            errors=[
                FieldError(field=f"body.{at}", code=code, message_key=f"errors.field.{code}")
                for at, code in problems
            ]
        )
    stored = sending.normalise(version.content, answers)
    response = SurveyResponse(
        tenant_id=_tenant(session),
        invite_id=invite.id,
        definition_id=invite.definition_id,
        work_item_id=invite.work_item_id,
        level=stored.level,
        channel=channel,
        answered_at=now,
    )
    session.add(response)
    await session.flush()
    for key, code in stored.coded:
        session.add(
            SurveyAnswer(
                tenant_id=response.tenant_id,
                response_id=response.id,
                question_key=key,
                value_code=code,
            )
        )
    for key, body in stored.free_text.items():
        session.add(
            SurveyFreeText(
                tenant_id=response.tenant_id, response_id=response.id, question_key=key, body=body
            )
        )
    invite.answered_at = now
    invite.token_hash = None  # the link works once
    definition = await session.get(SurveyDefinition, invite.definition_id)
    anonymous = bool(
        (definition is not None and definition.anonymous) or version.content.get("anonymous")
    )
    if invite.is_test or invite.work_item_id is None:
        # A test answer (REQ-ADM-074 AC2) is kept as a test and announced nowhere: no record to
        # notify, never in results or reports (they leave test invites out).
        await session.flush()
        return response
    await record_event(
        session,
        SurveyAnswered(
            invite_id=invite.id,
            definition_id=invite.definition_id,
            work_item_id=invite.work_item_id,
            level=stored.level,
            channel=channel,
            requester_id=None if anonymous else invite.requester_id,
        ),
        aggregate_id=invite.id,
    )
    await session.flush()
    return response


__all__ = [
    "ANSWERED",
    "EXPIRED",
    "NOT_FOUND",
    "OpenSurvey",
    "answer",
    "invite_for_token",
    "open_for",
]
