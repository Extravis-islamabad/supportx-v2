"""A consumable's unit cost is money (D-258): only assets.view_financials sees or sets it.

Reads leave it out (absent, never null or 0) for a reader without the right: the record, the
list and every ledger line. Writes that set it (add, change, receive with a cost) are refused in
words; the same writes without a cost go through. The tenant admin sees and sets it as before.
"""

import uuid
from typing import Any

from tests.db import test_incidents_api
from tests.db.test_asset_stock_api import BASE, _consumable, _key, _receive
from tests.db.test_assets_api import _product
from tests.db.test_cmdb_relationships import _given
from tests.db.test_incidents_api import World, problem

world = test_incidents_api.world  # the incident world fixture, reused


async def _as(world: World, user: uuid.UUID, method: str, path: str, **kw: Any) -> Any:  # noqa: ANN401 - httpx response
    return await world.call(method, path, world.a, user, **kw)


async def test_a_reader_without_the_money_right_never_sees_a_unit_cost(world: World) -> None:
    a = world.a
    tag = uuid.uuid4().hex[:6]
    toner = await _consumable(world, f"Cost toner {tag}")
    priced = await world.call(
        "PATCH", f"{BASE}/consumables/{toner['id']}", a, a.admin,
        json={"unit_cost": "12.50"}, headers={"If-Match": f'"{toner["version"]}"'},
    )  # fmt: skip
    assert priced.status_code == 200, priced.text
    assert (await _receive(world, toner, "4", a.s1, unit_cost="11.00")).status_code == 201
    # The admin sees the cost on the record, the list and the ledger.
    seen = await _as(world, a.admin, "GET", f"{BASE}/consumables/{toner['id']}")
    assert seen.json()["unit_cost"] == "12.50"
    ledger = await _as(world, a.admin, "GET", f"{BASE}/consumables/{toner['id']}/ledger")
    assert ledger.json()[0]["unit_cost"] == "11.00"
    # A stock keeper without assets.view_financials: the cost is absent everywhere.
    grants = [("assets.view", "all"), ("assets.manage", "all")]
    await _given(world, a, a.requester, f"Stock keeper {tag}", grants)
    record = await _as(world, a.requester, "GET", f"{BASE}/consumables/{toner['id']}")
    assert record.status_code == 200, record.text
    assert "unit_cost" not in record.json()
    listed = await _as(world, a.requester, "GET", f"{BASE}/consumables")
    mine = next(c for c in listed.json() if c["id"] == toner["id"])
    assert "unit_cost" not in mine
    lines = await _as(world, a.requester, "GET", f"{BASE}/consumables/{toner['id']}/ledger")
    assert lines.json()
    assert all("unit_cost" not in line for line in lines.json())


async def test_setting_a_cost_without_the_money_right_is_refused_in_words(world: World) -> None:
    a = world.a
    tag = uuid.uuid4().hex[:6]
    grants = [("assets.view", "all"), ("assets.manage", "all")]
    await _given(world, a, a.requester, f"Cost keeper {tag}", grants)
    product = await _product(world, a, "toner_and_ink", f"Keeper toner {tag}")
    priced = await _as(
        world, a.requester, "POST", f"{BASE}/consumables",
        json={"product_id": product, "batch_tracked": False, "unit_cost": "3.00"}, headers=_key(),
    )  # fmt: skip
    assert problem(priced)[0] == 403
    made = await _as(
        world, a.requester, "POST", f"{BASE}/consumables",
        json={"product_id": product, "batch_tracked": False}, headers=_key(),
    )  # fmt: skip
    assert made.status_code == 201, made.text
    item = made.json()
    assert "unit_cost" not in item  # the answer to its own write is masked too
    changed = await _as(
        world, a.requester, "PATCH", f"{BASE}/consumables/{item['id']}",
        json={"unit_cost": "4.00"}, headers={"If-Match": f'"{item["version"]}"'},
    )  # fmt: skip
    assert problem(changed)[0] == 403
    received = await _as(
        world, a.requester, "POST", f"{BASE}/consumables/{item['id']}/receipts",
        json={"site_id": str(a.s1), "quantity": "2", "unit_cost": "4.00"}, headers=_key(),
    )  # fmt: skip
    assert problem(received)[0] == 403
    plain = await _as(
        world, a.requester, "POST", f"{BASE}/consumables/{item['id']}/receipts",
        json={"site_id": str(a.s1), "quantity": "2"}, headers=_key(),
    )  # fmt: skip
    assert plain.status_code == 201, plain.text
    assert "unit_cost" not in plain.json()
