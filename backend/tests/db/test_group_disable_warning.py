"""Disabling a group warns and lists the routing rules that use it (REQ-ADM-032, D-236).

Haider: warn and list, never block; tickets never route to a disabled group silently. Real
PostgreSQL, the shared incidents world. Fresh groups only, so the world's own groups (GA, GB)
are never disabled.

- `GET /organization/groups/{id}/used-by`: the ENABLED rules that would route to the group
  (routing rules sending to it, business rules naming it), with their names for someone who may
  view automation and only a count for anyone else; `fallback` when it is a type's fallback
  group; 404 from another organisation (lanes A and B).
- Routing already passes a disabled group over (automation/service/routing.py); these pin it:
  a rule whose target is disabled lets the next rule or the fallback decide; a disabled fallback
  gives no group, and the ticket stays in the site's unassigned queue (never vanishes); a group
  enabled again is routed to again (nothing caches "disabled").
"""

import uuid
from typing import Any

import pytest

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_automation_api import add_routing, add_rule, category
from tests.db.test_incidents_api import BASE, Org, World, role

pytestmark = [pytest.mark.db, pytest.mark.valkey, MODULE_LOOP]
__all__ = ["module_world", "shared_world"]  # the fixtures, used by name


async def _group(world: World, org: Org, name: str) -> dict[str, Any]:
    made = await world.call(
        "POST",
        "/organization/groups",
        org,
        org.admin,
        json={"name": f"{name} {uuid.uuid4().hex[:6]}", "site_ids": [str(org.s1)]},
    )
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _set_disabled(world: World, org: Org, group: dict[str, Any], off: bool) -> dict[str, Any]:
    version = group["version"]
    saved = await world.call(
        "PATCH",
        f"/organization/groups/{group['id']}",
        org,
        org.admin,
        json={"disabled": off},
        headers={"If-Match": f'"{version}"'},
    )
    assert saved.status_code == 200, saved.text
    return dict(saved.json())


async def _fallback(world: World, org: Org, group_id: str | None) -> None:
    current = await world.call(
        "GET", "/automation/routing-settings", org, org.admin, params={"record_type": "incident"}
    )
    saved = await world.call(
        "PUT",
        "/automation/routing-settings",
        org,
        org.admin,
        params={"record_type": "incident"},
        json={"fallback_group_id": group_id},
        headers={"If-Match": current.headers["ETag"]},
    )
    assert saved.status_code == 200, saved.text


async def _used_by(world: World, org: Org, user: uuid.UUID, group_id: str) -> Any:  # noqa: ANN401
    return await world.call("GET", f"/organization/groups/{group_id}/used-by", org, user)


async def test_used_by_names_enabled_rules_for_automation_viewers_and_counts_for_others(
    world: World,
) -> None:
    a = world.a
    group = await _group(world, a, "Disable me")
    gid = group["id"]
    await add_routing(world, a, name="Printers to the doomed group", group_id=gid)
    await add_routing(world, a, name="A draft never routes", group_id=gid, state="draft")
    await add_rule(
        world,
        a,
        name="Escalate to the doomed group",
        conditions={"field": "group_id", "op": "eq", "value": gid},
        actions=[{"kind": "refuse", "message": {"en": "Not now"}}],
    )
    await _fallback(world, a, gid)
    try:
        seen = await _used_by(world, a, a.admin, gid)
        assert seen.status_code == 200, seen.text
        assert seen.json() == {
            "automation_rules": {
                "count": 2,  # enabled only: the draft routes nothing
                "names": ["Escalate to the doomed group", "Printers to the doomed group"],
                "fallback": True,
            }
        }
        # Someone who may manage groups but not view automation: the count, never the names.
        manager = await role(world, a, "Groups only", [("groups.manage", "all")])
        given = await world.call("PUT", f"/users/{a.requester2}/roles/{manager}", a, a.admin)
        assert given.status_code == 204, given.text
        hidden = await _used_by(world, a, a.requester2, gid)
        assert hidden.status_code == 200, hidden.text
        assert hidden.json()["automation_rules"] == {"count": 2, "names": None, "fallback": True}
        # Another organisation never sees this group, nor anything about it.
        other = await _used_by(world, world.b, world.b.admin, gid)
        assert other.status_code == 404, other.text
    finally:
        await _fallback(world, a, None)


async def test_two_rules_with_one_name_count_as_two(world: World) -> None:
    """Lane A (#1000): the count is rules, not distinct names; both lines are listed."""
    a = world.a
    group = await _group(world, a, "Twice")
    await add_routing(world, a, name="Same name", group_id=group["id"])
    await add_routing(world, a, name="Same name", group_id=group["id"])
    seen = await _used_by(world, a, a.admin, group["id"])
    assert seen.status_code == 200, seen.text
    assert seen.json()["automation_rules"] == {
        "count": 2,
        "names": ["Same name", "Same name"],
        "fallback": False,
    }


async def test_a_group_nothing_routes_to_lists_nothing(world: World) -> None:
    a = world.a
    group = await _group(world, a, "Unused")
    seen = await _used_by(world, a, a.admin, group["id"])
    assert (seen.status_code, seen.json()) == (200, {})


async def test_a_disabled_target_is_passed_over_and_routes_again_once_enabled(
    world: World,
) -> None:
    """The next rule decides while the target is disabled; enabled again, it is chosen again."""
    a = world.a
    doomed, backup = await _group(world, a, "Doomed"), await _group(world, a, "Backup")
    kind = await category(world, a, f"Routing {uuid.uuid4().hex[:6]}")
    match = {"field": "category_id", "op": "eq", "value": kind}
    await add_routing(world, a, name="First: doomed", conditions=match, group_id=doomed["id"])
    await add_routing(world, a, name="Then: backup", conditions=match, group_id=backup["id"])
    assert (await world.create(a, a.admin, category_id=kind))["group_id"] == doomed["id"]
    doomed = await _set_disabled(world, a, doomed, off=True)
    assert (await world.create(a, a.admin, category_id=kind))["group_id"] == backup["id"]
    doomed = await _set_disabled(world, a, doomed, off=False)
    assert (await world.create(a, a.admin, category_id=kind))["group_id"] == doomed["id"]


async def test_a_disabled_fallback_gives_no_group_and_the_ticket_stays_in_the_site_queue(
    world: World,
) -> None:
    """Never silently: no group rather than the disabled one, and the site's agents still see it."""
    a = world.a
    fallback = await _group(world, a, "Fallback")
    await _fallback(world, a, fallback["id"])
    try:
        assert (await world.create(a, a.admin))["group_id"] == fallback["id"]
        await _set_disabled(world, a, fallback, off=True)
        orphan = await world.create(a, a.admin)
        assert orphan["group_id"] is None  # not the disabled fallback
        # D-052: the site's technician sees the site's unassigned queue; it never vanishes.
        listed = await world.call("GET", f"{BASE}?limit=200", a, a.tech_a)
        assert listed.status_code == 200, listed.text
        assert orphan["id"] in {r["id"] for r in listed.json()["items"]}
    finally:
        await _fallback(world, a, None)
