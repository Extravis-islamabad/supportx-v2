"""D-253 PR 2: never a silent zero, and an upgrade check that only reports.

- The "Price needed" view lists the assets with no purchase price, for those who may see money;
  for anyone else it is empty (whether a price is missing is money too, D-157).
- A report with a money measure says how many assets have no price (`unpriced`), so "Total
  cost of ownership" never leaves them out silently.
- `app.modules.assets.currency_check` lists each tenant's assets and products priced in another
  currency than its base, and changes nothing.
"""

import uuid

import pytest

from app.modules.analytics.domain.builtin import BUILTIN
from app.modules.assets import currency_check
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_asset_financials_api import _asset
from tests.db.test_assets_catalogue_api import _post
from tests.db.test_incidents_api import CONSOLE, World

pytestmark = [pytest.mark.db, MODULE_LOOP]
__all__ = ["module_world", "shared_world"]  # the fixture, used by name


async def test_d253_price_needed_lists_unpriced_assets_for_money_readers_only(world: World) -> None:
    a = world.a
    unpriced = await _asset(world, a, f"Unpriced {uuid.uuid4().hex[:6]}")
    priced = await _asset(world, a, f"Priced {uuid.uuid4().hex[:6]}", purchase_price="10.00")
    found = await world.call("GET", "/assets", a, a.admin, params={"view": "price_needed"})
    assert found.status_code == 200, found.text
    ids = {row["id"] for row in found.json()["items"]}
    assert unpriced["id"] in ids
    assert priced["id"] not in ids
    tech = await world.call("GET", "/assets", a, a.tech_a, params={"view": "price_needed"})
    assert tech.status_code == 200, tech.text
    assert tech.json()["items"] == []  # no assets.view_financials: nothing, never a hint


async def test_d253_a_money_report_counts_the_assets_it_leaves_out(world: World) -> None:
    a = world.a
    await _asset(world, a, f"No price {uuid.uuid4().hex[:6]}")
    await _asset(world, a, f"With price {uuid.uuid4().hex[:6]}", purchase_price="25.00")
    ran = await world.call(
        "POST",
        "/reports/run",
        a,
        a.admin,
        json={
            "definition": BUILTIN["assets_total_cost_of_ownership"].definition.model_dump(
                mode="json"
            ),
            "language": "en",
        },
        headers=CONSOLE,
    )
    assert ran.status_code == 200, ran.text
    (expected,) = await world.sql(
        "SELECT count(*) AS n FROM assets"
        " WHERE tenant_id = $1 AND deleted_at IS NULL AND purchase_price IS NULL",
        a.tenant,
    )
    assert ran.json()["unpriced"] == expected["n"]
    assert ran.json()["unpriced"] >= 1  # never a silent zero
    counts = await world.call(
        "POST",
        "/reports/run",
        a,
        a.admin,
        json={
            "definition": BUILTIN["assets_by_state"].definition.model_dump(mode="json"),
            "language": "en",
        },
        headers=CONSOLE,
    )
    assert counts.json()["unpriced"] is None  # no money measure: nothing to say


async def test_d253_the_upgrade_check_lists_other_currencies_and_changes_nothing(
    world: World,
) -> None:
    a = world.a
    tag = uuid.uuid4().hex[:6]
    foreign = await _asset(world, a, f"Bought abroad {tag}", purchase_price="5.00")
    in_base = await _asset(world, a, f"Bought here {tag}", purchase_price="5.00", currency="USD")
    types = (await world.call("GET", "/assets/product-types", a, a.admin)).json()
    laptop = next(t for t in types if t["api_name"] == "laptop")
    made = await _post(
        world, a, "/products", {"product_type_id": laptop["id"], "name": f"Abroad {tag}"}
    )
    assert made.status_code == 201, made.text
    # Priced before D-253 in another currency (as an older stack has them; by SQL).
    await world.sql(
        "UPDATE assets SET currency = 'PKR' WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(foreign["id"]),
    )
    await world.sql(
        "UPDATE asset_products SET currency = 'EUR' WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(made.json()["id"]),
    )
    found = await currency_check.check(world.app.state.db)
    (mine,) = [t for t in found if t.tenant_id == a.tenant]
    assert mine.base == "USD"
    labels = {(r.kind, r.currency) for r in mine.records if tag in r.label}
    assert labels == {("asset", "PKR"), ("product", "EUR")}
    assert not any(in_base["name"] in r.label for r in mine.records)
    report = currency_check.lines(found)
    assert report[-1].startswith("D-253 check:")
    assert any("(base USD)" in line for line in report)
    (row,) = await world.sql(
        "SELECT currency FROM assets WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(foreign["id"]),
    )
    assert row["currency"] == "PKR"  # read only: nothing was changed
