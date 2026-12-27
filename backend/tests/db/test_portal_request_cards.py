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


async def _card(world: World, user: Any, record_id: str) -> dict[str, Any]:  # noqa: ANN401 - a person
    listed = await world.call("GET", LIST, world.a, user)
    assert listed.status_code == 200, listed.text
    (card,) = [r for r in listed.json()["items"] if r["id"] == record_id]
    found: dict[str, Any] = card["waiting_on"]
    return found


async def test_a_card_gives_the_stage_place_only_with_more_than_one_stage(world: World) -> None:
    """Haider 12-16 (#996): "Waiting for approval by X (step 1 of 2)"; a one-stage request says
    no step. Lane A's ask: the new waiting fields have their own test."""
    a = world.a
    first, second = await fresh(world, a, "Stage One"), await fresh(world, a, "Stage Two")
    asker = await fresh(world, a, "Stage Asker")
    two = await an_item(
        world,
        a,
        approval={
            "approvers": [{"kind": "person", "person_id": str(first)}],
            "stages": [
                {"approvers": [{"kind": "person", "person_id": str(first)}]},
                {"approvers": [{"kind": "person", "person_id": str(second)}]},
            ],
        },
    )
    one = await an_item(
        world, a, approval={"approvers": [{"kind": "person", "person_id": str(first)}]}
    )
    staged = await raise_request(
        world, a, asker, catalog_item_id=two["id"], answers={"model": "air"}
    )
    single = await raise_request(
        world, a, asker, catalog_item_id=one["id"], answers={"model": "air"}
    )
    assert staged.status_code == 201, staged.text
    assert single.status_code == 201, single.text
    waiting = await _card(world, asker, staged.json()["id"])
    assert (waiting["kind"], waiting["names"], waiting["position"], waiting["total"]) == (
        "approval",
        ["Stage One"],
        1,
        2,
    )
    alone = await _card(world, asker, single.json()["id"])
    assert (alone["kind"], alone["position"], alone["total"]) == ("approval", None, None)


async def test_a_card_in_fulfilment_names_its_group_and_none_without_one(world: World) -> None:
    """Haider 12-16 (#996): "With IT Service Desk"; a request with no group names none."""
    from tests.db.test_fulfilment_api import PLAN  # noqa: PLC0415 - its plan, this test only

    a = world.a
    asker = await fresh(world, a, "Group Asker")
    item = await an_item(world, a, plan=PLAN)  # no approval: fulfilment starts at once
    grouped = await raise_request(
        world,
        a,
        a.admin,  # staff raise it for the person, with a group
        requester_id=str(asker),
        catalog_item_id=item["id"],
        answers={"model": "air"},
        group_id=str(a.ga),
    )
    plain = await raise_request(
        world, a, asker, catalog_item_id=item["id"], answers={"model": "air"}
    )
    assert grouped.status_code == 201, grouped.text
    assert plain.status_code == 201, plain.text
    (group,) = await world.sql("SELECT name FROM support_groups WHERE id = $1", a.ga)
    with_group = await _card(world, asker, grouped.json()["id"])
    assert (with_group["kind"], with_group["group"]) == ("step", group["name"])
    # The item routes to a group by default; a request with none (routing found no group) is
    # made here by clearing it, in this test's own database.
    await world.sql(
        "UPDATE work_items SET group_id = NULL WHERE id = $1", uuid.UUID(plain.json()["id"])
    )
    without = await _card(world, asker, plain.json()["id"])
    assert (without["kind"], without["group"]) == ("step", None)


async def test_r08_a_request_page_names_whom_it_was_raised_for(world: World) -> None:
    """R-08 (D-241): a service request's page has the same panel as an incident's; raised on
    someone's behalf, it names them (a name only); the list's cards carry no panel."""
    a = world.a
    item = await an_item(world, a)
    made = await raise_request(
        world,
        a,
        a.admin,
        requester_id=str(a.requester),
        on_behalf_of_id=str(a.requester2),
        catalog_item_id=item["id"],
        answers={"model": "air"},
    )
    assert made.status_code == 201, made.text
    got = await world.call("GET", f"/portal/service-requests/{made.json()['id']}", a, a.requester)
    assert got.status_code == 200, got.text
    panel = got.json()["panel"]
    [behalf] = await world.sql("SELECT display_name, email FROM users WHERE id = $1", a.requester2)
    assert panel["raised_for"] == behalf["display_name"]
    assert "due_at" in panel  # always sent (D-241), even when no time is set yet
    assert behalf["email"] not in got.text  # names only (D-180/181)
    listed = await world.call("GET", "/portal/service-requests", a, a.requester)
    assert all("panel" not in row or row["panel"] is None for row in listed.json()["items"])
