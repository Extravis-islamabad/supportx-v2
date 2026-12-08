"""REQ-WF-006 over HTTP (WP-048a S4): a draft names the status nothing reaches and a move through
a turned-off status; it saves with them and does not publish, as with every other problem.

The coordinator's conditions: the new checks block where the old ones do (publishing, never
saving a draft), and a published version keeps working while a draft has problems.
"""

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import World, problem
from tests.db.test_lifecycle_versions_api import _discard, _publish, _save, _start

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixtures, re-used


async def test_an_unreachable_status_is_named_saves_and_does_not_publish(world: World) -> None:
    await world.create(world.a, world.a.admin)  # the type is seeded
    _number, moves = await _start(world)
    cut = [m for m in moves if m["to_status"] != "awaiting_third_party"]
    assert len(cut) < len(moves)  # the shipped life cycle leads to it
    saved = await _save(world, cut)  # saved, with its problems
    unreachable = {"code": "status_unreachable", "params": {"status": "awaiting_third_party"}}
    assert unreachable in saved["problems"]
    assert problem(await _publish(world)) == (422, "lifecycle_version_has_problems")
    # Records go on starting on the published version meanwhile (never a retroactive refusal).
    made = await world.create(world.a, world.a.admin)
    assert made["status"] == "new"
    await _discard(world)


async def test_a_move_through_a_turned_off_status_names_it_as_turned_off(world: World) -> None:
    a = world.a
    await world.create(a, a.admin)
    off = "UPDATE work_item_statuses SET disabled_at = now() WHERE tenant_id = $1"
    on = "UPDATE work_item_statuses SET disabled_at = NULL WHERE tenant_id = $1"
    where = " AND type = 'incident' AND code = 'awaiting_third_party'"
    await world.sql(off + where, a.tenant)
    try:
        _number, moves = await _start(world)
        saved = await _save(world, moves)
        named = {"code": "status_disabled", "params": {"status": "awaiting_third_party"}}
        assert named in saved["problems"]
        assert all(p["code"] != "unknown_status" for p in saved["problems"])
        assert problem(await _publish(world)) == (422, "lifecycle_version_has_problems")
        await _discard(world)
    finally:
        await world.sql(on + where, a.tenant)
