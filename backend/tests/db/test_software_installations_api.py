"""Installations and licence allocation over HTTP (WP-065 L4; SAM-005, -013; 0255). Real Postgres.

An installation is never refused for want of a seat (it stays unlicensed); allocation stops at
the licence's allowed uses, under the licence's row lock, so two people can't both take the last
seat; auto-allocate takes the site's licence before the organisation's; uninstalling frees the
seat. Both tables are isolated per tenant.
"""

import asyncio
import uuid
from typing import Any

import httpx

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_assets_api import _add as _add_asset
from tests.db.test_assets_api import _product
from tests.db.test_incidents_api import CONSOLE, Org, World, problem
from tests.db.test_software_licences_api import _licence, _title, _types

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixtures, re-used

BASE = "/software"


def _key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4()), **CONSOLE}


async def _asset(world: World, org: Org, **body: Any) -> dict[str, Any]:  # noqa: ANN401 - JSON
    product = await _product(world, org, "laptop", f"Laptop {uuid.uuid4().hex[:6]}")
    made = await _add_asset(world, org, {"name": "Laptop", "product_id": product, **body})
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _install(world: World, org: Org, asset: str, title: str) -> httpx.Response:
    return await world.call(
        "POST", f"{BASE}/installations", org, org.admin,
        json={"asset_id": asset, "title_id": title}, headers=_key(),
    )  # fmt: skip


async def _seats(world: World, org: Org, title: str, quantity: int, **body: Any) -> str:  # noqa: ANN401 - JSON
    volume = (await _types(world, org))["volume"]
    made = await _licence(
        world, org, title_id=title, licence_type_id=volume["id"], quantity=quantity, **body
    )
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


async def _allocate(world: World, org: Org, licence: str, installation: str) -> httpx.Response:
    return await world.call(
        "POST", f"{BASE}/licences/{licence}/allocations", org, org.admin,
        json={"installation_id": installation}, headers=_key(),
    )  # fmt: skip


async def test_an_installation_is_never_refused_for_want_of_a_seat(world: World) -> None:
    """The coordinator, 12-17: no free licence → installed and unlicensed (L5's over-deployed)."""
    a = world.a
    title = (await _title(world, a))["id"]
    asset = await _asset(world, a)
    made = await _install(world, a, asset["id"], title)
    assert made.status_code == 201, made.text
    listed = await world.call("GET", f"{BASE}/installations?title_id={title}", a, a.tech_a)
    [row] = listed.json()["items"]
    assert (row["source"], row["licence_id"]) == ("manual", None)
    again = await _install(world, a, asset["id"], title)
    assert problem(again) == (409, "software_installation_exists")


async def test_allocation_stops_at_the_allowed_uses(world: World) -> None:
    """REQ-SAM-013 AC2."""
    a = world.a
    title = (await _title(world, a))["id"]
    licence = await _seats(world, a, title, 1)
    one = (await _install(world, a, (await _asset(world, a))["id"], title)).json()
    two = (await _install(world, a, (await _asset(world, a))["id"], title)).json()
    assert (await _allocate(world, a, licence, one["id"])).status_code == 201
    full = await _allocate(world, a, licence, two["id"])
    assert problem(full) == (409, "software_licence_full")
    assert full.json()["params"] == {"allowed": 1}
    seats = (await world.call("GET", f"{BASE}/licences/{licence}/allocations", a, a.admin)).json()
    assert (len(seats["items"]), seats["allowed"]) == (1, 1)


async def test_two_people_racing_for_the_last_seat_one_wins(world: World) -> None:
    a = world.a
    title = (await _title(world, a))["id"]
    licence = await _seats(world, a, title, 1)
    first = (await _install(world, a, (await _asset(world, a))["id"], title)).json()
    second = (await _install(world, a, (await _asset(world, a))["id"], title)).json()
    both = await asyncio.gather(
        _allocate(world, a, licence, first["id"]), _allocate(world, a, licence, second["id"])
    )
    assert sorted(r.status_code for r in both) == [201, 409]


async def test_auto_allocate_takes_the_sites_licence_first_and_reports_the_rest(
    world: World,
) -> None:
    """REQ-SAM-013 AC1."""
    a = world.a
    title = (await _title(world, a))["id"]
    org_wide = await _seats(world, a, title, 5)
    site = await _seats(world, a, title, 1, org_wide=False, site_id=str(a.s1))
    here = (
        await _install(world, a, (await _asset(world, a, site_id=str(a.s1)))["id"], title)
    ).json()
    done = await world.call(
        "POST", f"{BASE}/titles/{title}/auto-allocate", a, a.admin, headers=_key()
    )
    assert done.status_code == 200, done.text
    assert done.json() == {"allocated": 1, "unlicensed": 0}
    listed = (await world.call("GET", f"{BASE}/installations?title_id={title}", a, a.admin)).json()
    assert {r["id"]: r["licence_id"] for r in listed["items"]} == {here["id"]: site}
    assert org_wide != site


async def test_uninstalling_frees_the_seat(world: World) -> None:
    """REQ-SAM-013 AC3."""
    a = world.a
    title = (await _title(world, a))["id"]
    licence = await _seats(world, a, title, 1)
    gone = (await _install(world, a, (await _asset(world, a))["id"], title)).json()
    assert (await _allocate(world, a, licence, gone["id"])).status_code == 201
    out = await world.call(
        "POST", f"{BASE}/installations/{gone['id']}/uninstall", a, a.admin,
        headers={"If-Match": f'"{gone["version"]}"', **CONSOLE},
    )  # fmt: skip
    assert out.status_code == 200, out.text
    nxt = (await _install(world, a, (await _asset(world, a))["id"], title)).json()
    assert (await _allocate(world, a, licence, nxt["id"])).status_code == 201


async def test_reading_needs_software_view_and_writing_software_manage(world: World) -> None:
    a = world.a
    title = (await _title(world, a))["id"]
    asset = await _asset(world, a)
    tech = await world.call(
        "POST", f"{BASE}/installations", a, a.tech_a,
        json={"asset_id": asset["id"], "title_id": title}, headers=_key(),
    )  # fmt: skip
    assert tech.status_code == 403, tech.text
    requester = await world.call("GET", f"{BASE}/installations?title_id={title}", a, a.requester)
    assert requester.status_code == 403, requester.text


async def test_installations_and_allocations_are_isolated_per_tenant(world: World) -> None:
    a, b = world.a, world.b
    title = (await _title(world, a))["id"]
    licence = await _seats(world, a, title, 2)
    mine = (await _install(world, a, (await _asset(world, a))["id"], title)).json()
    assert (await _allocate(world, a, licence, mine["id"])).status_code == 201
    theirs = await world.call("GET", f"{BASE}/installations?title_id={title}", b, b.admin)
    assert theirs.json()["items"] == []
    cross = await world.call(
        "POST", f"{BASE}/licences/{licence}/allocations", b, b.admin,
        json={"installation_id": mine["id"]}, headers=_key(),
    )  # fmt: skip
    assert cross.status_code == 404, cross.text
    for table in ("software_installations", "software_allocations"):
        rows = await world.sql(f"SELECT count(*) AS n FROM {table} WHERE tenant_id = $1", b.tenant)  # noqa: S608 - a fixed table name
        assert rows[0]["n"] == 0


async def test_an_installation_holds_one_seat_whichever_licence(world: World) -> None:
    """Lane B's #1016 review: a second licence can't add a seat, nor can a race with auto."""
    a = world.a
    title = (await _title(world, a))["id"]
    first, second = await _seats(world, a, title, 3), await _seats(world, a, title, 3)
    one = (await _install(world, a, (await _asset(world, a))["id"], title)).json()
    assert (await _allocate(world, a, first, one["id"])).status_code == 201
    twice = await _allocate(world, a, second, one["id"])
    assert problem(twice) == (409, "software_allocation_exists")
    racing = (await _install(world, a, (await _asset(world, a))["id"], title)).json()
    both = await asyncio.gather(
        _allocate(world, a, second, racing["id"]),
        world.call("POST", f"{BASE}/titles/{title}/auto-allocate", a, a.admin, headers=_key()),
    )
    assert both[0].status_code in (201, 409), both[0].text
    assert both[1].status_code == 200, both[1].text
    seats = await world.sql(
        "SELECT count(*) AS n FROM software_allocations"
        " WHERE tenant_id = $1 AND installation_id = $2 AND released_at IS NULL",
        a.tenant,
        uuid.UUID(racing["id"]),
    )
    assert seats[0]["n"] == 1


async def test_a_person_holds_one_seat_of_a_title_whichever_licence(world: World) -> None:
    """The coordinator (12-21): per-person seats, one per title, from any of its licences."""
    a = world.a
    title = (await _title(world, a))["id"]
    named = (await _types(world, a))["named_user"]
    licences = []
    for _ in range(2):
        made = await _licence(world, a, title_id=title, licence_type_id=named["id"], quantity=5)
        assert made.status_code == 201, made.text
        licences.append(made.json()["id"])

    async def give(licence: str) -> httpx.Response:
        return await world.call(
            "POST", f"{BASE}/licences/{licence}/allocations", a, a.admin,
            json={"user_id": str(a.tech_b)}, headers=_key(),
        )  # fmt: skip

    both = await asyncio.gather(give(licences[0]), give(licences[1]))
    assert sorted(r.status_code for r in both) == [201, 409]
