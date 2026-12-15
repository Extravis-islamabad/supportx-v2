"""The portal's service request cards (Haider's portal pass, fixes 4 and 5, 12-15). Real Postgres.

Each card says what its request waits on (the pending approvers' names, D-180: names only)
and the Service requests tab searches as the Issues tab does (words of the subject, or the ID).
"""

import uuid
from typing import Any

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_approvals_api import MANAGER, manager_of
from tests.db.test_incidents_api import World
from tests.db.test_portal_may_approve import fresh
from tests.db.test_service_requests_api import an_item, raise_request

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixture, re-used

LIST = "/portal/service-requests"


async def test_a_card_names_who_it_waits_for_and_the_tab_searches(world: World) -> None:
    a = world.a
    boss, member = await fresh(world, a, "Card Manager"), await fresh(world, a, "Card Member")
    await manager_of(world, member, boss)
    item = await an_item(world, a, **MANAGER)
    tag = uuid.uuid4().hex[:8]
    made = await raise_request(
        world,
        a,
        member,
        catalog_item_id=item["id"],
        answers={"model": "air"},
        subject=f"Docking station {tag}",
    )
    assert made.status_code == 201, made.text
    listed = await world.call("GET", LIST, a, member)
    assert listed.status_code == 200, listed.text
    (card,) = [r for r in listed.json()["items"] if r["id"] == made.json()["id"]]
    waiting: dict[str, Any] = card["waiting_on"]
    assert (waiting["kind"], waiting["names"], waiting["administrators"]) == (
        "approval",
        ["Card Manager"],
        False,
    )
    assert "@" not in str(waiting)  # names only, never contact details
    found = await world.call("GET", LIST, a, member, params={"q": f"docking {tag}"})
    assert [r["id"] for r in found.json()["items"]] == [made.json()["id"]]
    by_id = await world.call("GET", LIST, a, member, params={"q": made.json()["display_id"]})
    assert [r["id"] for r in by_id.json()["items"]] == [made.json()["id"]]
    none = await world.call("GET", LIST, a, member, params={"q": f"zz-{tag}-nothing"})
    assert none.json()["items"] == []
