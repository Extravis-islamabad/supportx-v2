"""The built-in buyer role (D-254 point 6): purchase prices, never asset or contract money.

The incident world: org A's admin holds every permission. requester2 is given only the built-in
`buyer` role, so what it reaches is the role's own. Its exact rights, and the rights it never
holds, are pinned without a database in identity_access/tests/test_role_matrix.py.
"""

from typing import Any

import pytest

from conftest import assign_system_role
from tests.db import test_incidents_api
from tests.db.test_contracts_api import _add as _add_contract
from tests.db.test_contracts_api import _type, _vendor
from tests.db.test_incidents_api import World, problem
from tests.db.test_knowledge_api import _match, _new

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

ORDERS = "/procurement/purchase-orders"
PRICED = {"kind": "asset", "item_text": "Dell Latitude laptop", "quantity": 4, "unit_cost": "9"}
# The seeds' own role name, with its en dash (tooling/showcase_procurement.py BUYER).
THEIR_ROLE = "Purchasing \N{EN DASH} buyer"


async def test_a_buyer_raises_priced_orders_but_sees_no_contract_cost(world: World) -> None:
    a = world.a
    buyer = a.requester2
    await assign_system_role(world.db.admin_url, a.tenant, buyer, "buyer")
    vendor = await _vendor(world, a, "Buyer Supplies Ltd")
    # A priced order: raised, read with its prices and totals, a line edited, then cancelled.
    made = await world.call(
        "POST", ORDERS, a, buyer,
        json={"title": "Laptops for the buyers' test", "vendor_id": vendor, "lines": [PRICED]},
        headers=_new(),
    )  # fmt: skip
    assert made.status_code == 201, made.text
    order: dict[str, Any] = made.json()
    assert order["lines"][0]["unit_cost"] == "9.00"
    assert "total" in order
    line = order["lines"][0]["id"]
    edited = await world.call(
        "PATCH", f"{ORDERS}/{order['id']}/lines/{line}", a, buyer,
        json={"unit_cost": "11"}, headers=_match(order["version"]),
    )  # fmt: skip
    assert edited.status_code == 200, edited.text
    order = (await world.call("GET", f"{ORDERS}/{order['id']}", a, buyer)).json()
    assert order["lines"][0]["unit_cost"] == "11.00"
    cancelled = await world.call(
        "POST", f"{ORDERS}/{order['id']}/cancel", a, buyer,
        json={"reason": "Raised in a test"}, headers=_match(order["version"]),
    )  # fmt: skip
    assert cancelled.status_code == 200, cancelled.text
    # Never removing an order (purchase_orders.delete is not the buyer's).
    trash = await world.call(
        "DELETE", f"{ORDERS}/{order['id']}", a, buyer,
        headers=_match(cancelled.json()["version"]),
    )  # fmt: skip
    assert problem(trash)[0] == 403

    # Contracts are read to pick from, without their cost (contracts.view_costs, D-254 2).
    contract = await _add_contract(
        world, a, vendor=vendor, type_id=await _type(world, a), cost="1250.50"
    )
    assert contract.status_code == 201, contract.text
    seen = await world.call("GET", f"/procurement/contracts/{contract.json()['id']}", a, buyer)
    assert seen.status_code == 200, seen.text
    assert "cost" not in seen.json()
    vendors = await world.call("GET", "/procurement/vendors", a, buyer)
    assert vendors.status_code == 200, vendors.text


async def test_the_built_in_buyer_sits_next_to_a_tenant_s_own_buyer_role(world: World) -> None:
    """D-254 5: a tenant that made its own buyer role keeps it unchanged."""
    a = world.a
    own = await world.call(
        "POST", "/roles", a, a.admin,
        json={"name": THEIR_ROLE,
              "permissions": [{"permission": "purchase_orders.view", "scope": "all"}]},
    )  # fmt: skip
    assert own.status_code == 201, own.text
    roles = (await world.call("GET", "/roles", a, a.admin)).json()
    built_in = [r for r in roles if r["key"] == "buyer"]
    assert len(built_in) == 1
    assert built_in[0]["is_system"] is True
    theirs = next(r for r in roles if r["id"] == own.json()["id"])
    assert theirs["is_system"] is False
    assert theirs["name"] == THEIR_ROLE
    assert theirs["key"].startswith("custom_")
