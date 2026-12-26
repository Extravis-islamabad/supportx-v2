"""Asset reports by where they are and who holds them (WP-065, BID-055; L-c).

The four new built-ins run for the admin and count what the admin may list: by site, by site
then building (named as typed), by department, by cost centre. A location holder (BID-011) is
a grouping too.
"""

from typing import Any

import pytest

from tests.db import test_incidents_api
from tests.db.test_asset_location_holder import _place
from tests.db.test_assets_api import _add, _product
from tests.db.test_incidents_api import CONSOLE, World

pytestmark = [pytest.mark.db, pytest.mark.valkey]
world = test_incidents_api.world  # the incident world fixture, reused


async def _run(world: World, code: str, **change: Any) -> dict[str, Any]:  # noqa: ANN401 - JSON
    from app.modules.analytics.domain.builtin import BUILTIN  # noqa: PLC0415 - this test only

    a = world.a
    definition = BUILTIN[code].definition.model_dump(mode="json") | change
    ran = await world.call(
        "POST",
        "/reports/run",
        a,
        a.admin,
        json={"definition": definition, "language": "en"},
        headers=CONSOLE,
    )
    assert ran.status_code == 200, (code, ran.text)
    return dict(ran.json())


async def test_the_location_built_ins_count_by_site_building_department_and_cost_centre(
    world: World,
) -> None:
    a = world.a
    laptop = await _product(world, a, "laptop", "Where report laptop")
    for name, site, building in (
        ("North 1", a.s1, "Tower A"),
        ("North 2", a.s1, "Tower A"),
        ("North 3", a.s1, "Annex"),
        ("South 1", a.s2, "Tower A"),
    ):
        made = await _add(
            world,
            a,
            {"name": name, "product_id": laptop, "site_id": str(site), "building": building},
        )
        assert made.status_code == 201, made.text
    by_site = await _run(world, "assets_by_site")
    counts = {row["keys"][0]: row["values"][0] for row in by_site["rows"]}
    assert counts[str(a.s1)] == 3
    assert counts[str(a.s2)] == 1
    # Sites are named by the console's own site list (names.ts), never shown as IDs.
    both = await _run(world, "assets_by_site_and_building")
    pairs = {tuple(row["keys"]): row["values"][0] for row in both["rows"]}
    assert pairs[(str(a.s1), "Tower A")] == 2
    assert pairs[(str(a.s1), "Annex")] == 1
    for code in ("assets_by_department", "assets_by_cost_centre"):
        assert "rows" in await _run(world, code)


async def test_a_location_holder_is_a_grouping(world: World) -> None:
    a = world.a
    laptop = await _product(world, a, "laptop", "Held report laptop")
    made = await _add(world, a, {"name": "Lobby kiosk", "product_id": laptop})
    held = await _place(world, made.json(), {"kind": "location", "id": str(a.s2)})
    assert held.status_code == 200, held.text
    result = await _run(world, "assets_by_site", group_by=[{"field": "held_at_site_id"}])
    counts = {row["keys"][0]: row["values"][0] for row in result["rows"]}
    assert counts[str(a.s2)] >= 1
