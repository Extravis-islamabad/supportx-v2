"""WP-047b S4a (REQ-CAT-025, 0250): catalogue item versions, over HTTP with real PostgreSQL + RLS.

A published item's edits wait in a draft until they are published; each publish keeps a version;
a request keeps the version it was raised on; versions compare and restore as a new draft. The
coordinator's conditions: If-Match on every write (two editors meet a 409), publish re-checks the
merged item and keeps an invalid draft, everything is audited and evented, and a requester never
sees a draft value (list, get, search, request again).
"""

import uuid
from typing import Any

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_catalog_api import add
from tests.db.test_incidents_api import Org, World, problem
from tests.db.test_knowledge_api import _match
from tests.db.test_service_requests_api import raise_request

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixtures, re-used

ITEMS = "/catalog/items"
QUESTION = {
    "key": "model",
    "label": {"en": "Model"},
    "kind": "choice",
    "required": True,
    "options": ["air", "pro"],
}


async def _item(world: World, org: Org, name: str) -> dict[str, Any]:
    made = await add(world, org, org.admin, names={"en": name}, questions=[QUESTION])
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _patch(world: World, org: Org, item_id: str, version: int, **body: Any) -> Any:  # noqa: ANN401
    return await world.call(
        "PATCH", f"{ITEMS}/{item_id}", org, org.admin, json=body, headers=_match(version)
    )


async def _post(world: World, org: Org, path: str, version: int) -> Any:  # noqa: ANN401
    return await world.call("POST", path, org, org.admin, json={}, headers=_match(version))


async def test_cat_025_a_published_items_edit_waits_until_it_is_published(world: World) -> None:
    a = world.a
    item = await _item(world, a, "Laptop V")
    assert item["published_version"] == 1  # the first publish keeps version 1
    edited = await _patch(world, a, item["id"], item["version"], names={"en": "Laptop V2"})
    assert edited.status_code == 200, edited.text
    assert (edited.json()["unpublished"], edited.json()["names"]["en"]) == (True, "Laptop V2")
    # Live: still the published name for everyone reading the item.
    live = (await world.call("GET", f"{ITEMS}/{item['id']}", a, a.admin)).json()
    assert (live["names"]["en"], live["published_version"]) == ("Laptop V", 1)
    working = (await world.call("GET", f"{ITEMS}/{item['id']}/working", a, a.admin)).json()
    assert (working["names"]["en"], working["unpublished"]) == ("Laptop V2", True)
    published = await _post(world, a, f"{ITEMS}/{item['id']}/publish", working["version"])
    assert published.status_code == 200, published.text
    body = published.json()
    assert (body["names"]["en"], body["unpublished"], body["published_version"]) == (
        "Laptop V2",
        False,
        2,
    )
    listed = (await world.call("GET", f"{ITEMS}/{item['id']}/versions", a, a.admin)).json()
    assert [(v["number"], v["live"]) for v in listed] == [(2, True), (1, False)]


async def test_a_requester_never_sees_a_draft_value(world: World) -> None:
    """The coordinator's condition 5: get, list, search and request again read the live item."""
    a = world.a
    item = await _item(world, a, "Monitor live")
    edited = await _patch(world, a, item["id"], item["version"], names={"en": "Monitor DRAFT"})
    assert edited.status_code == 200, edited.text
    seen = [
        (await world.call("GET", f"{ITEMS}/{item['id']}", a, a.requester)).text,
        (await world.call("GET", ITEMS, a, a.requester)).text,
        (await world.call("GET", f"{ITEMS}/search", a, a.requester, params={"q": "Monitor"})).text,
    ]
    # Request again: the form of a request raised before the edit comes from the live item.
    made = await raise_request(
        world, a, a.requester, catalog_item_id=item["id"], answers={"model": "air"}
    )
    assert made.status_code == 201, made.text
    again = await world.call(
        "GET", f"/portal/service-requests/{made.json()['id']}/request-again", a, a.requester
    )
    assert again.status_code == 200, again.text
    seen.append(again.text)
    assert all("Monitor DRAFT" not in text for text in seen)
    assert "Monitor live" in seen[0]
    # The working copy is the managers' alone.
    refused = await world.call("GET", f"{ITEMS}/{item['id']}/working", a, a.requester)
    assert refused.status_code in {403, 404}, refused.text


async def test_two_editors_of_one_draft_meet_a_409(world: World) -> None:
    a = world.a
    item = await _item(world, a, "Dock")
    first = await _patch(world, a, item["id"], item["version"], names={"en": "Dock A"})
    assert first.status_code == 200, first.text
    second = await _patch(world, a, item["id"], item["version"], names={"en": "Dock B"})
    assert problem(second)[0] == 409, second.text
    stale = await _post(world, a, f"{ITEMS}/{item['id']}/publish", item["version"])
    assert problem(stale)[0] == 409, stale.text


async def test_discard_drops_the_draft_and_the_live_item_stays(world: World) -> None:
    a = world.a
    item = await _item(world, a, "Headset")
    edited = (await _patch(world, a, item["id"], item["version"], names={"en": "Headset X"})).json()
    discarded = await _post(world, a, f"{ITEMS}/{item['id']}/discard", edited["version"])
    assert discarded.status_code == 200, discarded.text
    working = (await world.call("GET", f"{ITEMS}/{item['id']}/working", a, a.admin)).json()
    assert (working["names"]["en"], working["unpublished"]) == ("Headset", False)
    nothing = await _post(world, a, f"{ITEMS}/{item['id']}/discard", working["version"])
    assert problem(nothing) == (409, "catalog_item_nothing_to_discard")


async def test_publish_rechecks_the_merged_item_and_keeps_an_invalid_draft(world: World) -> None:
    """The coordinator's condition 2: a group removed since the edit refuses, the draft stays."""
    a = world.a
    item = await _item(world, a, "Badge")
    group = uuid.uuid4()
    await world.sql(
        "INSERT INTO support_groups (id, tenant_id, name, desk_id) "
        "SELECT $1, $2, 'Short-lived', desk_id FROM support_groups WHERE id = $3",
        group,
        a.tenant,
        a.ga,
    )
    edited = await _patch(world, a, item["id"], item["version"], group_id=str(group))
    assert edited.status_code == 200, edited.text
    await world.sql("UPDATE support_groups SET deleted_at = now() WHERE id = $1", group)
    refused = await _post(world, a, f"{ITEMS}/{item['id']}/publish", edited.json()["version"])
    assert refused.status_code == 422, refused.text
    working = (await world.call("GET", f"{ITEMS}/{item['id']}/working", a, a.admin)).json()
    assert (working["unpublished"], working["group_id"]) == (True, str(group))


async def test_cat_025_ac1_a_request_keeps_the_version_it_was_raised_on(world: World) -> None:
    a = world.a
    item = await _item(world, a, "Phone")
    made = await raise_request(
        world, a, a.requester, catalog_item_id=item["id"], answers={"model": "air"}
    )
    assert made.status_code == 201, made.text
    extra = {"key": "case", "label": {"en": "Case"}, "kind": "text", "required": False}
    edited = await _patch(world, a, item["id"], item["version"], questions=[QUESTION, extra])
    published = await _post(world, a, f"{ITEMS}/{item['id']}/publish", edited.json()["version"])
    assert published.status_code == 200, published.text
    kept = await world.sql(
        "SELECT catalog_item_version FROM work_items WHERE id = $1 AND tenant_id = $2",
        uuid.UUID(made.json()["id"]),
        a.tenant,
    )
    assert kept[0]["catalog_item_version"] == 1


async def test_cat_025_ac2_ac3_compare_and_restore_as_a_draft(world: World) -> None:
    a = world.a
    item = await _item(world, a, "Tablet")
    extra = {"key": "size", "label": {"en": "Size"}, "kind": "text", "required": False}
    edited = await _patch(world, a, item["id"], item["version"], questions=[QUESTION, extra])
    published = (
        await _post(world, a, f"{ITEMS}/{item['id']}/publish", edited.json()["version"])
    ).json()
    diff = await world.call(
        "GET", f"{ITEMS}/{item['id']}/versions/compare", a, a.admin, params={"from": 1, "to": 2}
    )
    assert diff.status_code == 200, diff.text
    assert {"key": "size", "kind": "added", "fields": [], "names": {"en": "Size"}} in diff.json()[
        "questions"
    ]
    restored = await _post(
        world, a, f"{ITEMS}/{item['id']}/versions/1/restore", published["version"]
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["unpublished"] is True
    assert [q["key"] for q in restored.json()["questions"]] == ["model"]
    # AC3: nothing changed for requesters until it is published.
    live = (await world.call("GET", f"{ITEMS}/{item['id']}", a, a.requester)).json()
    assert [q["key"] for q in live["questions"]] == ["model", "size"]


async def test_versions_are_tenant_private(world: World) -> None:
    a, b = world.a, world.b
    item = await _item(world, a, "Private item")
    other = await world.call("GET", f"{ITEMS}/{item['id']}/versions", b, b.admin)
    assert other.status_code == 404, other.text
    rows = await world.sql(
        "SELECT count(*) AS n FROM catalog_item_versions WHERE tenant_id = $1", b.tenant
    )
    assert rows[0]["n"] == 0


async def test_d237_the_review_step_reads_on_from_an_old_version_and_waits_for_publish(
    world: World,
) -> None:
    """Lane A's #976 conditions: `review_step` is versioned with the item; a version kept before
    0274 has no key and reads on (the live column, which defaults to true); turning it off waits
    in the draft until published; and it is presentation only: a request raises the same way."""
    a = world.a
    item = await _item(world, a, "Badge")
    await world.sql(
        "UPDATE catalog_item_versions SET snapshot = snapshot - 'review_step'"
        " WHERE tenant_id = $1 AND item_id = $2",
        a.tenant,
        uuid.UUID(item["id"]),
    )

    async def seen() -> bool:
        got = await world.call("GET", f"{ITEMS}/{item['id']}", a, a.requester)
        assert got.status_code == 200, got.text
        return bool(got.json()["review_step"])

    assert await seen() is True  # an old version: on
    off = await _patch(world, a, item["id"], item["version"], review_step=False)
    assert off.status_code == 200, off.text
    assert await seen() is True  # still the published value: the change waits in the draft
    published = await _post(world, a, f"{ITEMS}/{item['id']}/publish", off.json()["version"])
    assert published.status_code == 200, published.text
    assert await seen() is False
    [kept] = await world.sql(
        "SELECT snapshot->'review_step' AS step FROM catalog_item_versions"
        " WHERE tenant_id = $1 AND item_id = $2 AND number = 2",
        a.tenant,
        uuid.UUID(item["id"]),
    )
    assert kept["step"] == "false"
    # Lane A: restoring the version kept before 0274 brings back the value it had then (on),
    # never today's live value (off).
    restored = await _post(
        world, a, f"{ITEMS}/{item['id']}/versions/1/restore", published.json()["version"]
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["review_step"] is True
    assert await seen() is False  # restored as a draft: requesters keep the published value
    made = await raise_request(
        world, a, a.requester, catalog_item_id=item["id"], answers={"model": "air"}
    )
    assert made.status_code == 201, made.text
