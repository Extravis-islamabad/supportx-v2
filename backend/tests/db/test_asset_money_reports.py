"""Assets' money in reports (WP-048b S4 bundle; WP-049b S2's fields; REQ-AST-036..038).

- "Book value by cost centre" and "Total cost of ownership" sum each asset's valuation, the
  same numbers the asset's Financials tab shows.
- Only for those who may see money (assets.view_financials): for anyone else the library leaves
  them out (and the "Add widget" catalogue too), and a run of their definition is refused as
  measure_not_permitted (403), because the money fields do not exist in their reporting source.
"""

import uuid
from decimal import Decimal

import httpx
import pytest

from app.modules.analytics.domain.builtin import BUILTIN
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_asset_financials_api import _asset
from tests.db.test_incidents_api import CONSOLE, World

pytestmark = [pytest.mark.db, MODULE_LOOP]
__all__ = ["module_world", "shared_world"]  # the fixture, used by name

MONEY = (
    "assets_book_value_by_cost_centre",
    "assets_total_cost_of_ownership",
    "assets_by_financial_owner",  # WP-065 B7: book value too, so money only (D-164)
)


async def _run(world: World, user: uuid.UUID, code: str) -> httpx.Response:
    return await world.call(
        "POST",
        "/reports/run",
        world.a,
        user,
        json={"definition": BUILTIN[code].definition.model_dump(mode="json"), "language": "en"},
        headers=CONSOLE,
    )


async def test_book_value_by_cost_centre_adds_up_each_centre(world: World) -> None:
    """WP-065 B7 (D-231): by the organization's cost centre (its ID), and by its owner."""
    a = world.a
    made = await world.call(
        "POST", "/organization/cost-centres", a, a.admin,
        json={"code": "CC-REPORT-7", "names": {"en": "Reports"}, "owner_id": str(a.lead)},
        headers={"Idempotency-Key": "CC-REPORT-7"},
    )  # fmt: skip
    assert made.status_code == 201, made.text
    centre = made.json()["id"]
    for name in ("Money A", "Money B"):
        await _asset(world, a, name, purchase_price="1000.00", cost_centre_id=centre)
    ran = await _run(world, a.admin, "assets_book_value_by_cost_centre")
    assert ran.status_code == 200, ran.text
    rows = {tuple(r["keys"]): r["values"] for r in ran.json()["rows"]}
    book, count = rows[(centre,)]
    assert count == 2
    assert Decimal(str(book)) == Decimal(2000)  # nothing depreciated yet: worth what it cost
    owned = await _run(world, a.admin, "assets_by_financial_owner")
    assert owned.status_code == 200, owned.text
    by_owner = {tuple(r["keys"]): r["values"] for r in owned.json()["rows"]}
    book, count = by_owner[(str(a.lead),)]
    assert (count, Decimal(str(book))) == (2, Decimal(2000))


async def test_the_money_reports_are_only_for_those_who_see_money(world: World) -> None:
    a = world.a
    admin = await world.call("GET", "/reports/library", a, a.admin)
    assert set(MONEY) <= {r["code"] for r in admin.json()["builtin"]}
    tech = await world.call("GET", "/reports/library", a, a.tech_a)
    assert tech.status_code == 200, tech.text
    listed = {r["code"] for r in tech.json()["builtin"]}
    assert "assets_by_state" in listed  # assets, yes
    assert not set(MONEY) & listed  # their money, no
    # Asked for directly (a widget's data is a run of its definition): a labelled refusal that
    # says why, never "unknown measure" (the coordinator, #379).
    for code in MONEY:
        refused = await _run(world, a.tech_a, code)
        assert refused.status_code == 403, refused.text
        assert refused.json()["code"] == "measure_not_permitted"
