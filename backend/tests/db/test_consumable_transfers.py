"""Consumable stock moved between sites (BID-032; the coordinator's plan, 2026-12-29).

A transfer is two ledger rows sharing a transfer_id (out at the source, in at the destination),
in one transaction: never more than is available at the source (on hand, or the lot's), never to
the same site, by someone who manages stock at both sites. A batch-tracked lot moves with its
number. Racing transfers never take the same units twice. The minimum is checked at both sites.

The incident world: org A's admin holds everything, with sites s1 and s2; the requester is a
member of s1 only (given assets rights at site scope here).
"""

import asyncio
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text

from app.core.tenancy import TenantContext
from tests.db import test_incidents_api
from tests.db.test_asset_stock_api import BASE, _consumable, _key, _receive, _rule
from tests.db.test_cmdb_relationships import _given
from tests.db.test_incidents_api import World, field_codes, problem

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused


async def _move(
    world: World,
    item: dict[str, Any],
    stock_id: str,
    to_site: uuid.UUID,
    quantity: str,
    user: uuid.UUID | None = None,
    **extra: Any,  # noqa: ANN401 - JSON
) -> Any:  # noqa: ANN401 - httpx response
    a = world.a
    body = {"stock_id": stock_id, "to_site_id": str(to_site), "quantity": quantity, **extra}
    return await world.call(
        "POST", f"{BASE}/consumables/{item['id']}/transfers", a, user or a.admin,
        json=body, headers=_key(),
    )  # fmt: skip


async def _stock(world: World, item: dict[str, Any]) -> dict[str | None, Decimal]:
    rows = await world.sql(
        "SELECT site_id, quantity FROM asset_consumable_stocks"
        " WHERE tenant_id = $1 AND consumable_id = $2",
        world.a.tenant,
        uuid.UUID(item["id"]),
    )
    return {None if r["site_id"] is None else str(r["site_id"]): r["quantity"] for r in rows}


async def test_a_transfer_moves_stock_in_one_pair_of_rows(world: World) -> None:
    a = world.a
    toner = await _consumable(world, "Transfer toner")
    received = await _receive(world, toner, "10", a.s1)
    assert received.status_code == 201, received.text
    moved = await _move(world, toner, received.json()["stock_id"], a.s2, "4")
    assert moved.status_code == 201, moved.text
    pair = moved.json()
    out, arrived = pair["out"], pair["arrived"]
    assert (out["kind"], Decimal(out["quantity"]), Decimal(out["balance_after"])) == (
        "transfer",
        Decimal(-4),
        Decimal(6),
    )
    assert (arrived["kind"], Decimal(arrived["quantity"]), Decimal(arrived["balance_after"])) == (
        "transfer",
        Decimal(4),
        Decimal(4),
    )
    assert out["transfer_id"] == arrived["transfer_id"] == pair["transfer_id"]
    assert await _stock(world, toner) == {str(a.s1): Decimal(6), str(a.s2): Decimal(4)}
    events = await world.sql(
        "SELECT envelope FROM outbox_events WHERE aggregate_id = $1"
        " AND event_type = 'assets.stock.moved'",
        toner["id"],
    )
    paired = [e for e in events if pair["transfer_id"] in str(e["envelope"])]
    assert len(paired) == 2  # one per site, IDs only
    audit = await world.sql(
        "SELECT count(*) AS n FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'asset_consumable.transferred' AND outcome = 'done'",
        a.tenant,
    )
    assert audit[0]["n"] == 1


async def test_never_more_than_available_never_the_same_site(world: World) -> None:
    a = world.a
    toner = await _consumable(world, "Short toner")
    stock_id = (await _receive(world, toner, "3", a.s1)).json()["stock_id"]
    assert problem(await _move(world, toner, stock_id, a.s2, "5")) == (409, "asset_stock_short")
    same = await _move(world, toner, stock_id, a.s1, "1")
    assert same.status_code == 422, same.text
    assert field_codes(same) == {"to_site_id": "asset_transfer_same_site"}
    assert await _stock(world, toner) == {str(a.s1): Decimal(3)}  # nothing moved


async def test_a_site_scoped_person_moves_nothing_to_a_site_they_do_not_manage(
    world: World,
) -> None:
    a = world.a
    tag = uuid.uuid4().hex[:6]
    toner = await _consumable(world, f"Scoped toner {tag}")
    stock_id = (await _receive(world, toner, "5", a.s1)).json()["stock_id"]
    grants = [("assets.view", "site"), ("assets.manage", "site")]
    await _given(world, a, a.requester, f"Site stock keeper {tag}", grants)
    refused = await _move(world, toner, stock_id, a.s2, "2", a.requester)  # s2 isn't theirs
    assert refused.status_code == 403, refused.text
    assert await _stock(world, toner) == {str(a.s1): Decimal(5)}  # and no s2 row stays


async def test_a_batch_tracked_lot_moves_with_its_number(world: World) -> None:
    a = world.a
    toner = await _consumable(world, "Lot toner", batches=True)
    got = await _receive(
        world, toner, "8", a.s1, batch={"lot_number": "LOT-77", "expires_on": "2028-01-31"}
    )
    assert got.status_code == 201, got.text
    stock_id, batch_id = got.json()["stock_id"], got.json()["batch_id"]
    without = await _move(world, toner, stock_id, a.s2, "1")
    assert field_codes(without) == {"batch_id": "asset_batch_required"}
    moved = await _move(world, toner, stock_id, a.s2, "3", batch_id=batch_id)
    assert moved.status_code == 201, moved.text
    lots = await world.sql(
        "SELECT s.site_id, b.lot_number, b.quantity, b.expires_on FROM asset_consumable_batches b"
        " JOIN asset_consumable_stocks s ON s.tenant_id = b.tenant_id AND s.id = b.stock_id"
        " WHERE b.tenant_id = $1 AND b.consumable_id = $2 ORDER BY b.quantity",
        a.tenant,
        uuid.UUID(toner["id"]),
    )
    assert [(str(r["site_id"]), r["lot_number"], r["quantity"]) for r in lots] == [
        (str(a.s2), "LOT-77", Decimal(3)),
        (str(a.s1), "LOT-77", Decimal(5)),
    ]
    assert lots[0]["expires_on"] == lots[1]["expires_on"]  # the lot's expiry goes with it


async def test_racing_transfers_never_take_the_same_units_twice(world: World) -> None:
    a = world.a
    toner = await _consumable(world, "Race toner")
    stock_id = (await _receive(world, toner, "10", a.s1)).json()["stock_id"]
    first, second = await asyncio.gather(
        _move(world, toner, stock_id, a.s2, "6"),
        _move(world, toner, stock_id, a.s2, "6"),
    )
    assert sorted([first.status_code, second.status_code]) == [201, 409]
    assert await _stock(world, toner) == {str(a.s1): Decimal(4), str(a.s2): Decimal(6)}


async def test_the_minimum_is_checked_at_both_sites(world: World) -> None:
    a = world.a
    toner = await _consumable(world, "Minimum toner")
    stock_id = (await _receive(world, toner, "6", a.s1)).json()["stock_id"]
    assert (await _receive(world, toner, "1", a.s2)).status_code == 201
    rule = await _rule(world, product_id=toner["product_id"], min_quantity="3")
    assert rule.status_code == 201, rule.text
    assert (await _move(world, toner, stock_id, a.s2, "4")).status_code == 201  # s1 6→2, s2 1→5
    rows = await world.sql(
        "SELECT site_id, low_alerted_at FROM asset_consumable_stocks"
        " WHERE tenant_id = $1 AND consumable_id = $2",
        a.tenant,
        uuid.UUID(toner["id"]),
    )
    alerted = {str(r["site_id"]): r["low_alerted_at"] is not None for r in rows}
    assert alerted == {str(a.s1): True, str(a.s2): False}  # s1 fell below; s2 rose above


async def test_transfers_are_isolated_by_rls(world: World) -> None:
    a, b = world.a, world.b
    toner = await _consumable(world, "RLS toner")
    stock_id = (await _receive(world, toner, "5", a.s1)).json()["stock_id"]
    assert (await _move(world, toner, stock_id, a.s2, "2")).status_code == 201
    database = world.app.state.db
    async with database.tenant_session(TenantContext(b.tenant, b.admin)) as session:
        seen = await session.scalar(
            text("SELECT count(*) FROM asset_consumable_movements WHERE kind = 'transfer'")
        )
    assert seen == 0
