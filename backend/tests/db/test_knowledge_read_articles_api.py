"""From an article to a request (WP-060 S3; REQ-KB-083).

After raising an incident in the portal, the requester's page links the articles they read
(`POST /knowledge/portal/read-articles`). The record must be their own (the records port's
`is_own`, never the staff read rule); unreadable articles are dropped without a word; repeating
it changes nothing; staff see the links live (`knowledge.link.saved` through the outbox). The
incident world of test_incidents_api.py.
"""

import json
import uuid
from collections.abc import Sequence
from typing import Any

import pytest

from app.shared.events import EventEnvelope
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import Org, World, problem
from tests.db.test_knowledge_api import _article, _new, _topic
from tests.db.test_knowledge_review_api import _published

__all__ = ["module_world", "shared_world"]  # fixtures, re-used
pytestmark = [pytest.mark.db, MODULE_LOOP]

URL = "/knowledge/portal/read-articles"


async def _read(
    world: World,
    org: Org,
    user: uuid.UUID,
    record: dict[str, Any],
    articles: Sequence[dict[str, Any] | str],
    key: str | None = None,
) -> Any:  # noqa: ANN401 - httpx response
    ids = [a if isinstance(a, str) else a["id"] for a in articles]
    headers = {"Idempotency-Key": key or str(uuid.uuid4())}
    body = {"record_type": "incident", "record_id": record["id"], "article_ids": ids}
    return await world.call("POST", URL, org, user, json=body, headers=headers)


async def _links(world: World, record: dict[str, Any]) -> list[tuple[str, str]]:
    rows = await world.sql(
        "SELECT article_id, source FROM kb_record_links WHERE record_id = $1"
        " AND deleted_at IS NULL ORDER BY created_at",
        uuid.UUID(record["id"]),
    )
    return [(str(r["article_id"]), r["source"]) for r in rows]


async def test_a_requester_links_what_they_read_to_their_own_incident(world: World) -> None:
    a = world.a
    article = await _published(world, a, await _topic(world, a, "Help", requesters="all"))
    item = await world.create(a, a.admin)  # requester: a.requester
    done = await _read(world, a, a.requester, item, [article])
    assert done.status_code == 201, done.text
    assert done.json() == {"article_ids": [article["id"]]}
    assert await _links(world, item) == [(article["id"], "report")]
    # Staff see it on the incident, with its source (the console's "read by the requester").
    seen = await world.call("GET", f"/knowledge/records/incident/{item['id']}/articles", a, a.admin)
    assert [(i["article"]["id"], i["source"]) for i in seen.json()["items"]] == [
        (article["id"], "report")
    ]
    # The outbox carries the existing event, so the incident's card updates live.
    events = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'knowledge.link.saved'",
        a.tenant,
    )
    (row,) = events
    envelope = EventEnvelope.model_validate(json.loads(row["envelope"]))
    assert envelope.payload["source"] == "report"
    assert envelope.payload["record_id"] == item["id"]


async def test_the_person_it_is_raised_for_may_link_too(world: World) -> None:
    a = world.a
    article = await _published(world, a, await _topic(world, a, "Help", requesters="all"))
    item = await world.create(a, a.admin)
    await world.sql(
        "UPDATE work_items SET on_behalf_of_id = $2 WHERE id = $1",
        uuid.UUID(item["id"]),
        a.requester2,
    )
    done = await _read(world, a, a.requester2, item, [article])
    assert done.status_code == 201, done.text
    assert await _links(world, item) == [(article["id"], "report")]


async def test_someone_elses_or_an_unknown_incident_is_not_found(world: World) -> None:
    a = world.a
    article = await _published(world, a, await _topic(world, a, "Help", requesters="all"))
    theirs = await world.create(a, a.admin, requester_id=str(a.requester2))
    refused = await _read(world, a, a.requester, theirs, [article])
    assert problem(refused) == (404, "kb_record_not_found")
    unknown = await _read(world, a, a.requester, {"id": str(uuid.uuid4())}, [article])
    assert problem(unknown) == (404, "kb_record_not_found")
    # A technician who may open it is still not its requester: this route is ownership only.
    staff = await _read(world, a, a.admin, theirs, [article])
    assert problem(staff) == (404, "kb_record_not_found")
    assert await _links(world, theirs) == []


async def test_unreadable_articles_are_dropped_without_a_word(world: World) -> None:
    a = world.a
    readable = await _published(world, a, await _topic(world, a, "Help", requesters="all"))
    staff_only = await _published(world, a, await _topic(world, a, "Internal"))
    draft = await _article(world, a, a.tech_a, await _topic(world, a, "Drafts", requesters="all"))
    item = await world.create(a, a.admin)
    done = await _read(
        world, a, a.requester, item, [staff_only, readable, draft, str(uuid.uuid4())]
    )
    assert done.status_code == 201, done.text
    assert done.json() == {"article_ids": [readable["id"]]}
    assert await _links(world, item) == [(readable["id"], "report")]


async def test_repeating_it_links_nothing_twice(world: World) -> None:
    a = world.a
    article = await _published(world, a, await _topic(world, a, "Help", requesters="all"))
    item = await world.create(a, a.admin)
    key = str(uuid.uuid4())
    first = await _read(world, a, a.requester, item, [article, article], key=key)
    replay = await _read(world, a, a.requester, item, [article, article], key=key)
    fresh = await _read(world, a, a.requester, item, [article])  # a new key, the same work
    assert first.status_code == replay.status_code == fresh.status_code == 201
    assert first.json() == replay.json() == fresh.json() == {"article_ids": [article["id"]]}
    assert await _links(world, item) == [(article["id"], "report")]
    events = await world.sql(
        "SELECT id FROM outbox_events WHERE tenant_id = $1 AND event_type = 'knowledge.link.saved'",
        a.tenant,
    )
    assert len(events) == 1
    # A link staff made already keeps its own source.
    staff_item = await world.create(a, a.admin)
    made = await world.call(
        "POST",
        f"/knowledge/articles/{article['id']}/links",
        a,
        a.admin,
        json={"record_type": "incident", "record_id": staff_item["id"]},
        headers=_new(),
    )
    assert made.status_code == 201, made.text
    assert (await _read(world, a, a.requester, staff_item, [article])).status_code == 201
    assert await _links(world, staff_item) == [(article["id"], "link")]


async def test_the_body_is_bounded(world: World) -> None:
    a = world.a
    item = await world.create(a, a.admin)
    eleven = [str(uuid.uuid4()) for _ in range(11)]
    assert (await _read(world, a, a.requester, item, eleven)).status_code == 422
    body = {"record_type": "service_request", "record_id": item["id"], "article_ids": []}
    other = await world.call(
        "POST", URL, a, a.requester, json=body, headers={"Idempotency-Key": str(uuid.uuid4())}
    )
    assert other.status_code == 422  # Release 1: incidents only (Q5)


async def test_tenant_b_cannot_reach_tenant_a_incident(world: World) -> None:
    a, b = world.a, world.b
    in_b = await _published(world, b, await _topic(world, b, "Help", requesters="all"))
    item = await world.create(a, a.admin)
    refused = await _read(world, b, b.requester, item, [in_b])
    assert problem(refused) == (404, "kb_record_not_found")
    assert await _links(world, item) == []
