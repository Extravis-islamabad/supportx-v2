"""Finding an asset by a scanned code (BID-033; lane A's matcher rule, 12-28).

The incident world: org A's admin sees every asset; the requester is given assets.view at site
scope here (site S1), so an asset at S2 is invisible to them. Org B is for isolation.

1. A label's link or an ID: that asset if visible.
2. Else an exact tag, ignoring case: it wins outright (over another asset's serial or barcode).
3. Else serial or barcode: every visible match (the lookup lists them; the audit's scan box
   refuses `asset_code_ambiguous`). An invisible asset never counts, hides or joins a list.
None and "not yours to see" are the same 404 `asset_not_found`.
"""

import uuid
from typing import Any

import pytest

from tests.db import test_incidents_api
from tests.db.test_asset_audits_api import _plan, _scan, _start
from tests.db.test_assets_api import _add, _product
from tests.db.test_incidents_api import Org, World, problem

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

LOOKUP = "/assets/lookup"


def _code(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


async def _asset(world: World, org: Org, name: str, **values: Any) -> dict[str, Any]:  # noqa: ANN401 - JSON
    product = await _product(world, org, "laptop", f"P {name} {uuid.uuid4().hex[:4]}")
    made = await _add(world, org, {"name": name, "product_id": product, **values})
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _lookup(world: World, org: Org, user: uuid.UUID, code: str) -> Any:  # noqa: ANN401 - httpx response
    return await world.call("GET", LOOKUP, org, user, params={"code": code})


async def test_a_link_an_id_a_tag_a_serial_or_a_barcode_finds_the_asset(world: World) -> None:
    a = world.a
    serial, barcode = _code("SN"), _code("BC")
    asset = await _asset(world, a, "Scanned laptop", serial_number=serial, barcode=barcode)
    for code in (
        f"https://desk.example/assets/{asset['id']}/",
        asset["id"],
        asset["tag"].lower(),
        serial.lower(),
        f"  {barcode}  ",
    ):
        found = await _lookup(world, a, a.admin, code)
        assert found.status_code == 200, (code, found.text)
        assert found.json() == [{"id": asset["id"], "tag": asset["tag"], "name": "Scanned laptop"}]
    assert problem(await _lookup(world, a, a.admin, _code("NONE"))) == (404, "asset_not_found")


async def test_a_tag_wins_over_another_assets_serial_and_barcode(world: World) -> None:
    a = world.a
    tagged = await _asset(world, a, "Tagged")
    await _asset(world, a, "Serial twin", serial_number=tagged["tag"])
    await _asset(world, a, "Barcode twin", barcode=tagged["tag"])
    found = await _lookup(world, a, a.admin, tagged["tag"])
    assert [m["id"] for m in found.json()] == [tagged["id"]]


async def test_a_shared_barcode_or_serial_lists_every_visible_match_and_the_audit_refuses_it(
    world: World,
) -> None:
    a = world.a
    shared = _code("BC")
    one = await _asset(world, a, "Shared one", barcode=shared, site_id=str(a.s1))
    two = await _asset(world, a, "Shared two", serial_number=shared, site_id=str(a.s1))
    found = await _lookup(world, a, a.admin, shared)
    assert found.status_code == 200, found.text
    assert {m["id"] for m in found.json()} == {one["id"], two["id"]}
    # The audit's scan box never picks one for the auditor.
    audit = await _start(world, a, await _plan(world, a, site_ids=[str(a.s1)]))
    refused = await _scan(world, a, audit, shared, a.tech_a, a.s1)
    assert problem(refused) == (409, "asset_code_ambiguous")
    marked = await _scan(world, a, audit, one["tag"], a.tech_a, a.s1)
    assert marked.status_code == 201, marked.text


async def test_an_asset_you_cannot_see_is_not_found_and_never_counts(world: World) -> None:
    a, b = world.a, world.b
    role = await world.call(
        "POST", "/roles", a, a.admin,
        json={"name": f"Lookup site viewer {uuid.uuid4().hex[:4]}",
              "permissions": [{"permission": "assets.view", "scope": "site"}]},
    )  # fmt: skip
    assert role.status_code == 201, role.text
    granted = await world.call("PUT", f"/users/{a.requester}/roles/{role.json()['id']}", a, a.admin)
    assert granted.status_code in {200, 204}, granted.text
    shared = _code("BC")
    near = await _asset(world, a, "Near", barcode=shared, site_id=str(a.s1))
    far = await _asset(world, a, "Far", barcode=shared, site_id=str(a.s2))
    # The invisible one neither joins the list nor makes the code ambiguous.
    found = await _lookup(world, a, a.requester, shared)
    assert found.status_code == 200, found.text
    assert [m["id"] for m in found.json()] == [near["id"]]
    # Its tag and its link answer exactly as a code that names nothing.
    nothing = problem(await _lookup(world, a, a.requester, _code("NONE")))
    assert problem(await _lookup(world, a, a.requester, far["tag"])) == nothing
    assert problem(await _lookup(world, a, a.requester, f"/assets/{far['id']}")) == nothing
    assert nothing == (404, "asset_not_found")
    # Another tenant never learns either exists.
    assert problem(await _lookup(world, b, b.admin, near["tag"])) == nothing
    # No asset right at all: refused before any lookup.
    assert (await _lookup(world, a, a.requester2, near["tag"])).status_code == 403


async def test_a_guid_serial_is_found_by_it_and_a_link_stays_strict(world: World) -> None:
    """Lane A: some vendors print GUID serials; a bare UUID naming no asset falls through."""
    a = world.a
    guid = str(uuid.uuid4())
    asset = await _asset(world, a, "GUID serial", serial_number=guid)
    found = await _lookup(world, a, a.admin, guid.upper())
    assert [m["id"] for m in found.json()] == [asset["id"]]
    # A link naming no asset never falls through to the serial search.
    assert problem(await _lookup(world, a, a.admin, f"https://desk/assets/{guid}")) == (
        404,
        "asset_not_found",
    )
