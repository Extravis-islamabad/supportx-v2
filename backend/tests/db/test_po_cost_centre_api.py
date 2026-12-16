"""A purchase order names its cost centre by ID (WP-065 B7, D-231, 0271). Real Postgres.

By ID from the picker or by code or English name from older clients, with the ID and the code
both kept; an unknown text is refused, never made into a centre. A retired centre stays on the
order that has it but is refused for a new choice. The ID never reaches history (the code says
which). A centre a live order names can't be deleted, only retired.
"""

import uuid
from typing import Any

import pytest

from tests.db import test_incidents_api
from tests.db.test_contracts_api import _vendor
from tests.db.test_cost_centres_api import BASE as CENTRES
from tests.db.test_cost_centres_api import _centre
from tests.db.test_incidents_api import World, field_codes, problem
from tests.db.test_knowledge_api import _match
from tests.db.test_purchase_orders_api import BASE, _raise

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused


async def _patch(world: World, order: dict[str, Any], **body: Any) -> Any:  # noqa: ANN401 - JSON, response
    a = world.a
    return await world.call(
        "PATCH", f"{BASE}/{order['id']}", a, a.admin, json=body, headers=_match(order["version"])
    )


async def test_an_order_names_its_cost_centre_by_id_or_by_code_and_keeps_both(
    world: World,
) -> None:
    a = world.a
    vendor = await _vendor(world, a, "Dell Technologies")
    it = await _centre(world, a, "CC-6100")
    finance = await _centre(world, a, "CC-6200")

    by_id = await _raise(world, a, vendor=vendor, cost_centre_id=it["id"])
    assert by_id.status_code == 201, by_id.text
    assert (by_id.json()["cost_centre_id"], by_id.json()["cost_centre"]) == (it["id"], "CC-6100")

    by_code = await _raise(world, a, vendor=vendor, cost_centre=" cc-6200 ")
    assert by_code.status_code == 201, by_code.text
    assert (by_code.json()["cost_centre_id"], by_code.json()["cost_centre"]) == (
        finance["id"],
        "CC-6200",
    )
    unknown = await _raise(world, a, vendor=vendor, cost_centre="NOPE-1")
    assert field_codes(unknown) == {"cost_centre": "cost_centre_unknown"}

    # Changed by ID; cleared clears both.
    order = by_id.json()
    moved = await _patch(world, order, cost_centre_id=finance["id"])
    assert moved.status_code == 200, moved.text
    assert (moved.json()["cost_centre_id"], moved.json()["cost_centre"]) == (
        finance["id"],
        "CC-6200",
    )
    cleared = await _patch(world, moved.json(), cost_centre_id=None)
    assert (cleared.json()["cost_centre_id"], cleared.json()["cost_centre"]) == (None, None)

    # The ID never reaches history: the code beside it says which.
    fields = await world.sql(
        "SELECT field FROM field_changes WHERE tenant_id = $1 AND record_id = $2",
        a.tenant,
        uuid.UUID(order["id"]),
    )
    assert "cost_centre" in {r["field"] for r in fields}
    assert "cost_centre_id" not in {r["field"] for r in fields}


async def test_a_retired_centre_stays_on_its_order_and_a_named_one_is_never_deleted(
    world: World,
) -> None:
    a = world.a
    vendor = await _vendor(world, a, "HP Pakistan")
    centre = await _centre(world, a, "CC-6300")
    made = await _raise(world, a, vendor=vendor, cost_centre_id=centre["id"])
    assert made.status_code == 201, made.text
    retired = await world.call(
        "PATCH", f"{CENTRES}/{centre['id']}", a, a.admin,
        json={"is_active": False}, headers=_match(centre["version"]),
    )  # fmt: skip
    assert retired.status_code == 200, retired.text
    # Kept where it is: the order can be saved with its retired centre unchanged.
    kept = await _patch(world, made.json(), cost_centre_id=centre["id"], title="Kept")
    assert kept.status_code == 200, kept.text
    # Refused as a new choice, by ID or by code.
    fresh = await _raise(world, a, vendor=vendor, cost_centre_id=centre["id"])
    assert field_codes(fresh) == {"cost_centre_id": "cost_centre_inactive"}
    by_code = await _raise(world, a, vendor=vendor, cost_centre="CC-6300")
    assert field_codes(by_code) == {"cost_centre": "cost_centre_inactive"}
    # A live order names it: removing it is refused (retire instead).
    gone = await world.call(
        "DELETE", f"{CENTRES}/{centre['id']}", a, a.admin, headers=_match(retired.json()["version"])
    )
    assert problem(gone) == (409, "cost_centre_in_use")


async def test_another_orgs_cost_centre_is_unknown(world: World) -> None:
    a, b = world.a, world.b
    vendor = await _vendor(world, a, "Lenovo")
    theirs = await _centre(world, b, "CC-6400")
    refused = await _raise(world, a, vendor=vendor, cost_centre_id=theirs["id"])
    assert field_codes(refused) == {"cost_centre_id": "unknown_value"}
    by_code = await _raise(world, a, vendor=vendor, cost_centre="CC-6400")
    assert field_codes(by_code) == {"cost_centre": "cost_centre_unknown"}
