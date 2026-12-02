"""Preview as a reader over HTTP (WP-060 S6, REQ-KB-047; trimmed: pick an audience and view).

The incident world of test_incidents_api.py: org A has an admin (every permission), technicians
tech_a (GA, S1), tech_b (GB, S2) with no previewer right, requester (S1) and requester2 (S2);
org B for isolation. The preview runs `articles.reader_rule`, the rule of a real requester.
"""

import json
import uuid
from typing import Any

import pytest

from tests.db import test_incidents_api
from tests.db.test_incidents_api import Org, World, problem, role
from tests.db.test_knowledge_api import _topic
from tests.db.test_knowledge_visibility import _published

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

PREVIEW = "/knowledge/preview"
PARTS = ("recent", "popular", "featured")


async def _preview(
    world: World,
    org: Org,
    user: uuid.UUID,
    article: dict[str, Any] | None = None,
    **audience: uuid.UUID,
) -> Any:  # noqa: ANN401 - httpx response
    path = f"{PREVIEW}/articles/{article['id']}" if article else f"{PREVIEW}/home"
    params = {name: str(value) for name, value in audience.items()}
    return await world.call("GET", path, org, user, params=params)


def _home_ids(response: Any) -> set[str]:  # noqa: ANN401 - httpx response
    assert response.status_code == 200, response.text
    return {row["id"] for part in PARTS for row in response.json()[part]}


async def _two_sites(world: World, org: Org) -> tuple[dict[str, Any], dict[str, Any]]:
    """An article for every requester, and one for site S2's requesters only."""
    everyone = await _topic(world, org, "Everyone", requesters="all")
    s2_only = await _topic(
        world, org, "S2 requesters", requesters="selected", req_sites=[str(org.s2)]
    )
    shared = await _published(world, org, org.tech_a, everyone, title="VPN guide")
    s2 = await _published(world, org, org.tech_a, s2_only, title="S2 printers")
    return shared, s2


async def _preview_entries(world: World, org: Org) -> list[Any]:
    return await world.sql(
        "SELECT outcome, object_id, details FROM audit_entries"
        " WHERE tenant_id = $1 AND action = 'knowledge.preview' ORDER BY occurred_at",
        org.tenant,
    )


# --- the audience's real visibility (AC1) ---------------------------------------------------------


async def test_ac1_a_site_s1_audience_does_not_see_an_s2_only_article(world: World) -> None:
    a = world.a
    shared, s2 = await _two_sites(world, a)

    hidden = await _preview(world, a, a.admin, s2, as_site=a.s1)
    assert problem(hidden) == (404, "kb_article_not_found")
    shown = await _preview(world, a, a.admin, s2, as_site=a.s2)
    assert shown.status_code == 200, shown.text
    body = shown.json()
    assert body["id"] == s2["id"]
    assert body["my_vote"] is None
    assert "drafts" not in body  # the reader shape (D-198), nothing of its upkeep
    assert (await _preview(world, a, a.admin, shared, as_site=a.s1)).status_code == 200

    assert s2["id"] not in _home_ids(await _preview(world, a, a.admin, as_site=a.s1))
    assert s2["id"] in _home_ids(await _preview(world, a, a.admin, as_site=a.s2))


async def test_parity_the_audience_lists_what_a_requester_there_lists(world: World) -> None:
    a = world.a
    await _two_sites(world, a)
    for requester, site in ((a.requester, a.s1), (a.requester2, a.s2)):
        own = await world.call("GET", "/knowledge/portal/home", a, requester)
        preview = await _preview(world, a, a.admin, as_site=site)
        assert _home_ids(preview) == _home_ids(own), requester
        assert {p: [r["id"] for r in preview.json()[p]] for p in PARTS} == {
            p: [r["id"] for r in own.json()[p]] for p in PARTS
        }


# --- who may preview ------------------------------------------------------------------------------


async def test_without_a_previewer_right_it_is_403(world: World) -> None:
    a = world.a
    shared, _ = await _two_sites(world, a)  # written by tech_a
    # tech_b reads the article as staff, holds none of edit_any, approve, manage_settings and
    # is not its author or owner.
    assert problem(await _preview(world, a, a.tech_b, shared, as_site=a.s1))[0] == 403
    assert problem(await _preview(world, a, a.tech_b, as_site=a.s1))[0] == 403
    # A requester never previews, even an article they may read.
    assert problem(await _preview(world, a, a.requester, shared, as_site=a.s1))[0] == 403
    assert problem(await _preview(world, a, a.requester))[0] == 403


async def test_an_author_previews_their_own_article_but_not_another(world: World) -> None:
    a = world.a
    shared, _ = await _two_sites(world, a)  # tech_a's
    everyone = await _topic(world, a, "Other", requesters="all")
    others = await _published(world, a, a.tech_b, everyone, title="Tech B's guide")

    assert (await _preview(world, a, a.tech_a, shared, as_site=a.s1)).status_code == 200
    assert problem(await _preview(world, a, a.tech_a, others, as_site=a.s1))[0] == 403
    # Author rights cover their article only, never the home lists.
    assert problem(await _preview(world, a, a.tech_a, as_site=a.s1))[0] == 403


async def test_the_home_preview_never_names_an_article_the_previewer_cannot_see(
    world: World,
) -> None:
    """Lane C's #687 review: the audience's view AND the previewer's own staff view."""
    a = world.a
    ga_only = await _topic(
        world, a, "GA only", tech_all=False, tech_groups=[str(a.ga)], requesters="all"
    )
    article = await _published(world, a, a.tech_a, ga_only, title="GA printers")
    # tech_b (group GB) approves within their groups: a previewer whose staff audience
    # leaves out the GA-only topic, though every requester may read the article.
    approver = await role(world, a, "GB approver", [("knowledge.approve", "group")])
    assigned = await world.call("PUT", f"/users/{a.tech_b}/roles/{approver}", a, a.admin)
    assert assigned.status_code == 204, assigned.text

    assert article["id"] in _home_ids(await _preview(world, a, a.admin, as_site=a.s1))
    assert article["id"] in _home_ids(
        await world.call("GET", "/knowledge/portal/home", a, a.requester)
    )
    narrowed = await _preview(world, a, a.tech_b, as_site=a.s1)
    assert article["id"] not in _home_ids(narrowed)
    # The article preview agrees: not theirs to see as staff, so 404 before anything else.
    assert problem(await _preview(world, a, a.tech_b, article, as_site=a.s1)) == (
        404,
        "kb_article_not_found",
    )


# --- audit (AC3) ----------------------------------------------------------------------------------


async def test_ac3_every_preview_call_is_audited_with_its_audience(world: World) -> None:
    a = world.a
    shared, s2 = await _two_sites(world, a)
    await _preview(world, a, a.admin, shared, as_site=a.s1, as_group=a.ga)
    await _preview(world, a, a.admin, s2, as_site=a.s1)  # hidden from that audience: 404
    await _preview(world, a, a.admin, as_site=a.s2)
    await _preview(world, a, a.tech_b, shared, as_site=a.s1)  # refused: 403

    entries = await _preview_entries(world, a)
    assert len(entries) == 4
    done, hidden, home, refused = entries
    assert (done["outcome"], done["object_id"]) == ("done", shared["id"])
    assert (
        _details(done).items()
        >= {"as_site": str(a.s1), "as_group": str(a.ga), "page": "article"}.items()
    )
    assert (hidden["outcome"], hidden["object_id"]) == ("failed", s2["id"])
    assert _details(hidden)["requested"] == {"as_site": str(a.s1)}
    assert (home["outcome"], home["object_id"]) == ("done", None)
    assert _details(home).items() >= {"as_site": str(a.s2), "page": "home"}.items()
    assert (refused["outcome"], refused["object_id"]) == ("refused", shared["id"])


def _details(entry: Any) -> dict[str, Any]:  # noqa: ANN401 - asyncpg record
    """The entry's details (asyncpg returns jsonb as text)."""
    value = entry["details"]
    return dict(json.loads(value) if isinstance(value, str) else value)


# --- the audience must exist in the tenant --------------------------------------------------------


async def test_an_unknown_or_other_tenants_unit_is_refused(world: World) -> None:
    a, b = world.a, world.b
    shared, _ = await _two_sites(world, a)
    for audience, field in (
        ({"as_site": b.s1}, "query.as_site"),
        ({"as_group": b.ga}, "query.as_group"),
        ({"as_site": uuid.uuid4()}, "query.as_site"),
        ({"as_department": uuid.uuid4()}, "query.as_department"),
    ):
        for article in (shared, None):
            response = await _preview(world, a, a.admin, article, **audience)
            assert response.status_code == 422, response.text
            assert [e["field"] for e in response.json()["errors"]] == [field]


async def test_tenant_b_cannot_preview_tenant_a_article(world: World) -> None:
    a, b = world.a, world.b
    shared, _ = await _two_sites(world, a)
    assert problem(await _preview(world, b, b.admin, shared)) == (404, "kb_article_not_found")
    assert shared["id"] not in _home_ids(await _preview(world, b, b.admin))


async def test_ac3_a_preview_signs_in_as_nobody(world: World) -> None:
    """No session or token row: the preview builds a reader, it never acts as a person."""
    a = world.a
    shared, _ = await _two_sites(world, a)
    tables = [
        r["table_name"]
        for r in await world.sql(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
            " AND table_type = 'BASE TABLE'"
            " AND (table_name LIKE '%session%' OR table_name LIKE '%token%'"
            " OR table_name LIKE '%link%' OR table_name LIKE '%key%')"
        )
    ]
    assert tables  # the check looks at something

    async def counts() -> dict[str, int]:
        # Every tenant's rows (admin connection): nothing new anywhere.
        return {t: (await world.sql(f'SELECT count(*) AS n FROM "{t}"'))[0]["n"] for t in tables}  # noqa: S608 - names from the catalogue

    before = await counts()
    assert (await _preview(world, a, a.admin, shared, as_site=a.s1)).status_code == 200
    assert (await _preview(world, a, a.admin, as_site=a.s1)).status_code == 200
    assert await counts() == before
