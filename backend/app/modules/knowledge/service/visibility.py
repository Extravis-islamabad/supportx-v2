"""The knowledge visibility port: which articles a subject may read (WP-060 S1).

For other modules that hold knowledge article IDs of their own (AI retrieval and citations,
WP-059b) and must never show one the subject could not open in the knowledge base.

- `visible_article_ids`: a SELECT of the IDs, to compose into the caller's own query
  (`column.in_(...)`); never a materialised list, so it scales with the knowledge base.
- `readable_article_ids`: the readable subset of a few IDs (citation checks), at most 500.
- `published_versions`: for readable articles among a few IDs, every published version (one
  per language), at most 500 article IDs.
- `published_text`: index-time only, no subject: the title and plain text of an article's
  current published version, for the AI worker's embeddings.
- `index_versions` / `index_article_ids`: index-time only, no subject, the tenant named: current
  published versions for a few IDs, and keyset pages of live published IDs for a backfill.

Both are built on `reader_predicate`, the one rule the knowledge API uses for pages, lists,
search and files, so the port cannot drift from what a reader sees in the knowledge base. On
top of it, the port keeps only what the API's `published` list shows (not deleted, not
withdrawn, with a published version) and drops expired articles for everyone, staff included
(WP-060 plan Q1: staff still see expired articles in the knowledge base, marked, but AI answers
must not cite them).

No right, no results: a subject without `knowledge.view`, or a tenant whose plan has no
knowledge (the entitlement interface, CLAUDE.md rule f), gets an empty SELECT or an empty set,
never an error, so a caller can always compose the port.
"""

import uuid
from collections.abc import Collection
from dataclasses import dataclass

from sqlalchemy import Select, and_, exists, false, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import FieldError, ValidationFailed
from app.modules.identity_access import Subject
from app.modules.knowledge.domain.knowledge import VersionStatus
from app.modules.knowledge.domain.personal_data import plain_text
from app.modules.knowledge.infra.models import KbArticle, KbArticleVersion, KbTopic
from app.modules.knowledge.service.access import VIEW
from app.modules.knowledge.service.articles import reader_predicate
from app.modules.licensing import Feature, has_feature
from app.shared.clock import system_clock

MAX_READABLE_IDS = 500  # citation checks name a handful; more is a caller's bug


def _none() -> Select[uuid.UUID]:
    """The empty SELECT: composes like the real one, matches nothing."""
    return select(KbArticle.id).where(false())


async def _may_read(subject: Subject) -> bool:
    """`knowledge.view` held, and the tenant's plan includes knowledge."""
    return subject.holds(VIEW) and await has_feature(subject.tenant_id, Feature.KNOWLEDGE)


async def visible_article_ids(session: AsyncSession, subject: Subject) -> Select[uuid.UUID]:
    """A SELECT of the IDs of the articles `subject` may read now, for composing.

    The tenant comes from the session (RLS); the subject's own tenant is named too, so a subject
    of another tenant than the session's matches nothing.
    """
    if not await _may_read(subject):
        return _none()
    return await _visible(session, subject)


async def _visible(session: AsyncSession, subject: Subject) -> Select[uuid.UUID]:
    """The SELECT itself, for a subject already known to hold the right and the feature."""
    today = system_clock.now().date()
    published = exists(
        select(KbArticleVersion.id).where(
            KbArticleVersion.article_id == KbArticle.id,
            KbArticleVersion.tenant_id == KbArticle.tenant_id,
            KbArticleVersion.deleted_at.is_(None),
            KbArticleVersion.status == VersionStatus.PUBLISHED.value,
        )
    )
    return (
        select(KbArticle.id)
        .join(
            KbTopic,
            and_(KbTopic.id == KbArticle.topic_id, KbTopic.tenant_id == KbArticle.tenant_id),
        )
        .where(
            KbArticle.tenant_id == subject.tenant_id,
            KbArticle.deleted_at.is_(None),
            KbArticle.withdrawn_at.is_(None),
            # Expired for everyone here, staff too (plan Q1); the API keeps them for staff.
            or_(KbArticle.expires_on.is_(None), KbArticle.expires_on > today),
            published,
            await reader_predicate(session, subject),
        )
    )


def _check_count(ids: Collection[uuid.UUID]) -> None:
    if len(ids) > MAX_READABLE_IDS:
        raise ValidationFailed(
            errors=[
                FieldError(
                    field="article_ids",
                    code="too_many_values",
                    message_key="errors.field.too_many_values",
                    params={"max": MAX_READABLE_IDS},
                )
            ]
        )


async def readable_article_ids(
    session: AsyncSession, subject: Subject, ids: Collection[uuid.UUID]
) -> set[uuid.UUID]:
    """The subset of `ids` that `subject` may read now (citation checks).

    More than 500 distinct IDs is refused (422 `too_many_values`), whatever the subject's
    rights; an unknown, unreadable or other tenant's ID is simply left out.
    """
    wanted = set(ids)
    _check_count(wanted)
    if not wanted or not await _may_read(subject):
        return set()
    statement = (await _visible(session, subject)).where(KbArticle.id.in_(wanted))
    return set((await session.scalars(statement)).all())


@dataclass(frozen=True)
class PublishedVersion:
    """The published version a reader gets for an article (WP-060 S1, for lane C's citations)."""

    version_id: uuid.UUID
    language: str


async def published_versions(
    session: AsyncSession, subject: Subject, ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, list[PublishedVersion]]:
    """For each article of `ids` that `subject` may read now, every published version.

    One per language (uq_kb_versions_published), ordered by language code: an article published
    in English and Arabic gives both, so each is indexed in its own language. Same visibility
    and the same 500 cap (on article IDs) as `readable_article_ids`; unreadable IDs are left out.
    """
    wanted = set(ids)
    _check_count(wanted)
    if not wanted or not await _may_read(subject):
        return {}
    readable = (await _visible(session, subject)).where(KbArticle.id.in_(wanted))
    rows = (
        await session.execute(
            select(KbArticleVersion.article_id, KbArticleVersion.id, KbArticleVersion.language)
            .where(
                KbArticleVersion.article_id.in_(readable.scalar_subquery()),
                KbArticleVersion.deleted_at.is_(None),
                KbArticleVersion.status == VersionStatus.PUBLISHED.value,
            )
            .order_by(KbArticleVersion.article_id, KbArticleVersion.language)
        )
    ).all()
    found: dict[uuid.UUID, list[PublishedVersion]] = {}
    for article_id, version_id, language in rows:
        found.setdefault(article_id, []).append(
            PublishedVersion(version_id=version_id, language=language)
        )
    return found


@dataclass(frozen=True)
class PublishedText:
    """An article version's title and body as plain text, for an embedding."""

    title: str
    body_plain: str


async def published_text(
    session: AsyncSession, article_id: uuid.UUID, version_id: uuid.UUID
) -> PublishedText | None:
    """The title and plain text of `version_id`, if it is `article_id`'s current published one.

    Index-time only (the AI worker builds embeddings with it, under the tenant session, with no
    subject). Never show its result to a person without the visibility Select
    (`visible_article_ids` / `readable_article_ids`), which applies the audience, the rights and
    expiry this function does not.

    None for a draft, a version in review, a rejected or superseded (older) version, a withdrawn
    or deleted article, or another tenant's article (RLS).
    """
    row = (
        await session.execute(
            select(KbArticleVersion.title, KbArticleVersion.body_html)
            .join(
                KbArticle,
                and_(
                    KbArticle.id == KbArticleVersion.article_id,
                    KbArticle.tenant_id == KbArticleVersion.tenant_id,
                ),
            )
            .where(
                KbArticleVersion.id == version_id,
                KbArticleVersion.article_id == article_id,
                KbArticleVersion.deleted_at.is_(None),
                KbArticleVersion.status == VersionStatus.PUBLISHED.value,
                KbArticle.deleted_at.is_(None),
                KbArticle.withdrawn_at.is_(None),
            )
        )
    ).first()
    if row is None:
        return None
    title, body_html = row
    # The stored body is already sanitised (nh3, on save); the module's own text helper reads it.
    return PublishedText(title=title, body_plain=" ".join(plain_text(body_html).split()))


# --- index time (WP-059b's AI source; lane C, 2026-12-02) ---------------------------------------
#
# Subject-less, like `published_text`: the AI worker re-embeds and backfills from IDs alone, under
# the tenant session. They name the tenant as well as relying on RLS, so a call from a context
# without RLS (a definer, a maintenance job) still reads one tenant only. Never show their result
# to a person without the visibility Select (`visible_article_ids` / `readable_article_ids`): they
# apply no audience, rights or expiry.

MAX_INDEX_PAGE = 500


def _live_published(tenant_id: uuid.UUID) -> Select[uuid.UUID]:
    """Live articles (not deleted, not withdrawn) of the tenant with a published version."""
    return select(KbArticle.id).where(
        KbArticle.tenant_id == tenant_id,
        KbArticle.deleted_at.is_(None),
        KbArticle.withdrawn_at.is_(None),
        exists().where(
            KbArticleVersion.tenant_id == KbArticle.tenant_id,
            KbArticleVersion.article_id == KbArticle.id,
            KbArticleVersion.deleted_at.is_(None),
            KbArticleVersion.status == VersionStatus.PUBLISHED.value,
        ),
    )


async def index_versions(
    session: AsyncSession, tenant_id: uuid.UUID, ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, list[PublishedVersion]]:
    """Index time: each live article's current published version per language (no subject).

    For the AI worker's re-embedding. At most 500 distinct IDs (422 `too_many_values`); an article
    that is deleted, withdrawn, unpublished or another tenant's is absent. Expiry is not applied:
    search drops expired articles through `visible_article_ids`.
    """
    wanted = set(ids)
    _check_count(wanted)
    if not wanted:
        return {}
    live = _live_published(tenant_id).where(KbArticle.id.in_(wanted))
    rows = (
        await session.execute(
            select(KbArticleVersion.article_id, KbArticleVersion.id, KbArticleVersion.language)
            .where(
                KbArticleVersion.tenant_id == tenant_id,
                KbArticleVersion.article_id.in_(live.scalar_subquery()),
                KbArticleVersion.deleted_at.is_(None),
                KbArticleVersion.status == VersionStatus.PUBLISHED.value,
            )
            .order_by(KbArticleVersion.article_id, KbArticleVersion.language)
        )
    ).all()
    found: dict[uuid.UUID, list[PublishedVersion]] = {}
    for article_id, version_id, language in rows:
        found.setdefault(article_id, []).append(
            PublishedVersion(version_id=version_id, language=language)
        )
    return found


async def index_article_ids(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    after: uuid.UUID | None = None,
    limit: int = MAX_INDEX_PAGE,
) -> list[uuid.UUID]:
    """Index time: a page of live, published article IDs for a backfill (no subject).

    Ordered by ID (UUIDv7, so roughly by creation) and keyset-paged: pass the last ID back as
    `after` until a page comes back shorter than `limit`. `limit` is 1 to 500.
    """
    if not 1 <= limit <= MAX_INDEX_PAGE:
        # A caller's bug (no person can reach this), so a plain error, not a labelled problem.
        message = f"limit must be 1 to {MAX_INDEX_PAGE}, got {limit}"
        raise ValueError(message)
    statement = _live_published(tenant_id)
    if after is not None:
        statement = statement.where(KbArticle.id > after)
    rows = await session.scalars(statement.order_by(KbArticle.id).limit(limit))
    return list(rows.all())
