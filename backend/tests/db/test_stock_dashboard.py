"""The built-in "Stock and inventory" dashboard, one stockroom by the site filter (BID-056).

The dashboard's tiles run on the stock and asset sources, both of which have a site, so the
filter bar's site narrows every one of them, as the console adds it (widgetDefinition.ts: the
widget's own filter ANDed with `site_id = <site>`). Here: below-minimum and units in stock across
sites and at each site, and the dashboard offered in the library.
"""

from typing import Any

import pytest

from app.modules.analytics.domain.widgets import BUILTIN_DASHBOARDS, CATALOGUE
from tests.db import test_incidents_api
from tests.db.test_asset_stock_api import _consumable, _receive, _rule
from tests.db.test_incidents_api import CONSOLE, Org, World

pytestmark = [pytest.mark.db, pytest.mark.valkey]
world = test_incidents_api.world  # the incident world fixture, reused


async def _tile(world: World, org: Org, code: str, site: object | None = None) -> float:
    """A key-number tile's value, with the filter bar's site added as the console adds it."""
    definition: dict[str, Any] = dict(CATALOGUE[code].source["report"])
    if site is not None:
        by_site = {"field": "site_id", "op": "eq", "value": str(site)}
        own = definition.get("filter")
        definition["filter"] = by_site if own is None else {"and": [own, by_site]}
    ran = await world.call(
        "POST",
        "/reports/run",
        org,
        org.admin,
        json={"definition": definition, "language": "en"},
        headers=CONSOLE,
    )
    assert ran.status_code == 200, (code, ran.text)
    return float(ran.json()["totals"][0] or 0)


async def test_the_stock_tiles_count_across_sites_and_one_stockroom_by_the_site_filter(
    world: World,
) -> None:
    a = world.a
    toner = await _consumable(world, "Dashboard toner")
    paper = await _consumable(world, "Dashboard paper", api_name="paper")
    for item, quantity, site in ((toner, "4", a.s1), (toner, "9", a.s2), (paper, "50", a.s1)):
        assert (await _receive(world, item, quantity, site)).status_code == 201
    # The toner's minimum at s1 is 5 (4 is below it); none at s2; paper's 20 everywhere.
    assert (
        await _rule(world, product_id=toner["product_id"], site_id=str(a.s1), min_quantity="5")
    ).status_code == 201
    assert (
        await _rule(world, product_id=paper["product_id"], min_quantity="20")
    ).status_code == 201

    assert await _tile(world, a, "stock_below_minimum_count") == 1
    assert await _tile(world, a, "stock_below_minimum_count", a.s1) == 1
    assert await _tile(world, a, "stock_below_minimum_count", a.s2) == 0
    assert await _tile(world, a, "stock_units_total") == 63
    assert await _tile(world, a, "stock_units_total", a.s1) == 54
    assert await _tile(world, a, "stock_units_total", a.s2) == 9


async def test_the_stock_dashboard_is_offered_with_its_widgets(world: World) -> None:
    a = world.a
    library = await world.call("GET", "/dashboards", a, a.admin, headers=CONSOLE)
    assert library.status_code == 200, library.text
    assert "stock" in library.text
    assert {w.id for w in BUILTIN_DASHBOARDS["stock"].widgets} == {
        "stock_below_minimum_count",
        "stock_units_total",
        "assets_total",
        "report_stock_below_minimum",
        "report_stock_by_product_and_site",
        "report_assets_by_product_and_state",
    }
