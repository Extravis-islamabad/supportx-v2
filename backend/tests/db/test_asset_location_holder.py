"""An asset held by a location (WP-065, BID-011; migration 0294).

A site holds the asset like a person or a department: one holder at a time, a holding in the
history, the asset put at that site and where in it (0293), in use when it was in stock. A
building, floor or room goes only with a location; an unknown site is refused; moving it within
the same location changes its fields and keeps the one holding.
"""

import uuid
from typing import Any

import pytest

from tests.db import test_incidents_api
from tests.db.test_asset_holders_api import _asset
from tests.db.test_asset_moves_api import _states
from tests.db.test_incidents_api import World, field_codes, problem
from tests.db.test_knowledge_api import _match

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

BASE = "/assets"


async def _place(world: World, asset: dict[str, Any], body: dict[str, Any]) -> Any:  # noqa: ANN401 - httpx response
    a = world.a
    return await world.call(
        "PUT",
        f"{BASE}/{asset['id']}/holder",
        a,
        a.admin,
        json=body,
        headers=_match(asset["version"]),
    )


async def test_a_location_holds_the_asset_at_its_site_and_where_in_it(world: World) -> None:
    a = world.a
    asset = await _asset(world, "Meeting room screen")
    held = await _place(
        world, asset, {"kind": "location", "id": str(a.s1), "building": "HQ", "room": "Board"}
    )
    assert held.status_code == 200, held.text
    body = held.json()
    assert (body["held_at_site_id"], body["site_id"]) == (str(a.s1), str(a.s1))
    assert (body["building"], body["floor"], body["room"]) == ("HQ", None, "Board")
    assert body["owner_user_id"] is None
    assert body["department_id"] is None
    states = await _states(world, a)
    assert body["state_id"] == states["in_use"]  # given to a place: in use (REQ-AST-015)
    holdings = (await world.call("GET", f"{BASE}/{asset['id']}/holdings", a, a.admin)).json()
    assert [(h["holder_kind"], h["holder_id"]) for h in holdings] == [("location", str(a.s1))]
    found = await world.call(
        "GET", f"{BASE}/held-by", a, a.admin, params={"kind": "location", "id": str(a.s1)}
    )
    assert [h["asset"]["id"] for h in found.json()] == [asset["id"]]


async def test_a_move_within_the_same_location_keeps_its_one_holding(world: World) -> None:
    a = world.a
    asset = await _asset(world, "Branch printer")
    held = (await _place(world, asset, {"kind": "location", "id": str(a.s1), "floor": "1"})).json()
    moved = await _place(world, held, {"kind": "location", "id": str(a.s1), "floor": "2"})
    assert moved.status_code == 200, moved.text
    assert moved.json()["floor"] == "2"
    holdings = (await world.call("GET", f"{BASE}/{asset['id']}/holdings", a, a.admin)).json()
    assert len(holdings) == 1  # the same holder: no second holding row
    history = (await world.call("GET", f"{BASE}/{asset['id']}/history", a, a.admin)).json()
    assert [c["field"] for c in history["items"][0]["changes"]] == ["floor"]


async def test_a_place_only_with_a_location_and_only_a_live_site(world: World) -> None:
    a = world.a
    asset = await _asset(world, "Loose laptop")
    person_with_room = await _place(
        world, asset, {"kind": "user", "id": str(a.tech_a), "room": "12"}
    )
    assert field_codes(person_with_room) == {"room": "invalid_choice"}
    nowhere = await _place(world, asset, {"kind": "location", "id": str(uuid.uuid4())})
    assert problem(nowhere)[0] == 422
    assert field_codes(nowhere) == {"holder_id": "asset_holder_not_found"}
