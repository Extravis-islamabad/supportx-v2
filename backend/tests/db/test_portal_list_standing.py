"""R-07 (Haider 12-17): the portal's "My requests" lists say who has each record and whether it
is late, as the record page's panel does (D-241; names only, D-180/181). Real Postgres."""

import uuid
from datetime import timedelta

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import World
from tests.db.test_service_requests_api import an_item, raise_request

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixtures, used by name


async def _set(world: World, ident: str, *, tech: uuid.UUID | None, due: timedelta) -> None:
    await world.sql(
        "UPDATE work_items SET technician_id = $2, resolution_due_at = now() + $3 WHERE id = $1",
        uuid.UUID(ident),
        tech,
        due,
    )


async def test_the_incident_list_names_the_technician_and_says_when_it_is_late(
    world: World,
) -> None:
    a = world.a
    late = await world.create(a, a.admin, requester_id=str(a.requester))
    fresh = await world.create(a, a.admin, requester_id=str(a.requester))
    await _set(world, late["id"], tech=a.tech_a, due=timedelta(hours=-2))
    await _set(world, fresh["id"], tech=None, due=timedelta(days=2))
    listed = await world.call("GET", "/portal/incidents", a, a.requester)
    assert listed.status_code == 200, listed.text
    rows = {r["id"]: r for r in listed.json()["items"]}
    assert rows[late["id"]]["technician"].endswith("Tech A")  # a name only, never contacts
    assert rows[late["id"]]["late"] is True
    assert rows[fresh["id"]].get("technician") is None
    assert rows[fresh["id"]]["late"] is False
    assert "email" not in str(rows[late["id"]]).lower()


async def test_the_request_list_does_the_same(world: World) -> None:
    a = world.a
    item = await an_item(world, a, status="published")
    made = (
        await raise_request(
            world, a, a.requester, catalog_item_id=item["id"], answers={"model": "air"}
        )
    ).json()
    await _set(world, made["id"], tech=a.tech_a, due=timedelta(hours=-1))
    listed = await world.call("GET", "/portal/service-requests", a, a.requester)
    assert listed.status_code == 200, listed.text
    [row] = [r for r in listed.json()["items"] if r["id"] == made["id"]]
    assert row["technician"].endswith("Tech A")
    assert row["late"] is True
