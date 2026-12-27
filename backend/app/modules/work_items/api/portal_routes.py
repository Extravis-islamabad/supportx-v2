"""The portal's incidents for requesters over HTTP (WP-028; ~/Desktop/wp-028-plan.md D1).

    GET /api/v1/portal/incidents            "My requests": own, or one reach as a filter
    GET /api/v1/portal/incidents/{id}       one record in the viewer's reach
    GET /api/v1/portal/incidents/templates  the forms the portal offers (requester fields only)
    POST /api/v1/portal/incidents           report an issue (REQ-INC-028), Idempotency-Key
    GET  .../{id}/conversation              public replies and notes only
    POST .../{id}/replies                   the requester's reply (own records only)
    POST .../{id}/resolution/confirm|reject the requester's answer to a fix (WP-020f)

Only signed-in people; what they see is decided in `service/portal.py` (the one scope check).
Responses carry the allow-listed fields only: a field the record's template hides, and every
staff-only field, is absent, never null-with-a-value-elsewhere.
"""

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_signed_in
from app.core.database import TenantSession
from app.modules.identity_access import PolicyService, Subject, get_policy
from app.modules.work_items.api.portal_panel_out import PortalPanelOut, panel_out
from app.modules.work_items.api.routes import RESOLUTION_MAX, RESPONSES
from app.modules.work_items.api.settings_routes import FormRuleIO
from app.modules.work_items.domain.classification import Impact, Urgency
from app.modules.work_items.domain.conversation import EntryKind
from app.modules.work_items.domain.form_layout import LabelPosition, LayoutAudience, arrange
from app.modules.work_items.domain.portal import (
    KnownProblem,
    PortalReach,
    PortalStatus,
    requester_fillable,
)
from app.modules.work_items.domain.requester_rules import RequesterCancel
from app.modules.work_items.domain.templates import (
    IMPACT_DETAILS_MAX,
    TemplateField,
    rules_from_json,
)
from app.modules.work_items.domain.types import DESCRIPTION_MAX, INCIDENT, SUBJECT_MAX
from app.modules.work_items.infra.models import WorkItemTemplate
from app.modules.work_items.service import asset_links, requester_requests
from app.modules.work_items.service import portal as service
from app.modules.work_items.service.portal_panel import standing_of
from app.shared.api.concurrency import ExpectedVersion
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.listing import ListQuery, list_query
from app.shared.api.ratelimit import rate_limit
from app.shared.form_rules import limited_to
from app.shared.history import source_of

SignedIn = Annotated[Subject, Depends(require_signed_in())]
Query_ = Annotated[
    ListQuery,
    Depends(list_query(service.FIELDS, extra_parameters=frozenset({"reach", "state", "q"}))),
]


class PortalCancellationOut(BaseModel):
    """Your waiting ask to cancel (WP-046b S5): staff decide; the incident stays open."""

    reason: str
    asked_at: datetime


class PortalIncidentOut(BaseModel):
    """An incident as its requester's side sees it (fields the template hides are absent)."""

    id: uuid.UUID
    display_id: str
    subject: str
    portal_status: PortalStatus
    reach: PortalReach = Field(description="Why you see it: own, or a wider reach you hold.")
    known_problem: KnownProblem | None = Field(
        default=None,
        description="The issue is known and being worked on, or was fixed (REQ-PRB-075); never"
        " the problem itself.",
    )
    # WP-046b S5 (REQ-INC-148): on your own incident only (absent elsewhere).
    may_cancel: RequesterCancel | None = Field(
        default=None, description="Off, cancel directly, or ask (staff decide)."
    )
    editable_fields: list[str] | None = Field(
        default=None,
        description="Fields you may still edit; empty: read-only but for replies.",
    )
    cancellation: PortalCancellationOut | None = Field(
        default=None, description="Your waiting ask to cancel, if any."
    )
    # R-08: the record page's status panel (one record only; never on the list).
    panel: PortalPanelOut | None = None
    # R-07 (Haider 12-17): the list's own columns, as the record page's panel names them
    # (lists only; D-241, D-180/181: a name only, masked where names are masked).
    technician: str | None = Field(
        default=None, description="Who has it: a name only, or none yet (lists only)."
    )
    late: bool = Field(
        default=False,
        description="Past its due time and still open (lists only): the page says it is taking "
        "longer than expected.",
    )
    requester_id: uuid.UUID
    on_behalf_of_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None = None
    closed_at: datetime | None = None
    resolution: str | None = None
    resolution_due_at: datetime | None = Field(
        default=None, description="Only when the tenant shows it (REQ-INC-147)."
    )
    version: int
    description: str | None = None
    category_id: uuid.UUID | None = None
    site_id: uuid.UUID | None = None
    department_id: uuid.UUID | None = None
    impact: str | None = None
    urgency: str | None = None
    impact_details: str | None = None


class PortalIncidentPage(BaseModel):
    """One page of "My requests"."""

    items: list[PortalIncidentOut]
    next_cursor: str | None
    has_more: bool
    estimated_total: int | None = None


class PortalFieldOut(BaseModel):
    """A field the requester fills in on this form."""

    name: TemplateField
    required: bool


class PortalSectionOut(BaseModel):
    """A section of the portal form (the requester layout, or the technician one)."""

    id: str
    names: dict[str, str]
    columns: int
    collapsible: bool
    collapsed: bool
    fields: list[TemplateField]


class PortalTemplateOut(BaseModel):
    """A form the portal offers: its name and the requester's fields, nothing staff-side."""

    id: uuid.UUID
    code: str | None = Field(description="Seeded templates: labelled by the UI from this code.")
    labels: dict[str, str] | None
    description: str | None
    is_default: bool
    fields: list[PortalFieldOut]
    label_position: LabelPosition = LabelPosition.TOP
    sections: list[PortalSectionOut] = Field(
        default_factory=list,
        description="The requester layout (REQ-INC-036), with only the fields above.",
    )
    form_rules: list[FormRuleIO] = Field(
        default_factory=list,
        description="The form rules that read and change only the fields above (REQ-INC-037);"
        " the server enforces every rule of the template on save.",
    )

    @classmethod
    def of(cls, row: WorkItemTemplate) -> "PortalTemplateOut":
        """The template as the portal shows it, fields in the form's order."""
        rules = rules_from_json(row.field_rules)
        fillable = requester_fillable(rules)
        order = [f.value for f in TemplateField if f.value in fillable]
        laid = arrange(row.layout, LayoutAudience.REQUESTER, order)
        return cls(
            label_position=laid.label_position,
            sections=[
                PortalSectionOut(
                    id=s.id,
                    names=dict(s.names),
                    columns=s.columns,
                    collapsible=s.collapsible,
                    collapsed=s.collapsed,
                    fields=[TemplateField(f) for f in s.fields],
                )
                for s in laid.sections
                if s.fields
            ],
            form_rules=[
                FormRuleIO.model_validate(r) for r in limited_to(row.form_rules or [], order)
            ],
            id=row.id,
            code=row.code,
            labels=row.labels,
            description=row.description,
            is_default=row.is_default,
            fields=[
                PortalFieldOut(name=f, required=rules[f.value].required)
                for f in TemplateField
                if f.value in fillable
            ],
        )


class PortalIncidentIn(BaseModel):
    """What a requester sends; the template decides which of these they may fill in."""

    model_config = ConfigDict(extra="forbid")  # a staff field is refused, never ignored

    template_id: uuid.UUID | None = Field(default=None, description="Default: the first offered.")
    subject: str = Field(max_length=SUBJECT_MAX * 2)
    description: str | None = Field(
        default=None, max_length=DESCRIPTION_MAX * 2, description="Rich text (HTML), sanitised."
    )
    category_id: uuid.UUID | None = None
    impact: Impact | None = None
    urgency: Urgency | None = None
    impact_details: str | None = Field(default=None, max_length=IMPACT_DETAILS_MAX * 2)
    on_behalf_of_id: uuid.UUID | None = Field(
        default=None,
        description="Report it for someone else, within the tenant's scope (REQ-SR-011; 403).",
    )
    asset_ids: list[uuid.UUID] | None = Field(
        default=None,
        max_length=20,
        description="Assets it is about: ones you hold (REQ-AST-025; the assets feature).",
    )


class PortalPersonOut(BaseModel):
    """Someone you may report for: a name only (no address, no placement)."""

    id: uuid.UUID
    display_name: str


class PortalEntryOut(BaseModel):
    """A public reply or note: who wrote it (name only) and what it says."""

    id: uuid.UUID
    kind: EntryKind
    body: str = Field(description="Sanitised HTML.")
    created_at: datetime
    author_name: str | None
    by_you: bool


class PortalConversationOut(BaseModel):
    """The public conversation, oldest first."""

    items: list[PortalEntryOut]


class PortalReplyIn(BaseModel):
    """The requester's reply."""

    model_config = ConfigDict(extra="forbid")

    body: str = Field(min_length=1, max_length=DESCRIPTION_MAX * 2, description="Rich text.")


class PortalRejectIn(BaseModel):
    """Why it is not fixed: shown as the requester's public reply."""

    model_config = ConfigDict(extra="forbid")

    comment: str = Field(min_length=1, max_length=RESOLUTION_MAX)


def _out(found: service.PortalRecord) -> PortalIncidentOut:
    return PortalIncidentOut.model_validate(found.values())


async def _with_options(session: TenantSession, found: service.PortalRecord) -> PortalIncidentOut:
    """Your own record, with what you may still do on it (WP-046b S5; REQ-INC-148)."""
    out = _out(found)
    if found.reach is not PortalReach.OWN:
        return out
    options = await requester_requests.requester_options(session, INCIDENT, found.record)
    out.may_cancel = options.may_cancel
    out.editable_fields = sorted(options.editable_fields)
    out.cancellation = (
        None
        if options.pending is None
        else PortalCancellationOut(
            reason=options.pending.reason, asked_at=options.pending.created_at
        )
    )
    return out


router = APIRouter(
    prefix="/portal/incidents",
    tags=["portal"],
    dependencies=[Depends(rate_limit("work_items"))],
    responses=RESPONSES,
)


@router.get(
    "",
    summary="Your incidents in the portal",
    response_model_exclude_unset=True,
)
async def list_portal_incidents(  # noqa: PLR0913, PLR0917 - FastAPI dependencies and query options
    session: TenantSession,
    query: Query_,
    subject: SignedIn,
    reach: Annotated[
        PortalReach | None, Query(description="Only one reach (e.g. reports).")
    ] = None,
    state: Annotated[service.PortalState | None, Query(description="Open or closed.")] = None,
    q: Annotated[str | None, Query(max_length=service.SEARCH_MAX)] = None,
) -> PortalIncidentPage:
    """Own incidents, plus those of a wider reach the person holds (REQ-PRT-007)."""
    rows, page = await service.list_records(
        session, subject, query, only=reach, state=state, search=q
    )
    standing = await standing_of(session, [r.record for r in rows], now=datetime.now(UTC))
    return PortalIncidentPage(
        items=[
            _out(r).model_copy(
                update={
                    "technician": standing[r.record.id].technician,
                    "late": standing[r.record.id].late,
                }
            )
            for r in rows
        ],
        next_cursor=page.next_cursor,
        has_more=page.has_more,
        estimated_total=page.estimated_total,
    )


@router.get("/on-behalf-people", summary="People you may report for")
async def on_behalf_people(
    session: TenantSession,
    subject: SignedIn,
    search: Annotated[str, Query(min_length=2, max_length=100)],
) -> list[PortalPersonOut]:
    """Names matching `search` that the tenant's scope lets you report for (REQ-SR-011).

    At most 20; nobody outside the scope is ever listed, so the search reveals no one else.
    """
    found = await service.on_behalf_people(session, subject, search)
    return [PortalPersonOut(id=person, display_name=name) for person, name in found]


@router.get("/templates", summary="The forms the portal offers")
async def list_portal_templates(
    session: TenantSession, subject: SignedIn
) -> list[PortalTemplateOut]:
    """Templates marked for requesters (else the default), with the requester's fields only."""
    del subject
    return [PortalTemplateOut.of(t) for t in await service.portal_templates(session)]


@router.post(
    "",
    summary="Report an issue in the portal",
    status_code=status.HTTP_201_CREATED,
    response_model=PortalIncidentOut,
)
async def create_portal_incident(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    body: PortalIncidentIn,
    session: TenantSession,
    subject: SignedIn,
    idempotency: Idempotency,
    request: Request,
    policy: Annotated[PolicyService, Depends(get_policy)],
) -> Response:
    """A new incident in your name; the new ID comes back at once (REQ-INC-028 AC1)."""

    async def run() -> Created:
        values = body.model_dump(exclude_unset=True, exclude={"template_id", "asset_ids"})
        found = await service.create_record(
            session,
            subject,
            values,
            template_id=body.template_id,
            source=source_of(request),
            holders=policy,
        )
        if body.asset_ids:  # REQ-AST-025 AC1: the picker offered only what they may link
            await asset_links.link_new(
                session, subject, found.record, body.asset_ids, source=source_of(request)
            )
        out = _out(found)
        return Created(
            body=out.model_dump(mode="json", exclude_unset=True),
            headers={"Location": f"/api/v1/portal/incidents/{out.id}"},
        )

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.get(
    "/{record_id}",
    summary="One of your incidents in the portal",
    response_model_exclude_unset=True,
)
async def get_portal_incident(
    session: TenantSession, subject: SignedIn, record_id: uuid.UUID
) -> PortalIncidentOut:
    """The record as the requester's side sees it; 404 when out of reach."""
    found = await service.get_record(session, subject, record_id)
    out = await _with_options(session, found)
    out.panel = await panel_out(session, found.record)  # R-08: the record page's side panel
    return out


@router.get("/{record_id}/conversation", summary="The public conversation of your incident")
async def portal_conversation(
    session: TenantSession, subject: SignedIn, record_id: uuid.UUID
) -> PortalConversationOut:
    """Public replies and notes only; private notes never (REQ-INC-147 AC2)."""
    entries = await service.conversation(session, subject, record_id)
    return PortalConversationOut(
        items=[
            PortalEntryOut(
                id=e.id,
                kind=EntryKind(e.kind),
                body=e.body,
                created_at=e.created_at,
                author_name=e.author_name,
                by_you=e.by_you,
            )
            for e in entries
        ]
    )


@router.post(
    "/{record_id}/replies",
    summary="Reply on your incident",
    status_code=status.HTTP_201_CREATED,
    response_model=PortalIncidentOut,
    response_model_exclude_unset=True,
)
async def portal_reply(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    record_id: uuid.UUID,
    body: PortalReplyIn,
    session: TenantSession,
    subject: SignedIn,
    request: Request,
    policy: Annotated[PolicyService, Depends(get_policy)],
    idempotency: Idempotency,
) -> Response:
    """A public reply in your name; waiting on you resumes, a late one may reopen (WP-020f).

    Takes an Idempotency-Key (audit #19): a phone retrying after a lost answer never posts twice.
    """

    async def run() -> Created:
        replied = await service.reply(
            session, subject, record_id, body=body.body, source=source_of(request), holders=policy
        )
        target = replied.follow_up.id if replied.follow_up is not None else record_id
        out = _out(await service.get_record(session, subject, target))
        # Exactly what the route showed before: only the fields the portal sets.
        return Created(body=out.model_dump(mode="json", exclude_unset=True))

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.post(
    "/{record_id}/resolution/confirm",
    summary="Confirm the fix",
    response_model_exclude_unset=True,
)
async def portal_confirm(
    record_id: uuid.UUID, session: TenantSession, subject: SignedIn, request: Request
) -> PortalIncidentOut:
    """It is fixed (REQ-INC-096 AC1); 409 `not_resolved` when there is nothing to confirm."""
    return _out(
        await service.answer_resolution(
            session, subject, record_id, confirmed=True, comment=None, source=source_of(request)
        )
    )


@router.post(
    "/{record_id}/resolution/reject",
    summary="Say it is not fixed",
    response_model_exclude_unset=True,
)
async def portal_reject(
    record_id: uuid.UUID,
    body: PortalRejectIn,
    session: TenantSession,
    subject: SignedIn,
    request: Request,
) -> PortalIncidentOut:
    """It reopens; the comment is your public reply (REQ-INC-096 AC2)."""
    return _out(
        await service.answer_resolution(
            session,
            subject,
            record_id,
            confirmed=False,
            comment=body.comment,
            source=source_of(request),
        )
    )


__all__ = ["router"]


# --- WP-046b S5 (REQ-INC-148): the requester's cancel and edit, as the tenant allows ------------


class PortalCancelIn(BaseModel):
    """Why you no longer need it (recorded, and shown to whoever decides an ask)."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=requester_requests.REASON_MAX)


class PortalCancelOut(BaseModel):
    """Cancelled now (`canceled`), or asked: staff decide, and the incident stays open."""

    canceled: bool
    request_id: uuid.UUID | None = None


class PortalEditIn(BaseModel):
    """The fields the tenant lets requesters change; anything else is refused by name."""

    model_config = ConfigDict(extra="forbid")

    changes: dict[str, object] = Field(max_length=20)


@router.post("/{record_id}/cancel", summary="Cancel your incident, or ask to")
async def portal_cancel(
    record_id: uuid.UUID,
    body: PortalCancelIn,
    session: TenantSession,
    subject: SignedIn,
    request: Request,
) -> PortalCancelOut:
    """As your organisation set it: cancelled at once, or asked (AC1).

    403 `requester_cancel_off` when requesters may not; 409 `cancellation_already_asked` when an
    ask is waiting; 409 `requester_cancel_not_possible` when its status allows no cancel.
    """
    outcome = await requester_requests.cancel(
        session, subject, INCIDENT, record_id, reason=body.reason, source=source_of(request)
    )
    return PortalCancelOut(canceled=outcome.canceled, request_id=outcome.request_id)


@router.delete(
    "/{record_id}/cancel-request",
    summary="Take back your ask to cancel",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def portal_withdraw_cancel(
    record_id: uuid.UUID, session: TenantSession, subject: SignedIn
) -> Response:
    """Your waiting ask is withdrawn; 404 when there is none."""
    await requester_requests.withdraw(session, subject, INCIDENT, record_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch(
    "/{record_id}",
    summary="Edit your incident (the fields your organisation allows)",
    response_model_exclude_unset=True,
)
async def portal_edit(  # noqa: PLR0913, PLR0917 - FastAPI dependencies and the body
    record_id: uuid.UUID,
    body: PortalEditIn,
    session: TenantSession,
    subject: SignedIn,
    request: Request,
    version: ExpectedVersion,
) -> PortalIncidentOut:
    """With the version you read (If-Match).

    Editing off, or a field not allowed (a staff-only one always): 422
    `field_not_editable_by_requester`, naming the field (AC2).
    """
    await requester_requests.edit(
        session,
        subject,
        INCIDENT,
        record_id,
        body.changes,
        expected_version=version,
        source=source_of(request),
    )
    return await _with_options(session, await service.get_record(session, subject, record_id))
