"""Answering surveys: the portal's pending list and the one-click mail link (SV2; PRT-012).

    GET  /api/v1/portal/surveys                      my open surveys, in my language
    POST /api/v1/portal/surveys/{invite_id}/answer   answer one of mine
    POST /api/v1/public/survey-links/peek            what the link page shows (never acts)
    POST /api/v1/public/survey-links/answer          answer through the link, once

The mail link opens a page that asks first: a GET of the page records nothing (scanners follow
links), and the token travels in the POST body, never a URL a server logs. Unknown, used and
another tenant's tokens get one answer (404): answering clears the token, so a used link reads
as unknown; an expired one says so (409, D-191: valid while the survey is open, at most 14
days). Without a sign-in the page never names the record: it says "your request" (the
coordinator's condition), as it cannot know who is reading.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field

from app.core.authorization import public_route, require_signed_in
from app.core.database import Database, TenantSession, get_database
from app.core.entitlements import entitlement_exempt
from app.core.errors import ReadOnlyMode
from app.core.tenancy import TenantContext
from app.modules import licensing
from app.modules.identity_access import Subject
from app.modules.organization import link_tenant
from app.modules.work_items.domain import surveys as survey_rules
from app.modules.work_items.service import survey_answers as service
from app.shared.api.public_links import PublicLinks, private_answers
from app.shared.api.ratelimit import ip_rate_limit, rate_limit

SignedIn = Annotated[Subject, Depends(require_signed_in())]
DatabaseDep = Annotated[Database, Depends(get_database)]
NO_REFERRER = {"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"}
TOKEN_MAX = 200
PER_ADDRESS = 60

portal_router = APIRouter(
    prefix="/portal/surveys", tags=["portal"], dependencies=[Depends(rate_limit("portal"))]
)
public_router = APIRouter(
    prefix="/public/survey-links",
    tags=["work-items"],
    dependencies=[
        Depends(private_answers),
        Depends(ip_rate_limit("survey_links_public_address", PER_ADDRESS)),
    ],
)
GUARD = PublicLinks(
    group="survey_links_public", scope_name="survey-links-address", resolver=link_tenant
)


class SurveyAnswerIn(BaseModel):
    """Answers by question key: a level or option code, codes for several, yes/no, or text."""

    # Any: each answer is a JSON value of its question's kind, checked against the version.
    answers: dict[str, Any] = Field(max_length=30)


class SurveyChoiceOut(BaseModel):
    """A scale level or an option: its code and its text in the reader's language."""

    code: str
    label: str


class SurveyQuestionOut(BaseModel):
    """One question as the reader sees it."""

    key: str
    kind: str = Field(description="rating, single, multi, yes_no or text")
    label: str
    required: bool
    options: list[SurveyChoiceOut]
    conditional: bool
    # Any: the shared condition DSL (app/shared/conditions.py) over `answers.<key>`, codes only.
    show_when: dict[str, Any] | None = Field(
        default=None, description="Shown only when this holds over the earlier answers."
    )


class SurveyShownOut(BaseModel):
    """The survey in one language (never the record, never the sending rule)."""

    language: str
    name: str
    intro: str
    thanks: str = Field(description="Shown once answered (ADM-072); empty: the screen's own words.")
    scale: list[SurveyChoiceOut]
    questions: list[SurveyQuestionOut]


class PendingSurveyOut(BaseModel):
    """One open survey: the invite and the survey as it reads in your language."""

    invite_id: uuid.UUID
    work_item_id: uuid.UUID
    expires_at: datetime
    survey: SurveyShownOut


class SurveyLinkIn(BaseModel):
    """The token from the page's URL fragment, and the link's `?t=` slug."""

    token: str = Field(max_length=TOKEN_MAX)
    tenant: str | None = Field(default=None, max_length=63)
    language: str = Field(default="en", max_length=5)


class SurveyLinkAnswerIn(SurveyLinkIn):
    """The link's token with the answers."""

    answers: dict[str, Any] = Field(max_length=30)  # Any: as SurveyAnswerIn


class SurveyLinkOut(BaseModel):
    """What the link page shows before asking: the survey only, never the record (no sign-in)."""

    survey: SurveyShownOut
    expires_at: datetime


@portal_router.get("", summary="Your open surveys (PRT-012)")
async def pending_surveys(
    session: TenantSession,
    subject: SignedIn,
    language: Annotated[str, Query(max_length=5)] = "en",
) -> list[PendingSurveyOut]:
    """Not answered and not expired, newest first."""
    found = await service.open_for(session, subject.user_id, _language(language))
    return [
        PendingSurveyOut(
            invite_id=s.invite.id,
            work_item_id=s.invite.work_item_id,
            expires_at=s.invite.expires_at,
            survey=SurveyShownOut.model_validate(s.survey),
        )
        for s in found
        if s.invite.work_item_id is not None  # never a test send (open_for leaves them out)
    ]


@portal_router.post("/{invite_id}/answer", summary="Answer one of your surveys", status_code=204)
async def answer_survey(
    invite_id: uuid.UUID,
    body: SurveyAnswerIn,
    session: TenantSession,
    subject: SignedIn,
    language: Annotated[str, Query(max_length=5, description="For the survey's own words.")] = "en",
) -> None:
    """Once; another person's survey reads as not found. A closed one says so in its own words."""
    await service.answer(
        session,
        invite_id,
        body.answers,
        channel="portal",
        requester_id=subject.user_id,
        language=_language(language),
    )


def _language(code: str) -> str:
    return code if code in survey_rules.LANGUAGES else "en"


@public_router.post("/peek", summary="What a survey link shows (no sign-in, never acts)")
@entitlement_exempt  # no session: the token is the credential
@public_route  # no sign-in on purpose: one click from the mail (D-191)
async def peek(
    payload: SurveyLinkIn, request: Request, response: Response, database: DatabaseDep
) -> SurveyLinkOut:
    """The survey in the reader's language; answered or expired links say so (409)."""
    response.headers.update(NO_REFERRER)
    tenant_id = await GUARD.tenant(request, response, database, payload.tenant)
    async with database.tenant_session(TenantContext(tenant_id)) as session:
        invite = await service.invite_for_token(session, payload.token)
        if invite.answered_at is not None:  # in the survey's own words when it has some (ADM-072)
            await service.refuse_answered(session, invite, _language(payload.language))
        found = await service.render_invite(session, invite, _language(payload.language))
        return SurveyLinkOut(
            survey=SurveyShownOut.model_validate(found.survey), expires_at=invite.expires_at
        )


@public_router.post("/answer", summary="Answer through a survey link (no sign-in)", status_code=204)
@entitlement_exempt  # as peek
@public_route  # as peek
async def answer_by_link(
    payload: SurveyLinkAnswerIn, request: Request, response: Response, database: DatabaseDep
) -> None:
    """Once: the link stops working; answering in the portal closes it too.

    Exempt from the request gate only because there is no session to gate (the token is the
    credential); a read-only licence still refuses the answer here, as the portal's answer is
    refused by the gate (ADR-055, D-201: a read-only tenant takes no new data).
    """
    response.headers.update(NO_REFERRER)
    tenant_id = await GUARD.tenant(request, response, database, payload.tenant)
    async with database.tenant_session(TenantContext(tenant_id)) as session:
        # The token first: an invented one gets the same 404 whatever the licence (lane C).
        invite = await service.invite_for_token(session, payload.token)
        state = await licensing.current_state(tenant_id)
        if not state.allows_writes:  # the gate's own refusal and reason (licensing's codes)
            reason = state.reason.value if state.reason is not None else "no_entitlement"
            raise ReadOnlyMode(params={"reason": reason})
        await service.answer(
            session,
            invite.id,
            payload.answers,
            channel="mail",
            requester_id=None,
            language=_language(payload.language),
        )


__all__ = ["portal_router", "public_router"]
