"""An asset's building, floor and room beside its site (WP-065, BID-005; migration 0293).

Saved and read back with history; too long is refused field by field; lists filter and sort by
them; reports group by them, each value named as typed; a technician working a ticket on the
asset may change where it is (D-157's limited fields), and nothing else.
"""

import json
from typing import Any

import pytest

from tests.db import test_incidents_api
from tests.db.test_asset_d157_api import _patch as _tech_patch
from tests.db.test_asset_d157_api import _requesters_asset, _ticket
from tests.db.test_assets_api import _add, _patch, _product
from tests.db.test_incidents_api import CONSOLE, World, field_codes

pytestmark = [pytest.mark.db, pytest.mark.valkey]
world = test_incidents_api.world  # the incident world fixture, reused

BASE = "/assets"


async def _asset(world: World, name: str, **where: str) -> dict[str, Any]:
    a = world.a
    laptop = await _product(world, a, "laptop", f"Product {name}")
    made = await _add(world, a, {"name": name, "product_id": laptop, **where})
    assert made.status_code == 201, made.text
    return dict(made.json())


async def test_building_floor_and_room_are_saved_with_history_and_checked(world: World) -> None:
    a = world.a
    asset = await _asset(
        world, "Branch laptop", site_id=str(a.s1), building="Tower B", floor="3", room="301"
    )
    assert (asset["site_id"], asset["building"], asset["floor"], asset["room"]) == (
        str(a.s1),
        "Tower B",
        "3",
        "301",
    )
    moved = await _patch(world, a, asset, {"floor": "4", "room": "  "})
    assert moved.status_code == 200, moved.text
    assert (moved.json()["floor"], moved.json()["room"]) == ("4", None)  # blank clears
    history = await world.call("GET", f"{BASE}/{asset['id']}/history", a, a.admin)
    newest = history.json()["items"][0]
    assert sorted(c["field"] for c in newest["changes"]) == ["floor", "room"]
    too_long = await _patch(
        world, a, moved.json(), {"building": "b" * 101, "floor": "f" * 41, "room": "r" * 61}
    )
    assert too_long.status_code == 422, too_long.text
    assert set(field_codes(too_long)) >= {"building", "floor", "room"}


async def test_lists_filter_and_sort_by_building_floor_and_room(world: World) -> None:
    a = world.a
    for name, building, room in (
        ("Desk PC 1", "Tower A", "12"),
        ("Desk PC 2", "Tower B", "03"),
        ("Desk PC 3", "Tower B", "07"),
    ):
        await _asset(world, name, building=building, room=room)
    found = await world.call(
        "GET",
        f"{BASE}?sort=room&filter="
        + json.dumps({"field": "building", "op": "eq", "value": "Tower B"}),
        a,
        a.admin,
    )
    assert found.status_code == 200, found.text
    assert [x["name"] for x in found.json()["items"]] == ["Desk PC 2", "Desk PC 3"]


async def test_a_report_groups_assets_by_building_named_as_typed(world: World) -> None:
    from app.modules.analytics.domain.builtin import BUILTIN  # noqa: PLC0415 - this test only

    a = world.a
    for name, building in (("Rack 1", "Data hall"), ("Rack 2", "Data hall"), ("Kiosk", "Lobby")):
        await _asset(world, name, building=building)
    definition = BUILTIN["assets_by_state"].definition.model_dump(mode="json")
    definition["group_by"] = [{"field": "building"}]
    ran = await world.call(
        "POST",
        "/reports/run",
        a,
        a.admin,
        json={"definition": definition, "language": "en"},
        headers=CONSOLE,
    )
    assert ran.status_code == 200, ran.text
    body = ran.json()
    counts = {row["keys"][0]: row["values"][0] for row in body["rows"]}
    assert counts["Data hall"] == 2
    assert counts["Lobby"] == 1
    # Named as typed: a name, when the run gives one, is the text itself, never a code.
    assert body.get("names", {}).get("building", {}).get("Data hall", "Data hall") == "Data hall"


async def test_a_technician_on_the_ticket_may_change_where_the_asset_is_and_nothing_else(
    world: World,
) -> None:
    """D-157: building, floor and room join the location as what the ticket path may change."""
    a = world.a
    laptop = await _requesters_asset(world, "Where laptop")
    await _ticket(world, laptop, a.tech_a)
    moved = await _tech_patch(world, a.tech_a, laptop, building="Annex", floor="1", room="104")
    assert moved.status_code == 200, moved.text
    assert (moved.json()["building"], moved.json()["floor"], moved.json()["room"]) == (
        "Annex",
        "1",
        "104",
    )
    renamed = await _tech_patch(world, a.tech_a, moved.json(), name="Renamed")
    assert renamed.status_code == 403, renamed.text
