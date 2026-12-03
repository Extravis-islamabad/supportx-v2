"""Knowledge over HTTP (WP-033 sessions 1-2): `/api/v1/knowledge`.

Topics, articles and their drafts (session 1); review and approval, withdrawal, "still
correct", trash, versions, settings and requesters' reading (session 2, D-108). Static paths
come before `/{id}`.
"""

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authorization import require_permission
from app.core.database import TenantSession
from app.core.errors import ProblemDetail
from app.modules.audit import AuditNote, audited
from app.modules.identity_access import Subject, user_names
from app.modules.knowledge.domain.knowledge import ID_PREFIX
from app.modules.knowledge.infra.models import (
    VOTE_REASONS,
    KbArticleVersion,
    KbSettings,
    KbTopic,
    KbType,
    KbVote,
)
from app.modules.knowledge.service import (
    articles,
    portal,
    preview,
    review,
    search,
    suggest,
    topics,
    votes,
)
from app.modules.knowledge.service import types as kb_types
from app.modules.knowledge.service.access import VIEW, is_staff
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.filters import FieldType
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.listing import CursorScope, SortKey, get_cursor_codec
from app.shared.api.ratelimit import rate_limit
from app.shared.clock import system_clock
from app.shared.history import HistoryEntry, source_of

Responses = dict[int | str, dict[str, Any]]
RESPONSES: Responses = {
    401: {"model": ProblemDetail, "description": "Not signed in."},
    403: {"model": ProblemDetail, "description": "Missing permission or licence feature."},
    404: {"model": ProblemDetail, "description": "No such topic or article visible to you."},
}
CONFLICT: Responses = {409: {"model": ProblemDetail, "description": "Stale If-Match."}}

router = APIRouter(
    prefix="/knowledge",
    tags=["knowledge"],
    dependencies=[Depends(rate_limit("knowledge"))],
    responses=RESPONSES,
)
Viewer = Annotated[Subject, Depends(require_permission(VIEW))]
Language = Literal["en", "ar"]


# --- schemas ------------------------------------------------------------------------------------


class AudienceIn(BaseModel):
    """Who may read (REQ-KB-044, 045): technicians (all or groups) and requesters."""

    model_config = ConfigDict(extra="forbid")

    tech_all: bool = True
    tech_groups: list[uuid.UUID] = Field(default_factory=list, max_length=200)
    requesters: Literal["none", "all", "selected"] = "none"
    req_groups: list[uuid.UUID] = Field(default_factory=list, max_length=200)
    req_sites: list[uuid.UUID] = Field(default_factory=list, max_length=200)
    req_departments: list[uuid.UUID] = Field(default_factory=list, max_length=200)


class TopicIn(AudienceIn):
    """A new topic: a name per language, optionally under a parent (REQ-KB-003)."""

    names: dict[Literal["en", "ar", "ur"], str]
    parent_id: uuid.UUID | None = None
    description: str | None = Field(default=None, max_length=1000)
    icon: str | None = Field(default=None, max_length=40)
    owner_id: uuid.UUID | None = None


class TopicPatch(BaseModel):
    """The fields to change (a move sends `parent_id`, null for the top)."""

    model_config = ConfigDict(extra="forbid")

    names: dict[Literal["en", "ar", "ur"], str] | None = None
    parent_id: uuid.UUID | None = None
    sort_order: int | None = Field(default=None, ge=0, le=100000)
    description: str | None = Field(default=None, max_length=1000)
    icon: str | None = Field(default=None, max_length=40)
    owner_id: uuid.UUID | None = None
    tech_all: bool | None = None
    tech_groups: list[uuid.UUID] | None = Field(default=None, max_length=200)
    requesters: Literal["none", "all", "selected"] | None = None
    req_groups: list[uuid.UUID] | None = Field(default=None, max_length=200)
    req_sites: list[uuid.UUID] | None = Field(default=None, max_length=200)
    req_departments: list[uuid.UUID] | None = Field(default=None, max_length=200)


class TopicDeleteIn(BaseModel):
    """Where a topic's articles go before it goes to the trash (REQ-KB-004 AC2)."""

    model_config = ConfigDict(extra="forbid")

    move_to: uuid.UUID | None = None


class TopicOut(BaseModel):
    """A topic of the tree (names per language; the UI falls back to English)."""

    id: uuid.UUID
    parent_id: uuid.UUID | None
    depth: int
    sort_order: int
    names: dict[str, str]
    description: str | None
    icon: str | None
    owner_id: uuid.UUID | None
    tech_all: bool
    tech_groups: list[uuid.UUID]
    requesters: str
    req_groups: list[uuid.UUID]
    req_sites: list[uuid.UUID]
    req_departments: list[uuid.UUID]
    version: int

    @classmethod
    def of(cls, topic: KbTopic) -> "TopicOut":
        """From the row."""
        return cls(
            id=topic.id,
            parent_id=topic.parent_id,
            depth=topic.depth,
            sort_order=topic.sort_order,
            names=dict(topic.names),
            description=topic.description,
            icon=topic.icon,
            owner_id=topic.owner_id,
            tech_all=topic.tech_all,
            tech_groups=list(topic.tech_groups),
            requesters=topic.requesters,
            req_groups=list(topic.req_groups),
            req_sites=list(topic.req_sites),
            req_departments=list(topic.req_departments),
            version=topic.version,
        )


class ArticleTypeOut(BaseModel):
    """An article type (built-in ones are named by `kb_type.<code>`)."""

    code: str
    names: dict[str, str]
    review_months: int
    builtin: bool
    retired: bool
    version: int

    @classmethod
    def of(cls, kind: KbType) -> "ArticleTypeOut":
        """From the row."""
        return cls(
            code=kind.code,
            names=dict(kind.names),
            review_months=kind.review_months,
            builtin=kind.builtin,
            retired=kind.retired_at is not None,
            version=kind.version,
        )


class ArticleIn(AudienceIn):
    """A new article and its first draft (REQ-KB-001, 012)."""

    topic_id: uuid.UUID
    type_code: str = Field(max_length=40)
    language: Language = "en"
    title: str = Field(max_length=250)
    body_html: str = Field(default="", max_length=500000, description="Rich text, sanitised.")
    keywords: list[str] = Field(default_factory=list, max_length=30)
    internal_note: str | None = Field(default=None, max_length=2000)
    own_audience: bool = False
    review_on: date | None = None
    expires_on: date | None = None


class ArticlePatch(BaseModel):
    """What to change on the article itself (the fields sent)."""

    model_config = ConfigDict(extra="forbid")

    topic_id: uuid.UUID | None = None
    type_code: str | None = Field(default=None, max_length=40)
    owner_id: uuid.UUID | None = None
    own_audience: bool | None = None
    tech_all: bool | None = None
    tech_groups: list[uuid.UUID] | None = Field(default=None, max_length=200)
    requesters: Literal["none", "all", "selected"] | None = None
    req_groups: list[uuid.UUID] | None = Field(default=None, max_length=200)
    req_sites: list[uuid.UUID] | None = Field(default=None, max_length=200)
    req_departments: list[uuid.UUID] | None = Field(default=None, max_length=200)
    review_on: date | None = None
    expires_on: date | None = None
    featured: bool | None = Field(default=None, description="Featured in the portal (D-125).")


class DraftPatch(BaseModel):
    """Autosave of a draft (REQ-KB-013): the fields sent."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=250)
    body_html: str | None = Field(default=None, max_length=500000)
    keywords: list[str] | None = Field(default=None, max_length=30)
    internal_note: str | None = Field(default=None, max_length=2000)
    change_note: str | None = Field(default=None, max_length=500)


class VersionOut(BaseModel):
    """One version of one language. `internal_note` only for those who may edit (KB-001 AC2)."""

    id: uuid.UUID
    language: str
    number: int
    status: str
    title: str
    body_html: str
    keywords: list[str]
    change_note: str | None
    internal_note: str | None
    reject_reason: str | None
    version: int
    updated_at: datetime
    published_at: datetime | None

    @classmethod
    def of(cls, version: KbArticleVersion, *, editor: bool) -> "VersionOut":
        """From the row; the internal note left out for readers."""
        return cls(
            id=version.id,
            language=version.language,
            number=version.number,
            status=version.status,
            title=version.title,
            body_html=version.body_html,
            keywords=list(version.keywords),
            change_note=version.change_note,
            internal_note=version.internal_note if editor else None,
            reject_reason=version.reject_reason if editor else None,
            version=version.version,
            updated_at=version.updated_at,
            published_at=version.published_at,
        )


class ArticleOut(BaseModel):
    """An article as you see it: its published versions, and its drafts if you may see them."""

    id: uuid.UUID
    display_id: str
    topic_id: uuid.UUID
    type_code: str
    owner_id: uuid.UUID
    default_language: str
    audience: dict[str, Any]
    review_on: date | None
    expires_on: date | None
    expired: bool
    review_due: bool
    withdrawn: bool
    withdrawn_reason: str | None = Field(description="For editors and withdrawers only.")
    published: dict[str, VersionOut]
    drafts: dict[str, VersionOut]
    can_edit: bool
    can_approve: bool
    can_withdraw: bool
    self_approval_blocked: list[str] = Field(
        default_factory=list,
        description="Languages whose version in review is yours while self-approval is off: "
        "you may not approve them (REQ-KB-028).",
    )
    featured: bool = False
    version: int
    created_at: datetime
    updated_at: datetime

    owner_name: str | None = Field(default=None, description="The owner's display name.")

    @classmethod
    def of(cls, view: articles.ArticleView, owner_name: str | None = None) -> "ArticleOut":
        """From the service view."""
        article = view.article
        return cls(
            id=article.id,
            display_id=article.display_id,
            topic_id=article.topic_id,
            type_code=article.type_code,
            owner_id=article.owner_id,
            owner_name=owner_name,
            default_language=article.default_language,
            audience=articles.audience_text(view),
            review_on=article.review_on,
            expires_on=article.expires_on,
            expired=view.expired,
            review_due=view.review_due,
            withdrawn=article.withdrawn_at is not None,
            withdrawn_reason=(
                article.withdrawn_reason if view.can_edit or view.can_withdraw else None
            ),
            published={
                k: VersionOut.of(v, editor=view.can_edit) for k, v in view.published.items()
            },
            drafts={k: VersionOut.of(v, editor=True) for k, v in view.drafts.items()},
            can_edit=view.can_edit,
            can_approve=view.can_approve,
            self_approval_blocked=sorted(view.self_approval_blocked),
            can_withdraw=view.can_withdraw,
            featured=article.featured,
            version=article.version,
            created_at=article.created_at,
            updated_at=article.updated_at,
        )


async def _article_out(session: AsyncSession, view: articles.ArticleView) -> ArticleOut:
    """The article with its owner's name."""
    owner = str(view.article.owner_id)
    return ArticleOut.of(view, (await user_names(session, [owner])).get(owner))


VoteReason = Literal[VOTE_REASONS]  # type: ignore[valid-type]  # the tuple of reason codes


class VoteIn(BaseModel):
    """Whether the version you read helped; a "no" may say why (REQ-KB-069)."""

    model_config = ConfigDict(extra="forbid")

    version_id: uuid.UUID = Field(description="The published version you read.")
    helpful: bool
    reason: VoteReason | None = Field(default=None, description="Only with helpful=false.")
    comment: str | None = Field(default=None, max_length=votes.COMMENT_MAX)


class VoteOut(BaseModel):
    """Your vote."""

    version_id: uuid.UUID
    helpful: bool
    reason: str | None
    comment: str | None
    updated_at: datetime

    @classmethod
    def of(cls, vote: KbVote) -> "VoteOut":
        """From the row."""
        return cls(
            version_id=vote.version_id,
            helpful=vote.helpful,
            reason=vote.reason,
            comment=vote.comment,
            updated_at=vote.updated_at,
        )


class ArticleReadOut(ArticleOut):
    """The article as you read it, with your own vote on it."""

    my_vote: VoteOut | None = None


# --- what requesters receive (WP-060 S2) ----------------------------------------------------------
# Separate schemas, never the staff ones with fields nulled: a requester's answer has no owner,
# audience, review or expiry dates, rights, workflow state or notes at all. Each field keeps the
# name and type it has in the staff schema, so a staff answer still reads as a reader's.


class ReaderVersionOut(BaseModel):
    """A published version of one language, as a reader reads it."""

    id: uuid.UUID
    language: str
    number: int
    title: str
    body_html: str
    keywords: list[str]
    updated_at: datetime
    published_at: datetime | None

    @classmethod
    def of(cls, version: KbArticleVersion) -> "ReaderVersionOut":
        """From the row."""
        return cls(
            id=version.id,
            language=version.language,
            number=version.number,
            title=version.title,
            body_html=version.body_html,
            keywords=list(version.keywords),
            updated_at=version.updated_at,
            published_at=version.published_at,
        )


class PortalArticleOut(BaseModel):
    """An article as a requester reads it: its published versions and their own vote."""

    id: uuid.UUID
    display_id: str
    topic_id: uuid.UUID
    type_code: str
    default_language: str
    published: dict[str, ReaderVersionOut]
    featured: bool = False
    version: int = Field(description="The article's version, to match live updates.")
    updated_at: datetime
    my_vote: VoteOut | None = None

    @classmethod
    def of(cls, view: articles.ArticleView, mine: KbVote | None = None) -> "PortalArticleOut":
        """From the service view; drafts are never a reader's (D-108)."""
        article = view.article
        return cls(
            id=article.id,
            display_id=article.display_id,
            topic_id=article.topic_id,
            type_code=article.type_code,
            default_language=article.default_language,
            published={k: ReaderVersionOut.of(v) for k, v in view.published.items()},
            featured=article.featured,
            version=article.version,
            updated_at=article.updated_at,
            my_vote=None if mine is None else VoteOut.of(mine),
        )


def reader_shaped(subject: Subject) -> bool:
    """Requesters (knowledge at `own`) get the reader schemas; staff the full ones."""
    return not is_staff(subject)


class SnippetOut(BaseModel):
    """A run of a search snippet: text, and whether it is a searched word (shown marked)."""

    text: str
    mark: bool


class ArticleRowOut(BaseModel):
    """One line of the knowledge list."""

    id: uuid.UUID
    display_id: str
    topic_id: uuid.UUID
    type_code: str
    language: str
    title: str
    status: str
    review_on: date | None
    updated_at: datetime
    owner_id: uuid.UUID
    expired: bool
    withdrawn: bool
    review_due: bool
    # Who wrote the version shown (the approval inbox names it; D-120).
    author_id: uuid.UUID | None = None
    author_name: str | None = None
    # Where the searched words were found, as text and marks (never HTML; REQ-KB-053 AC4).
    snippet: list[SnippetOut] = Field(default_factory=list)


class PortalArticleRowOut(BaseModel):
    """One line of a reader's list: no owner, author, status or review dates (WP-060 S2)."""

    id: uuid.UUID
    display_id: str
    topic_id: uuid.UUID
    type_code: str
    language: str
    title: str
    updated_at: datetime
    snippet: list[SnippetOut] = Field(default_factory=list)


async def _reader_rows_out(
    session: AsyncSession, rows: list[articles.ArticleRow], query: str | None = None
) -> list[PortalArticleRowOut]:
    """Reader lines, with snippets when the list was searched."""
    found = await search.snippets(session, [r.version.id for r in rows], query) if query else {}
    return [
        PortalArticleRowOut(
            id=r.article.id,
            display_id=r.article.display_id,
            topic_id=r.article.topic_id,
            type_code=r.article.type_code,
            language=r.version.language,
            title=r.version.title,
            updated_at=r.article.updated_at,
            snippet=[SnippetOut(text=p.text, mark=p.mark) for p in found.get(r.version.id, [])],
        )
        for r in rows
    ]


async def _rows_out(
    session: AsyncSession, rows: list[articles.ArticleRow], query: str | None = None
) -> list[ArticleRowOut]:
    """List lines with their authors' names, and snippets when the list was searched."""
    today = system_clock.now().date()
    authors = await user_names(
        session, sorted({str(r.version.created_by) for r in rows if r.version.created_by})
    )
    found = await search.snippets(session, [r.version.id for r in rows], query) if query else {}
    return [
        ArticleRowOut(
            id=r.article.id,
            display_id=r.article.display_id,
            topic_id=r.article.topic_id,
            type_code=r.article.type_code,
            language=r.version.language,
            title=r.version.title,
            status=r.version.status,
            review_on=r.article.review_on,
            updated_at=r.article.updated_at,
            owner_id=r.article.owner_id,
            expired=r.article.expires_on is not None and r.article.expires_on <= today,
            withdrawn=r.article.withdrawn_at is not None,
            review_due=r.article.review_on is not None and r.article.review_on <= today,
            author_id=r.version.created_by,
            author_name=(authors.get(str(r.version.created_by)) if r.version.created_by else None),
            snippet=[SnippetOut(text=p.text, mark=p.mark) for p in found.get(r.version.id, [])],
        )
        for r in rows
    ]


# --- topics ---------------------------------------------------------------------------------------


@router.get("/topics", summary="The topic tree")
async def list_topics(session: TenantSession, subject: Viewer) -> list[TopicOut]:
    """Topics you may see, parents first, in their order."""
    return [TopicOut.of(t) for t in await topics.list_topics(session, subject)]


@router.post(
    "/topics",
    summary="Create a topic",
    status_code=status.HTTP_201_CREATED,
    response_model=TopicOut,
)
async def create_topic(
    body: TopicIn,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    idempotency: Idempotency,
) -> Response:
    """Needs `knowledge.manage_topics`. At the top, or under `parent_id` (≤ 6 levels)."""

    async def go() -> Created:
        topic = await topics.create_topic(
            session, subject, body.model_dump(), source=source_of(request)
        )
        out = TopicOut.of(topic)
        return Created(body=out, headers={"ETag": f'"{out.version}"'})

    return await idempotency.run(body, go, status_code=status.HTTP_201_CREATED)


@router.patch("/topics/{topic_id}", summary="Change a topic", responses=CONFLICT)
async def update_topic(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    topic_id: uuid.UUID,
    body: TopicPatch,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    response: Response,
) -> TopicOut:
    """Rename, reorder, move (with its subtopics) or change its audience. Needs If-Match."""
    topic = await topics.update_topic(
        session,
        subject,
        topic_id,
        {name: getattr(body, name) for name in body.model_fields_set},
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, topic.version)
    return TopicOut.of(topic)


@router.delete(
    "/topics/{topic_id}",
    summary="Delete a topic",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=CONFLICT,
)
async def delete_topic(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    topic_id: uuid.UUID,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    move_to: Annotated[uuid.UUID | None, Query(description="Where its articles go.")] = None,
) -> None:
    """To the trash with its subtopics; their articles move to `move_to` first."""
    await topics.delete_topic(
        session,
        subject,
        topic_id,
        move_to=move_to,
        expected_version=version,
        source=source_of(request),
    )


# --- types ----------------------------------------------------------------------------------------


@router.get("/types", summary="Article types")
async def list_types(session: TenantSession, subject: Viewer) -> list[ArticleTypeOut]:
    """The organisation's article types (file 08 Appendix A defaults on first use)."""
    del subject
    return [ArticleTypeOut.of(t) for t in await articles.article_types(session)]


class TypeNames(BaseModel):
    """A custom type's names: English and Arabic required, Urdu optional (rule d)."""

    model_config = ConfigDict(extra="forbid")

    en: str = Field(default="", max_length=200)
    ar: str = Field(default="", max_length=200)
    ur: str = Field(default="", max_length=200)


class ArticleTypeIn(BaseModel):
    """A new custom article type (D-120)."""

    model_config = ConfigDict(extra="forbid")

    names: TypeNames
    review_months: int = Field(ge=1, le=60)


class ArticleTypePatch(BaseModel):
    """Change a type (If-Match): a built-in type keeps its names."""

    model_config = ConfigDict(extra="forbid")

    names: TypeNames | None = None
    review_months: int | None = Field(default=None, ge=1, le=60)
    retired: bool | None = None


@router.post(
    "/types",
    summary="Add an article type",
    status_code=status.HTTP_201_CREATED,
    response_model=ArticleTypeOut,
    dependencies=[audited("knowledge.type_created", object_type="kb_type")],
)
async def create_type(
    body: ArticleTypeIn,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    idempotency: Idempotency,
) -> Response:
    """Needs `knowledge.manage_types`."""

    async def go() -> Created:
        kind = await kb_types.create_type(
            session, subject, body.model_dump(), source=source_of(request)
        )
        out = ArticleTypeOut.of(kind)
        return Created(body=out, headers={"ETag": f'"{out.version}"'})

    return await idempotency.run(body, go, status_code=status.HTTP_201_CREATED)


@router.patch(
    "/types/{code}",
    summary="Change an article type",
    responses=CONFLICT,
    dependencies=[audited("knowledge.type_changed", object_type="kb_type")],
)
async def update_type(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    code: Annotated[str, Field(max_length=40)],
    body: ArticleTypePatch,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    response: Response,
) -> ArticleTypeOut:
    """Needs `knowledge.manage_types` and If-Match. Retired types stay on their articles."""
    values = {name: getattr(body, name) for name in body.model_fields_set}
    if isinstance(values.get("names"), TypeNames):
        values["names"] = values["names"].model_dump()
    kind = await kb_types.update_type(
        session, subject, code, values, expected_version=version, source=source_of(request)
    )
    set_etag(response, kind.version)
    return ArticleTypeOut.of(kind)


# --- articles -------------------------------------------------------------------------------------


@router.get("/articles", summary="Articles")
async def list_articles(  # noqa: PLR0913, PLR0917 - FastAPI query parameters
    session: TenantSession,
    subject: Viewer,
    view: Annotated[
        Literal[
            "published",
            "my_drafts",
            "in_review",
            "awaiting_approval",
            "review_due",
            "due_today",
            "overdue",
            "expired",
            "withdrawn",
            "trash",
        ],
        Query(),
    ] = "published",
    language: Annotated[Language, Query(description="Preferred language of each row.")] = "en",
    topic_id: Annotated[uuid.UUID | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=200, description="Search words.")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    type_code: Annotated[str | None, Query(max_length=40)] = None,
    owner_id: Annotated[uuid.UUID | None, Query()] = None,
    only_language: Annotated[
        Language | None, Query(description="Only versions in this language.")
    ] = None,
    audience: Annotated[
        Literal["requesters", "staff_only"] | None,
        Query(description="Readable by some requesters, or by staff only."),
    ] = None,
    updated_from: Annotated[date | None, Query()] = None,
    updated_to: Annotated[date | None, Query()] = None,
    featured: Annotated[bool | None, Query()] = None,
    order: Annotated[
        Literal["recent", "popular"],
        Query(description="`popular`: helpful votes and record links of the last 90 days."),
    ] = "recent",
) -> list[ArticleRowOut] | list[PortalArticleRowOut]:
    """Published articles you may read, or the drafts you may work on; searchable (REQ-KB-053).

    A search returns a highlighted snippet per row. Requesters get reader lines (WP-060 S2).
    """
    rows = await articles.list_articles(
        session,
        subject,
        view=view,
        language=language,
        topic_id=topic_id,
        query=q,
        limit=limit,
        type_code=type_code,
        owner_id=owner_id,
        only_language=only_language,
        audience=audience,
        updated_from=updated_from,
        updated_to=updated_to,
        featured=featured,
        order=order,
    )
    if reader_shaped(subject):
        return await _reader_rows_out(session, rows, q)
    return await _rows_out(session, rows, q)


@router.post(
    "/articles",
    summary="Write an article",
    status_code=status.HTTP_201_CREATED,
    response_model=ArticleOut,
)
async def create_article(
    body: ArticleIn,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    idempotency: Idempotency,
) -> Response:
    """Needs `knowledge.create`. Creates the article and its first draft."""

    async def go() -> Created:
        view = await articles.create_article(
            session, subject, body.model_dump(), source=source_of(request)
        )
        out = await _article_out(session, view)
        return Created(
            body=out,
            headers={
                "Location": f"/api/v1/knowledge/articles/{out.id}",
                "ETag": f'"{out.version}"',
            },
        )

    return await idempotency.run(body, go, status_code=status.HTTP_201_CREATED)


@router.get("/articles/{article_id}", summary="Get an article")
async def get_article(
    article_id: uuid.UUID, session: TenantSession, subject: Viewer, response: Response
) -> ArticleReadOut | PortalArticleOut:
    """Published versions for its audience; drafts for its author, owners and approvers.

    Requesters get `PortalArticleOut`: the article as a reader, nothing of its upkeep (WP-060 S2).
    """
    view = await articles.get_article(session, subject, article_id)
    set_etag(response, view.article.version)
    mine = await votes.my_vote(session, subject, view)
    if reader_shaped(subject):
        return PortalArticleOut.of(view, mine)
    return ArticleReadOut(
        **(await _article_out(session, view)).model_dump(),
        my_vote=None if mine is None else VoteOut.of(mine),
    )


@router.put("/articles/{article_id}/vote", summary="Say whether an article helped")
async def save_vote(
    article_id: uuid.UUID, body: VoteIn, session: TenantSession, subject: Viewer
) -> VoteOut:
    """One vote per person and version; voting again changes it (REQ-KB-069 AC2)."""
    vote = await votes.save_vote(
        session,
        subject,
        article_id,
        version_id=body.version_id,
        helpful=body.helpful,
        reason=body.reason,
        comment=body.comment,
        now=system_clock.now(),
    )
    return VoteOut.of(vote)


class VersionScoreOut(BaseModel):
    """Helpful and not helpful for one version."""

    version_id: uuid.UUID
    language: str
    number: int
    helpful: int
    not_helpful: int


class FeedbackOut(BaseModel):
    """A "not helpful" with what the reader said; never who."""

    version_number: int
    language: str
    reason: str | None
    comment: str | None
    at: datetime


class ScoresOut(BaseModel):
    """The current versions' score, every version's, and the feedback (REQ-KB-069 AC3)."""

    helpful: int
    not_helpful: int
    versions: list[VersionScoreOut]
    feedback: list[FeedbackOut]


@router.get("/articles/{article_id}/votes", summary="How helpful an article was")
async def article_votes(
    article_id: uuid.UUID, session: TenantSession, subject: Viewer
) -> ScoresOut:
    """For those who may change or approve the article; never requesters."""
    view = await articles.get_article(session, subject, article_id)
    by_version, feedback = await votes.scores(session, subject, article_id)
    helpful, not_helpful = votes.current_score(view, by_version)
    return ScoresOut(
        helpful=helpful,
        not_helpful=not_helpful,
        versions=[
            VersionScoreOut(
                version_id=v.version_id,
                language=v.language,
                number=v.number,
                helpful=v.helpful,
                not_helpful=v.not_helpful,
            )
            for v in by_version
        ],
        feedback=[
            FeedbackOut(
                version_number=f.version_number,
                language=f.language,
                reason=f.reason,
                comment=f.comment,
                at=f.at,
            )
            for f in feedback
        ],
    )


# --- feedback for the owner (REQ-KB-070, WP-060 S5) ----------------------------------------------

_FEEDBACK_KEYS = (
    SortKey("at", KbVote.updated_at, FieldType.DATETIME, descending=True),
    SortKey("id", KbVote.id, FieldType.UUID, descending=True),
)


class OwnerFeedbackOut(BaseModel):
    """A "not helpful" with a comment, and who said it (a name, never contact details)."""

    id: uuid.UUID = Field(description="The vote's ID.")
    version_number: int
    language: str
    reason: str | None = Field(description="Label code (`kb_vote_reason.*`), or none given.")
    comment: str
    at: datetime = Field(description="When the reader last saved it.")
    voter_id: uuid.UUID
    voter_name: str | None = Field(description="Display name; null when not known.")


class OwnerFeedbackPage(BaseModel):
    """One page of feedback, newest first."""

    items: list[OwnerFeedbackOut]
    next_cursor: str | None = Field(description="Pass as `cursor` for the next page.")
    has_more: bool


@router.get("/articles/{article_id}/feedback", summary="Readers' feedback on an article")
async def article_feedback(  # noqa: PLR0913, PLR0917 - path, paging and dependencies
    article_id: uuid.UUID,
    request: Request,
    session: TenantSession,
    subject: Viewer,
    cursor: Annotated[str | None, Query(max_length=2048)] = None,
    limit: Annotated[int, Query(ge=1, le=votes.FEEDBACK_PAGE_MAX)] = 25,
) -> OwnerFeedbackPage:
    """The "not helpful" votes with a comment, newest first (REQ-KB-070).

    For the article's owner and those who may edit it; anyone else gets 404, as for an article
    that does not exist.
    """
    scope = CursorScope(
        endpoint="knowledge.article_feedback",
        tenant_id=subject.tenant_id,
        user_id=subject.user_id,
        sort="at.desc,id.desc",
        filter_fingerprint=repr((article_id, limit)),
    )
    codec = get_cursor_codec(request)
    after = None
    if cursor is not None:
        at, last = codec.decode(cursor, scope, _FEEDBACK_KEYS)
        after = (at, last)
    rows, more = await votes.feedback_for_owner(
        session, subject, article_id, after=after, limit=limit
    )
    tail = rows[-1] if rows else None
    return OwnerFeedbackPage(
        items=[
            OwnerFeedbackOut(
                id=r.vote_id,
                version_number=r.version_number,
                language=r.language,
                reason=r.reason,
                comment=r.comment,
                at=r.at,
                voter_id=r.voter_id,
                voter_name=r.voter_name,
            )
            for r in rows
        ],
        next_cursor=(
            codec.encode(scope, _FEEDBACK_KEYS, [tail.at, tail.vote_id])
            if more and tail is not None
            else None
        ),
        has_more=more,
    )


@router.get("/suggestions", summary="Articles that may answer a text")
async def suggestions(
    session: TenantSession,
    subject: Viewer,
    text: Annotated[str, Query(max_length=2000, description="Subject and description so far.")],
    language: Annotated[Language, Query()] = "en",
    limit: Annotated[int, Query(ge=3, le=10)] = suggest.DEFAULT_LIMIT,
) -> list[ArticleRowOut] | list[PortalArticleRowOut]:
    """Published articles you may read that match any word, best first (REQ-KB-062)."""
    rows = await suggest.suggest(session, subject, text, language=language, limit=limit)
    if reader_shaped(subject):
        return await _reader_rows_out(session, rows, text)
    return await _rows_out(session, rows, text)


class PortalTopicOut(BaseModel):
    """A topic with articles you may read, and how many."""

    id: uuid.UUID
    parent_id: uuid.UUID | None
    names: dict[str, str]
    articles: int


@router.get("/portal/topics", summary="Topics for the portal")
async def portal_topics(session: TenantSession, subject: Viewer) -> list[PortalTopicOut]:
    """Only topics holding an article you may read (REQ-KB-081 AC1)."""
    return [
        PortalTopicOut(
            id=t.topic.id, parent_id=t.topic.parent_id, names=t.topic.names, articles=t.articles
        )
        for t in await portal.topics(session, subject)
    ]


class PortalHomeOut(BaseModel):
    """The portal's knowledge lists, as reader lines for everyone (a portal read, WP-060 S2)."""

    recent: list[PortalArticleRowOut]
    popular: list[PortalArticleRowOut]
    featured: list[PortalArticleRowOut]


@router.get("/portal/home", summary="The portal's knowledge lists")
async def portal_home(
    session: TenantSession,
    subject: Viewer,
    language: Annotated[Language, Query()] = "en",
    topic_id: Annotated[uuid.UUID | None, Query()] = None,
) -> PortalHomeOut:
    """Recently updated, popular and featured articles you may read (REQ-KB-081)."""
    found = await portal.home(session, subject, language=language, topic_id=topic_id)
    return PortalHomeOut(
        recent=await _reader_rows_out(session, list(found.recent)),
        popular=await _reader_rows_out(session, list(found.popular)),
        featured=await _reader_rows_out(session, list(found.featured)),
    )


# --- preview as a reader (REQ-KB-047, WP-060 S6) ----------------------------------------------

AsSite = Annotated[uuid.UUID | None, Query(description="Preview as a requester at this site.")]
AsGroup = Annotated[uuid.UUID | None, Query(description="Preview as a requester in this group.")]
AsDepartment = Annotated[
    uuid.UUID | None, Query(description="Preview as a requester in this department.")
]
PREVIEW_RESPONSES: Responses = {
    422: {"model": ProblemDetail, "description": "A site, group or department not found here."}
}


def _preview_note(note: AuditNote, audience: preview.Audience) -> None:
    """The audience goes in the audit entry: IDs only.

    Set before the service runs, so a refused or failed preview names them too (`requested`).
    """
    note.details.update(
        {
            name: str(value)
            for name, value in (
                ("as_site", audience.site_id),
                ("as_group", audience.group_id),
                ("as_department", audience.department_id),
            )
            if value is not None
        }
    )


@router.get(
    "/preview/articles/{article_id}",
    summary="An article as an audience of requesters reads it",
    responses=PREVIEW_RESPONSES,
)
async def preview_article(  # noqa: PLR0913, PLR0917 - FastAPI dependencies and the audience
    article_id: uuid.UUID,
    session: TenantSession,
    subject: Viewer,
    note: Annotated[
        AuditNote,
        audited("knowledge.preview", object_type="kb_article", object_param="article_id"),
    ],
    as_site: AsSite = None,
    as_group: AsGroup = None,
    as_department: AsDepartment = None,
) -> PortalArticleOut:
    """For `knowledge.edit_any`, `approve` or `manage_settings`, or the article's author or owner.

    What a requester (scope `own`) at that site, group and department would get, or 404
    `kb_article_not_found` when they can't read it. Signs in as nobody; every call is audited.
    """
    audience = preview.Audience(site_id=as_site, group_id=as_group, department_id=as_department)
    _preview_note(note, audience)
    note.details["page"] = "article"
    view = await preview.article(session, subject, article_id, audience)
    return PortalArticleOut.of(view)


@router.get(
    "/preview/home",
    summary="The portal's knowledge lists as an audience of requesters gets them",
    responses=PREVIEW_RESPONSES,
)
async def preview_home(  # noqa: PLR0913, PLR0917 - FastAPI dependencies and the audience
    session: TenantSession,
    subject: Viewer,
    note: Annotated[AuditNote, audited("knowledge.preview")],
    as_site: AsSite = None,
    as_group: AsGroup = None,
    as_department: AsDepartment = None,
    language: Annotated[Language, Query()] = "en",
) -> PortalHomeOut:
    """For `knowledge.edit_any`, `approve` or `manage_settings`; signs in as nobody; audited."""
    audience = preview.Audience(site_id=as_site, group_id=as_group, department_id=as_department)
    _preview_note(note, audience)
    note.details["page"] = "home"
    found = await preview.home(session, subject, audience, language=language)
    return PortalHomeOut(
        recent=await _reader_rows_out(session, list(found.recent)),
        popular=await _reader_rows_out(session, list(found.popular)),
        featured=await _reader_rows_out(session, list(found.featured)),
    )


@router.patch("/articles/{article_id}", summary="Change an article", responses=CONFLICT)
async def update_article(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    article_id: uuid.UUID,
    body: ArticlePatch,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    response: Response,
) -> ArticleOut:
    """Topic, type, owner, its own audience and dates. Needs If-Match."""
    view = await articles.update_article(
        session,
        subject,
        article_id,
        {name: getattr(body, name) for name in body.model_fields_set},
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, view.article.version)
    return await _article_out(session, view)


@router.post(
    "/articles/{article_id}/drafts/{language}",
    summary="Start a draft",
    status_code=status.HTTP_201_CREATED,
    responses={409: {"model": ProblemDetail, "description": "kb_draft_exists."}},
    response_model=VersionOut,
)
async def new_draft(  # noqa: PLR0913, PLR0917 - FastAPI parameters
    article_id: uuid.UUID,
    language: Language,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    idempotency: Idempotency,
) -> Response:
    """A new version from the published one, or a translation (same ID, topic and audience).

    Idempotency-Key (audit #19): a retry replays the first answer instead of a kb_draft_exists
    refusal for the draft it just made.
    """

    async def operation() -> Created:
        draft = await articles.new_draft(
            session, subject, article_id, language, source=source_of(request)
        )
        return Created(VersionOut.of(draft, editor=True), {})

    # No body: the article and language are what a repeat must match.
    return await idempotency.run({"article_id": str(article_id), "language": language}, operation)


@router.patch(
    "/articles/{article_id}/drafts/{language}", summary="Save a draft", responses=CONFLICT
)
async def save_draft(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    article_id: uuid.UUID,
    language: Language,
    body: DraftPatch,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    response: Response,
) -> VersionOut:
    """Autosave (REQ-KB-013). If-Match carries the draft's own version."""
    draft = await articles.save_draft(
        session,
        subject,
        article_id,
        language,
        {name: getattr(body, name) for name in body.model_fields_set},
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, draft.version)
    return VersionOut.of(draft, editor=True)


# --- session 2: review and approval (REQ-KB-027, 028) ---------------------------------------------


class SubmitIn(BaseModel):
    """Send a draft to review, with an optional note for the approver."""

    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=500)


class ReasonIn(BaseModel):
    """A reason, required (sending back, withdrawing)."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(max_length=2000)


@router.post(
    "/articles/{article_id}/drafts/{language}/submit",
    summary="Send a draft to review",
    responses=CONFLICT,
)
async def submit_draft(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    article_id: uuid.UUID,
    language: Language,
    body: SubmitIn,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    response: Response,
) -> VersionOut:
    """If-Match carries the draft's version. Approvers see it at once (no mail needed)."""
    submitted = await review.submit(
        session,
        subject,
        article_id,
        language,
        note=body.note,
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, submitted.version)
    return VersionOut.of(submitted, editor=True)


@router.post(
    "/articles/{article_id}/drafts/{language}/approve",
    summary="Approve and publish",
    responses=CONFLICT,
    dependencies=[
        audited(
            "knowledge.article_approved",
            object_type="kb_article",
            object_param="article_id",
            detail_params=("language",),
        )
    ],
)
async def approve_draft(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    article_id: uuid.UUID,
    language: Language,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    response: Response,
) -> ArticleOut:
    """Publishes the version in review; the previous one is replaced at the same moment."""
    view = await review.approve(
        session, subject, article_id, language, expected_version=version, source=source_of(request)
    )
    set_etag(response, view.article.version)
    return await _article_out(session, view)


@router.post(
    "/articles/{article_id}/drafts/{language}/reject",
    summary="Send back to the author",
    responses=CONFLICT,
)
async def reject_draft(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    article_id: uuid.UUID,
    language: Language,
    body: ReasonIn,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    response: Response,
) -> VersionOut:
    """The version becomes a draft again; the author sees the reason."""
    rejected = await review.reject(
        session,
        subject,
        article_id,
        language,
        reason=body.reason,
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, rejected.version)
    return VersionOut.of(rejected, editor=True)


# --- session 2: withdraw, still correct, trash, versions (REQ-KB-020, 031, 034, 079) --------------


@router.post(
    "/articles/{article_id}/withdraw",
    summary="Withdraw",
    responses=CONFLICT,
    dependencies=[
        audited("knowledge.article_withdrawn", object_type="kb_article", object_param="article_id")
    ],
)
async def withdraw_article(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    article_id: uuid.UUID,
    body: ReasonIn,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    response: Response,
) -> ArticleOut:
    """Off every reader path at once; approving a new version brings it back."""
    view = await review.withdraw(
        session,
        subject,
        article_id,
        reason=body.reason,
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, view.article.version)
    return await _article_out(session, view)


@router.post("/articles/{article_id}/still-correct", summary="Still correct", responses=CONFLICT)
async def still_correct(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    article_id: uuid.UUID,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    response: Response,
) -> ArticleOut:
    """Records a review; the review date moves on, with no new version."""
    view = await review.still_correct(
        session, subject, article_id, expected_version=version, source=source_of(request)
    )
    set_etag(response, view.article.version)
    return await _article_out(session, view)


@router.delete(
    "/articles/{article_id}",
    summary="Move to the trash",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=CONFLICT,
    dependencies=[
        audited("knowledge.article_deleted", object_type="kb_article", object_param="article_id")
    ],
)
async def delete_article(
    article_id: uuid.UUID,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
) -> None:
    """Restorable; nothing is deleted for good here (GDPR erasure jobs only)."""
    await review.delete_article(
        session, subject, article_id, expected_version=version, source=source_of(request)
    )


@router.post(
    "/articles/{article_id}/restore",
    summary="Restore from the trash",
    responses=CONFLICT,
    dependencies=[
        audited("knowledge.article_restored", object_type="kb_article", object_param="article_id")
    ],
)
async def restore_article(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    article_id: uuid.UUID,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    response: Response,
) -> ArticleOut:
    """Back into its topic (409 kb_topic_in_trash while the topic is in the trash)."""
    view = await review.restore_article(
        session, subject, article_id, expected_version=version, source=source_of(request)
    )
    set_etag(response, view.article.version)
    return await _article_out(session, view)


@router.get("/articles/{article_id}/versions", summary="Versions")
async def article_versions(
    article_id: uuid.UUID, session: TenantSession, subject: Viewer
) -> list[VersionOut] | list[ReaderVersionOut]:
    """Published and earlier versions; drafts and reviews for those who may see them.

    Requesters get reader versions: no status, change or internal notes (WP-060 S2).
    """
    view = await articles.get_article(session, subject, article_id)
    found = await review.list_versions(session, subject, article_id)
    if reader_shaped(subject):
        return [ReaderVersionOut.of(v) for v in found]
    return [VersionOut.of(v, editor=view.can_edit or view.can_approve) for v in found]


class KbFieldChangeOut(BaseModel):
    """One field of one save. Values are codes, IDs, text or ISO dates; the UI labels them.

    Version fields are named `version.<language>.<what>` (e.g. `version.ar.status`).
    """

    field: str
    old: Any = None
    new: Any = None


class KbHistoryEntryOut(BaseModel):
    """One save of an article."""

    version: int
    kind: str = Field(description="history_kind code: created, updated, status, deleted…")
    occurred_at: datetime
    actor_type: Literal["user", "system"]
    actor_id: str | None
    actor_name: str | None
    source: str = Field(description="history_source code: ui, api, system…")
    reason: str | None
    changes: list[KbFieldChangeOut]

    @classmethod
    def of(cls, entry: HistoryEntry, names: dict[str, str]) -> "KbHistoryEntryOut":
        """From a history entry plus resolved actor names."""
        return cls(
            version=entry.version,
            kind=entry.kind,
            occurred_at=entry.occurred_at,
            actor_type="user" if entry.actor_type == "user" else "system",
            actor_id=entry.actor_id,
            actor_name=names.get(entry.actor_id or ""),
            source=entry.source,
            reason=entry.reason,
            changes=[KbFieldChangeOut(field=c.field, old=c.old, new=c.new) for c in entry.changes],
        )


class KbHistoryOut(BaseModel):
    """Saves of one article, newest first."""

    items: list[KbHistoryEntryOut]
    next_cursor: str | None


@router.get("/articles/{article_id}/history", summary="History of an article")
async def article_history(
    article_id: uuid.UUID,
    session: TenantSession,
    subject: Viewer,
    cursor: Annotated[str | None, Query(description="next_cursor of the previous page.")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> KbHistoryOut:
    """Every save, newest first: who, when, from where, what, why (editors and approvers)."""
    before = int(cursor) if cursor and cursor.isdigit() else None
    entries, next_version, names = await review.history(
        session, subject, article_id, before_version=before, limit=limit
    )
    return KbHistoryOut(
        items=[KbHistoryEntryOut.of(entry, names) for entry in entries],
        next_cursor=None if next_version is None else str(next_version),
    )


# --- session 2: the approval count and settings (REQ-KB-086, 090) ---------------------------------


class ApprovalCountOut(BaseModel):
    """A number for a menu badge."""

    count: int


@router.get("/approvals/count", summary="Articles awaiting my approval")
async def approvals_count(session: TenantSession, subject: Viewer) -> ApprovalCountOut:
    """The live count in the Knowledge menu (refreshed by realtime)."""
    return ApprovalCountOut(count=await review.awaiting_count(session, subject))


class KnowledgeSettingsDefaults(BaseModel):
    """What each setting is before anyone changes it (the page's "reset")."""

    prefix: str = ID_PREFIX
    self_approval: bool = False  # D-120 (4)
    requesters_enabled: bool = True
    suggest_on_technician_form: bool = True  # REQ-KB-062 AC3


class KnowledgeSettingsOut(BaseModel):
    """Knowledge settings (REQ-KB-090; prefix and next number, D-120)."""

    prefix: str
    next_number: int = Field(description="The number the next new article gets.")
    self_approval: bool
    requesters_enabled: bool
    suggest_on_technician_form: bool
    version: int
    defaults: KnowledgeSettingsDefaults = Field(default_factory=KnowledgeSettingsDefaults)

    @classmethod
    async def of(cls, session: AsyncSession, found: KbSettings) -> "KnowledgeSettingsOut":
        """From the row and the article counter."""
        return cls(
            prefix=found.prefix,
            next_number=await review.next_article_number(session),
            self_approval=found.self_approval,
            requesters_enabled=found.requesters_enabled,
            suggest_on_technician_form=found.suggest_on_technician_form,
            version=found.version,
        )


class KnowledgeSettingsPatch(BaseModel):
    """Change knowledge settings (If-Match). A new prefix applies to new articles only."""

    model_config = ConfigDict(extra="forbid")

    prefix: str | None = Field(default=None, max_length=6)
    next_number: int | None = Field(default=None, ge=1, le=999_999_999)
    self_approval: bool | None = None
    requesters_enabled: bool | None = None
    suggest_on_technician_form: bool | None = None


@router.get("/settings", summary="Knowledge settings")
async def get_settings(
    session: TenantSession, subject: Viewer, response: Response
) -> KnowledgeSettingsOut:
    """Read by every reader (the screens need self-approval); changed by settings managers."""
    del subject
    found = await articles.settings_row(session)
    set_etag(response, found.version)
    return await KnowledgeSettingsOut.of(session, found)


@router.patch(
    "/settings",
    summary="Change knowledge settings",
    responses=CONFLICT,
    dependencies=[audited("knowledge.settings_changed", object_type="kb_settings")],
)
async def patch_settings(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    body: KnowledgeSettingsPatch,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    response: Response,
) -> KnowledgeSettingsOut:
    """Needs `knowledge.manage_settings`."""
    values = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    found = await review.update_settings(
        session, subject, values, expected_version=version, source=source_of(request)
    )
    set_etag(response, found.version)
    return await KnowledgeSettingsOut.of(session, found)
