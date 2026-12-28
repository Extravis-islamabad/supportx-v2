"""Whether a product type's devices store data (B9 data-wipe, D-257; lane A's half).

A type says yes, no, or nothing (as its parent); `type_holds_data` reads the nearest answer up the
tree, and a top-level type with none doesn't. Lane B's disposal check calls it at completion, so
it reads the current answer, never a cached one. The setting goes through the type's own API
(If-Match), into its history.
"""

import uuid
from typing import Any

from app.core.tenancy import TenantContext
from app.modules.assets import type_holds_data
from tests.db import test_incidents_api
from tests.db.test_assets_api import BASE
from tests.db.test_incidents_api import Org, World

world = test_incidents_api.world  # the incident world fixture, reused


async def _set(
    world: World, org: Org, type_row: dict[str, Any], value: bool | None
) -> dict[str, Any]:
    changed = await world.call(
        "PATCH", f"{BASE}/product-types/{type_row['id']}", org, org.admin,
        json={"holds_data": value}, headers={"If-Match": f'"{type_row["version"]}"'},
    )  # fmt: skip
    assert changed.status_code == 200, changed.text
    found: dict[str, Any] = changed.json()
    return found


async def _resolved(world: World, org: Org, type_id: str) -> bool:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant, org.admin)) as session:
        return await type_holds_data(session, uuid.UUID(type_id))


async def _type(world: World, org: Org, name: str, parent: str | None) -> dict[str, Any]:
    """A fresh product type of the test's own (never a seeded one another test may change)."""
    body: dict[str, Any] = {
        "api_name": f"wipe_{uuid.uuid4().hex[:8]}",
        "names": {"en": name},
        "parent_id": parent,
    }
    if parent is None:
        body.update({"category": "it", "kind": "asset"})
    made = await world.call(
        "POST", f"{BASE}/product-types", org, org.admin, json=body,
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )  # fmt: skip
    assert made.status_code == 201, made.text
    found: dict[str, Any] = made.json()
    return found


async def test_a_type_stores_data_as_its_nearest_ancestor_says(world: World) -> None:
    a = world.a
    top = await _type(world, a, "Wipe computers", None)
    child = await _type(world, a, "Wipe laptops", top["id"])
    leaf = await _type(world, a, "Wipe thin laptops", child["id"])
    assert (top["holds_data"], child["holds_data"], leaf["holds_data"]) == (None, None, None)
    # Nothing set anywhere up the tree: it doesn't store data.
    assert await _resolved(world, a, leaf["id"]) is False
    top = await _set(world, a, top, value=True)
    assert await _resolved(world, a, leaf["id"]) is True  # two levels up, read now
    # The child says otherwise: the nearest answer wins for it and below it.
    child = await _set(world, a, child, value=False)
    assert await _resolved(world, a, leaf["id"]) is False
    assert await _resolved(world, a, top["id"]) is True
    # Back to "as its parent" (null sent on purpose).
    child = await _set(world, a, child, value=None)
    assert child["holds_data"] is None
    assert await _resolved(world, a, leaf["id"]) is True
    history = await world.sql(
        "SELECT count(*) AS n FROM field_changes WHERE tenant_id = $1 AND field = 'holds_data'",
        a.tenant,
    )
    assert history[0]["n"] >= 3


async def test_another_tenant_never_reads_this_tenants_answer(world: World) -> None:
    a, b = world.a, world.b
    mine = await _set(world, a, await _type(world, a, "Wipe servers", None), value=True)
    assert await _resolved(world, a, mine["id"]) is True
    # A's type ID read in B's session is no type of B's: it doesn't store data, never A's answer.
    assert await _resolved(world, b, mine["id"]) is False
    seen = await world.call("GET", f"{BASE}/product-types", b, b.admin)
    assert mine["id"] not in {t["id"] for t in seen.json()}
