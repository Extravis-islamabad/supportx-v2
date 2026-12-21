"""Receive-only reads for mobile receiving (WP-065 B3-3; lane C's item 22). Real Postgres.

A store-keeper holds purchase_orders.receive WITHOUT purchase_orders.view: they list the orders
waiting for goods, open one, and receive it, never seeing money. The exact field sets are pinned
(no price, cost, tax, total, currency amount or cost centre). Not receivable and not found
answer alike (404). Another tenant's orders are out of reach (RLS).
"""

import uuid
from typing import Any

import pytest

from tests.db import test_incidents_api
from tests.db.test_contracts_api import _grant, _vendor
from tests.db.test_incidents_api import Org, World, problem
from tests.db.test_knowledge_api import _new
from tests.db.test_purchase_orders_api import _act, _raise

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

BASE = "/procurement/receivable-orders"
ORDER_FIELDS = {
    "id", "display_id", "title", "status", "version", "vendor_name", "deliver_site_id",
    "deliver_site_name", "open_lines", "open_units",
}  # fmt: skip
LINE_FIELDS = {"id", "kind", "item_text", "quantity", "received_quantity", "open"}
LAPTOPS = {"kind": "asset", "item_text": "Latitude 5450", "quantity": 20, "unit_cost": "350000"}


async def _ordered(world: World, org: Org, title: str) -> dict[str, Any]:
    vendor = await _vendor(world, org, f"Vendor {uuid.uuid4().hex[:8]}")
    made = await _raise(world, org, vendor=vendor, title=title, lines=[LAPTOPS])
    order = (await _act(world, org, made.json(), "submit")).json()
    return dict((await _act(world, org, order, "mark_ordered")).json())


async def test_a_storekeeper_lists_opens_and_receives_without_seeing_money(world: World) -> None:
    a = world.a
    await _grant(world, a.tech_c, ["purchase_orders.receive"])  # receive only, no view
    stamp = uuid.uuid4().hex[:6]
    order = await _ordered(world, a, f"Docks {stamp}")
    draft = (
        await _raise(world, a, vendor=await _vendor(world, a, f"V {stamp}"), lines=[LAPTOPS])
    ).json()
    # The list: receivable orders only, searched by title or number, no money.
    listed = await world.call("GET", BASE, a, a.tech_c, params={"q": stamp})
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    assert [i["id"] for i in items] == [order["id"]]
    assert set(items[0]) == ORDER_FIELDS
    assert (items[0]["open_lines"], items[0]["open_units"]) == (1, 20)
    by_number = await world.call("GET", BASE, a, a.tech_c, params={"q": order["display_id"]})
    assert [i["id"] for i in by_number.json()["items"]] == [order["id"]]
    # One order: its lines and what is open, no money; a draft is "not found" alike.
    detail = await world.call("GET", f"{BASE}/{order['id']}", a, a.tech_c)
    assert detail.status_code == 200, detail.text
    assert set(detail.json()) == ORDER_FIELDS | {"lines"}
    assert set(detail.json()["lines"][0]) == LINE_FIELDS
    assert detail.headers["ETag"] == f'"{order["version"]}"'
    assert problem(await world.call("GET", f"{BASE}/{draft['id']}", a, a.tech_c)) == (
        404,
        "purchase_order_not_found",
    )
    # The normal order read stays closed to them; receiving works.
    assert (
        await world.call("GET", f"/procurement/purchase-orders/{order['id']}", a, a.tech_c)
    ).status_code == 403
    took = await world.call(
        "POST", f"/procurement/purchase-orders/{order['id']}/receipts", a, a.tech_c,
        json={"lines": [{"line_id": detail.json()["lines"][0]["id"], "quantity": 5}]},
        headers=_new(),
    )  # fmt: skip
    assert took.status_code == 201, took.text
    after = (await world.call("GET", f"{BASE}/{order['id']}", a, a.tech_c)).json()
    assert (after["status"], after["open_units"]) == ("partly_received", 15)


async def test_without_the_receive_right_and_across_tenants_nothing(world: World) -> None:
    a, b = world.a, world.b
    order = await _ordered(world, a, f"Bay {uuid.uuid4().hex[:6]}")
    assert (await world.call("GET", BASE, a, a.requester)).status_code == 403
    other = await world.call("GET", f"{BASE}/{order['id']}", b, b.admin)
    assert problem(other) == (404, "purchase_order_not_found")
    assert order["id"] not in {
        i["id"] for i in (await world.call("GET", BASE, b, b.admin)).json()["items"]
    }


async def test_the_list_pages_with_a_cursor(world: World) -> None:
    a = world.a
    stamp = uuid.uuid4().hex[:6]
    made = [await _ordered(world, a, f"Page {stamp} {n}") for n in range(3)]
    first = (await world.call("GET", BASE, a, a.admin, params={"q": stamp, "limit": 2})).json()
    assert len(first["items"]) == 2 and first["next_cursor"]  # noqa: PT018
    rest = (
        await world.call(
            "GET", BASE, a, a.admin, params={"q": stamp, "limit": 2, "cursor": first["next_cursor"]}
        )
    ).json()
    assert [i["id"] for i in first["items"] + rest["items"]] == [m["id"] for m in made]
    assert rest["next_cursor"] is None
    bad = await world.call("GET", BASE, a, a.admin, params={"cursor": "not-a-cursor"})
    assert problem(bad) == (400, "invalid_cursor")
