"""Who may see and request a catalog item (REQ-CAT-015, 0224). Real PostgreSQL with RLS.

The incident world: the requester works at site S1, requester 2 at S2; the admin manages the
catalog. Lane B's conditions: include rules OR across kinds and any exclude wins; a category's
rules hold for every item under it, at any depth; a request for someone else is judged by that
person's audience, at submit; a rule naming a principal gone since matches nobody.
"""

import uuid
from typing import Any

from sqlalchemy import text

from app.core.tenancy import TenantContext
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_catalog_api import ITEMS, add, category
from tests.db.test_incidents_api import CONSOLE, Org, World
from tests.db.test_service_requests_api import raise_request

pytestmark = MODULE_LOOP
__all__ = ["module_world", "shared_world"]  # the fixture, re-used


async def _item(world: World, org: Org, **body: Any) -> dict[str, Any]:  # noqa: ANN401 - JSON
    made = await add(world, org, org.admin, **body)
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _rules(
    world: World, org: Org, path: str, *rules: tuple[str, str, Any], user: uuid.UUID | None = None
) -> Any:  # noqa: ANN401 - httpx response
    current = await world.call("GET", f"{path}/audience", org, org.admin)
    assert current.status_code == 200, current.text
    return await world.call(
        "PUT",
        f"{path}/audience",
        org,
        user or org.admin,
        json={
            "rules": [
                {"effect": e, "principal_kind": k, "principal_id": str(i)} for e, k, i in rules
            ]
        },
        headers={"If-Match": f'"{current.json()["version"]}"', **CONSOLE},
    )


async def _sees(world: World, org: Org, user: uuid.UUID, item: dict[str, Any]) -> bool:
    listed = await world.call("GET", ITEMS, org, user)
    one = await world.call("GET", f"{ITEMS}/{item['id']}", org, user)
    in_list = item["id"] in {i["id"] for i in listed.json()}
    assert in_list == (one.status_code == 200), (in_list, one.status_code)
    return in_list


async def test_req_cat_015_ac1_an_item_for_one_site_is_not_listed_found_or_served_elsewhere(
    world: World,
) -> None:
    a = world.a
    item = await _item(world, a, names={"en": f"S1 laptop {uuid.uuid4().hex[:6]}"})
    saved = await _rules(world, a, f"{ITEMS}/{item['id']}", ("include", "site", a.s1))
    assert saved.status_code == 200, saved.text
    assert await _sees(world, a, a.requester, item)  # S1
    assert not await _sees(world, a, a.requester2, item)  # S2: not listed, and a 404
    found = await world.call(
        "GET", f"{ITEMS}/search", a, a.requester2, params={"q": item["names"]["en"]}
    )
    assert item["id"] not in {i["id"] for i in found.json()}
    assert await _sees(world, a, a.admin, item)  # staff see every item


async def test_req_cat_015_ac2_a_request_for_someone_outside_the_audience_is_refused(
    world: World,
) -> None:
    a = world.a
    item = await _item(world, a)
    await _rules(world, a, f"{ITEMS}/{item['id']}", ("include", "site", a.s1))
    # Staff raising it for a person at S2: the person's audience decides (the coordinator), and
    # as the asker sees the item, the reason is named (lane C's note).
    refused = await raise_request(
        world, a, a.admin, catalog_item_id=item["id"], requester_id=str(a.requester2)
    )
    assert refused.status_code == 422, refused.text
    assert {e["code"] for e in refused.json()["errors"]} == {"catalog_item_not_for_person"}
    allowed = await raise_request(
        world, a, a.admin, catalog_item_id=item["id"], requester_id=str(a.requester)
    )
    assert allowed.status_code == 201, allowed.text
    # Someone who cannot see it at all: the same answer as an unknown item.
    unseen = await raise_request(world, a, a.requester2, catalog_item_id=item["id"])
    assert unseen.status_code == 422
    assert {e["code"] for e in unseen.json()["errors"]} == {"catalog_item_not_found"}


async def test_an_exclude_wins_and_a_grandparent_category_rule_hides_the_item(
    world: World,
) -> None:
    a = world.a
    item = await _item(world, a)
    await _rules(
        world,
        a,
        f"{ITEMS}/{item['id']}",
        ("include", "site", a.s1),
        ("exclude", "user", a.requester),
    )
    assert not await _sees(world, a, a.requester, item)  # at S1, but excluded by name
    top = await category(world, a)
    middle = await category(world, a, parent_id=top)
    leaf = await category(world, a, parent_id=middle)
    deep = await _item(world, a, category_id=leaf)
    assert await _sees(world, a, a.requester2, deep)
    await _rules(world, a, f"/catalog/categories/{top}", ("include", "site", a.s1))
    assert not await _sees(world, a, a.requester2, deep)  # the grandparent's rule holds
    assert await _sees(world, a, a.requester, deep)
    listed = await world.call("GET", "/catalog/categories", a, a.requester2)
    assert not {top, middle, leaf} & {c["id"] for c in listed.json()}


async def test_a_rule_naming_someone_gone_matches_nobody_and_says_so(world: World) -> None:
    a = world.a
    item = await _item(world, a)
    gone = uuid.uuid4()
    await world.sql(
        "INSERT INTO catalog_audience_rules (id, tenant_id, target_kind, target_id, effect,"
        " principal_kind, principal_id) VALUES ($1, $2, 'item', $3, 'include', 'group', $4)",
        uuid.uuid4(),
        a.tenant,
        uuid.UUID(item["id"]),
        gone,
    )
    assert not await _sees(world, a, a.requester, item)  # an include exists; it names nobody
    shown = (await world.call("GET", f"{ITEMS}/{item['id']}/audience", a, a.admin)).json()
    assert [(r["principal_id"], r["available"]) for r in shown["rules"]] == [(str(gone), False)]
    # Keeping it is no error; adding an unknown one is (lane B's condition 4).
    kept = await _rules(world, a, f"{ITEMS}/{item['id']}", ("include", "group", gone))
    assert kept.status_code == 200, kept.text
    unknown = await _rules(world, a, f"{ITEMS}/{item['id']}", ("include", "site", uuid.uuid4()))
    assert unknown.status_code == 422
    assert {e["code"] for e in unknown.json()["errors"]} == {"audience_principal_unknown"}
    denied = await _rules(
        world, a, f"{ITEMS}/{item['id']}", ("include", "site", a.s1), user=a.requester
    )
    assert denied.status_code == 403


async def test_rules_changed_between_the_form_and_submit_are_applied_at_submit(
    world: World,
) -> None:
    a = world.a
    item = await _item(world, a)
    opened = await world.call("GET", f"{ITEMS}/{item['id']}", a, a.requester)
    assert opened.status_code == 200
    await _rules(world, a, f"{ITEMS}/{item['id']}", ("exclude", "user", a.requester))
    submitted = await raise_request(world, a, a.requester, catalog_item_id=item["id"])
    assert submitted.status_code == 422
    assert {e["code"] for e in submitted.json()["errors"]} == {"catalog_item_not_found"}


async def test_a_rule_change_is_in_the_history_and_refreshes_open_catalogs(world: World) -> None:
    a = world.a
    item = await _item(world, a)
    await _rules(world, a, f"{ITEMS}/{item['id']}", ("include", "site", a.s1))
    changes = await world.sql(
        "SELECT field FROM field_changes WHERE record_type = 'catalog_item' AND record_id = $1",
        uuid.UUID(item["id"]),
    )
    assert "audience" in {c["field"] for c in changes}
    events = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1 AND aggregate_id = $2"
        " AND event_type = 'service_catalog.item.changed' ORDER BY id",
        a.tenant,
        item["id"],
    )
    assert '"audience"' in str(events[-1]["envelope"])


async def test_audience_rules_are_isolated_by_tenant(world: World) -> None:
    a, b = world.a, world.b
    item = await _item(world, a)
    await _rules(world, a, f"{ITEMS}/{item['id']}", ("include", "site", a.s1))
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        rows = (
            await session.execute(
                text("SELECT id FROM catalog_audience_rules WHERE target_id = :t"),
                {"t": uuid.UUID(item["id"])},
            )
        ).all()
    assert rows == []
    assert (
        await world.call("GET", f"{ITEMS}/{item['id']}/audience", b, b.admin)
    ).status_code == 404
