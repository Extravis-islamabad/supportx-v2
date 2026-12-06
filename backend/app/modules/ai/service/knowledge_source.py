"""Knowledge articles in the AI index (REQ-AI-059), through the knowledge module's public port.

The port is WP-060 S1's (lane B's #673) plus its index-time additions.

The knowledge module owns its articles and its reader rule; this file only adapts its public
port to the AI index's registries, so the index never reads a knowledge table:

- text: each current published version (one per language) as plain text, through the port's
  index-time `index_versions` and `published_text`. A version that is not the article's
  current published one gives no text, so a withdrawn, deleted or unpublished article's vectors
  go on its next indexing.
- visibility: `visible_article_ids` before ranking and `readable_article_ids` per hit, the
  same rule the knowledge base applies to a reader (audience, rights, plan), plus expiry: an
  expired article stays in the index but is never found, so extending it needs no re-embedding.
- backfill: live articles with a published version and no vector yet, walking the port's
  keyset-paged `index_article_ids`.

Indexing follows the article's workflow events (approved, withdrawn, deleted, restored; see
`on_article_workflow`), with the same switches as incidents: AI on for the tenant, its plan
including AI, and the index feature on.
"""

import uuid
from collections.abc import Mapping, Sequence

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import knowledge
from app.modules.ai.infra.models import AiEmbedding
from app.modules.ai.service.settings import session_tenant
from app.modules.identity_access import Subject

SOURCE_TYPE = "kb_article"  # the knowledge events' aggregate type

# A piece is embedded on its own: long articles are cut at paragraph breaks into pieces of about
# this many characters, and an article gives at most so many pieces per language, so one very
# long article never crowds out the rest of a sweep.
PIECE_CHARS = 1500
MAX_PIECES_PER_LANGUAGE = 20
PAGE = 500  # the port's own cap per call


def pieces_of(title: str, body: str) -> list[str]:
    """The title with the first part of the body, then the rest at paragraph breaks."""
    pieces: list[str] = []
    current = title.strip()
    for paragraph in (p.strip() for p in body.split("\n")):
        if not paragraph:
            continue
        joined = f"{current}\n{paragraph}" if current else paragraph
        if len(joined) <= PIECE_CHARS or not current:
            current = joined[: PIECE_CHARS * 2]  # a single giant paragraph is cut, never lost
            continue
        pieces.append(current)
        if len(pieces) == MAX_PIECES_PER_LANGUAGE:
            return pieces
        current = paragraph[: PIECE_CHARS * 2]
    if current:
        pieces.append(current)
    return pieces[:MAX_PIECES_PER_LANGUAGE]


async def article_texts(
    session: AsyncSession, ids: Sequence[uuid.UUID]
) -> Mapping[uuid.UUID, Sequence[str]]:
    """Each article's current published text, every language's pieces in language order.

    Absent: an article with nothing published now (the index then forgets it).
    """
    found: dict[uuid.UUID, list[str]] = {}
    tenant_id = session_tenant(session)
    for start in range(0, len(ids), PAGE):
        versions = await knowledge.index_versions(session, tenant_id, ids[start : start + PAGE])
        for article_id, published in versions.items():
            pieces: list[str] = []
            for version in published:
                text = await knowledge.published_text(session, article_id, version.version_id)
                if text is not None:
                    pieces.extend(pieces_of(text.title, text.body_plain))
            if pieces:
                found[article_id] = pieces
    return found


async def unindexed_article_ids(session: AsyncSession, limit: int) -> list[uuid.UUID]:
    """Up to `limit` articles with something published and no vector at all, oldest first.

    The port pages by ID; the pages already in the index are skipped here, so a backfill keeps
    moving through a large knowledge base instead of looking at its first page again and again.
    A model change is the re-embed sweep's work, not this one's.
    """
    wanted: list[uuid.UUID] = []
    after: uuid.UUID | None = None
    tenant_id = session_tenant(session)
    while len(wanted) < limit:
        page = await knowledge.index_article_ids(session, tenant_id, after=after, limit=PAGE)
        if not page:
            break
        indexed = set(
            (
                await session.scalars(
                    select(AiEmbedding.source_id)
                    .where(
                        AiEmbedding.source_type == SOURCE_TYPE,
                        AiEmbedding.source_id.in_(page),
                    )
                    .distinct()
                )
            ).all()
        )
        wanted.extend(i for i in page if i not in indexed)
        if len(page) < PAGE:
            break
        after = page[-1]
    return wanted[:limit]


async def may_read_article(session: AsyncSession, subject: Subject, article_id: uuid.UUID) -> bool:
    """Whether the subject may read the article now (the knowledge base's reader rule)."""
    return article_id in await knowledge.readable_article_ids(session, subject, [article_id])


async def readable_by(
    session: AsyncSession, subject: Subject, ids: Sequence[uuid.UUID]
) -> set[uuid.UUID]:
    """The subset of `ids` the subject may read now (the knowledge base's reader rule)."""
    return await knowledge.readable_article_ids(session, subject, ids)


async def visible_article_ids(session: AsyncSession, subject: Subject) -> Select[uuid.UUID]:
    """The articles the subject may read now, composed into the search before ranking."""
    return await knowledge.visible_article_ids(session, subject)
