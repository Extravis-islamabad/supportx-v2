"""Feedback reaching the article's owner over HTTP (REQ-KB-070, WP-060 S5, the approved trim).

A reader's "not helpful" with a comment notifies the article's owner (`kb_article.feedback`) once
per voter, version and comment; the owner and those who may edit the article read the list with
the reader's name (D-180), never their contact details. The incident world of
test_incidents_api.py: tech_a writes the articles (so owns them, holding `edit_own`), the admin
edits any; tech_c reads group GA's knowledge but may not edit tech_a's; org B for isolation.
"""

import uuid
from typing import Any

import pytest

from tests.db import test_incidents_api
from tests.db.test_incidents_api import Org, World, problem
from tests.db.test_knowledge_api import _topic
from tests.db.test_knowledge_review_api import _published, _read, _url
from tests.db.test_notifications_api import run_engine

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

FEEDBACK = "kb_article.feedback"


async def _vote(
    world: World,
    org: Org,
    user: uuid.UUID,
    article: dict[str, Any],
    **body: Any,  # noqa: ANN401 - JSON
) -> None:
    response = await world.call("PUT", _url(article, "/vote"), org, user, json=body)
    assert response.status_code == 200, response.text


async def _told(world: World, org: Org, article: dict[str, Any]) -> list[uuid.UUID]:
    """Who got the feedback notification in the app, once per delivery."""
    await run_engine(world, org)
    rows = await world.sql(
        "SELECT user_id FROM notification_deliveries WHERE tenant_id = $1 AND record_id = $2"
        " AND event_code = $3 AND channel = 'in_app' AND state <> 'suppressed'",
        org.tenant,
        uuid.UUID(article["id"]),
        FEEDBACK,
    )
    return [r["user_id"] for r in rows]


async def _setup(world: World, org: Org, title: str) -> tuple[dict[str, Any], str]:
    topic = await _topic(world, org, f"{title} topic", requesters="all")
    article = await _published(world, org, topic, title=title)
    version = (await _read(world, org, org.requester, article)).json()["published"]["en"]["id"]
    return article, str(version)


async def test_req_kb_070_a_no_with_a_comment_tells_the_owner_once(world: World) -> None:
    a = world.a
    article, version = await _setup(world, a, "Printer offline")
    await _vote(
        world,
        a,
        a.requester,
        article,
        version_id=version,
        helpful=False,
        reason="steps_did_not_work",
        comment="Step 3 fails.",
    )
    assert await _told(world, a, article) == [a.tech_a]  # the owner, and only the owner

    # Saved again with the same words, or only a new reason: no spam.
    await _vote(
        world, a, a.requester, article, version_id=version, helpful=False, comment="Step 3 fails."
    )
    await _vote(
        world,
        a,
        a.requester,
        article,
        version_id=version,
        helpful=False,
        reason="out_of_date",
        comment="  Step 3 fails.  ",
    )
    assert await _told(world, a, article) == [a.tech_a]

    # A changed comment is news: the owner hears it once more.
    await _vote(
        world, a, a.requester, article, version_id=version, helpful=False, comment="Step 4 too."
    )
    assert await _told(world, a, article) == [a.tech_a, a.tech_a]


async def test_req_kb_070_yes_or_a_no_without_a_comment_tells_nobody(world: World) -> None:
    a = world.a
    article, version = await _setup(world, a, "Mail quota")
    await _vote(world, a, a.requester, article, version_id=version, helpful=True)
    await _vote(
        world, a, a.requester2, article, version_id=version, helpful=False, reason="out_of_date"
    )
    await _vote(world, a, a.tech_c, article, version_id=version, helpful=False, comment="   ")
    assert await _told(world, a, article) == []


async def test_req_kb_070_the_owner_and_editors_read_the_list_others_get_404(
    world: World,
) -> None:
    a = world.a
    article, version = await _setup(world, a, "VPN drops")
    await _vote(
        world,
        a,
        a.requester,
        article,
        version_id=version,
        helpful=False,
        reason="hard_to_follow",
        comment="Which menu?",
    )
    await _vote(world, a, a.requester2, article, version_id=version, helpful=False)  # no comment
    await _vote(world, a, a.tech_c, article, version_id=version, helpful=True, comment="Thanks")

    for reader in (a.tech_a, a.admin):  # the owner; an editor (`edit_any`)
        response = await world.call("GET", _url(article, "/feedback"), a, reader)
        assert response.status_code == 200, response.text
        page = response.json()
        assert [i["comment"] for i in page["items"]] == ["Which menu?"]  # "no" with a comment only
        item = page["items"][0]
        assert item["voter_id"] == str(a.requester)
        assert item["voter_name"] == "Alpha Requester"  # names shown by default (D-180)
        assert (item["reason"], item["version_number"]) == ("hard_to_follow", 1)
        assert page["has_more"] is False
        assert page["next_cursor"] is None

    # A technician who reads it but may not edit it, and a requester: as if it did not exist.
    for outsider in (a.tech_c, a.requester):
        response = await world.call("GET", _url(article, "/feedback"), a, outsider)
        assert problem(response) == (404, "kb_article_not_found")


async def test_req_kb_070_newest_first_in_pages(world: World) -> None:
    a = world.a
    article, version = await _setup(world, a, "Badge reader")
    for voter, said in ((a.requester, "First"), (a.requester2, "Second")):
        await _vote(world, a, voter, article, version_id=version, helpful=False, comment=said)
    first = await world.call("GET", _url(article, "/feedback"), a, a.tech_a, params={"limit": "1"})
    assert first.status_code == 200, first.text
    assert [i["comment"] for i in first.json()["items"]] == ["Second"]
    cursor = first.json()["next_cursor"]
    assert cursor is not None
    second = await world.call(
        "GET", _url(article, "/feedback"), a, a.tech_a, params={"limit": "1", "cursor": cursor}
    )
    assert [i["comment"] for i in second.json()["items"]] == ["First"]
    assert second.json()["has_more"] is False
    # A cursor is bound to its reader: someone else's is refused.
    stolen = await world.call(
        "GET", _url(article, "/feedback"), a, a.admin, params={"limit": "1", "cursor": cursor}
    )
    assert problem(stolen)[0] == 400


async def test_req_kb_070_the_voters_contact_details_never_appear(world: World) -> None:
    a = world.a
    article, version = await _setup(world, a, "Shared drive")
    await _vote(
        world, a, a.requester, article, version_id=version, helpful=False, comment="Wrong path."
    )
    [person] = await world.sql(
        "SELECT email, phone FROM users WHERE tenant_id = $1 AND id = $2", a.tenant, a.requester
    )
    text = (await world.call("GET", _url(article, "/feedback"), a, a.tech_a)).text
    assert "Wrong path." in text
    assert person["email"] not in text
    if person["phone"]:
        assert person["phone"] not in text
    assert "email" not in text
    # Nor in the notification the owner reads.
    await run_engine(world, a)
    centre = (await world.call("GET", "/notifications", a, a.tech_a)).text
    assert "Wrong path." in centre
    assert person["email"] not in centre


async def test_req_kb_070_tenant_b_cannot_read_tenant_as_feedback(world: World) -> None:
    a, b = world.a, world.b
    article, version = await _setup(world, a, "Laptop dock")
    await _vote(
        world, a, a.requester, article, version_id=version, helpful=False, comment="No video."
    )
    for reader in (b.admin, b.tech_a):
        response = await world.call("GET", _url(article, "/feedback"), b, reader)
        assert problem(response) == (404, "kb_article_not_found")
    assert await _told(world, b, article) == []
