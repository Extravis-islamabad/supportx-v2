"""A change's impact from the CMDB (REQ-CHG-082 R1: AC1, AC2; REQ-CMDB-011). Real PostgreSQL.

The change's linked CIs (work_item_cis) go to cmdb's one impact service with the reader's own
subject: a database two applications depend on reaches both and the services above them; the
depth and direction change the answer; no linked CI, no walk; no cmdb licence, no route.
"""

import uuid
from typing import Any

import pytest

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_changes_api import CHG, a_change
from tests.db.test_cmdb_relationships import _link, _made
from tests.db.test_incidents_api import World
from tests.db.test_work_item_cis_api import _link as _link_cis

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixture, re-used


async def _impact(world: World, change: dict[str, Any], **params: Any) -> Any:  # noqa: ANN401 - httpx response
    a = world.a
    return await world.call("GET", f"{CHG}/{change['id']}/impact", a, a.admin, params=params)


async def test_req_chg_082_ac1_ac2_the_change_reaches_both_apps_and_their_services(
    world: World,
) -> None:
    a = world.a
    tag = uuid.uuid4().hex[:6]
    db = await _made(world, a, f"Orders db {tag}", "database")
    app1 = await _made(world, a, f"Shop {tag}", "application")
    app2 = await _made(world, a, f"Billing {tag}", "application")
    svc1 = await _made(world, a, f"Online shop {tag}", "business_service")
    svc2 = await _made(world, a, f"Invoicing {tag}", "business_service")
    for source, target in ((app1, db), (app2, db), (svc1, app1), (svc2, app2)):
        made = await _link(world, a, source, "depends_on", [target])
        assert made.status_code == 201, made.text
    change = await a_change(world, a)
    linked = await _link_cis(world, a, a.admin, f"{CHG}/{change['id']}", [db["id"]])
    assert linked.status_code == 201, linked.text

    two = await _impact(world, change, depth=2)
    assert two.status_code == 200, two.text
    body = two.json()
    assert [s["key"] for s in body["starts"]] == [db["id"]]
    assert {c["key"] for c in body["cis"]} == {app1["id"], app2["id"], svc1["id"], svc2["id"]}
    assert {s["id"] for s in body["services"]} == {svc1["id"], svc2["id"]}  # AC1
    assert (body["direction"], body["depth"], body["truncated"]) == ("down", 2, False)

    one = await _impact(world, change, depth=1)  # AC2: the depth changes the answer
    assert {c["key"] for c in one.json()["cis"]} == {app1["id"], app2["id"]}
    up = await _impact(world, change, direction="up", depth=3)  # AC2: and the direction
    assert up.json()["cis"] == []  # the database relies on nothing here


async def test_a_change_without_cis_answers_an_empty_impact(world: World) -> None:
    change = await a_change(world, world.a)
    found = await _impact(world, change)
    assert found.status_code == 200, found.text
    assert (found.json()["starts"], found.json()["cis"], found.json()["services"]) == ([], [], [])


async def test_only_changes_have_an_impact_route(world: World) -> None:
    a = world.a
    item = await world.create(a, a.admin)
    other = await world.call("GET", f"/incidents/{item['id']}/impact", a, a.admin)
    assert other.status_code in (404, 405)
