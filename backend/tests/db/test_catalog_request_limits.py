"""How often a person may request an item (REQ-CAT-022, 0225). Real PostgreSQL with RLS.

The incident world's requester asks for items made by the admin. A request over the item's
limit is refused naming the earlier one (AC1), or accepted with an extra approval stage (AC2).
Cancelled requests do not count; a request for someone else counts for that person.
"""

import asyncio
import uuid
from typing import Any

import pytest

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import Org, World
from tests.db.test_service_requests_api import an_item, raise_request

pytestmark = MODULE_LOOP
__all__ = ["module_world", "shared_world"]  # the fixture, re-used

LIMIT_ONCE = {"request_limit": 1, "request_limit_days": 730}


async def _ask(world: World, org: Org, item: dict[str, Any], **extra: Any) -> Any:  # noqa: ANN401 - httpx response
    return await raise_request(
        world, org, org.requester, catalog_item_id=item["id"], answers={"model": "air"}, **extra
    )


async def test_req_cat_022_ac1_a_second_laptop_is_refused_naming_the_first(world: World) -> None:
    a = world.a
    item = await an_item(world, a, **LIMIT_ONCE, over_limit="refuse")
    first = await _ask(world, a, item)
    assert first.status_code == 201, first.text
    second = await _ask(world, a, item)
    assert second.status_code == 422, second.text
    (problem,) = second.json()["errors"]
    assert problem["code"] == "catalog_item_limit_reached"
    assert problem["params"]["earlier"] == first.json()["display_id"]  # names the earlier one


async def test_req_cat_022_ac2_over_the_limit_it_gets_an_extra_approval(world: World) -> None:
    a = world.a
    item = await an_item(world, a, **LIMIT_ONCE, over_limit="extra_approval")
    first = await _ask(world, a, item)
    assert first.status_code == 201, first.text
    assert first.json()["approval_status"] != "pending"  # within the limit: no approval
    second = await _ask(world, a, item)
    assert second.status_code == 201, second.text
    assert (second.json()["status"], second.json()["approval_status"]) == (
        "awaiting_approval",
        "pending",
    )


async def test_cancelled_requests_do_not_count_and_others_count_for_their_person(
    world: World,
) -> None:
    a = world.a
    item = await an_item(world, a, **LIMIT_ONCE, over_limit="refuse")
    first = await _ask(world, a, item)
    assert first.status_code == 201, first.text
    await world.sql(
        "UPDATE work_items SET status_category = 'canceled' WHERE id = $1",
        uuid.UUID(first.json()["id"]),
    )
    again = await _ask(world, a, item)
    assert again.status_code == 201, again.text  # the cancelled one is not counted
    # The admin asking for requester 2 counts for requester 2, not for the admin.
    for_other = await raise_request(
        world,
        a,
        a.admin,
        catalog_item_id=item["id"],
        answers={"model": "air"},
        requester_id=str(a.requester2),
    )
    assert for_other.status_code == 201, for_other.text


async def test_on_behalf_the_earlier_request_is_named_only_to_who_may_see_it(
    world: World,
) -> None:
    """The coordinator: asking for someone never reveals their other requests' numbers."""
    a = world.a
    item = await an_item(world, a, **LIMIT_ONCE, over_limit="refuse")  # group GA's requests
    theirs = await raise_request(
        world, a, a.requester2, catalog_item_id=item["id"], answers={"model": "air"}
    )
    assert theirs.status_code == 201, theirs.text
    # A colleague in the same department asks for requester 2 (REQ-SR-011) but cannot open
    # requester 2's own request: the same code, with no number.
    finance = uuid.uuid4()
    await world.sql(
        "INSERT INTO departments (id, tenant_id, name) VALUES ($1, $2, 'Finance')",
        finance,
        a.tenant,
    )
    await world.sql(
        "UPDATE users SET department_id = $1 WHERE id = ANY($2::uuid[])",
        finance,
        [a.requester, a.requester2],
    )
    for_them = await raise_request(
        world,
        a,
        a.requester,
        catalog_item_id=item["id"],
        answers={"model": "air"},
        on_behalf_of_id=str(a.requester2),
    )
    assert for_them.status_code == 422, for_them.text
    (problem,) = for_them.json()["errors"]
    assert problem["code"] == "catalog_item_limit_reached"
    assert problem["params"] == {}  # fully generic: no number, count or period
    assert theirs.json()["display_id"] not in for_them.text
    # The admin sees it: named.
    by_admin = await raise_request(
        world,
        a,
        a.admin,
        catalog_item_id=item["id"],
        answers={"model": "air"},
        on_behalf_of_id=str(a.requester2),
    )
    assert by_admin.json()["errors"][0]["params"]["earlier"] == theirs.json()["display_id"]


async def test_over_the_limit_without_approval_a_manager_never_approves_it_alone(
    world: World,
) -> None:
    """Lane B: on a self-approval item with no approval, the extra stage is not self-approvable."""
    a = world.a
    item = await an_item(world, a, **LIMIT_ONCE, over_limit="extra_approval")
    # No approvers (so no approval) but self-approval on: the item as lane B described it.
    await world.sql(
        'UPDATE catalog_items SET approval = \'{"approvers": [], "self_approval": true}\'::jsonb'
        " WHERE id = $1",
        uuid.UUID(item["id"]),
    )
    # The admin manages requester 2 and asks for them twice.
    await world.sql("UPDATE users SET manager_id = $1 WHERE id = $2", a.admin, a.requester2)
    first = await raise_request(
        world,
        a,
        a.admin,
        catalog_item_id=item["id"],
        answers={"model": "air"},
        on_behalf_of_id=str(a.requester2),
    )
    assert first.status_code == 201, first.text
    second = await raise_request(
        world,
        a,
        a.admin,
        catalog_item_id=item["id"],
        answers={"model": "air"},
        on_behalf_of_id=str(a.requester2),
    )
    assert second.status_code == 201, second.text
    assert second.json()["approval_status"] == "pending"
    approver = await world.sql(
        "SELECT approver_id FROM work_item_approvals WHERE tenant_id = $1 AND work_item_id = $2",
        a.tenant,
        uuid.UUID(second.json()["id"]),
    )
    assert all(row["approver_id"] != a.admin for row in approver)  # never the asker themselves


async def test_two_submits_at_the_limit_never_both_pass(world: World) -> None:
    """Lane B: count and insert are serialised per item and person."""
    a = world.a
    item = await an_item(world, a, **LIMIT_ONCE, over_limit="refuse")
    one, two = await asyncio.gather(_ask(world, a, item), _ask(world, a, item))
    assert sorted([one.status_code, two.status_code]) == [201, 422], (one.text, two.text)


async def test_a_limit_is_whole_or_absent(world: World) -> None:
    a = world.a
    item = await an_item(world, a)
    half = await world.call(
        "PATCH",
        f"/catalog/items/{item['id']}",
        a,
        a.admin,
        json={"request_limit": 2},
        headers={"If-Match": f'"{item["version"]}"'},
    )
    assert half.status_code == 422, half.text
    fields = {e["field"] for e in half.json()["errors"]}
    assert fields == {"body.request_limit_days", "body.over_limit"}
    whole = await world.call(
        "PATCH",
        f"/catalog/items/{item['id']}",
        a,
        a.admin,
        json={"request_limit": 2, "request_limit_days": 30, "over_limit": "refuse"},
        headers={"If-Match": f'"{item["version"]}"'},
    )
    assert whole.status_code == 200, whole.text
    assert (whole.json()["request_limit"], whole.json()["over_limit"]) == (2, "refuse")


@pytest.mark.parametrize("bad", [{"over_limit": "maybe"}])
async def test_an_unknown_over_limit_is_refused(world: World, bad: dict[str, Any]) -> None:
    a = world.a
    item = await an_item(world, a)
    refused = await world.call(
        "PATCH",
        f"/catalog/items/{item['id']}",
        a,
        a.admin,
        json={"request_limit": 1, "request_limit_days": 30, **bad},
        headers={"If-Match": f'"{item["version"]}"'},
    )
    assert refused.status_code == 422, refused.text
