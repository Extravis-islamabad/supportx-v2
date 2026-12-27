"""Consumable stock levels in the reports library (VMQA-87; BID-028, BID-029; migration 0295).

The two stock built-ins run for the admin over the stock list's own rows: "Stock by product and
site" adds up the units at each site; "Stock below minimum" keeps the rows at or below their
minimum (the product's own rule for the site, else for all sites). Reports run as
supportx_report, which may now read the three stock tables' granted columns (0295), never another
tenant's rows (RLS). A third built-in counts the hardware by product and state.
"""

from typing import Any

import pytest

from tests.db import test_incidents_api
from tests.db.test_asset_stock_api import _consumable, _receive, _rule
from tests.db.test_incidents_api import CONSOLE, Org, World

pytestmark = [pytest.mark.db, pytest.mark.valkey]
world = test_incidents_api.world  # the incident world fixture, reused


async def _run(world: World, org: Org, code: str) -> dict[str, Any]:
    from app.modules.analytics.domain.builtin import BUILTIN  # noqa: PLC0415 - this test only

    ran = await world.call(
        "POST",
        "/reports/run",
        org,
        org.admin,
        json={"definition": BUILTIN[code].definition.model_dump(mode="json"), "language": "en"},
        headers=CONSOLE,
    )
    assert ran.status_code == 200, (code, ran.text)
    return dict(ran.json())


def _by_keys(result: dict[str, Any]) -> dict[tuple[str, ...], Any]:
    return {tuple(row["keys"]): row["values"][0] for row in result["rows"]}


async def test_stock_by_product_and_site_and_below_minimum(world: World) -> None:
    a = world.a
    toner = await _consumable(world, "Report toner 59A")
    paper = await _consumable(world, "Report paper A4", api_name="paper")
    for item, quantity, site in ((toner, "4", a.s1), (toner, "9", a.s2), (paper, "50", a.s1)):
        assert (await _receive(world, item, quantity, site)).status_code == 201
    # A minimum of 5 for the toner at s1 only, and of 20 for paper everywhere.
    assert (
        await _rule(world, product_id=toner["product_id"], site_id=str(a.s1), min_quantity="5")
    ).status_code == 201
    assert (
        await _rule(world, product_id=paper["product_id"], min_quantity="20")
    ).status_code == 201

    levels = _by_keys(await _run(world, a, "stock_by_product_and_site"))
    assert float(levels[(toner["product_id"], str(a.s1))]) == 4
    assert float(levels[(toner["product_id"], str(a.s2))]) == 9
    assert float(levels[(paper["product_id"], str(a.s1))]) == 50

    below = _by_keys(await _run(world, a, "stock_below_minimum"))
    assert set(below) == {(toner["product_id"], str(a.s1))}  # 4 <= 5; s2 has no rule; paper 50 > 20


async def test_one_tenant_s_stock_never_reaches_another_s_report(world: World) -> None:
    a, b = world.a, world.b
    toner = await _consumable(world, "Tenant A toner")
    assert (await _receive(world, toner, "3", a.s1)).status_code == 201
    seen_by_b = await _run(world, b, "stock_by_product_and_site")
    assert all(toner["product_id"] not in row["keys"] for row in seen_by_b["rows"])


async def test_the_hardware_by_product_and_state_built_in_runs(world: World) -> None:
    result = await _run(world, world.a, "assets_by_product_and_state")
    assert "rows" in result
