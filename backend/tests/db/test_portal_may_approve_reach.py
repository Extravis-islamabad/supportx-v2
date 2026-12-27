"""The rest of "who may approve" (Haider's portal pass G2; D-223's people), each allow AND deny.

Its own module, so its world holds only the items these tests make: a manager's item elsewhere
in the suite would otherwise decide the manager-of-manager cases. Fresh people only.

- manager of manager: the grand-manager may; the manager whose report manages nobody may not;
- department head: the head may; someone else may not;
- a change stage's approval levels: the named person and a named group's member may; others not;
- a request waiting on a fulfilment step tells its requester which step (portal cards).
"""

import uuid
from typing import Any

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_approvals_api import manager_of
from tests.db.test_fulfilment_api import PLAN, done, tasks
from tests.db.test_incidents_api import CONSOLE, World
from tests.db.test_portal_may_approve import fresh, group_with, summary
from tests.db.test_service_requests_api import an_item, raise_request

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixture, re-used


async def _may(world: World, user: uuid.UUID) -> bool:
    return bool((await summary(world, world.a, user))["may_approve"])


async def test_a_manager_of_manager_item_asks_the_grand_manager_only(world: World) -> None:
    a = world.a
    grand, mid, leaf = (
        await fresh(world, a, "Grand Manager"),
        await fresh(world, a, "Mid Manager"),
        await fresh(world, a, "Leaf Person"),
    )
    await manager_of(world, mid, grand)
    await manager_of(world, leaf, mid)
    await an_item(world, a, approval={"approvers": [{"kind": "manager_of_manager"}]})
    assert await _may(world, grand) is True  # their report has a report
    assert await _may(world, mid) is False  # deny: their only report manages nobody
    assert await _may(world, leaf) is False  # deny: no reports at all


async def test_a_department_head_item_asks_the_head_only(world: World) -> None:
    a = world.a
    head, other = await fresh(world, a, "Department Head"), await fresh(world, a, "Not A Head")
    made = await world.call(
        "POST",
        "/organization/departments",
        a,
        a.admin,
        json={"name": f"Finance {uuid.uuid4().hex[:6]}", "head_id": str(head)},
    )
    assert made.status_code == 201, made.text
    assert await _may(world, head) is False  # no live item asks a department head yet
    await an_item(world, a, approval={"approvers": [{"kind": "department_head"}]})
    assert await _may(world, head) is True
    assert await _may(world, other) is False  # deny


async def test_a_change_stages_levels_name_a_person_and_a_group(world: World) -> None:
    a = world.a
    named, member, other = (
        await fresh(world, a, "Level Person"),
        await fresh(world, a, "Level Group Member"),
        await fresh(world, a, "Not On A Level"),
    )
    group = await group_with(world, a, member)
    assert await _may(world, named) is False
    version = (await world.call("GET", "/changes/settings", a, a.admin)).json()["version"]
    saved = await world.call(
        "PUT",
        "/changes/settings/stages/submission/approvals",
        a,
        a.admin,
        json={
            "approvals": {
                "raised_by": "submission_awaiting_acceptance",
                "approved": "submission_accepted",
                "rejected": "submission_rejected",
                "levels": [
                    {"approvers": [{"user_id": str(named)}]},
                    {"approvers": [{"group_id": str(group)}]},
                ],
            }
        },
        headers={"If-Match": f'"{version}"', **CONSOLE},
    )
    assert saved.status_code == 200, saved.text
    assert await _may(world, named) is True
    assert await _may(world, member) is True
    assert await _may(world, other) is False  # deny: on no level, no board


async def test_a_card_waiting_on_a_step_names_it_and_an_internal_one_only_its_place(
    world: World,
) -> None:
    a = world.a
    item = await an_item(world, a, plan=PLAN)  # no approval: the plan starts at once
    made = await raise_request(
        world,
        a,
        a.requester,
        catalog_item_id=item["id"],
        answers={"model": "air"},
    )
    assert made.status_code == 201, made.text
    record: dict[str, Any] = made.json()

    async def waiting() -> dict[str, Any]:
        listed = await world.call("GET", "/portal/service-requests", a, a.requester)
        assert listed.status_code == 200, listed.text
        (card,) = [r for r in listed.json()["items"] if r["id"] == record["id"]]
        found: dict[str, Any] = card["waiting_on"]
        return found

    first = await waiting()
    assert (first["kind"], first["step"], first["position"], first["total"]) == (
        "step",
        "Order the laptop",
        1,
        3,
    )
    await done(world, a, record, (await tasks(world, a, record))[0])
    second = await waiting()  # the internal step: its place, never its name (REQ-SR-051)
    assert (second["kind"], second["step"], second["position"], second["total"]) == (
        "step",
        None,
        2,
        3,
    )
