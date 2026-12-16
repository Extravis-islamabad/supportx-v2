"""Release 1 cite pass, part 2 (lane C, 2026-12-16): organisation behaviour that was built but
untested. Each test asserts the whole acceptance criterion it names. Real Postgres.

- REQ-ADM-031 AC1: a group serving two sites is listed when filtering by either.
- REQ-ADM-037 AC3: a site in use can't be deleted but can be made inactive.
- REQ-ADM-039 AC1: the department list filtered by a site shows only that site's departments.
- REQ-ADM-039 AC3: a department can't be its own ancestor; the save is refused with a message.
"""

from typing import Any

from tests.db.test_access_api import problem
from tests.db.test_people_api import World, world

__all__ = ["world"]  # the fixture, re-used


async def _made(world: World, path: str, body: dict[str, Any]) -> dict[str, Any]:
    response = await world.call("POST", path, world.a, json=body)
    assert response.status_code == 201, response.text
    return dict(response.json())


async def test_req_adm_031_ac1_a_group_serving_two_sites_is_listed_under_either(
    world: World,
) -> None:
    riyadh = await _made(world, "/organization/sites", {"name": "Riyadh"})
    jeddah = await _made(world, "/organization/sites", {"name": "Jeddah"})
    dammam = await _made(world, "/organization/sites", {"name": "Dammam"})
    both = await _made(
        world,
        "/organization/groups",
        {"name": "Field IT", "site_ids": [riyadh["id"], jeddah["id"]]},
    )
    other = await _made(
        world, "/organization/groups", {"name": "East IT", "site_ids": [dammam["id"]]}
    )

    async def listed(site: dict[str, Any]) -> set[str]:
        response = await world.call("GET", f"/organization/groups?site_id={site['id']}", world.a)
        assert response.status_code == 200, response.text
        return {g["id"] for g in response.json()}

    assert both["id"] in await listed(riyadh)
    assert both["id"] in await listed(jeddah)
    assert other["id"] not in await listed(riyadh)
    assert both["id"] not in await listed(dammam)


async def test_req_adm_037_ac3_a_site_in_use_is_kept_and_can_be_made_inactive(
    world: World,
) -> None:
    org = world.a
    site = await _made(world, "/organization/sites", {"name": "Branch 7"})
    await world.person(org, email="branch7@a.test", site_id=site["id"])
    blocked = await world.call(
        "DELETE",
        f"/organization/sites/{site['id']}",
        org,
        headers={"If-Match": f'"{site["version"]}"'},
    )
    assert problem(blocked) == (409, "site_in_use")
    inactive = await world.call(
        "PATCH",
        f"/organization/sites/{site['id']}",
        org,
        json={"disabled": True},
        headers={"If-Match": f'"{site["version"]}"'},
    )
    assert inactive.status_code == 200, inactive.text
    assert inactive.json()["disabled"] is True
    kept = await world.call("GET", "/organization/sites", org)
    assert any(s["id"] == site["id"] and s["disabled"] for s in kept.json())  # kept, marked


async def test_req_adm_039_ac1_departments_filtered_by_site_are_that_sites_only(
    world: World,
) -> None:
    north = await _made(world, "/organization/sites", {"name": "North"})
    south = await _made(world, "/organization/sites", {"name": "South"})
    finance = await _made(
        world, "/organization/departments", {"name": "Finance N", "site_id": north["id"]}
    )
    treasury = await _made(
        world, "/organization/departments", {"name": "Treasury S", "site_id": south["id"]}
    )
    listed = await world.call("GET", f"/organization/departments?site_id={north['id']}", world.a)
    assert listed.status_code == 200, listed.text
    ids = {d["id"] for d in listed.json()}
    assert finance["id"] in ids
    assert treasury["id"] not in ids
    assert all(d["site_id"] == north["id"] for d in listed.json())


async def test_req_adm_039_ac3_a_department_is_never_its_own_ancestor(world: World) -> None:
    org = world.a
    top = await _made(world, "/organization/departments", {"name": "Operations"})
    child = await _made(
        world, "/organization/departments", {"name": "Branch ops", "parent_id": top["id"]}
    )
    looped = await world.call(
        "PATCH",
        f"/organization/departments/{top['id']}",
        org,
        json={"parent_id": child["id"]},
        headers={"If-Match": f'"{top["version"]}"'},
    )
    assert looped.status_code == 422, looped.text
    errors = [(e["field"], e["code"], e["message_key"]) for e in looped.json()["errors"]]
    assert ("body.parent_id", "parent_loop", "errors.field.parent_loop") in errors, errors
    itself = await world.call(
        "PATCH",
        f"/organization/departments/{top['id']}",
        org,
        json={"parent_id": top["id"]},
        headers={"If-Match": f'"{top["version"]}"'},
    )
    assert itself.status_code == 422, itself.text
    mine = [(e["field"], e["code"]) for e in itself.json()["errors"]]
    assert ("body.parent_id", "parent_loop") in mine, mine
    unchanged = await world.call("GET", "/organization/departments", org)
    assert next(d for d in unchanged.json() if d["id"] == top["id"])["parent_id"] is None
