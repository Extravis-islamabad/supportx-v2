"""Receiving goods against purchase orders over HTTP (WP-065 B3-1, 0276). Real Postgres.

The incident world: org A's admin holds every right; org B is there for isolation. An order is
raised, submitted (approved at once: no approval stages until B2) and marked ordered.

- Partial then full: counts, status ordered → partly_received → received, RCV-n numbers,
  receipts listed with serials, the outbox, history.
- Never past what is open, nothing written when refused; two receipts racing for the same line:
  exactly one wins (row locks).
- Idempotency-Key: a retry takes nothing in twice.
- Only an ordered order; purchase_orders.receive needed.
- Separation of duties (on by default): whoever approved the order, or had it approved for them
  by a delegate, or decided an administrators' row, may not receive it; off, they may.
- Asset lines are counted only (`made: counted`): no asset is made yet (lane A's receiver next).
- RLS: another tenant sees and touches no receipt; the app role can't change or remove one.
"""

import asyncio
import uuid
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text

from app.core.errors import FieldError, ValidationFailed
from app.core.tenancy import TenantContext
from app.modules.procurement.service import receivers
from app.modules.procurement.service.receivers import (
    AssetRef,
    ConsumableReceipt,
    ConsumableRef,
    register_asset_receiver,
    register_consumable_receiver,
)
from tests.db import test_incidents_api
from tests.db.test_contracts_api import _grant, _vendor
from tests.db.test_incidents_api import Org, World, field_codes, problem
from tests.db.test_knowledge_api import _new
from tests.db.test_purchase_orders_api import BASE, _act, _raise
from tests.db.test_software_licence_receiving import _title

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused


@pytest.fixture(autouse=True)
def _registries() -> Iterator[None]:
    """Each test may register fakes; the real receivers (assets') are put back after it.

    Never `clear()`: once assets registers its receivers at import, clearing would unregister
    them for every later test in the process (lane A's 0277 run, the coordinator 12-17).
    """
    saved = (
        list(receivers._LICENCE_RECEIVER),  # noqa: SLF001 - the registries under test
        list(receivers._ASSET_RECEIVER),  # noqa: SLF001
        list(receivers._CONSUMABLE_RECEIVER),  # noqa: SLF001
    )
    yield
    receivers._LICENCE_RECEIVER[:] = saved[0]  # noqa: SLF001
    receivers._ASSET_RECEIVER[:] = saved[1]  # noqa: SLF001
    receivers._CONSUMABLE_RECEIVER[:] = saved[2]  # noqa: SLF001


LAPTOPS = {"kind": "asset", "item_text": "Dell Latitude 5450", "quantity": 20, "unit_cost": "1000"}
TONER = {"kind": "consumable", "item_text": "HP 26A toner", "quantity": 10, "unit_cost": "50"}


async def _ordered(world: World, org: Org, *lines: dict[str, Any]) -> dict[str, Any]:
    """An order raised, submitted (approved at once until B2) and marked ordered."""
    vendor = await _vendor(world, org, f"Vendor {uuid.uuid4().hex[:8]}")
    made = await _raise(world, org, vendor=vendor, lines=list(lines))
    assert made.status_code == 201, made.text
    order = (await _act(world, org, made.json(), "submit")).json()
    marked = await _act(world, org, order, "mark_ordered")
    assert marked.status_code == 200, marked.text
    return dict(marked.json())


async def _receive(
    world: World,
    org: Org,
    order: dict[str, Any],
    lines: list[dict[str, Any]],
    *,
    user: uuid.UUID | None = None,
    key: dict[str, str] | None = None,
    **body: Any,  # noqa: ANN401 - other body fields
) -> Any:  # noqa: ANN401 - httpx response
    return await world.call(
        "POST",
        f"{BASE}/{order['id']}/receipts",
        org,
        user or org.admin,
        json={"lines": lines, **body},
        headers=key or _new(),
    )


def _line(order: dict[str, Any], index: int = 0) -> str:
    return str(order["lines"][index]["id"])


async def _receipt_rows(world: World, org: Org) -> int:
    rows = await world.sql("SELECT count(*) AS n FROM po_receipts WHERE tenant_id = $1", org.tenant)
    return int(rows[0]["n"])


async def test_partial_then_full_receipt_counts_moves_status_and_lists_receipts(
    world: World,
) -> None:
    a = world.a
    order = await _ordered(world, a, LAPTOPS)
    assert order["status"] == "ordered"
    first = await _receive(
        world, a, order, [{"line_id": _line(order), "quantity": 15, "serials": ["SN-1", " SN-2 "]}]
    )
    assert first.status_code == 201, first.text
    got = first.json()
    assert got["receipt"]["display_id"].startswith("RCV-")
    assert got["order"]["status"] == "partly_received"
    assert got["order"]["lines"][0]["received_quantity"] == 15
    assert got["lines"] == [
        {
            "line_id": _line(order),
            "kind": "asset",
            "quantity": 15,
            "made": "counted",
            "licences": [],
            "assets": [],
            "stock": [],
        }
    ]
    assert got["receipt"]["lines"][0]["serials"] == ["SN-1", "SN-2"]  # trimmed
    rest = await _receive(world, a, order, [{"line_id": _line(order), "quantity": 5}])
    assert rest.status_code == 201, rest.text
    assert rest.json()["order"]["status"] == "received"
    listed = (await world.call("GET", f"{BASE}/{order['id']}/receipts", a, a.admin)).json()
    assert [r["lines"][0]["quantity"] for r in listed] == [15, 5]
    assert listed[0]["received_by"] == str(a.admin)
    # The outbox, in the same transaction: one recorded receipt per delivery.
    events = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'procurement.receipt.recorded'"
        " AND envelope->'payload'->>'purchase_order_id' = $2",
        a.tenant,
        order["id"],
    )
    assert len(events) == 2
    history = await world.sql(
        "SELECT field FROM field_changes WHERE tenant_id = $1 AND record_id = $2",
        a.tenant,
        uuid.UUID(order["id"]),
    )
    assert {"line.received_quantity", "status"} <= {r["field"] for r in history}


async def test_never_past_what_is_open_and_nothing_is_written_when_refused(world: World) -> None:
    a = world.a
    order = await _ordered(world, a, LAPTOPS)
    before = await _receipt_rows(world, a)
    over = await _receive(world, a, order, [{"line_id": _line(order), "quantity": 21}])
    assert field_codes(over) == {"lines.0.quantity": "receive_more_than_open"}
    assert over.json()["errors"][0]["params"] == {"open": 20}
    assert await _receipt_rows(world, a) == before
    fresh = (await world.call("GET", f"{BASE}/{order['id']}", a, a.admin)).json()
    assert (fresh["status"], fresh["lines"][0]["received_quantity"]) == ("ordered", 0)


async def test_two_receipts_racing_for_one_line_only_one_wins(world: World) -> None:
    a = world.a
    order = await _ordered(world, a, LAPTOPS)
    both = await asyncio.gather(
        _receive(world, a, order, [{"line_id": _line(order), "quantity": 20}]),
        _receive(world, a, order, [{"line_id": _line(order), "quantity": 20}]),
    )
    # The winner takes all 20, so the order is fully received: the second is refused as such.
    assert sorted(r.status_code for r in both) == [201, 409]
    loser = next(r for r in both if r.status_code == 409)
    assert problem(loser) == (409, "purchase_order_not_receivable")
    fresh = (await world.call("GET", f"{BASE}/{order['id']}", a, a.admin)).json()
    assert fresh["lines"][0]["received_quantity"] == 20


async def test_a_retry_with_the_same_key_takes_nothing_in_twice(world: World) -> None:
    a = world.a
    order = await _ordered(world, a, LAPTOPS)
    key = _new()
    lines = [{"line_id": _line(order), "quantity": 3}]
    first = await _receive(world, a, order, lines, key=key)
    again = await _receive(world, a, order, lines, key=key)
    assert first.status_code == again.status_code == 201
    assert again.json()["receipt"]["id"] == first.json()["receipt"]["id"]
    fresh = (await world.call("GET", f"{BASE}/{order['id']}", a, a.admin)).json()
    assert fresh["lines"][0]["received_quantity"] == 3


async def test_only_an_ordered_order_and_only_with_the_receive_right(world: World) -> None:
    a = world.a
    vendor = await _vendor(world, a, f"Vendor {uuid.uuid4().hex[:8]}")
    draft = (await _raise(world, a, vendor=vendor, lines=[LAPTOPS])).json()
    refused = await _receive(world, a, draft, [{"line_id": _line(draft), "quantity": 1}])
    assert problem(refused) == (409, "purchase_order_not_receivable")
    order = await _ordered(world, a, LAPTOPS)
    denied = await _receive(
        world, a, order, [{"line_id": _line(order), "quantity": 1}], user=a.tech_a
    )
    assert denied.status_code == 403
    await _grant(world, a.tech_b, ["purchase_orders.view", "purchase_orders.receive"])
    storekeeper = await _receive(
        world, a, order, [{"line_id": _line(order), "quantity": 1}], user=a.tech_b
    )
    assert storekeeper.status_code == 201, storekeeper.text


async def _approved_by(
    world: World,
    org: Org,
    order: dict[str, Any],
    *,
    decided_by: uuid.UUID,
    on_behalf_of: uuid.UUID | None = None,
    administrators: bool = False,
    state: str = "approved",
    round_: int = 1,
    stage: int = 1,
) -> None:
    """A decided vote on the order, as B2's approvals will write it (seeded until B2 lands)."""
    await world.sql(
        "INSERT INTO work_item_approvals (id, tenant_id, subject_kind, subject_id, origin,"
        " approver_id, on_behalf_of_id, state, decided_by, decided_at, round, stage)"
        " VALUES ($1, $2, 'purchase_order', $3, $4, $5, $6, $7, $8, now(), $9, $10)",
        uuid.uuid4(),
        org.tenant,
        uuid.UUID(order["id"]),
        "administrators" if administrators else "named",
        None if administrators else decided_by,
        on_behalf_of,
        state,
        decided_by,
        round_,
        stage,
    )


async def test_whoever_approved_an_order_may_not_receive_it_unless_turned_off(
    world: World,
) -> None:
    a = world.a
    await _grant(world, a.lead, ["purchase_orders.view", "purchase_orders.receive"])
    await _grant(world, a.tech_c, ["purchase_orders.view", "purchase_orders.receive"])
    # The admin approved directly; the lead had it approved for them by a delegate (tech_b);
    # tech_c decided an administrators' row. All three are refused.
    order = await _ordered(world, a, LAPTOPS)
    await _approved_by(world, a, order, decided_by=a.admin)
    await _approved_by(world, a, order, decided_by=a.tech_b, on_behalf_of=a.lead, stage=2)
    await _approved_by(world, a, order, decided_by=a.tech_c, administrators=True, stage=2)
    take = [{"line_id": _line(order), "quantity": 1}]
    for person in (a.admin, a.lead, a.tech_c):
        refused = await _receive(world, a, order, take, user=person)
        assert problem(refused) == (403, "receive_by_approver"), person
    # Someone who only rejected, or approved an earlier round, is not an approver of this one.
    other = await _ordered(world, a, LAPTOPS)
    await _approved_by(world, a, other, decided_by=a.lead, round_=1)
    await _approved_by(world, a, other, decided_by=a.tech_c, state="rejected", round_=2)
    await _approved_by(world, a, other, decided_by=a.admin, round_=2)
    for person in (a.lead, a.tech_c):
        took = await _receive(
            world, a, other, [{"line_id": _line(other), "quantity": 1}], user=person
        )
        assert took.status_code == 201, (person, took.text)
    # Turned off by the tenant: the approver may receive.
    await world.sql(
        "INSERT INTO procurement_settings (tenant_id, receive_separation) VALUES ($1, false)"
        " ON CONFLICT (tenant_id) DO UPDATE SET receive_separation = false",
        a.tenant,
    )
    try:
        allowed = await _receive(world, a, order, take, user=a.admin)
        assert allowed.status_code == 201, allowed.text
    finally:
        await world.sql(
            "UPDATE procurement_settings SET receive_separation = true WHERE tenant_id = $1",
            a.tenant,
        )


async def test_receipts_are_isolated_by_rls_and_append_only(world: World) -> None:
    a, b = world.a, world.b
    order = await _ordered(world, a, LAPTOPS, TONER)
    made = await _receive(world, a, order, [{"line_id": _line(order), "quantity": 2}])
    assert made.status_code == 201, made.text
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        for table in ("po_receipts", "po_receipt_lines"):
            assert await session.scalar(text(f"SELECT count(*) FROM {table}")) == 0  # noqa: S608 - fixed names
    assert problem(await world.call("GET", f"{BASE}/{order['id']}/receipts", b, b.admin)) == (
        404,
        "purchase_order_not_found",
    )
    stolen = await _receive(
        world, b, order, [{"line_id": _line(order), "quantity": 1}], user=b.admin
    )
    assert problem(stolen) == (404, "purchase_order_not_found")
    # The app role may add receipts, never change or remove them (a delivery is a fact).
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        for statement in ("UPDATE po_receipts SET note = 'x'", "DELETE FROM po_receipt_lines"):
            with pytest.raises(Exception, match="permission denied"):
                async with session.begin_nested():
                    await session.execute(text(statement))


async def _licences_of(world: World, org: Org, order: dict[str, Any]) -> int:
    rows = await world.sql(
        "SELECT count(*) AS n FROM software_licences WHERE tenant_id = $1"
        " AND purchase_order_id = $2",
        org.tenant,
        uuid.UUID(order["id"]),
    )
    return int(rows[0]["n"])


async def _software_order(world: World, org: Org, *titles: uuid.UUID) -> dict[str, Any]:
    lines = [
        {"kind": "software", "item_text": f"Licence {i}", "quantity": 50, "unit_cost": "20",
         "product_id": str(t)}
        for i, t in enumerate(titles)
    ]  # fmt: skip
    return await _ordered(world, org, *lines, LAPTOPS)


async def test_two_software_lines_of_one_receipt_make_two_licences_through_assets(
    world: World,
) -> None:
    a = world.a
    office, acrobat = await _title(world, a), await _title(world, a)
    order = await _software_order(world, a, office, acrobat)
    both = [
        {"line_id": _line(order, 0), "quantity": 50},
        {"line_id": _line(order, 1), "quantity": 10},
    ]
    took = await _receive(world, a, order, both)
    assert took.status_code == 201, took.text
    made = {ln["line_id"]: ln for ln in took.json()["lines"]}
    assert [made[_line(order, i)]["made"] for i in (0, 1)] == ["licences", "licences"]
    seats = [made[_line(order, i)]["licences"][0]["quantity"] for i in (0, 1)]
    assert seats == [50, 10]
    assert await _licences_of(world, a, order) == 2


async def test_a_software_line_without_its_title_is_refused(world: World) -> None:
    a = world.a
    untitled = {"kind": "software", "item_text": "Some licence", "quantity": 5, "unit_cost": "1"}
    order = await _ordered(world, a, untitled)
    refused = await _receive(world, a, order, [{"line_id": _line(order), "quantity": 1}])
    assert field_codes(refused) == {"lines.0.line_id": "software_licence_line_no_title"}


async def test_a_receiver_failing_rolls_back_the_whole_receipt_licences_included(
    world: World,
) -> None:
    """All or none (the coordinator): a later line's receiver fails, so nothing stays."""
    a = world.a
    order = await _software_order(world, a, await _title(world, a))

    async def failing(*_: Any) -> list[AssetRef]:  # noqa: ANN401 - the receiver's arguments
        raise ValidationFailed(
            errors=[
                FieldError(
                    field="serials",
                    code="value_too_long",
                    message_key="errors.field.value_too_long",
                )
            ]
        )

    before = await _receipt_rows(world, a)
    register_asset_receiver(failing)  # the fixture puts the real one back
    both = [
        {"line_id": _line(order, 0), "quantity": 50},
        {"line_id": _line(order, 1), "quantity": 1},
    ]
    refused = await _receive(world, a, order, both)
    # The receiver's own field problem points at the line sent (lane A's #1008 review).
    assert field_codes(refused) == {"lines.1.serials": "value_too_long"}
    assert await _receipt_rows(world, a) == before
    assert await _licences_of(world, a, order) == 0  # the first line's licence rolled back too
    fresh = (await world.call("GET", f"{BASE}/{order['id']}", a, a.admin)).json()
    assert [ln["received_quantity"] for ln in fresh["lines"]] == [0, 0]
    assert fresh["status"] == "ordered"


async def test_without_a_licence_receiver_a_software_line_is_refused_and_nothing_written(
    world: World,
) -> None:
    a = world.a
    order = await _software_order(world, a, await _title(world, a))
    before = await _receipt_rows(world, a)
    # As if assets had not registered (the fixture puts the real receiver back after).
    receivers._LICENCE_RECEIVER.clear()  # noqa: SLF001 - the registry under test
    refused = await _receive(world, a, order, [{"line_id": _line(order, 0), "quantity": 1}])
    assert problem(refused) == (409, "receiving_unavailable")
    assert await _receipt_rows(world, a) == before
    assert await _licences_of(world, a, order) == 0


async def test_a_registered_consumable_receiver_gets_the_site(world: World) -> None:
    """Lane A's 0277 hook: when registered it runs (made "stock") at the receipt's site."""
    a = world.a
    order = await _ordered(world, a, {**TONER, "product_id": str(uuid.uuid4())})
    seen: list[ConsumableReceipt] = []

    async def stock(_session: Any, _by: Any, receipt: ConsumableReceipt) -> list[ConsumableRef]:  # noqa: ANN401 - the receiver's arguments
        seen.append(receipt)
        return [ConsumableRef(uuid.uuid4(), uuid.uuid4(), receipt.quantity)]

    no_site = await _receive(world, a, order, [{"line_id": _line(order), "quantity": 4}])
    assert field_codes(no_site) == {"lines.0.line_id": "receipt_site_required"}
    register_consumable_receiver(stock)  # the fixture puts the real one back
    took = await _receive(
        world, a, order, [{"line_id": _line(order), "quantity": 4}], site_id=str(a.s1)
    )
    assert took.status_code == 201, took.text
    assert took.json()["lines"][0]["made"] == "stock"
    assert (seen[0].site_id, seen[0].quantity) == (a.s1, Decimal(4))
    assert took.json()["receipt"]["site_id"] == str(a.s1)


async def test_a_receiver_making_nothing_reports_the_line_as_counted(world: World) -> None:
    """A free-text asset line (no catalogue product) makes no asset: counted, never "assets"."""
    a = world.a
    order = await _ordered(world, a, LAPTOPS)  # item text only, no product

    async def nothing(*_: Any) -> list[AssetRef]:  # noqa: ANN401 - the receiver's arguments
        return []

    register_asset_receiver(nothing)  # the fixture puts the real one back
    took = await _receive(world, a, order, [{"line_id": _line(order), "quantity": 2}])
    assert took.status_code == 201, took.text
    assert (took.json()["lines"][0]["made"], took.json()["lines"][0]["assets"]) == ("counted", [])


async def test_each_receipt_names_who_took_it_in_without_users_view(world: World) -> None:
    """Lane A's Received card on the order: "RCV-1 · Tech C". The name comes with the receipt, in
    the list and in the receive answer, for a reader holding no users.view (never contact data).
    """
    a = world.a
    await _grant(world, a.tech_c, ["purchase_orders.view", "purchase_orders.receive"])
    order = await _ordered(world, a, LAPTOPS)
    took = await _receive(
        world, a, order, [{"line_id": _line(order), "quantity": 2}], user=a.tech_c
    )
    assert took.status_code == 201, took.text
    name = (await world.sql("SELECT display_name FROM users WHERE id = $1", a.tech_c))[0][
        "display_name"
    ]
    assert took.json()["receipt"]["received_by_name"] == name
    listed = await world.call("GET", f"{BASE}/{order['id']}/receipts", a, a.tech_c)
    assert listed.status_code == 200, listed.text
    receipt = listed.json()[0]
    assert (receipt["received_by"], receipt["received_by_name"]) == (str(a.tech_c), name)
    assert not {k for k in receipt if "email" in k or "phone" in k}  # a name, never contact data
    # No name to show reads as null, never "": a receiver whose display name is blank.
    await world.sql("UPDATE users SET display_name = '' WHERE id = $1", a.tech_c)
    again = await world.call("GET", f"{BASE}/{order['id']}/receipts", a, a.tech_c)
    assert again.status_code == 200, again.text
    assert again.json()[0]["received_by_name"] is None
