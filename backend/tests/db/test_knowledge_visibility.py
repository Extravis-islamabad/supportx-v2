"""The knowledge visibility port for AI retrieval (WP-060 S1, plan Q1).

The incident world of test_incidents_api.py: org A has an admin (every permission), technicians
tech_a (group GA, site S1), tech_b (GB, S2), tech_c (GA and GB, S1), requester (S1) and
requester2 (S2); org B for isolation. The port's IDs must equal the API's `published` list for
the same person, minus expired articles (left out for staff too, Q1).
"""

import dataclasses
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.core.errors import ValidationFailed
from app.core.tenancy import TenantContext
from app.modules.identity_access import Subject, subject_for
from app.modules.knowledge import (
    MAX_INDEX_PAGE,
    MAX_READABLE_IDS,
    PublishedText,
    PublishedVersion,
    index_article_ids,
    index_versions,
    published_text,
    published_versions,
    readable_article_ids,
    visible_article_ids,
)
from conftest import assign_system_role, create_tenant
from tests.db import test_incidents_api
from tests.db.test_incidents_api import Org, World
from tests.db.test_knowledge_api import ARTICLES, _article, _match, _topic
from tests.db.test_knowledge_review_api import SETTINGS, _approve, _list, _submit
from tests.db.test_users_api import seed_users

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused


# --- helpers --------------------------------------------------------------------------------------


async def _subject(world: World, org: Org, user: uuid.UUID) -> Subject:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        return await subject_for(session, org.tenant, user)


async def _visible(world: World, org: Org, subject: Subject) -> set[str]:
    """The port's SELECT, run in `org`'s session, composed as a caller would (an IN)."""
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        ids = await visible_article_ids(session, subject)
        rows = await session.scalars(ids)
        return {str(i) for i in rows.all()}


async def _readable(world: World, org: Org, subject: Subject, ids: Iterable[str]) -> set[str]:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        found = await readable_article_ids(session, subject, [uuid.UUID(i) for i in ids])
        return {str(i) for i in found}


async def _port(world: World, org: Org, user: uuid.UUID) -> set[str]:
    return await _visible(world, org, await _subject(world, org, user))


async def _api(world: World, org: Org, user: uuid.UUID) -> set[str]:
    return await _list(world, org, user, view="published", limit="200")


async def _published(
    world: World,
    org: Org,
    author: uuid.UUID,
    topic: dict[str, Any],
    **extra: Any,  # noqa: ANN401 - JSON
) -> dict[str, Any]:
    """An article `author` wrote and the admin approved."""
    article = await _article(world, org, author, topic, **extra)
    await _submit(world, org, author, article)
    approved = await _approve(world, org, org.admin, article)
    assert approved.status_code == 200, approved.text
    return dict(approved.json())


async def _expires(world: World, article: dict[str, Any], days: int) -> None:
    when = datetime.now(UTC).date() + timedelta(days=days)
    await world.sql(
        "UPDATE kb_articles SET review_on = NULL, expires_on = $1 WHERE id = $2",
        when,
        uuid.UUID(article["id"]),
    )


@dataclasses.dataclass
class Mix:
    """One of each kind of article, by name; `expired` is published but expired yesterday."""

    ids: dict[str, str]

    def __getitem__(self, name: str) -> str:
        return self.ids[name]


async def _mix(world: World, org: Org) -> Mix:
    """Published, draft, in review, withdrawn, deleted, expired, group- and audience-limited."""
    everyone = await _topic(world, org, "Everyone", requesters="all")
    ga_only = await _topic(world, org, "GA only", tech_all=False, tech_groups=[str(org.ga)])
    s2_only = await _topic(
        world, org, "S2 requesters", requesters="selected", req_sites=[str(org.s2)]
    )

    published = await _published(world, org, org.tech_a, everyone, title="Open guide")
    future = await _published(world, org, org.tech_a, everyone, title="Still valid guide")
    await _expires(world, future, 30)
    expired = await _published(world, org, org.tech_a, everyone, title="Old guide")
    await _expires(world, expired, -1)
    draft = await _article(world, org, org.tech_a, everyone, title="Unfinished")
    in_review = await _article(world, org, org.tech_a, everyone, title="Waiting")
    await _submit(world, org, org.tech_a, in_review)

    withdrawn = await _published(world, org, org.tech_a, everyone, title="Withdrawn guide")
    response = await world.call(
        "POST",
        f"{ARTICLES}/{withdrawn['id']}/withdraw",
        org,
        org.admin,
        json={"reason": "Out of date"},
        headers=_match(withdrawn["version"]),
    )
    assert response.status_code == 200, response.text

    deleted = await _published(world, org, org.tech_a, everyone, title="Deleted guide")
    response = await world.call(
        "DELETE", f"{ARTICLES}/{deleted['id']}", org, org.admin, headers=_match(deleted["version"])
    )
    assert response.status_code == 204, response.text

    group_topic = await _published(world, org, org.tech_a, ga_only, title="GA guide")
    # The article's own audience, narrower than its topic's: group GB, staff only.
    own_gb = await _published(
        world,
        org,
        org.tech_c,
        everyone,
        title="GB guide",
        own_audience=True,
        tech_all=False,
        tech_groups=[str(org.gb)],
        requesters="none",
    )
    site_s2 = await _published(world, org, org.tech_a, s2_only, title="S2 printers")
    return Mix(
        {
            "published": published["id"],
            "future": future["id"],
            "expired": expired["id"],
            "draft": draft["id"],
            "in_review": in_review["id"],
            "withdrawn": withdrawn["id"],
            "deleted": deleted["id"],
            "group_topic": group_topic["id"],
            "own_gb": own_gb["id"],
            "site_s2": site_s2["id"],
        }
    )


# --- parity with the API --------------------------------------------------------------------------


async def test_port_equals_the_published_list_minus_expired_for_each_reader(world: World) -> None:
    a = world.a
    mix = await _mix(world, a)
    expected = {
        a.admin: {"published", "future", "group_topic", "own_gb", "site_s2"},
        a.tech_a: {"published", "future", "group_topic", "site_s2"},  # GA, not GB
        a.tech_b: {"published", "future", "own_gb", "site_s2"},  # GB, not GA
        a.requester: {"published", "future"},  # S1: not the S2 topic, no staff-only ones
        a.requester2: {"published", "future", "site_s2"},
    }
    for user, names in expected.items():
        api = await _api(world, a, user)
        port = await _port(world, a, user)
        assert port == api - {mix["expired"]}, user
        assert port == {mix[n] for n in names}, user

    # Staff still list the expired article in the knowledge base; the port leaves it out.
    assert mix["expired"] in await _api(world, a, a.tech_a)
    assert mix["expired"] not in await _port(world, a, a.admin)


async def test_readable_ids_returns_only_the_readable_subset(world: World) -> None:
    a = world.a
    mix = await _mix(world, a)
    asked = [*mix.ids.values(), str(uuid.uuid4())]  # every kind, and an unknown ID
    tech_a = await _subject(world, a, a.tech_a)
    assert await _readable(world, a, tech_a, asked) == {
        mix["published"],
        mix["future"],
        mix["group_topic"],
        mix["site_s2"],
    }
    requester2 = await _subject(world, a, a.requester2)
    assert await _readable(world, a, requester2, asked) == {
        mix["published"],
        mix["future"],
        mix["site_s2"],
    }
    # Repeats are fine; nothing readable among them gives an empty set.
    assert await _readable(world, a, tech_a, [mix["draft"], mix["draft"], mix["deleted"]]) == set()
    assert await _readable(world, a, tech_a, []) == set()


# --- tenants --------------------------------------------------------------------------------------


async def test_two_tenants_never_see_each_others_ids(world: World) -> None:
    a, b = world.a, world.b
    in_a = await _published(world, a, a.tech_a, await _topic(world, a, requesters="all"))
    in_b = await _published(world, b, b.tech_a, await _topic(world, b, requesters="all"))
    both = [in_a["id"], in_b["id"]]

    for org, mine, theirs in ((a, in_a, in_b), (b, in_b, in_a)):
        for user in (org.admin, org.tech_a, org.requester):
            subject = await _subject(world, org, user)
            seen = await _visible(world, org, subject)
            assert mine["id"] in seen
            assert theirs["id"] not in seen
            assert await _readable(world, org, subject, both) == {mine["id"]}

    # A subject of tenant B in tenant A's session matches nothing: the subject's tenant is named.
    b_admin = await _subject(world, b, b.admin)
    assert await _visible(world, a, b_admin) == set()
    assert await _readable(world, a, b_admin, both) == set()


# --- no right, no results -------------------------------------------------------------------------


async def test_no_view_right_gives_empty_results(world: World) -> None:
    a = world.a
    mix = await _mix(world, a)
    admin = await _subject(world, a, a.admin)
    assert await _visible(world, a, admin)  # the admin reads plenty
    no_view = dataclasses.replace(
        admin, grants={k: v for k, v in admin.grants.items() if k != "knowledge.view"}
    )
    assert await _visible(world, a, no_view) == set()
    assert await _readable(world, a, no_view, mix.ids.values()) == set()


async def test_requesters_switched_off_gives_requesters_nothing(world: World) -> None:
    a = world.a
    mix = await _mix(world, a)
    assert await _port(world, a, a.requester2)
    settings = (await world.call("GET", SETTINGS, a, a.admin)).json()
    off = await world.call(
        "PATCH",
        SETTINGS,
        a,
        a.admin,
        json={"requesters_enabled": False},
        headers=_match(settings["version"]),
    )
    assert off.status_code == 200, off.text
    requester2 = await _subject(world, a, a.requester2)
    assert await _visible(world, a, requester2) == set()
    assert await _readable(world, a, requester2, mix.ids.values()) == set()
    assert mix["published"] in await _port(world, a, a.tech_a)  # staff unaffected


async def test_no_knowledge_feature_gives_empty_results(world: World) -> None:
    a = world.a
    no_plan = await create_tenant(world.db.migrator_url, "No plan", edition=None)
    (admin,) = await seed_users(world.db, no_plan, [{"user_type": "technician"}])
    await assign_system_role(world.db.admin_url, no_plan, admin, "tenant_admin")
    org = Org(no_plan, admin, admin, admin, admin, admin, admin, admin)
    subject = await _subject(world, org, admin)
    # Even holding `knowledge.view`, the plan decides: the entitlement interface says no.
    reader = await _subject(world, a, a.admin)
    entitled_grants = {**subject.grants, "knowledge.view": reader.grants["knowledge.view"]}
    holding = dataclasses.replace(subject, grants=entitled_grants)
    assert await _visible(world, org, holding) == set()
    assert await _readable(world, org, holding, [str(uuid.uuid4())]) == set()


async def test_more_than_500_ids_is_refused(world: World) -> None:
    a = world.a
    admin = await _subject(world, a, a.admin)
    too_many = [str(uuid.uuid4()) for _ in range(MAX_READABLE_IDS + 1)]
    with pytest.raises(ValidationFailed) as refused:
        await _readable(world, a, admin, too_many)
    assert refused.value.errors[0].code == "too_many_values"
    # 500 is the limit, not over it.
    assert await _readable(world, a, admin, too_many[:MAX_READABLE_IDS]) == set()


# --- published versions (citations) ---------------------------------------------------------------


async def _version_ids(world: World, article_id: str, language: str = "en") -> dict[str, uuid.UUID]:
    """{status: version id} of the article's versions in `language` (the newest per status)."""
    rows = await world.sql(
        "SELECT id, status FROM kb_article_versions WHERE article_id = $1 AND language = $2"
        " ORDER BY number",
        uuid.UUID(article_id),
        language,
    )
    return {r["status"]: r["id"] for r in rows}


async def test_published_versions_name_every_published_language_of_readable_articles(
    world: World,
) -> None:
    a = world.a
    mix = await _mix(world, a)
    # The same article in English and Arabic: both versions, ordered by language code.
    bilingual = await _published(
        world, a, a.tech_a, await _topic(world, a, "Bilingual"), title="VPN guide"
    )
    made = await world.call("POST", f"{ARTICLES}/{bilingual['id']}/drafts/ar", a, a.tech_a)
    assert made.status_code == 201, made.text
    await _submit(world, a, a.tech_a, bilingual, "ar")
    approved = await _approve(world, a, a.admin, bilingual, "ar")
    assert approved.status_code == 200, approved.text

    tech_a = await _subject(world, a, a.tech_a)
    asked = [uuid.UUID(i) for i in [*mix.ids.values(), bilingual["id"]]]
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        found = await published_versions(session, tech_a, asked)
    assert {str(k) for k in found} == await _port(world, a, a.tech_a)
    assert bilingual["id"] in {str(k) for k in found}
    for article_id, versions in found.items():
        expected = (
            [
                PublishedVersion(
                    version_id=(await _version_ids(world, str(article_id), "ar"))["published"],
                    language="ar",
                )
            ]
            if str(article_id) == bilingual["id"]
            else []
        )
        expected.append(
            PublishedVersion(
                version_id=(await _version_ids(world, str(article_id)))["published"],
                language="en",
            )
        )
        assert versions == expected, article_id
    with pytest.raises(ValidationFailed):
        async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
            await published_versions(
                session, tech_a, [uuid.uuid4() for _ in range(MAX_READABLE_IDS + 1)]
            )


# --- published text (index time) ------------------------------------------------------------------


async def _text(
    world: World, org: Org, article_id: str, version_id: uuid.UUID
) -> PublishedText | None:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        return await published_text(session, uuid.UUID(article_id), version_id)


async def test_published_text_only_for_the_current_published_version(world: World) -> None:
    a, b = world.a, world.b
    topic = await _topic(world, a, requesters="all")
    body = "<p>Open the portal.</p><p>Then sign in &amp; reset.</p>"
    article = await _published(world, a, a.tech_a, topic, title="VPN guide", body_html=body)
    first = (await _version_ids(world, article["id"]))["published"]
    assert await _text(world, a, article["id"], first) == PublishedText(
        title="VPN guide", body_plain="Open the portal. Then sign in & reset."
    )
    # Another tenant's session never reads it (RLS); a wrong article never matches.
    assert await _text(world, b, article["id"], first) is None
    assert await _text(world, a, str(uuid.uuid4()), first) is None

    # A new draft: not text to index. Once approved, the first version is an older one.
    made = await world.call("POST", f"{ARTICLES}/{article['id']}/drafts/en", a, a.tech_a)
    assert made.status_code == 201, made.text
    draft = (await _version_ids(world, article["id"]))["draft"]
    assert await _text(world, a, article["id"], draft) is None
    await _submit(world, a, a.tech_a, article)
    approved = await _approve(world, a, a.admin, article)
    assert approved.status_code == 200, approved.text
    second = (await _version_ids(world, article["id"]))["published"]
    assert second == draft
    assert await _text(world, a, article["id"], first) is None  # superseded
    assert await _text(world, a, article["id"], second) is not None

    # Withdrawn, then deleted: nothing either way.
    current = approved.json()
    withdrawn = await world.call(
        "POST",
        f"{ARTICLES}/{article['id']}/withdraw",
        a,
        a.admin,
        json={"reason": "Out of date"},
        headers=_match(current["version"]),
    )
    assert withdrawn.status_code == 200, withdrawn.text
    assert await _text(world, a, article["id"], second) is None

    other = await _published(world, a, a.tech_a, topic, title="Printer guide")
    other_version = (await _version_ids(world, other["id"]))["published"]
    assert await _text(world, a, other["id"], other_version) is not None
    gone = await world.call(
        "DELETE", f"{ARTICLES}/{other['id']}", a, a.admin, headers=_match(other["version"])
    )
    assert gone.status_code == 204, gone.text
    assert await _text(world, a, other["id"], other_version) is None


# --- index time: versions and backfill pages (lane C's AI source, 2026-12-02) ---------------------


async def _index_versions(
    world: World, session_org: Org, tenant: uuid.UUID, ids: Iterable[str]
) -> dict[str, list[PublishedVersion]]:
    async with world.app.state.db.tenant_session(TenantContext(session_org.tenant)) as session:
        found = await index_versions(session, tenant, [uuid.UUID(i) for i in ids])
    return {str(k): v for k, v in found.items()}


async def _index_pages(world: World, org: Org, limit: int) -> list[list[str]]:
    pages: list[list[str]] = []
    after: uuid.UUID | None = None
    while True:
        async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
            page = await index_article_ids(session, org.tenant, after=after, limit=limit)
        pages.append([str(i) for i in page])
        if len(page) < limit:
            return pages
        after = page[-1]


async def test_index_versions_give_current_published_versions_of_live_articles(
    world: World,
) -> None:
    a, b = world.a, world.b
    topic = await _topic(world, a, "Index", requesters="all")
    live = await _published(world, a, a.tech_a, topic, title="Live guide")
    draft_only = await _article(world, a, a.tech_a, topic, title="Draft only")
    withdrawn = await _published(world, a, a.tech_a, topic, title="Withdrawn guide")
    pulled = await world.call(
        "POST",
        f"{ARTICLES}/{withdrawn['id']}/withdraw",
        a,
        a.admin,
        json={"reason": "Out of date"},
        headers=_match(withdrawn["version"]),
    )
    assert pulled.status_code == 200, pulled.text
    deleted = await _published(world, a, a.tech_a, topic, title="Deleted guide")
    gone = await world.call(
        "DELETE", f"{ARTICLES}/{deleted['id']}", a, a.admin, headers=_match(deleted["version"])
    )
    assert gone.status_code == 204, gone.text
    # v2 over v1, and an Arabic version: the current one per language, ordered by language.
    made = await world.call("POST", f"{ARTICLES}/{live['id']}/drafts/en", a, a.tech_a)
    assert made.status_code == 201, made.text
    await _submit(world, a, a.tech_a, live)
    assert (await _approve(world, a, a.admin, live)).status_code == 200
    made = await world.call("POST", f"{ARTICLES}/{live['id']}/drafts/ar", a, a.tech_a)
    assert made.status_code == 201, made.text
    await _submit(world, a, a.tech_a, live, "ar")
    assert (await _approve(world, a, a.admin, live, "ar")).status_code == 200

    asked = [live["id"], draft_only["id"], withdrawn["id"], deleted["id"], str(uuid.uuid4())]
    found = await _index_versions(world, a, a.tenant, asked)
    assert set(found) == {live["id"]}
    assert found[live["id"]] == [
        PublishedVersion(
            version_id=(await _version_ids(world, live["id"], "ar"))["published"], language="ar"
        ),
        PublishedVersion(
            version_id=(await _version_ids(world, live["id"]))["published"], language="en"
        ),
    ]
    # The tenant is named: tenant B's ID in A's call, or A's article asked for as B, gives nothing.
    assert await _index_versions(world, a, b.tenant, [live["id"]]) == {}
    assert await _index_versions(world, b, b.tenant, [live["id"]]) == {}
    with pytest.raises(ValidationFailed):
        await _index_versions(world, a, a.tenant, [str(uuid.uuid4()) for _ in range(501)])


async def test_index_article_ids_page_every_live_published_article_once(world: World) -> None:
    a, b = world.a, world.b
    topic = await _topic(world, a, "Backfill", requesters="all")
    published = [
        (await _published(world, a, a.tech_a, topic, title=f"Guide {n}"))["id"] for n in range(5)
    ]
    await _article(world, a, a.tech_a, topic, title="Never published")
    pages = await _index_pages(world, a, limit=2)
    seen = [i for page in pages for i in page]
    assert len(seen) == len(set(seen))  # each once
    assert seen == sorted(seen, key=uuid.UUID)  # keyset order
    assert set(published) <= set(seen)
    assert all(len(page) <= 2 for page in pages)
    # Tenant B's pages never hold tenant A's articles.
    b_seen = {i for page in await _index_pages(world, b, limit=MAX_INDEX_PAGE) for i in page}
    assert not b_seen & set(published)
    with pytest.raises(ValueError, match="limit"):
        async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
            await index_article_ids(session, a.tenant, limit=MAX_INDEX_PAGE + 1)


# --- the workflow event names the version ---------------------------------------------------------


async def test_approve_event_carries_the_published_version_id(world: World) -> None:
    a = world.a
    article = await _published(world, a, a.tech_a, await _topic(world, a))
    published = (await _version_ids(world, article["id"]))["published"]
    rows = await world.sql(
        "SELECT envelope->'payload'->>'step' AS step,"
        " envelope->'payload'->>'version_id' AS version_id"
        " FROM outbox_events WHERE tenant_id = $1 AND aggregate_id = $2"
        " AND event_type = 'knowledge.article.workflow'",
        a.tenant,
        article["id"],
    )
    steps = {r["step"]: r["version_id"] for r in rows}
    assert steps["approved"] == str(published)
    assert steps["submitted"] == str(published)  # the same version, submitted then approved
