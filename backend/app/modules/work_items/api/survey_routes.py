"""Survey definitions over HTTP: the designer's API (survey engine SV1; ADM-069 to ADM-074).

    GET   /api/v1/surveys/definitions                    list (?status=, ?record_type=)
    POST  /api/v1/surveys/definitions                    create a draft (Idempotency-Key)
    POST  /api/v1/surveys/definitions/validate           the server's problems, nothing saved
    GET   /api/v1/surveys/definitions/{id}               one (ETag)
    PATCH /api/v1/surveys/definitions/{id}               save the open draft (If-Match)
    POST  /api/v1/surveys/definitions/{id}/publish       the draft becomes a new version (If-Match)
    POST  /api/v1/surveys/definitions/{id}/draft         edit a published survey (If-Match)
    POST  /api/v1/surveys/definitions/{id}/enable        start sending (If-Match)
    POST  /api/v1/surveys/definitions/{id}/disable       stop sending (If-Match)
    POST  /api/v1/surveys/definitions/{id}/retire        no new invites (If-Match)
    GET   /api/v1/surveys/definitions/{id}/preview       as the requester sees it (?language=)
    POST  /api/v1/surveys/definitions/{id}/send-test     mail yourself a test (ADM-074)

Every call needs `surveys.manage` (the service checks it); every change is audited and raises
`work_items.survey_definition.changed`. Lane C's designer is a screen on these (P2).
"""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_signed_in
from app.core.database import TenantSession
from app.core.errors import PermissionDenied
from app.modules.audit import AuditNote, audited
from app.modules.identity_access import Subject
from app.modules.work_items.domain import surveys as rules
from app.modules.work_items.infra.models import SurveyDefinition, WorkItemSurveySettings
from app.modules.work_items.service import survey_sending, survey_settings
from app.modules.work_items.service import surveys as service
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.ratelimit import rate_limit
from app.shared.history import source_of

router = APIRouter(
    prefix="/surveys", tags=["surveys"], dependencies=[Depends(rate_limit("work_items"))]
)
SignedIn = Annotated[Subject, Depends(require_signed_in())]
OBJECT = "survey_definition"

Texts = dict[str, str]


def _note(action: str) -> Any:  # noqa: ANN401 - FastAPI's dependency marker
    return audited(f"surveys.{action}", object_type=OBJECT)


class LevelIn(BaseModel):
    """A scale level or an option: a stable code and its texts."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(max_length=40)
    label: Texts


class QuestionIn(BaseModel):
    """One question (`show_when`: the shared condition DSL over earlier answers)."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(max_length=40)
    kind: str = Field(description="rating, single, multi, yes_no or text")
    label: Texts
    required: bool = False
    options: list[LevelIn] = Field(default_factory=list, max_length=20)
    show_when: dict[str, Any] | None = None


class SurveyRulesIn(BaseModel):
    """How often it is sent and how long it stays open (ADM-073)."""

    model_config = ConfigDict(extra="forbid")

    mode: str = Field(description="every, nth or nth_requester")
    n: int | None = None
    cooldown_days: int = 0
    expiry_days: int = 14
    condition: dict[str, Any] | None = None


class DefinitionIn(BaseModel):
    """A survey definition (create: names and record types are required)."""

    model_config = ConfigDict(extra="forbid")

    names: Texts
    record_types: list[str] = Field(max_length=2)
    anonymous: bool = False
    scale: list[LevelIn] = Field(default_factory=list, max_length=10)
    questions: list[QuestionIn] = Field(default_factory=list, max_length=30)
    rules: SurveyRulesIn | None = None
    messages: dict[str, Texts] | None = None
    low_rating_level: str | None = None


class DefinitionPatch(BaseModel):
    """What to change in the open draft (only what is sent)."""

    model_config = ConfigDict(extra="forbid")

    names: Texts | None = None
    record_types: list[str] | None = Field(default=None, max_length=2)
    anonymous: bool | None = None
    scale: list[LevelIn] | None = Field(default=None, max_length=10)
    questions: list[QuestionIn] | None = Field(default=None, max_length=30)
    rules: SurveyRulesIn | None = None
    messages: dict[str, Texts] | None = None
    low_rating_level: str | None = None


class SurveyDraftOut(BaseModel):
    """A definition's content, typed (lane C's #654 ask 3): an open draft or a published version."""

    names: Texts
    record_types: list[str]
    anonymous: bool = False
    scale: list[LevelIn] = Field(default_factory=list)
    questions: list[QuestionIn] = Field(default_factory=list)
    rules: SurveyRulesIn | None = None
    messages: dict[str, Texts] | None = None
    low_rating_level: str | None = None


class SurveyVersionOut(BaseModel):
    """A published version, as its invites were sent (never changes)."""

    number: int
    published_at: datetime
    content: SurveyDraftOut


class SurveyValidationOut(BaseModel):
    """What the server would refuse, and what republishing would change for past answers."""

    problems: list["SurveyProblemOut"]
    warnings: list["SurveyProblemOut"] = Field(
        description="Republish warnings: scale levels dropped, question kinds changed (ask 5)"
    )


class SurveyProblemOut(BaseModel):
    """One thing the server would refuse (field path and code; the screen labels it)."""

    field: str
    code: str


class DefinitionOut(BaseModel):
    """A definition: its row, and its open draft if any."""

    id: uuid.UUID
    names: Texts
    record_types: list[str]
    status: str = Field(description="draft, published or retired")
    enabled: bool
    anonymous: bool
    published_version: int | None
    has_draft: bool
    draft: SurveyDraftOut | None = Field(description="The open draft's content; null when closed")
    retired_at: datetime | None
    version: int

    @classmethod
    def of(cls, row: SurveyDefinition) -> "DefinitionOut":
        """From the row: the draft's content only while one is open."""
        return cls(
            id=row.id,
            names=row.names,
            record_types=list(row.record_types),
            status=row.status,
            enabled=row.enabled,
            anonymous=row.anonymous,
            published_version=row.published_version,
            has_draft=row.draft is not None,
            draft=None
            if row.draft is None
            else SurveyDraftOut.model_validate(service.content(row)),
            retired_at=row.retired_at,
            version=row.version,
        )


def _given(body: BaseModel) -> dict[str, Any]:
    return body.model_dump(mode="json", exclude_unset=True)


@router.get("/definitions", summary="Survey definitions")
async def list_definitions(
    session: TenantSession,
    subject: SignedIn,
    status_: Annotated[str | None, Query(alias="status")] = None,
    record_type: str | None = None,
) -> list[DefinitionOut]:
    """Newest first; filter by status (draft, published, retired) and record type."""
    rows = await service.definitions(session, subject, status=status_, record_type=record_type)
    return [DefinitionOut.of(r) for r in rows]


@router.post(
    "/definitions",
    summary="Create a survey definition",
    status_code=status.HTTP_201_CREATED,
    response_model=DefinitionOut,
)
async def create_definition(
    body: DefinitionIn,
    session: TenantSession,
    subject: SignedIn,
    idempotency: Idempotency,
    note: Annotated[AuditNote, _note("definition_created")],
) -> Response:
    """A new draft; it sends nothing until published and enabled."""

    async def run() -> Created:
        row = await service.create(session, subject, _given(body))
        note.object_id = str(row.id)
        return Created(body=DefinitionOut.of(row), headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.post("/definitions/validate", summary="Check a draft without saving it")
async def validate_definition(
    body: DefinitionIn,
    session: TenantSession,
    subject: SignedIn,
    definition_id: uuid.UUID | None = None,
) -> SurveyValidationOut:
    """The server's rules for the designer to show inline, nothing saved (empty: publishable).

    The body is the same typed, size-capped shape a save takes (lane C's #654 ask 8): a body
    that doesn't fit that shape is a 422 whose field paths are `body.<field>.<index>.<field>`
    (FastAPI's), while the rules' problems and warnings here use `questions[0].kind` paths. With
    `definition_id`, the one-enabled-per-type rule and the republish warnings are included.
    """
    given = _given(body)
    found = await service.problems(session, subject, given, definition_id=definition_id)
    warned = (
        []
        if definition_id is None
        else await service.warnings(session, subject, given, definition_id)
    )
    return SurveyValidationOut(
        problems=[SurveyProblemOut(field=f, code=c) for f, c in found],
        warnings=[SurveyProblemOut(field=f, code=c) for f, c in warned],
    )


@router.get("/definitions/{definition_id}/versions/{number}", summary="A published version")
async def get_version(
    definition_id: uuid.UUID, number: int, session: TenantSession, subject: SignedIn
) -> SurveyVersionOut:
    """Its raw content as published (lane C's #654 ask 4); a version never changes."""
    found = await service.version(session, subject, definition_id, number)
    return SurveyVersionOut(
        number=found.number,
        published_at=found.published_at,
        content=SurveyDraftOut.model_validate(found.content),
    )


@router.get("/definitions/{definition_id}", summary="A survey definition")
async def get_definition(
    definition_id: uuid.UUID, session: TenantSession, subject: SignedIn, response: Response
) -> DefinitionOut:
    """With its open draft, if any (ETag for the next save)."""
    row = await service.definition(session, subject, definition_id)
    set_etag(response, row.version)
    return DefinitionOut.of(row)


@router.patch("/definitions/{definition_id}", summary="Save a survey's draft")
async def update_definition(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    definition_id: uuid.UUID,
    body: DefinitionPatch,
    version: ExpectedVersion,
    session: TenantSession,
    subject: SignedIn,
    response: Response,
    note: Annotated[AuditNote, _note("definition_updated")],
) -> DefinitionOut:
    """Only what is sent changes; a stale save is a 409 with what changed.

    `names`, `record_types` and `anonymous` take effect at once (they are the definition's own,
    shown in lists); the content (scale, questions, rules, messages) waits for publishing.
    Anonymity, once published, can never be taken back (409 `survey_anonymity_locked`).
    """
    note.object_id = str(definition_id)
    row = await service.update(
        session, subject, definition_id, _given(body), expected_version=version
    )
    set_etag(response, row.version)
    return DefinitionOut.of(row)


async def _move(  # noqa: PLR0913, PLR0917 - the move and its context, explicit
    action: str,
    definition_id: uuid.UUID,
    version: int,
    session: TenantSession,
    subject: Subject,
    response: Response,
) -> DefinitionOut:
    if action == "publish":
        row = await service.publish(session, subject, definition_id, expected_version=version)
    elif action == "draft":
        row = await service.open_draft(session, subject, definition_id, expected_version=version)
    elif action in {"enable", "disable"}:
        row = await service.set_enabled(
            session, subject, definition_id, enabled=action == "enable", expected_version=version
        )
    else:
        row = await service.retire(session, subject, definition_id, expected_version=version)
    set_etag(response, row.version)
    return DefinitionOut.of(row)


@router.post("/definitions/{definition_id}/publish", summary="Publish a survey's draft")
async def publish_definition(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    definition_id: uuid.UUID,
    version: ExpectedVersion,
    session: TenantSession,
    subject: SignedIn,
    response: Response,
    note: Annotated[AuditNote, _note("definition_published")],
) -> DefinitionOut:
    """The draft becomes the next immutable version; refused while it has problems."""
    note.object_id = str(definition_id)
    return await _move("publish", definition_id, version, session, subject, response)


@router.post("/definitions/{definition_id}/draft", summary="Edit a published survey")
async def open_draft(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    definition_id: uuid.UUID,
    version: ExpectedVersion,
    session: TenantSession,
    subject: SignedIn,
    response: Response,
    note: Annotated[AuditNote, _note("draft_opened")],
) -> DefinitionOut:
    """A draft copied from the published version; 409 when a draft is already open."""
    note.object_id = str(definition_id)
    return await _move("draft", definition_id, version, session, subject, response)


@router.post("/definitions/{definition_id}/enable", summary="Start sending a survey")
async def enable_definition(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    definition_id: uuid.UUID,
    version: ExpectedVersion,
    session: TenantSession,
    subject: SignedIn,
    response: Response,
    note: Annotated[AuditNote, _note("definition_enabled")],
) -> DefinitionOut:
    """Only a published survey; one enabled per record type (409 otherwise)."""
    note.object_id = str(definition_id)
    return await _move("enable", definition_id, version, session, subject, response)


@router.post("/definitions/{definition_id}/disable", summary="Stop sending a survey")
async def disable_definition(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    definition_id: uuid.UUID,
    version: ExpectedVersion,
    session: TenantSession,
    subject: SignedIn,
    response: Response,
    note: Annotated[AuditNote, _note("definition_disabled")],
) -> DefinitionOut:
    """No new invites; open ones stay answerable."""
    note.object_id = str(definition_id)
    return await _move("disable", definition_id, version, session, subject, response)


@router.post("/definitions/{definition_id}/retire", summary="Retire a survey")
async def retire_definition(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    definition_id: uuid.UUID,
    version: ExpectedVersion,
    session: TenantSession,
    subject: SignedIn,
    response: Response,
    note: Annotated[AuditNote, _note("definition_retired")],
) -> DefinitionOut:
    """No new invites ever; open ones stay answerable until they expire."""
    note.object_id = str(definition_id)
    return await _move("retire", definition_id, version, session, subject, response)


@router.get("/definitions/{definition_id}/preview", summary="Preview a survey")
async def preview_definition(
    definition_id: uuid.UUID,
    session: TenantSession,
    subject: SignedIn,
    language: str = "en",
    version: int | None = None,
) -> dict[str, Any]:
    """The draft (or a published version) as the requester sees it, in one language."""
    return await service.preview(
        session, subject, definition_id, language=language, version_number=version
    )


class SurveyTestOut(BaseModel):
    """The test invite just mailed to you."""

    invite_id: uuid.UUID


@router.post(
    "/definitions/{definition_id}/send-test",
    summary="Send yourself a test of a survey",
    status_code=status.HTTP_201_CREATED,
    response_model=SurveyTestOut,
)
async def send_test(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    definition_id: uuid.UUID,
    request: Request,
    session: TenantSession,
    subject: SignedIn,
    idempotency: Idempotency,
    note: Annotated[AuditNote, _note("test_sent")],
) -> Response:
    """The published version, mailed only to your own address (no address is taken here).

    Its answer is marked a test and counts in no result (ADM-074 AC2); a few per hour (429).
    With an Idempotency-Key a retried click replays the first answer and mails nothing more.
    """
    note.object_id = str(definition_id)

    async def run() -> Created:
        made = await survey_sending.send_test(
            session, request.app.state.settings, subject, definition_id
        )
        note.details = {"invite_id": str(made)}
        return Created(body=SurveyTestOut(invite_id=made))

    return await idempotency.run(
        {"definition_id": str(definition_id)}, run, status_code=status.HTTP_201_CREATED
    )


class SurveySettingsOut(BaseModel):
    """The tenant's survey settings (the defaults until changed)."""

    anonymous_min_group: int = Field(
        description="D-199: the fewest responses an anonymous survey's report group shows."
    )
    version: int


class SurveySettingsPatch(BaseModel):
    """What to change (only what is sent)."""

    model_config = ConfigDict(extra="forbid")

    anonymous_min_group: int = Field(
        ge=rules.ANONYMOUS_MIN_GROUP_MIN, le=rules.ANONYMOUS_MIN_GROUP_MAX
    )


def _settings_out(row: WorkItemSurveySettings) -> SurveySettingsOut:
    return SurveySettingsOut(anonymous_min_group=row.anonymous_min_group, version=row.version)


@router.get("/settings", summary="The survey settings")
async def get_survey_settings(
    session: TenantSession, subject: SignedIn, response: Response
) -> SurveySettingsOut:
    """The reporting threshold for anonymous surveys (D-199); `surveys.manage`."""
    if not subject.holds(service.MANAGE):
        raise PermissionDenied(params={"permission": service.MANAGE, "reason": "no_permission"})
    row = await survey_settings.read(session)
    set_etag(response, row.version)
    return _settings_out(row)


@router.patch("/settings", summary="Change the survey settings")
async def patch_survey_settings(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    body: SurveySettingsPatch,
    session: TenantSession,
    subject: SignedIn,
    version: ExpectedVersion,
    request: Request,
    response: Response,
    note: Annotated[AuditNote, audited("surveys.settings_changed", object_type="survey_settings")],
) -> SurveySettingsOut:
    """Takes effect on the next report run; every change is audited with the old and new value."""
    before = (await survey_settings.read(session)).anonymous_min_group
    row = await survey_settings.update(
        session,
        subject,
        expected_version=version,
        values=body.model_dump(include=body.model_fields_set),
        source=source_of(request),
    )
    if row.anonymous_min_group != before:
        note.details = {
            "changed_fields": [survey_settings.FIELD],
            "old": {survey_settings.FIELD: before},
            "new": {survey_settings.FIELD: row.anonymous_min_group},
        }
    set_etag(response, row.version)
    return _settings_out(row)
