"""Articles and their drafts (WP-033 session 1).

REQ-KB-001, 002, 005, 006, 008, 012, 013, 020, 021, 033, 034, 035, 049.

- Creating an article creates its first draft (version 1) in the author's language.
- A draft is saved in place, again and again (autosave, If-Match on the draft's version).
- Editing a published article starts a new draft from it; readers keep the published one until
  the new version is approved (session 2), so a published article never goes offline.
- A translation is a draft of another language of the same article (same ID, topic, audience).
- Settings and article types are created on first use (D-041: seed data, editable).
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy import ColumnElement, Subquery, and_, case, false, func, literal, select, union_all
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, FieldError, NotFound, PermissionDenied, ValidationFailed
from app.modules.identity_access import Subject, person_placement
from app.modules.knowledge.domain.knowledge import (
    BUILTIN_TYPES,
    COUNTER_KEY,
    ID_PREFIX,
    KbLanguage,
    RequesterAudience,
    VersionStatus,
    date_problems,
    default_review,
)
from app.modules.knowledge.events import KbArticleSaved
from app.modules.knowledge.infra.models import (
    KbArticle,
    KbArticleVersion,
    KbRecordLink,
    KbSettings,
    KbTopic,
    KbType,
    KbVote,
)
from app.modules.knowledge.service.access import (
    CREATE,
    DELETE,
    VIEW,
    article_audience,
    awaiting_approval,
    drafts_visible,
    is_staff,
    may_approve,
    may_withdraw,
    requester_sees,
    require,
    sees_drafts,
    staff_may_edit,
    staff_sees,
    topic_audience,
    withdrawals_visible,
)
from app.modules.knowledge.service.repos import ArticleRepository, VersionRepository
from app.modules.knowledge.service.search import text_match
from app.modules.knowledge.service.topics import (
    AUDIENCE_FIELDS,
    audience_columns,
    audience_of,
    check_audience,
    get_topic,
)
from app.shared.clock import system_clock
from app.shared.db.display_ids import format_display_id, next_display_number
from app.shared.events import record_event
from app.shared.history import Change, Source, record_changes
from app.shared.richtext import sanitize_html

RECORD_TYPE = "kb_article"
REVIEW_SOON_DAYS = 15  # "review due" includes the next 15 days (REQ-KB-034)
KEYWORD_MAX = 60
OPEN = (VersionStatus.DRAFT, VersionStatus.IN_REVIEW)
POPULAR_DAYS = 90  # "popular": helpful votes and record links of the last 90 days (D-125 Q1)


# --- settings and types (first use) ---------------------------------------------------------------


async def not_own_unless_allowed(
    session: AsyncSession, subject: Subject
) -> list[ColumnElement[bool]]:
    """Versions this subject may decide: never their own while self-approval is off.

    D-120 (4). The approval inbox and its count used to list those too, with only "Send back"
    possible (QA 12-09 P6-04); the article page already blocked approving them.
    """
    if (await settings_row(session)).self_approval:
        return []
    author = func.coalesce(KbArticleVersion.submitted_by, KbArticleVersion.created_by)
    return [author != subject.user_id]


async def settings_row(session: AsyncSession) -> KbSettings:
    """The tenant's knowledge settings, created with the defaults on first use."""
    found: KbSettings | None = await session.scalar(select(KbSettings))
    if found is not None:
        return found
    await session.execute(
        insert(KbSettings).values(tenant_id=_tenant(session)).on_conflict_do_nothing()
    )
    created: KbSettings | None = await session.scalar(select(KbSettings))
    assert created is not None  # noqa: S101 - just inserted in this transaction
    return created


async def article_types(session: AsyncSession) -> Sequence[KbType]:
    """The tenant's article types; built-in ones seeded on first use (file 08 Appendix A).

    Workaround and known issue need problems (Professional, D-044): seeded when problems exist.
    """
    rows = (await session.scalars(select(KbType).order_by(KbType.sort_order, KbType.code))).all()
    if rows:
        return rows
    tenant = _tenant(session)
    for order, kind in enumerate(t for t in BUILTIN_TYPES if not t.needs_problems):
        await session.execute(
            insert(KbType)
            .values(
                tenant_id=tenant,
                code=kind.code,
                review_months=kind.review_months,
                builtin=True,
                sort_order=order,
            )
            .on_conflict_do_nothing()
        )
    return (await session.scalars(select(KbType).order_by(KbType.sort_order, KbType.code))).all()


async def seed_tenant_defaults(session: AsyncSession) -> None:
    """The settings and built-in types (PRT-032: seeded ahead of a read-only preview)."""
    await settings_row(session)
    await article_types(session)


def _tenant(session: AsyncSession) -> uuid.UUID:
    from app.core.database import SESSION_TENANT_KEY  # noqa: PLC0415 - session info key

    context = session.info[SESSION_TENANT_KEY]
    tenant: uuid.UUID = context.tenant_id
    return tenant


# --- views ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ArticleView:
    """An article as one reader sees it: its versions they may see, and what they may do."""

    article: KbArticle
    topic: KbTopic
    published: dict[str, KbArticleVersion]
    drafts: dict[str, KbArticleVersion]
    can_edit: bool
    expired: bool
    review_due: bool
    can_approve: bool = False
    can_withdraw: bool = False
    # Languages whose version in review is this person's own while self-approval is off: the
    # approve step is not offered there (QA6-KB-02: the refusal came only after the click).
    self_approval_blocked: frozenset[str] = frozenset()


def _today() -> date:
    return system_clock.now().date()


async def _versions(session: AsyncSession, article_id: uuid.UUID) -> list[KbArticleVersion]:
    return list(
        (
            await session.scalars(
                select(KbArticleVersion)
                .where(
                    KbArticleVersion.article_id == article_id,
                    KbArticleVersion.deleted_at.is_(None),
                )
                .order_by(KbArticleVersion.language, KbArticleVersion.number)
            )
        ).all()
    )


@dataclass(frozen=True)
class Reader:
    """Where a requester reads from: what `reader_rule` decides on (WP-060 S6, REQ-KB-047).

    Built from a signed-in requester (`reader_of`) or from a chosen audience (the preview), so a
    preview runs the very rule a real requester's request runs and can't drift from it.
    """

    scope: str | None  # their `knowledge.view` scope (`own` for a requester); None: no reading
    group_ids: frozenset[uuid.UUID]
    site_ids: frozenset[uuid.UUID]
    department_id: uuid.UUID | None
    today: date


async def reader_of(session: AsyncSession, subject: Subject) -> Reader:
    """A signed-in requester's reading position: their groups, sites and department, today."""
    placement = await person_placement(session, subject.user_id)
    return Reader(
        scope=subject.broadest_scope(VIEW),
        group_ids=subject.group_ids,
        site_ids=subject.site_ids,
        department_id=placement.department_id,
        today=_today(),
    )


async def reader_rule(session: AsyncSession, reader: Reader) -> ColumnElement[bool]:
    """Which articles a requester may read, as SQL (REQ-KB-045, 048, 090).

    By requester audience, never withdrawn or expired ones, and none while requesters are
    switched off. The one requester rule: real requests and previews both come here.
    """
    if reader.scope is None:
        return false()
    settings = await settings_row(session)
    if not settings.requesters_enabled:
        return false()
    return requester_sees(reader.group_ids, reader.site_ids, reader.department_id, reader.today)


async def reader_predicate(session: AsyncSession, subject: Subject) -> ColumnElement[bool]:
    """Who may read which articles, as SQL: one rule for pages, lists, search and files.

    Staff by technician audience (D-108 (4)); requesters by `reader_rule` from where they are.
    """
    require(subject, VIEW)
    if is_staff(subject):
        return staff_sees(subject)
    return await reader_rule(session, await reader_of(session, subject))


async def _load(
    session: AsyncSession, subject: Subject, article_id: uuid.UUID
) -> tuple[KbArticle, KbTopic]:
    """The article and its topic, if the subject may read it; 404 otherwise."""
    return await _load_where(session, article_id, await reader_predicate(session, subject))


async def _load_where(
    session: AsyncSession, article_id: uuid.UUID, reader: ColumnElement[bool]
) -> tuple[KbArticle, KbTopic]:
    row = (
        await session.execute(
            select(KbArticle, KbTopic)
            .join(
                KbTopic,
                and_(KbTopic.id == KbArticle.topic_id, KbTopic.tenant_id == KbArticle.tenant_id),
            )
            .where(KbArticle.id == article_id, KbArticle.deleted_at.is_(None), reader)
        )
    ).first()
    if row is None:
        raise NotFound(code="kb_article_not_found")
    return row[0], row[1]


async def load_article(session: AsyncSession, subject: Subject, article_id: uuid.UUID) -> KbArticle:
    """The article, if the subject may read it (staff: by technician audience); 404 otherwise."""
    return (await _load(session, subject, article_id))[0]


async def read_as(session: AsyncSession, reader: Reader, article_id: uuid.UUID) -> ArticleView:
    """The article as a requester at `reader` gets it: published versions only (the preview).

    What `get_article` returns a requester: `reader_rule` already leaves out withdrawn and
    expired articles, and a requester never sees drafts.
    """
    article, topic = await _load_where(session, article_id, await reader_rule(session, reader))
    published = {
        v.language: v
        for v in await _versions(session, article.id)
        if v.status == VersionStatus.PUBLISHED
    }
    if not published:
        raise NotFound(code="kb_article_not_found")
    return ArticleView(
        article=article,
        topic=topic,
        published=published,
        drafts={},
        can_edit=False,
        expired=article.expires_on is not None and article.expires_on <= reader.today,
        review_due=article.review_on is not None and article.review_on <= reader.today,
    )


async def get_article(
    session: AsyncSession, subject: Subject, article_id: uuid.UUID
) -> ArticleView:
    """One article: published versions for its audience; drafts only for those who may (D-108)."""
    article, topic = await _load(session, subject, article_id)
    versions = await _versions(session, article.id)
    staff = is_staff(subject)
    # Drafts and versions in review: their author, owners and approvers only (D-108 (1)).
    drafts_ok = staff and sees_drafts(subject, article, topic)
    can_withdraw = staff and may_withdraw(subject, article, topic)
    if article.withdrawn_at is not None and not (drafts_ok or can_withdraw):
        # Readers who had it: "no longer available" (REQ-KB-031); the rest never reach here.
        raise NotFound(code="kb_article_withdrawn")
    published = {v.language: v for v in versions if v.status == VersionStatus.PUBLISHED}
    drafts = {v.language: v for v in versions if v.status in OPEN} if drafts_ok else {}
    if not published and not drafts:
        raise NotFound(code="kb_article_not_found")  # nothing this reader may see yet
    today = _today()
    can_approve = staff and may_approve(subject, article, topic)
    blocked: frozenset[str] = frozenset()
    if can_approve and drafts and not (await settings_row(session)).self_approval:
        blocked = frozenset(
            language
            for language, draft in drafts.items()
            if (draft.submitted_by or draft.created_by) == subject.user_id
        )
    return ArticleView(
        article=article,
        topic=topic,
        published=published,
        drafts=drafts,
        can_edit=staff and staff_may_edit(subject, article, topic),
        expired=article.expires_on is not None and article.expires_on <= today,
        review_due=article.review_on is not None and article.review_on <= today,
        can_approve=can_approve,
        can_withdraw=can_withdraw,
        self_approval_blocked=blocked,
    )


# --- create ---------------------------------------------------------------------------------------


def _keywords(values: Sequence[str]) -> list[str]:
    """Separate tags; a pasted "vpn, remote access" becomes two (REQ-KB-005 AC2)."""
    found: list[str] = []
    for value in values:
        for part in value.split(","):
            word = part.strip()[:KEYWORD_MAX]
            if word and word.lower() not in {f.lower() for f in found}:
                found.append(word)
    return found


def _title(value: str) -> str:
    title = value.strip()
    if not title:
        raise ValidationFailed(
            errors=[
                FieldError(
                    field="body.title",
                    code="title_required",
                    message_key="errors.field.title_required",
                )
            ]
        )
    return title


def _check_dates(
    review_on: date | None, expires_on: date | None, *, review_changed: bool = True
) -> None:
    """Both dates are always compared; a review date already past only matters when set now."""
    for problem in date_problems(review_on, expires_on, _today()):
        if problem == "review_date_past":
            if not review_changed:
                continue
            raise ValidationFailed(
                errors=[
                    FieldError(
                        field="body.review_on",
                        code="review_date_past",
                        message_key="errors.field.review_date_past",
                    )
                ]
            )
        raise ValidationFailed(
            errors=[
                FieldError(
                    field="body.expires_on",
                    code="expiry_before_review",
                    message_key="errors.field.expiry_before_review",
                )
            ]
        )


async def _type(session: AsyncSession, code: str) -> KbType:
    found = next((t for t in await article_types(session) if t.code == code), None)
    if found is None or found.retired_at is not None:
        raise ValidationFailed(
            errors=[
                FieldError(
                    field="body.type_code",
                    code="unknown_article_type",
                    message_key="errors.field.unknown_article_type",
                )
            ]
        )
    return found


def _own_audience(values: Mapping[str, Any], topic: KbTopic) -> dict[str, Any]:
    """The article's own audience, narrower than its topic's, or none (REQ-KB-044 AC3)."""
    if not values.get("own_audience"):
        return {"own_audience": False}
    audience = audience_of(values)
    check_audience(audience)
    if audience.within(topic_audience(topic)):
        raise ValidationFailed(
            errors=[
                FieldError(
                    field="body.tech_groups",
                    code="wider_than_topic",
                    message_key="errors.field.wider_than_topic",
                )
            ]
        )
    return {"own_audience": True, **audience_columns(audience)}


def _draft_snapshot(version: KbArticleVersion) -> dict[str, Any]:
    return {
        "title": version.title,
        "body_html": version.body_html,
        "keywords": list(version.keywords),
        "internal_note": version.internal_note,
        "change_note": version.change_note,
    }


async def create_article(
    session: AsyncSession,
    subject: Subject,
    values: Mapping[str, Any],
    *,
    source: Source,
) -> ArticleView:
    """A new article and its first draft (REQ-KB-001, 012); its owner is its author (KB-033)."""
    require(subject, CREATE)
    topic = await get_topic(session, subject, values["topic_id"])
    kind = await _type(session, values["type_code"])
    review_on = values.get("review_on") or default_review(_today(), kind.review_months)
    expires_on = values.get("expires_on")
    _check_dates(review_on, expires_on)
    settings = await settings_row(session)
    language = KbLanguage(values.get("language", "en"))
    article = KbArticle(
        display_id=format_display_id(
            settings.prefix or ID_PREFIX, await next_display_number(session, COUNTER_KEY)
        ),
        topic_id=topic.id,
        type_code=kind.code,
        owner_id=subject.user_id,
        default_language=language.value,
        review_on=review_on,
        expires_on=expires_on,
        **_own_audience(values, topic),
    )
    await ArticleRepository(session).add(article)
    draft = KbArticleVersion(
        article_id=article.id,
        language=language.value,
        number=1,
        status=VersionStatus.DRAFT.value,
        title=_title(values["title"]),
        body_html=sanitize_html(values.get("body_html") or ""),
        keywords=_keywords(values.get("keywords") or ()),
        internal_note=(values.get("internal_note") or "").strip() or None,
    )
    await VersionRepository(session).add(draft)
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=article.id,
        version=article.version,
        kind="created",
        changes=[
            Change("topic_id", None, str(topic.id)),
            Change("type_code", None, kind.code),
            Change("review_on", None, review_on.isoformat()),
            *[Change(k, None, v) for k, v in _draft_snapshot(draft).items() if k != "body_html"],
        ],
        source=source,
    )
    await saved_event(session, article, draft.language, created=True, changed=[])
    await session.flush()
    return await get_article(session, subject, article.id)


async def saved_event(
    session: AsyncSession,
    article: KbArticle,
    language: str | None,
    *,
    created: bool,
    changed: list[str],
) -> None:
    """The outbox event of a change to the article or one of its drafts (ids and names only)."""
    await record_event(
        session,
        KbArticleSaved(
            article_id=article.id,
            topic_id=article.topic_id,
            owner_id=article.owner_id,
            language=language,
            created=created,
            changed_fields=changed,
        ),
        aggregate_id=article.id,
        aggregate_version=article.version,
    )


# --- change the article ---------------------------------------------------------------------------


async def _editable(session: AsyncSession, subject: Subject, article_id: uuid.UUID) -> ArticleView:
    view = await get_article(session, subject, article_id)
    if not view.can_edit:
        raise PermissionDenied(code="kb_article_not_editable")
    return view


def _article_snapshot(article: KbArticle) -> dict[str, Any]:
    return {
        "topic_id": str(article.topic_id),
        "type_code": article.type_code,
        "owner_id": str(article.owner_id),
        "review_on": article.review_on.isoformat() if article.review_on else None,
        "expires_on": article.expires_on.isoformat() if article.expires_on else None,
        "own_audience": article.own_audience,
        "featured": article.featured,
        **{
            k: sorted(str(v) for v in getattr(article, k))
            if isinstance(getattr(article, k), list)
            else getattr(article, k)
            for k in AUDIENCE_FIELDS
        },
    }


async def update_article(  # noqa: PLR0913 - the change, explicit
    session: AsyncSession,
    subject: Subject,
    article_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    expected_version: int,
    source: Source,
) -> ArticleView:
    """Topic, type, owner, featured, own audience, review and expiry dates (the fields given)."""
    view = await _editable(session, subject, article_id)
    article, topic = view.article, view.topic
    columns: dict[str, Any] = {}
    if "topic_id" in values and values["topic_id"] != article.topic_id:
        topic = await get_topic(session, subject, values["topic_id"])
        columns["topic_id"] = topic.id
    if "type_code" in values:
        columns["type_code"] = (await _type(session, values["type_code"])).code
    if "owner_id" in values:
        columns["owner_id"] = values["owner_id"]
    if values.get("featured") is not None:
        columns["featured"] = bool(values["featured"])
    if "own_audience" in values or any(k in values for k in AUDIENCE_FIELDS):
        current = {k: getattr(article, k) for k in ("own_audience", *AUDIENCE_FIELDS)}
        columns |= _own_audience({**current, **values}, topic)
    review_on = values.get("review_on", article.review_on)
    expires_on = values.get("expires_on", article.expires_on)
    if "review_on" in values or "expires_on" in values:
        _check_dates(review_on, expires_on, review_changed="review_on" in values)
        columns |= {"review_on": review_on, "expires_on": expires_on}
    columns = {k: v for k, v in columns.items() if getattr(article, k) != v}
    if not columns:
        if article.version != expected_version:
            raise Conflict(
                code="version_conflict",
                params={"expected_version": expected_version, "current_version": article.version},
            )
        return view
    before = _article_snapshot(article)
    updated = await ArticleRepository(session).update(
        article.id, expected_version=expected_version, changes=columns
    )
    after = _article_snapshot(updated)
    changes = [Change(k, before[k], v) for k, v in after.items() if before[k] != v]
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=updated.id,
        version=updated.version,
        kind="updated",
        changes=changes,
        source=source,
    )
    await saved_event(session, updated, None, created=False, changed=[c.field for c in changes])
    return await get_article(session, subject, updated.id)


async def save_draft(  # noqa: PLR0913 - the change, explicit
    session: AsyncSession,
    subject: Subject,
    article_id: uuid.UUID,
    language: str,
    values: Mapping[str, Any],
    *,
    expected_version: int,
    source: Source,
) -> KbArticleVersion:
    """Autosave of a draft in place (REQ-KB-013): title, body, keywords and notes.

    `expected_version` is the draft's own version (If-Match). A version in review is no longer
    a draft: changing it needs it back from the approver (session 2).
    """
    view = await _editable(session, subject, article_id)
    draft = view.drafts.get(language)
    if draft is None:
        raise NotFound(code="kb_draft_not_found")
    if draft.status != VersionStatus.DRAFT:
        raise Conflict(code="kb_draft_in_review")
    columns: dict[str, Any] = {}
    if "title" in values:
        columns["title"] = _title(values["title"])
    if "body_html" in values:
        columns["body_html"] = sanitize_html(values["body_html"] or "")
    if "keywords" in values:
        columns["keywords"] = _keywords(values["keywords"] or ())
    for name in ("internal_note", "change_note"):
        if name in values:
            columns[name] = (values[name] or "").strip() or None
    columns = {k: v for k, v in columns.items() if getattr(draft, k) != v}
    if not columns:
        return draft
    before = _draft_snapshot(draft)
    saved = await VersionRepository(session).update(
        draft.id, expected_version=expected_version, changes=columns
    )
    after = _draft_snapshot(saved)
    changes = [Change(k, before[k], v) for k, v in after.items() if before[k] != v]
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=view.article.id,
        version=view.article.version,
        kind="updated",
        # The body's text is in the version itself; history names the change, not the HTML.
        changes=[c if c.field != "body_html" else Change("body_html", None, None) for c in changes],
        source=source,
    )
    await saved_event(
        session, view.article, language, created=False, changed=[c.field for c in changes]
    )
    return saved


async def new_draft(
    session: AsyncSession,
    subject: Subject,
    article_id: uuid.UUID,
    language: str,
    *,
    source: Source,
) -> KbArticleVersion:
    """A new draft: from the published version of `language` (REQ-KB-021), or a translation.

    A translation starts from the default language's latest text, to be translated (REQ-KB-049).
    One open draft per language: asking again returns 409 with the existing one.
    """
    view = await _editable(session, subject, article_id)
    lang = KbLanguage(language).value
    if lang in view.drafts:
        raise Conflict(code="kb_draft_exists", params={"language": lang})
    versions = await _versions(session, view.article.id)
    base = view.published.get(lang) or view.published.get(view.article.default_language)
    if base is None:
        own = [v for v in versions if v.language == view.article.default_language]
        base = own[-1] if own else None
    if base is None:
        raise NotFound(code="kb_draft_not_found")
    number = max((v.number for v in versions if v.language == lang), default=0) + 1
    draft = KbArticleVersion(
        article_id=view.article.id,
        language=lang,
        number=number,
        status=VersionStatus.DRAFT.value,
        title=base.title,
        body_html=base.body_html,
        keywords=list(base.keywords),
        internal_note=base.internal_note if base.language == lang else None,
    )
    await VersionRepository(session).add(draft)
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=view.article.id,
        version=view.article.version,
        kind="updated",
        changes=[Change("draft", None, f"{lang}:{number}")],
        source=source,
    )
    await saved_event(session, view.article, lang, created=False, changed=["draft"])
    return draft


# --- lists ----------------------------------------------------------------------------------------


def _view_filters(view: str, subject: Subject, today: date) -> list[ColumnElement[bool]]:
    """The conditions a list view adds to the reader's audience."""
    live = KbArticle.withdrawn_at.is_(None)
    soon = today + timedelta(days=REVIEW_SOON_DAYS)
    filters: dict[str, list[ColumnElement[bool]]] = {
        "published": [live],
        "review_due": [live, KbArticle.review_on <= soon],
        "due_today": [live, KbArticle.review_on == today],
        "overdue": [live, KbArticle.review_on < today],
        "withdrawn": [KbArticle.withdrawn_at.is_not(None), withdrawals_visible(subject)],
        "expired": [live, KbArticle.expires_on <= today],
        "my_drafts": [drafts_visible(subject)],
        "in_review": [drafts_visible(subject)],
        "awaiting_approval": [awaiting_approval(subject)],
    }
    return filters.get(view, [])


@dataclass(frozen=True)
class ArticleRow:
    """One line of a list: the article, and the version shown for it.

    In the reader's language when there is one, else its default language.
    """

    article: KbArticle
    version: KbArticleVersion


async def list_articles(  # noqa: PLR0913 - the list's filters, explicit
    session: AsyncSession,
    subject: Subject | Reader,
    *,
    view: str,
    language: str,
    topic_id: uuid.UUID | None = None,
    query: str | None = None,
    limit: int = 50,
    type_code: str | None = None,
    owner_id: uuid.UUID | None = None,
    only_language: str | None = None,
    any_word: bool = False,
    audience: str | None = None,
    updated_from: date | None = None,
    updated_to: date | None = None,
    featured: bool | None = None,
    order: str = "recent",
    within: ColumnElement[bool] | None = None,
) -> list[ArticleRow]:
    """Articles of one view (REQ-KB-013, 077), in the reader's audience; searchable (WP-027).

    `published`: what readers see (never withdrawn); `my_drafts` and `in_review`: open versions
    the subject may work on (D-108 (1)); `awaiting_approval`: versions in review this subject
    may decide (REQ-KB-027); `review_due`: published, review within 15 days (REQ-KB-034);
    `expired`: past their expiry (REQ-KB-035); `trash`: deleted articles (REQ-KB-079);
    `due_today` and `overdue`: review date today or past; `withdrawn`: off the reader paths, for
    those who may withdraw or edit them (REQ-KB-031, 077). Filters: type, owner, and
    `only_language` (versions in that language only; `language` merely prefers it).
    Requesters have the `published` view only.

    Search (REQ-KB-053): every word must match (`any_word` for suggestions: any word, ranked by
    how many). `audience`: `requesters` (some requesters may read it) or `staff_only`; updated
    between two dates; `featured`. `order`: `recent` or `popular` (D-125 Q1: only articles with
    helpful votes or record links in the last 90 days, the most first).

    A `Reader` (the preview, WP-060 S6) lists as a requester there: `reader_rule`, `published`.
    `within` narrows further (the preview: what the previewer may see as staff, lane C's #687).
    """
    if isinstance(subject, Reader):
        if view != "published":
            return []
        reader = await reader_rule(session, subject)
        # `_view_filters`' "published" (it needs a subject for the staff views)
        view_filters: list[ColumnElement[bool]] = [KbArticle.withdrawn_at.is_(None)]
    else:
        reader = await reader_predicate(session, subject)
        staff = is_staff(subject)
        if (not staff and view != "published") or (view == "trash" and not subject.holds(DELETE)):
            return []
        view_filters = _view_filters(view, subject, _today())
        if view == "awaiting_approval":
            view_filters += await not_own_unless_allowed(session, subject)
    statuses = {
        "my_drafts": [s.value for s in OPEN],
        "in_review": [VersionStatus.IN_REVIEW.value],
        "awaiting_approval": [VersionStatus.IN_REVIEW.value],
        "trash": [VersionStatus.PUBLISHED.value, *(s.value for s in OPEN)],
    }.get(view, [VersionStatus.PUBLISHED.value])
    deleted = (
        KbArticle.deleted_at.is_not(None) if view == "trash" else KbArticle.deleted_at.is_(None)
    )
    statement = (
        select(KbArticle, KbArticleVersion)
        .join(
            KbTopic,
            and_(KbTopic.id == KbArticle.topic_id, KbTopic.tenant_id == KbArticle.tenant_id),
        )
        .join(
            KbArticleVersion,
            and_(
                KbArticleVersion.article_id == KbArticle.id,
                KbArticleVersion.tenant_id == KbArticle.tenant_id,
                KbArticleVersion.deleted_at.is_(None),
                KbArticleVersion.status.in_(statuses),
            ),
        )
        .where(deleted, reader)
    )
    if within is not None:
        statement = statement.where(within)
    statement = statement.where(*view_filters)
    statement = statement.where(
        *_narrowing(
            ListFilters(
                topic_id=topic_id,
                type_code=type_code,
                owner_id=owner_id,
                only_language=only_language,
                audience=audience,
                updated_from=updated_from,
                updated_to=updated_to,
                featured=featured,
            )
        )
    )
    ordering: list[Any] = [KbArticle.updated_at.desc(), KbArticle.id]
    if order == "popular":
        score = _popularity()
        statement = statement.join(score, score.c.article_id == KbArticle.id)
        ordering = [score.c.score.desc(), *ordering]
    if query:
        found = await text_match(session, query, any_word=any_word)
        if found is not None:
            statement = statement.where(found.predicate)
            ordering = [found.rank.desc(), *ordering]
    rows = (await session.execute(statement.order_by(*ordering).limit(limit * 2))).all()
    return _rows_shown(rows, view=view, language=language, limit=limit)


def _rows_shown(rows: Sequence[Any], *, view: str, language: str, limit: int) -> list[ArticleRow]:
    """One row per article, in the preferred language when it has one.

    The approval inbox lists each language version waiting: each is its own decision (QA 12-09
    P6-04: an article's Arabic version in review was folded into its English one).
    """
    if view == "awaiting_approval":
        return [ArticleRow(article, version) for article, version in rows][:limit]
    chosen: dict[uuid.UUID, ArticleRow] = {}
    for article, version in rows:
        current = chosen.get(article.id)
        if current is None or (
            version.language == language and current.version.language != language
        ):
            chosen[article.id] = ArticleRow(article, version)
    return list(chosen.values())[:limit]


@dataclass(frozen=True)
class ListFilters:
    """The optional filters of a list (each None: not filtered)."""

    topic_id: uuid.UUID | None = None
    type_code: str | None = None
    owner_id: uuid.UUID | None = None
    only_language: str | None = None
    audience: str | None = None
    updated_from: date | None = None
    updated_to: date | None = None
    featured: bool | None = None


def _narrowing(given: ListFilters) -> list[ColumnElement[bool]]:
    """The conditions of the filters given."""
    requesters = case(
        (KbArticle.own_audience.is_(True), KbArticle.requesters), else_=KbTopic.requesters
    )
    staff_only = requesters == RequesterAudience.NONE.value
    updated = func.date(KbArticle.updated_at)
    # Built only for the filters given: comparing a column with None is an error in SQLAlchemy.
    conditions: list[ColumnElement[bool]] = []
    if given.topic_id is not None:
        conditions.append(KbArticle.topic_id == given.topic_id)
    if given.type_code is not None:
        conditions.append(KbArticle.type_code == given.type_code)
    if given.owner_id is not None:
        conditions.append(KbArticle.owner_id == given.owner_id)
    if given.only_language is not None:
        conditions.append(KbArticleVersion.language == given.only_language)
    if given.audience is not None:
        conditions.append(staff_only if given.audience == "staff_only" else ~staff_only)
    if given.updated_from is not None:
        conditions.append(updated >= given.updated_from)
    if given.updated_to is not None:
        conditions.append(updated <= given.updated_to)
    if given.featured is not None:
        conditions.append(KbArticle.featured.is_(given.featured))
    return conditions


def _popularity() -> Subquery:
    """Per article: helpful votes plus live record links of the last 90 days (D-125 Q1)."""
    since = func.now() - timedelta(days=POPULAR_DAYS)
    votes = select(KbVote.article_id.label("article_id"), literal(1).label("point")).where(
        KbVote.helpful.is_(True), KbVote.updated_at >= since
    )
    links = select(KbRecordLink.article_id, literal(1)).where(
        KbRecordLink.deleted_at.is_(None), KbRecordLink.created_at >= since
    )
    points = union_all(votes, links).subquery()
    return (
        select(points.c.article_id, func.sum(points.c.point).label("score"))
        .group_by(points.c.article_id)
        .subquery()
    )


def audience_text(view: ArticleView) -> dict[str, Any]:
    """The article's effective audience, for the screen to put in words (REQ-KB-045, 078)."""
    audience = article_audience(view.article, view.topic)
    return {
        "inherited": not view.article.own_audience,
        "tech_all": audience.tech_all,
        "tech_groups": sorted(str(g) for g in audience.tech_groups),
        "requesters": audience.requesters.value,
        "req_groups": sorted(str(g) for g in audience.req_groups),
        "req_sites": sorted(str(g) for g in audience.req_sites),
        "req_departments": sorted(str(g) for g in audience.req_departments),
    }
