"""D-234: purchase order numbers as a tenant setting, over HTTP. Real Postgres.

Each test makes its own tenant (`make_org`) so its counters start at nothing. The tenant's
"today" is pinned through `po_settings.tenant_today` to cross a year boundary in its time zone.
"""

import uuid
from datetime import date
from typing import Any

import pytest
from sqlalchemy import text

from app.core.tenancy import TenantContext
from app.modules.procurement.service import po_settings
from tests.db import test_incidents_api
from tests.db.test_contracts_api import _vendor
from tests.db.test_incidents_api import Org, World, field_codes, make_org, problem
from tests.db.test_knowledge_api import _match, _new

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

SETTINGS = "/procurement/settings"
ORDERS = "/procurement/purchase-orders"
BANK = {"prefix": "PO", "with_year": True, "padding": 4}


def _on(monkeypatch: pytest.MonkeyPatch, day: date) -> None:
    """The tenant's today (its time zone) for numbering, settings and previews."""

    async def today(session: Any) -> date:  # noqa: ANN401 - an AsyncSession
        del session
        return day

    monkeypatch.setattr(po_settings, "tenant_today", today)


async def _org(world: World) -> tuple[Org, str]:
    org = await make_org(world, f"Numbers {uuid.uuid4().hex[:6]}")
    return org, await _vendor(world, org, "Dell Technologies")


async def _number(world: World, org: Org, vendor: str) -> str:
    made = await world.call(
        "POST", ORDERS, org, org.admin,
        json={"title": "Laptops", "vendor_id": vendor}, headers=_new(),
    )  # fmt: skip
    assert made.status_code == 201, made.text
    number: str = made.json()["display_id"]
    return number


async def _set(world: World, org: Org, **body: Any) -> Any:  # noqa: ANN401 - JSON, response
    current = await world.call("GET", SETTINGS, org, org.admin)
    assert current.status_code == 200, current.text
    return await world.call(
        "PATCH", SETTINGS, org, org.admin, json=body, headers=_match(current.json()["version"])
    )


async def test_the_default_keeps_po_142_and_only_admins_see_the_settings(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    _on(monkeypatch, date(2026, 12, 16))
    org, vendor = await _org(world)
    assert [await _number(world, org, vendor) for _ in range(2)] == ["PO-1", "PO-2"]
    read = await world.call("GET", SETTINGS, org, org.admin)
    assert read.json() == {
        "prefix": "PO", "with_year": False, "padding": 0, "restart_yearly": False,
        "next_number": "PO-3", "version": 0,
        # WP-065 B5: the invoice match tolerance, 0 and 0 by default.
        "invoice_tolerance_percent": "0.00", "invoice_tolerance_amount": "0.00",
    }  # fmt: skip
    assert problem(await world.call("GET", SETTINGS, org, org.tech_a))[0] == 403


async def test_a_bank_format_numbers_new_orders_and_never_renumbers_old_ones(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    _on(monkeypatch, date(2026, 12, 16))
    org, vendor = await _org(world)
    old = await _number(world, org, vendor)
    saved = await _set(world, org, **BANK)
    assert saved.status_code == 200, saved.text
    assert (saved.json()["next_number"], saved.json()["version"]) == ("PO-2026-0002", 1)
    assert await _number(world, org, vendor) == "PO-2026-0002"  # the counter continues
    listed = await world.call("GET", ORDERS, org, org.admin)
    assert old in {o["display_id"] for o in listed.json()["items"]}  # PO-1 is still PO-1
    renamed = await _set(world, org, prefix="PUR")
    assert renamed.json()["next_number"] == "PUR-2026-0003"  # a new prefix continues too


async def test_numbers_never_repeat_across_a_year_boundary_in_either_mode(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Continuous: one counter, the year only shown.
    org, vendor = await _org(world)
    _on(monkeypatch, date(2026, 12, 31))
    assert (await _set(world, org, **BANK)).status_code == 200
    first = await _number(world, org, vendor)
    _on(monkeypatch, date(2027, 1, 1))
    assert (first, await _number(world, org, vendor)) == ("PO-2026-0001", "PO-2027-0002")
    # Restarting each year: a counter per year, so 0001 again, never the same full number.
    other, vendor_b = await _org(world)
    _on(monkeypatch, date(2026, 12, 31))
    assert (await _set(world, other, **BANK, restart_yearly=True)).status_code == 200
    late = [await _number(world, other, vendor_b) for _ in range(2)]
    _on(monkeypatch, date(2027, 1, 1))
    early = [await _number(world, other, vendor_b) for _ in range(2)]
    assert late + early == ["PO-2026-0001", "PO-2026-0002", "PO-2027-0001", "PO-2027-0002"]
    assert len(set(late + early)) == 4


async def test_switching_restart_mid_year_never_gives_a_number_twice(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    _on(monkeypatch, date(2026, 6, 1))
    org, vendor = await _org(world)
    assert (await _set(world, org, **BANK)).status_code == 200
    given = [await _number(world, org, vendor) for _ in range(3)]  # 0001..0003, continuous
    on = await _set(world, org, restart_yearly=True)
    assert on.json()["next_number"] == "PO-2026-0004"  # this year carries on, no second 0001
    given.append(await _number(world, org, vendor))
    _on(monkeypatch, date(2027, 2, 1))
    given += [await _number(world, org, vendor) for _ in range(5)]  # 2027-0001..0005
    off = await _set(world, org, restart_yearly=False)
    assert off.json()["next_number"] == "PO-2027-0006"  # past this year's last, never back
    given.append(await _number(world, org, vendor))
    assert len(given) == len(set(given)) == 10, given


async def test_refusals(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    _on(monkeypatch, date(2026, 12, 16))
    org, _ = await _org(world)
    assert field_codes(await _set(world, org, restart_yearly=True)) == {
        "restart_yearly": "po_restart_needs_year"
    }
    assert (await _set(world, org, **BANK, restart_yearly=True)).status_code == 200
    # The year can't go while restart is on: refused on the year, nothing changed.
    assert field_codes(await _set(world, org, with_year=False)) == {
        "with_year": "po_restart_needs_year"
    }
    assert (await world.call("GET", SETTINGS, org, org.admin)).json()["with_year"] is True
    assert field_codes(await _set(world, org, prefix="P0")) == {"prefix": "po_prefix_invalid"}
    stale = await world.call(
        "PATCH", SETTINGS, org, org.admin, json={"padding": 2}, headers=_match(0)
    )
    assert problem(stale) == (409, "version_conflict")
    refused = await world.call(
        "PATCH", SETTINGS, org, org.tech_a, json={"padding": 2}, headers=_match(1)
    )
    assert problem(refused)[0] == 403


async def test_settings_are_isolated_by_rls(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    _on(monkeypatch, date(2026, 12, 16))
    a, _ = await _org(world)
    b, vendor_b = await _org(world)
    assert (await _set(world, a, **BANK)).status_code == 200
    assert await _number(world, b, vendor_b) == "PO-1"  # B keeps its own default
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        assert await session.scalar(text("SELECT count(*) FROM procurement_settings")) == 0
        changed = await session.execute(text("UPDATE procurement_settings SET po_padding = 1"))
        assert changed.rowcount == 0
