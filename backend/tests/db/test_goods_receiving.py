"""Assets and stock received from a purchase order line (WP-065, 0277). Real Postgres.

The receivers assets registers for procurement's receiving (lane B's B3-1), called as receiving
calls them: in one tenant transaction, through procurement's registry. An asset line makes one
asset per unit (serials in order, the order, cost and site); a consumable line raises the stock
at the site. The same receipt line again makes nothing new; two lines of one receipt each make
their own. A serial another asset holds, a product that isn't an asset, a missing or lot-tracked
consumable are refused with the receipt's own field names.
"""

import uuid
from decimal import Decimal
from typing import Any

import pytest

from app.core.errors import AppError
from app.core.tenancy import TenantContext
from app.modules import procurement
from app.modules.assets.service import goods_receiving
from app.modules.identity_access import subject_for
from tests.db import test_incidents_api
from tests.db.test_asset_stock_api import _consumable, _detail, _stock
from tests.db.test_assets_api import _product
from tests.db.test_incidents_api import CONSOLE, Org, World

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused


def _assets(org: Org, product: str, **changes: Any) -> procurement.AssetReceipt:  # noqa: ANN401 - fields
    fields: dict[str, Any] = {
        "receipt_id": uuid.uuid4(),
        "purchase_order_id": uuid.uuid4(),
        "purchase_order_display_id": "PO-9",
        "line_id": uuid.uuid4(),
        "product_id": uuid.UUID(product),
        "quantity": 3,
        "unit_cost": Decimal("950.00"),
        "currency": "USD",  # the tenant's base currency (D-253)
        "vendor_id": None,
        "cost_centre_id": None,
        "site_id": org.s1,
        **changes,
    }
    return procurement.AssetReceipt(**fields)


def _stock_in(org: Org, consumable: str, **changes: Any) -> procurement.ConsumableReceipt:  # noqa: ANN401 - fields
    fields: dict[str, Any] = {
        "receipt_id": uuid.uuid4(),
        "purchase_order_id": uuid.uuid4(),
        "purchase_order_display_id": "PO-9",
        "line_id": uuid.uuid4(),
        "consumable_id": uuid.UUID(consumable),
        "quantity": Decimal(12),
        "unit_cost": Decimal("4.50"),
        "site_id": org.s2,
        **changes,
    }
    return procurement.ConsumableReceipt(**fields)


async def _receive(
    world: World,
    receipt: procurement.AssetReceipt | procurement.ConsumableReceipt,
    user: uuid.UUID | None = None,
) -> list[Any]:
    """As receiving calls it: the registered receiver, in one tenant transaction."""
    a = world.a
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        by = await subject_for(session, a.tenant, user or a.admin)
        if isinstance(receipt, procurement.AssetReceipt):
            to_assets = procurement.asset_receiver()
            assert to_assets is not None
            return list(await to_assets(session, by, receipt))
        to_stock = procurement.consumable_receiver()
        assert to_stock is not None
        return list(await to_stock(session, by, receipt))


async def test_an_asset_line_makes_one_asset_per_unit_serials_in_order(world: World) -> None:
    a = world.a
    laptop = await _product(world, a, "laptop", f"Received {uuid.uuid4().hex[:6]}")
    receipt = _assets(
        a, laptop, serials=("SN-R1-" + uuid.uuid4().hex[:6], "SN-R2-" + uuid.uuid4().hex[:6])
    )
    made = await _receive(world, receipt)
    assert len(made) == 3
    assert [m.serial for m in made] == [*receipt.serials, None]
    assert all(m.tag for m in made)  # assets' own tag pattern
    seen = (await world.call("GET", f"/assets/{made[0].id}", a, a.admin)).json()
    assert seen["product_id"] == laptop
    assert seen["site_id"] == str(a.s1)
    assert seen["purchase_order_id"] == str(receipt.purchase_order_id)
    assert (seen["purchase_price"], seen["currency"]) == ("950.00", "USD")
    rows = await world.sql(
        "SELECT receipt_unit FROM assets WHERE tenant_id = $1 AND receipt_key = $2"
        " ORDER BY receipt_unit",
        a.tenant,
        str(receipt.receipt_id),
    )
    assert [r["receipt_unit"] for r in rows] == [1, 2, 3]


async def test_the_same_line_again_returns_its_assets_two_lines_each_their_own(
    world: World,
) -> None:
    a = world.a
    laptop = await _product(world, a, "laptop", f"Twice {uuid.uuid4().hex[:6]}")
    receipt_id = uuid.uuid4()
    first = _assets(a, laptop, receipt_id=receipt_id, quantity=2)
    second = _assets(a, laptop, receipt_id=receipt_id, quantity=1)
    one = await _receive(world, first)
    two = await _receive(world, second)
    assert {m.id for m in one}.isdisjoint({m.id for m in two})
    again = await _receive(world, first)
    assert [m.id for m in again] == [m.id for m in one]
    rows = await world.sql(
        "SELECT count(*) AS n FROM assets WHERE tenant_id = $1 AND receipt_key = $2",
        a.tenant,
        str(receipt_id),
    )
    assert rows[0]["n"] == 3


async def test_a_taken_serial_refuses_the_whole_line_by_the_receipts_field(world: World) -> None:
    a = world.a
    laptop = await _product(world, a, "laptop", f"Taken {uuid.uuid4().hex[:6]}")
    taken = "SN-TAKEN-" + uuid.uuid4().hex[:6]
    await _receive(world, _assets(a, laptop, quantity=1, serials=(taken,)))
    receipt = _assets(
        a, laptop, quantity=2, serials=("SN-FREE-" + uuid.uuid4().hex[:6], taken.lower())
    )
    with pytest.raises(AppError) as refused:
        await _receive(world, receipt)
    error = refused.value.errors[0]
    assert (error.field, error.code, error.params) == (
        "serials",
        "asset_serial_taken",
        {"serial": taken},
    )
    rows = await world.sql(
        "SELECT count(*) AS n FROM assets WHERE tenant_id = $1 AND receipt_key = $2",
        a.tenant,
        str(receipt.receipt_id),
    )
    assert rows[0]["n"] == 0  # nothing of the line was kept


async def test_a_product_that_isnt_an_asset_is_refused(world: World) -> None:
    a = world.a
    toner = await _consumable(world, f"Toner {uuid.uuid4().hex[:6]}")
    with pytest.raises(AppError) as refused:
        await _receive(world, _assets(a, toner["product_id"]))
    assert (refused.value.errors[0].field, refused.value.errors[0].code) == (
        "product_id",
        "receipt_not_asset_product",
    )


async def test_assets_are_made_whatever_the_receivers_asset_rights(world: World) -> None:
    """Receiving is procurement's job, rights-checked there (as a received licence, L3)."""
    a = world.a
    laptop = await _product(world, a, "laptop", f"Rights {uuid.uuid4().hex[:6]}")
    made = await _receive(world, _assets(a, laptop, quantity=1, site_id=a.s2), user=a.requester)
    assert len(made) == 1


async def test_a_consumable_line_raises_the_stock_at_the_site_once(world: World) -> None:
    a = world.a
    toner = await _consumable(world, f"Toner {uuid.uuid4().hex[:6]}")
    receipt = _stock_in(a, toner["id"])
    [ref] = await _receive(world, receipt)
    assert (ref.consumable_id, ref.quantity) == (uuid.UUID(toner["id"]), Decimal(12))
    [again] = await _receive(world, receipt)
    assert again.movement_id == ref.movement_id
    stock = _stock(await _detail(world, toner), a.s2)
    assert Decimal(stock["quantity"]) == Decimal(12)


async def test_a_missing_or_lot_tracked_consumable_is_refused(world: World) -> None:
    a = world.a
    with pytest.raises(AppError) as missing:
        await _receive(world, _stock_in(a, str(uuid.uuid4())))
    assert missing.value.errors[0].code == "receipt_not_consumable"
    lots = await _consumable(world, f"Lots {uuid.uuid4().hex[:6]}", batches=True)
    with pytest.raises(AppError) as lot:
        await _receive(world, _stock_in(a, lots["id"]))
    assert (lot.value.errors[0].field, lot.value.errors[0].code) == (
        "consumable_id",
        "asset_batch_required",
    )


async def test_a_free_text_line_makes_nothing(world: World) -> None:
    """No catalogue product (free text): no asset and no stock; receiving reports "counted"."""
    a = world.a
    assert await _receive(world, _assets(a, str(uuid.uuid4()), product_id=None)) == []
    assert await _receive(world, _stock_in(a, str(uuid.uuid4()), consumable_id=None)) == []


async def test_more_than_the_cap_of_assets_in_one_line_is_refused(world: World) -> None:
    """Lane B's #1009 review: at most 1,000 assets per receipt line; the rest in another receipt."""
    a = world.a
    laptop = await _product(world, a, "laptop", f"Bulk {uuid.uuid4().hex[:6]}")
    with pytest.raises(AppError) as refused:
        await _receive(world, _assets(a, laptop, quantity=goods_receiving.ASSET_UNITS_MAX + 1))
    error = refused.value.errors[0]
    assert (error.field, error.code, error.params) == (
        "quantity",
        "receipt_too_many_assets",
        {"max": goods_receiving.ASSET_UNITS_MAX},
    )


async def test_d253_an_order_in_another_currency_makes_its_assets_without_a_price(
    world: World,
) -> None:
    """D-253 (Haider 12-26): receiving never refuses for the currency, and never puts a foreign
    price on an asset: the assets are made unpriced in the order's currency, so the asset can say
    "Bought in PKR: enter the price in USD"; the receipt keeps the order's own amount. A price
    added later is refused in that currency, and taken in the base one."""
    a = world.a
    laptop = await _product(world, a, "laptop", f"Foreign {uuid.uuid4().hex[:6]}")
    made = await _receive(world, _assets(a, laptop, currency="PKR", quantity=1))
    assert len(made) == 1
    seen = (await world.call("GET", f"/assets/{made[0].id}", a, a.admin)).json()
    assert (seen["purchase_price"], seen["currency"]) == (None, "PKR")
    priced = await world.call(
        "PATCH", f"/assets/{seen['id']}", a, a.admin, json={"purchase_price": "900.00"},
        headers={**CONSOLE, "If-Match": f'"{seen["version"]}"'},
    )  # fmt: skip
    assert priced.status_code == 422, priced.text
    assert priced.json()["errors"][0]["code"] == "asset_currency_not_base"
    in_base = await world.call(
        "PATCH", f"/assets/{seen['id']}", a, a.admin,
        json={"purchase_price": "900.00", "currency": "USD"},
        headers={**CONSOLE, "If-Match": f'"{seen["version"]}"'},
    )  # fmt: skip
    assert in_base.status_code == 200, in_base.text
