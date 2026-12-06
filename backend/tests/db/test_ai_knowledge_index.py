"""Knowledge articles in the AI index (REQ-AI-059), through the knowledge port (#673, #678).

- An approved article is embedded from its current published text, one set of pieces per
  language; a withdrawn or deleted one is forgotten.
- Search ranks only what the reader may read now: a requester never finds an article whose
  audience leaves them out, and nobody finds an expired one, though it stays indexed.
- The backfill walks the port's keyset pages, so articles beyond the first page are reached.
- Nothing here reaches another tenant.

The incident world of test_incidents_api.py; the fake provider (no model on CI).
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.core.tenancy import TenantContext
from app.modules.ai.infra.models import AiEmbedding
from app.modules.ai.service import knowledge_source
from app.modules.ai.service.embeddings import Embeddings, backfill
from app.modules.ai.service.knowledge_source import SOURCE_TYPE, article_texts
from app.modules.ai.service.providers import FakeProvider
from app.modules.identity_access import subject_for
from tests.db import test_incidents_api
from tests.db.test_incidents_api import Org, World
from tests.db.test_knowledge_api import _match, _topic
from tests.db.test_knowledge_visibility import _published

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused


async def _index(world: World, org: Org, article_id: uuid.UUID) -> int:
    """Index one article as the consumer would; how many vectors it now has."""
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        texts = await article_texts(session, [article_id])
        service = Embeddings(FakeProvider())
        pieces = texts.get(article_id)
        if pieces is None:
            await service.remove(session, source_type=SOURCE_TYPE, source_id=article_id)
        else:
            await service.index(
                session, source_type=SOURCE_TYPE, source_id=article_id, pieces=pieces
            )
        return int(
            await session.scalar(
                select(func.count())
                .select_from(AiEmbedding)
                .where(AiEmbedding.source_type == SOURCE_TYPE, AiEmbedding.source_id == article_id)
            )
            or 0
        )


async def _found(world: World, org: Org, user: uuid.UUID, query: str) -> set[uuid.UUID]:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant, user)) as session:
        subject = await subject_for(session, org.tenant, user)
        hits = await Embeddings(FakeProvider()).search(
            session, subject, source_type=SOURCE_TYPE, query=query, limit=20
        )
    return {h.source_id for h in hits}


async def test_an_approved_article_is_indexed_and_a_withdrawn_one_forgotten(world: World) -> None:
    a = world.a
    topic = await _topic(world, a, requesters="all")
    article = await _published(world, a, a.tech_a, topic)
    article_id = uuid.UUID(article["id"])
    assert await _index(world, a, article_id) >= 1
    withdrawn = await world.call(
        "POST",
        f"/knowledge/articles/{article['id']}/withdraw",
        a,
        a.admin,
        json={"reason": "Replaced"},
        headers=_match(article["version"]),
    )
    assert withdrawn.status_code == 200, withdrawn.text
    assert await _index(world, a, article_id) == 0


async def test_search_ranks_only_what_the_reader_may_read_and_never_expired(world: World) -> None:
    a = world.a
    staff_only = await _published(world, a, a.tech_a, await _topic(world, a, "Internal"))
    everyone = await _published(world, a, a.tech_a, await _topic(world, a, requesters="all"))
    expired = await _published(world, a, a.tech_a, await _topic(world, a, requesters="all"))
    for row in (staff_only, everyone, expired):
        assert await _index(world, a, uuid.UUID(row["id"])) >= 1
    yesterday = datetime.now(UTC).date() - timedelta(days=1)
    await world.sql(
        "UPDATE kb_articles SET review_on = NULL, expires_on = $1 WHERE id = $2",
        yesterday,
        uuid.UUID(expired["id"]),
    )
    query = "Reset your VPN token"
    staff = await _found(world, a, a.admin, query)
    requester = await _found(world, a, a.requester, query)
    assert uuid.UUID(everyone["id"]) in staff
    assert uuid.UUID(staff_only["id"]) in staff
    assert uuid.UUID(everyone["id"]) in requester
    assert uuid.UUID(staff_only["id"]) not in requester
    assert uuid.UUID(expired["id"]) not in staff | requester  # still indexed, never found


async def test_backfill_reaches_past_the_first_page_and_stays_in_the_tenant(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    a, b = world.a, world.b
    monkeypatch.setattr(knowledge_source, "PAGE", 1)  # one article per port page
    topic = await _topic(world, a, requesters="all")
    made = [uuid.UUID((await _published(world, a, a.tech_a, topic))["id"]) for _ in range(3)]
    theirs = uuid.UUID(
        (await _published(world, b, b.tech_a, await _topic(world, b, requesters="all")))["id"]
    )
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        done = await backfill(Embeddings(FakeProvider()), session, limit=50)
        indexed = set(
            await session.scalars(
                select(AiEmbedding.source_id).where(AiEmbedding.source_type == SOURCE_TYPE)
            )
        )
    assert done >= len(made)
    assert set(made) <= indexed
    assert theirs not in indexed


async def test_the_sweep_backfills_an_article_published_before_it_was_indexed(
    world: World,
) -> None:
    """The shared stack's gap (2026-12-03): articles that existed before the index, or were seeded
    or imported without an event, were never indexed, as the worker never knew the source."""
    from app.modules import ai  # noqa: PLC0415 - the import-time registration under test
    from app.modules.ai.service import embeddings  # noqa: PLC0415

    a = world.a
    article = await _published(world, a, a.tech_a, await _topic(world, a, requesters="all"))
    article_id = uuid.UUID(article["id"])
    await world.sql(
        "DELETE FROM ai_embeddings WHERE tenant_id = $1 AND source_id = $2", a.tenant, article_id
    )
    embeddings.unregister_embedding_source(SOURCE_TYPE)  # as the worker was: no API startup
    ai._register_knowledge()  # noqa: SLF001 - what importing the module does
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        done = await backfill(Embeddings(FakeProvider()), session, limit=500)
    assert done >= 1
    (row,) = await world.sql(
        "SELECT count(*) AS n FROM ai_embeddings WHERE tenant_id = $1 AND source_id = $2",
        a.tenant,
        article_id,
    )
    assert row["n"] >= 1
