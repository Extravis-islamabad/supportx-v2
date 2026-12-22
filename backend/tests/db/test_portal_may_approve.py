"""Who sees the portal's Approvals entry (Haider's portal pass G2, 12-15). Real Postgres.

`may_approve` on the portal summary: a pure requester never; someone named on a live item's
stage, in a named group, the manager a manager-approval item would ask, or named by an enabled
trigger, yes; someone with an approval waiting, yes; and `decided_recently` counts what they
decided. Fresh people only, so the shared world's other approvers never decide a case.
"""

import uuid
from typing import Any

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_approvals_api import MANAGER, manager_of
from tests.db.test_incidents_api import Org, World
from tests.db.test_search_api import person
from tests.db.test_service_requests_api import an_item, raise_request

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixture, re-used

SUMMARY = "/portal/summary"


async def summary(world: World, org: Org, user: uuid.UUID) -> dict[str, Any]:
    found = await world.call("GET", SUMMARY, org, user)
    assert found.status_code == 200, found.text
    body: dict[str, Any] = found.json()
    return body


async def fresh(world: World, org: Org, name: str) -> uuid.UUID:
    return await person(
        world, org, name, f"{name.lower().replace(' ', '.')}.{uuid.uuid4().hex[:8]}@example.test"
    )


async def group_with(world: World, org: Org, member: uuid.UUID) -> uuid.UUID:
    group = uuid.uuid4()
    (desk,) = await world.sql("SELECT id FROM desks WHERE tenant_id = $1 LIMIT 1", org.tenant)
    await world.sql(
        "INSERT INTO support_groups (id, tenant_id, name, desk_id) VALUES ($1, $2, $3, $4)",
        group,
        org.tenant,
        f"Approvers {group.hex[:6]}",
        desk["id"],
    )
    await world.sql(
        "INSERT INTO group_members (tenant_id, group_id, user_id) VALUES ($1, $2, $3)",
        org.tenant,
        group,
        member,
    )
    return group


async def test_a_pure_requester_never_sees_approvals(world: World) -> None:
    a = world.a
    rabia = await fresh(world, a, "Pure Requester")
    found = await summary(world, a, rabia)
    assert (found["may_approve"], found["approvals"], found["decided_recently"]) == (False, 0, 0)


async def test_named_on_a_live_item_or_in_its_group_may_approve(world: World) -> None:
    a = world.a
    named, member = await fresh(world, a, "Named Approver"), await fresh(world, a, "Group Member")
    # In the group before the person's first request: the policy caches a subject, and this
    # SQL membership skips the app's own cache refresh (a group edit through the API does it).
    group = await group_with(world, a, member)
    assert not (await summary(world, a, named))["may_approve"]
    assert not (await summary(world, a, member))["may_approve"]  # no item names the group yet
    item = await an_item(
        world,
        a,
        approval={
            # The first stage at the top as well, as the item API takes stages (WP-047a S2a).
            "approvers": [{"kind": "person", "person_id": str(named)}],
            "stages": [
                {"approvers": [{"kind": "person", "person_id": str(named)}]},
                {"approvers": [{"kind": "group", "group_id": str(group)}]},
            ],
        },
    )
    assert item["status"] == "published", item
    assert (await summary(world, a, named))["may_approve"] is True
    assert (await summary(world, a, member))["may_approve"] is True


async def test_a_manager_may_approve_waits_then_has_decided(world: World) -> None:
    a = world.a
    boss, report = await fresh(world, a, "Line Manager"), await fresh(world, a, "Team Member")
    assert not (await summary(world, a, boss))["may_approve"]
    await manager_of(world, report, boss)
    item = await an_item(world, a, **MANAGER)  # some live item asks the requested-for's manager
    assert (await summary(world, a, boss))["may_approve"] is True
    made = await raise_request(
        world, a, report, catalog_item_id=item["id"], answers={"model": "air"}
    )
    assert made.status_code == 201, made.text
    waiting = await summary(world, a, boss)
    assert waiting["approvals"] == 1
    (row,) = await world.sql(
        "SELECT id, version FROM work_item_approvals WHERE work_item_id = $1 AND approver_id = $2",
        uuid.UUID(made.json()["id"]),
        boss,
    )
    decided = await world.call(
        "POST",
        f"/service-requests/{made.json()['id']}/approvals/{row['id']}/decision",
        a,
        boss,
        json={"decision": "approve", "comment": None},
        headers={"If-Match": f'"{row["version"]}"', "X-SupportX-Client": "portal"},
    )
    assert decided.status_code == 200, decided.text
    after = await summary(world, a, boss)
    assert (after["approvals"], after["decided_recently"]) == (0, 1)


async def test_named_by_an_enabled_trigger_may_approve(world: World) -> None:
    a = world.a
    holder = await fresh(world, a, "Budget Holder")
    assert not (await summary(world, a, holder))["may_approve"]
    trigger = await world.call(
        "POST",
        "/automation/triggers",
        a,
        a.admin,
        json={
            "record_type": "service_request",
            "name": f"Ask the budget holder {holder.hex[:6]}",
            "state": "enabled",
            "events": ["created"],
            "actions": [{"kind": "start_approval", "approvers": {"user_ids": [str(holder)]}}],
        },
    )
    assert trigger.status_code == 201, trigger.text
    assert (await summary(world, a, holder))["may_approve"] is True
