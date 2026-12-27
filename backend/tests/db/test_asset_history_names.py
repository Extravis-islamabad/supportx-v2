"""VMQA-79 (BID-009): an asset's history says what changed by name, in true order.

- An ID field's change carries its values' names (here a site), read when the history is.
- Saves that don't bump the version (a scan) sit where they happened: the page is newest first
  throughout, never oldest first inside one version (the VM's 17:58 between 14:59 entries).
"""

import uuid
from datetime import datetime

from tests.db import test_incidents_api
from tests.db.test_asset_audits_api import _asset
from tests.db.test_asset_scans_api import _scan
from tests.db.test_incidents_api import World
from tests.db.test_knowledge_api import _match

world = test_incidents_api.world  # the incident world fixture, reused


async def test_vmqa_79_history_names_the_site_and_reads_newest_first(world: World) -> None:
    a = world.a
    asset = await _asset(world, a, f"History {uuid.uuid4().hex[:6]}")
    moved = await world.call(
        "PATCH",
        f"/assets/{asset['id']}",
        a,
        a.admin,
        json={"site_id": str(a.s1)},
        headers=_match(asset["version"]),
    )
    assert moved.status_code == 200, moved.text
    await _scan(a, world, moved.json(), days_ago=0)  # no version bump: shares the save's version
    await _scan(a, world, moved.json(), days_ago=0)
    page = await world.call("GET", f"/assets/{asset['id']}/history", a, a.admin)
    assert page.status_code == 200, page.text
    items = page.json()["items"]
    times = [datetime.fromisoformat(i["occurred_at"]) for i in items]
    assert times == sorted(times, reverse=True)  # newest first, inside a version too
    (site,) = await world.sql(
        "SELECT name FROM sites WHERE tenant_id = $1 AND id = $2", a.tenant, a.s1
    )
    (change,) = [c for i in items for c in i["changes"] if c["field"] == "site_id"]
    assert change["new"] == str(a.s1)
    assert change["new_name"] == site["name"]  # named, never only the ID
