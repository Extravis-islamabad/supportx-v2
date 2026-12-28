"""Receive-only reads for mobile receiving (WP-065 B3-3; lane C's item 22). Real Postgres.

A store-keeper holds purchase_orders.receive WITHOUT purchase_orders.view: they list the orders
waiting for goods, open one, and receive it, never seeing money. The exact field sets are pinned
(no price, cost, tax, total, currency amount or cost centre). Not receivable and not found
answer alike (404). Another tenant's orders are out of reach (RLS).
"""

import re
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
    "deliver_site_name", "needed_by", "open_lines", "open_units",
}  # fmt: skip
LINE_FIELDS = {
    "id", "kind", "item_text", "quantity", "received_quantity", "open", "makes_records",
}  # fmt: skip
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
    # VMQA-62: free text (no catalogue product): receiving counts it and makes no asset.
    assert detail.json()["lines"][0]["makes_records"] is False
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


_MONEY_OR_CONTACT = ("cost", "price", "total", "amount", "tax", "currency", "email", "phone",
                     "fax", "address", "contact", "website", "cost_centre")  # fmt: skip
# An amount key ends in one of these: unit_cost, line_total, subtotal, tax_amount, total, price.
_AMOUNT = re.compile(r"(^|_)(cost|price|total|subtotal|amount)$")


def _keys(value: Any) -> set[str]:  # noqa: ANN401 - any JSON
    """Every key anywhere in a JSON document."""
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in _keys(v)}
    return set()


async def test_no_receive_only_response_carries_money_or_vendor_contact(world: World) -> None:
    """The coordinator's check (B3-3): neither a key nor a value. A vendor with every contact
    field filled and a distinctive price; the list, the order and the receipt the store-keeper
    gets back hold none of it, at any depth."""
    a = world.a
    await _grant(world, a.tech_c, ["purchase_orders.receive"])  # receive only, no view
    stamp = uuid.uuid4().hex[:6]
    digits = str(uuid.uuid4().int)[:7]  # a phone number must be digits
    contact = {
        "contact_person": f"Pat {stamp}", "address": f"7 Quay {stamp}",
        "email": f"sales-{stamp}@vendor.example", "phone": f"+92 51 {digits}",
        "fax": f"+92 51 9{digits}", "website": f"https://{stamp}.vendor.example",
    }  # fmt: skip
    made = await world.call(
        "POST", "/procurement/vendors", a, a.admin,
        json={"name": f"Vendor {stamp}", "currency": "PKR", **contact}, headers=_new(),
    )  # fmt: skip
    assert made.status_code == 201, made.text
    line = {**LAPTOPS, "unit_cost": "350017"}  # 20 x 350017 = 7000340
    raised = await _raise(world, a, vendor=made.json()["id"], title=f"Quay {stamp}", lines=[line])
    order = (await _act(world, a, raised.json(), "submit")).json()
    order = (await _act(world, a, order, "mark_ordered")).json()
    listed = await world.call("GET", BASE, a, a.tech_c, params={"q": stamp})
    detail = await world.call("GET", f"{BASE}/{order['id']}", a, a.tech_c)
    took = await world.call(
        "POST", f"/procurement/purchase-orders/{order['id']}/receipts", a, a.tech_c,
        json={"lines": [{"line_id": detail.json()["lines"][0]["id"], "quantity": 1}]},
        headers=_new(),
    )  # fmt: skip
    for response in (listed, detail, took):
        assert response.status_code in (200, 201), response.text
        # No price, total or vendor contact as a value, at any depth, in any of the three.
        for secret in ("350017", "7000340", *contact.values()):
            assert secret not in response.text, secret
        # No amount key anywhere (the receipt's order withholds them without view_costs, D-164).
        assert not {k for k in _keys(response.json()) if _AMOUNT.search(k)}
    # The receive-only reads hold no money-related or contact key at all.
    for response in (listed, detail):
        assert not {
            k for k in _keys(response.json()) if any(word in k for word in _MONEY_OR_CONTACT)
        }, response.text
    assert listed.json()["items"][0]["vendor_name"] == f"Vendor {stamp}"  # the name only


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


async def test_an_order_that_leaves_receiving_answers_404_and_leaves_the_list(
    world: World,
) -> None:
    """Lane C's phone page reads a 404 after a successful read as "nothing left to receive": every
    way an order leaves the receiving path (received in full, closed short, cancelled) answers
    404 purchase_order_not_found on the one-order read and drops it from the list."""
    a = world.a
    await _grant(world, a.tech_c, ["purchase_orders.receive"])  # receive only, no view
    stamp = uuid.uuid4().hex[:6]

    async def receive(order: dict[str, Any], quantity: int) -> dict[str, Any]:
        line = (await world.call("GET", f"{BASE}/{order['id']}", a, a.tech_c)).json()["lines"][0]
        took = await world.call(
            "POST", f"/procurement/purchase-orders/{order['id']}/receipts", a, a.tech_c,
            json={"lines": [{"line_id": line["id"], "quantity": quantity}]}, headers=_new(),
        )  # fmt: skip
        assert took.status_code == 201, took.text
        return dict(took.json()["order"])

    waiting = await _ordered(world, a, f"Still {stamp}")  # stays ordered: the list is not empty
    received = await _ordered(world, a, f"Full {stamp}")
    assert (await receive(received, 20))["status"] == "received"
    closed = await _ordered(world, a, f"Short {stamp}")
    partly = await receive(closed, 5)
    assert partly["status"] == "partly_received"
    shut = await _act(world, a, partly, "close", reason="The rest won't come")
    assert shut.json()["status"] == "closed", shut.text
    canceled = await _ordered(world, a, f"Off {stamp}")
    off = await _act(world, a, canceled, "cancel", reason="Vendor can't deliver")
    assert off.json()["status"] == "canceled", off.text
    for order in (received, closed, canceled):
        assert problem(await world.call("GET", f"{BASE}/{order['id']}", a, a.tech_c)) == (
            404,
            "purchase_order_not_found",
        )
    listed = await world.call("GET", BASE, a, a.tech_c, params={"q": stamp})
    assert listed.status_code == 200, listed.text
    assert [i["id"] for i in listed.json()["items"]] == [waiting["id"]]  # only the one left


async def test_item_22_the_receiving_sheet_codes_carry_the_number_behind_the_same_gate(
    world: World,
) -> None:
    """Annexure B item 22 (4b): a QR code and a Code 128 barcode of the order's number for its
    receiving sheet, as SVG images (data: URIs, never markup). Lane B's conditions: the receive-only
    read's own gate (receive right, receivable, visible): 403 without the right, 404 for a draft,
    for another tenant and for an order that left receiving."""
    import base64  # noqa: PLC0415 - this test only

    a, b = world.a, world.b
    await _grant(world, a.tech_c, ["purchase_orders.receive"])  # receive only, no view
    stamp = uuid.uuid4().hex[:6]
    order = await _ordered(world, a, f"Sheet {stamp}")
    codes = await world.call("GET", f"{BASE}/{order['id']}/codes", a, a.tech_c)
    assert codes.status_code == 200, codes.text
    body = codes.json()
    assert set(body) == {"number", "qr", "code128"}
    assert body["number"] == order["display_id"]
    for key in ("qr", "code128"):
        prefix = "data:image/svg+xml;base64,"
        assert body[key].startswith(prefix)
        svg = base64.b64decode(body[key][len(prefix) :]).decode("utf-8")
        assert svg.startswith('<svg xmlns="http://www.w3.org/2000/svg"')  # decodes as an image
        assert "<script" not in svg
        assert "viewBox" in svg  # sized by the sheet, not fixed
    # The same gate as the read.
    assert (
        await world.call("GET", f"{BASE}/{order['id']}/codes", a, a.requester)
    ).status_code == 403
    draft = (
        await _raise(world, a, vendor=await _vendor(world, a, f"V {stamp}"), lines=[LAPTOPS])
    ).json()
    assert problem(await world.call("GET", f"{BASE}/{draft['id']}/codes", a, a.tech_c)) == (
        404,
        "purchase_order_not_found",
    )
    assert problem(await world.call("GET", f"{BASE}/{order['id']}/codes", b, b.admin)) == (
        404,
        "purchase_order_not_found",
    )
