"""Vendor scorecards (WP-065 B8, D-229; placeholder migration 9008). Real Postgres.

The incident world: org A's admin holds every right; technicians hold vendors.view only (the
default), never the cost right or vendors.manage; org B is there for isolation. Orders, receipts,
invoices and contracts are made through the API; the dates a measure reads (received at,
invoiced on, raised at) are then set by SQL, so each case is exact. Scorecards are computed at a
fixed instant (NOW) unless the test recomputes on demand.

- RLS: another tenant never reads or writes a snapshot (rule a);
- the event goes to the outbox in the snapshot's own transaction, IDs only (rule b);
- on time: receipt lines on or before the order's needed-by; orders without one left out;
- spend: matched or accepted invoices on base-currency orders only, the others counted apart
  (`spend_excluded`, D-253); hidden (null, spend_hidden, never sortable) without
  purchase_orders.view_costs (D-164);
- incidents and SLA through work_items' port, on the vendor's assets and its contracts' items,
  once per incident, also when a vendor's assets span several of the port's chunks;
- assets' `assets_by_vendor` (lane A's rule-8 conditions): one grouped read, every asked vendor
  a key, disposed assets in and trashed ones out; no asset ID ever reaches the scorecard API;
- inactive vendors left out by default; the on-demand refresh needs vendors.manage, is audited
  and runs at most once a minute; recomputing twice keeps one row per vendor and period.
"""

import json
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text

from app.core.tenancy import TenantContext
from app.modules.assets.service.assets import assets_by_vendor
from app.modules.procurement.service import scorecards as service
from app.modules.work_items.service import incident_counts as counts_service
from app.shared.events import EventEnvelope
from tests.db import test_incidents_api
from tests.db.test_asset_audits_api import _asset
from tests.db.test_contracts_api import _add as _add_contract
from tests.db.test_contracts_api import _grant, _type, _vendor
from tests.db.test_incidents_api import Org, World, problem
from tests.db.test_po_invoices_api import _add as _add_invoice
from tests.db.test_po_invoices_api import _invoice, _order
from tests.db.test_po_receiving_api import _receive
from tests.db.test_purchase_orders_api import _act, _raise
from tests.db.test_work_item_incident_counts import _incident

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

NOW = datetime(2026, 6, 15, 12, tzinfo=UTC)
MARCH = datetime(2026, 3, 10, 9, tzinfo=UTC)
SCORECARDS = "/procurement/vendor-scorecards"
COMPUTED = "procurement.vendor_scorecard.computed"


def _service_line(quantity: int = 1, unit_cost: str = "100") -> dict[str, Any]:
    return {"kind": "service", "item_text": "On-site support day", "quantity": quantity,
            "unit_cost": unit_cost}  # fmt: skip


async def _ordered(
    world: World, org: Org, vendor: str, needed_by: str | None, *lines: dict[str, Any]
) -> dict[str, Any]:
    """An order to `vendor`, approved at once (no limits) and marked ordered."""
    body: dict[str, Any] = {"lines": list(lines) or [_service_line()]}
    if needed_by is not None:
        body["needed_by"] = needed_by
    made = await _raise(world, org, vendor=vendor, **body)
    assert made.status_code == 201, made.text
    order = (await _act(world, org, made.json(), "submit")).json()
    marked = await _act(world, org, order, "mark_ordered")
    assert marked.status_code == 200, marked.text
    return dict(marked.json())


async def _received(
    world: World, org: Org, order: dict[str, Any], at: datetime, quantity: int = 1
) -> dict[str, Any]:
    """`quantity` of the order's first line taken in, the receipt dated `at`."""
    got = await _receive(
        world, org, order, [{"line_id": order["lines"][0]["id"], "quantity": quantity}]
    )
    assert got.status_code == 201, got.text
    await world.sql(
        "UPDATE po_receipts SET received_at = $2 WHERE purchase_order_id = $1",
        uuid.UUID(order["id"]), at,
    )  # fmt: skip
    return dict(got.json()["order"])


async def _compute(
    world: World, org: Org, vendors: list[str] | None = None, now: datetime = NOW
) -> list[uuid.UUID]:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        ids = None if vendors is None else [uuid.UUID(v) for v in vendors]
        return await service.compute_scorecards(session, now, ids)


async def _rows(world: World, org: Org, vendor: str) -> dict[str, dict[str, Any]]:
    rows = await world.sql(
        "SELECT * FROM vendor_scorecards WHERE tenant_id = $1 AND vendor_id = $2",
        org.tenant, uuid.UUID(vendor),
    )  # fmt: skip
    found: dict[str, dict[str, Any]] = {}
    for row in rows:
        values = dict(row)
        if isinstance(values["trend"], str):  # asyncpg hands JSONB back as text
            values["trend"] = json.loads(values["trend"])
        found[row["period"]] = values
    return found


async def _card(world: World, org: Org, vendor: str, user: uuid.UUID | None = None) -> Any:  # noqa: ANN401 - httpx response
    return await world.call(
        "GET", f"/procurement/vendors/{vendor}/scorecard", org, user or org.admin
    )


async def test_snapshots_are_isolated_by_rls(world: World) -> None:
    a, b = world.a, world.b
    vendor = await _vendor(world, a, f"Isolated {uuid.uuid4().hex[:6]}")
    await _compute(world, a, [vendor])
    assert len(await _rows(world, a, vendor)) == 3
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        assert await session.scalar(text("SELECT count(*) FROM vendor_scorecards")) == 0
        changed = await session.execute(text("UPDATE vendor_scorecards SET spend = 1"))
        assert changed.rowcount == 0
    # Writing a row for another tenant is refused by the policy's WITH CHECK.
    with pytest.raises(Exception, match="row-level security"):
        async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
            await session.execute(
                text(
                    "INSERT INTO vendor_scorecards (tenant_id, id, vendor_id, period,"
                    " computed_at, currency) VALUES (:t, :i, :v, 'this_year', now(), 'PKR')"
                ),
                {"t": a.tenant, "i": uuid.uuid4(), "v": uuid.UUID(vendor)},
            )
    assert problem(await _card(world, b, vendor, b.admin)) == (404, "vendor_not_found")


class _Abort(Exception):
    """Raised inside a transaction to roll it back."""


async def _compute_then_abort(world: World, org: Org, vendor: str) -> None:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        await service.compute_scorecards(session, NOW, [uuid.UUID(vendor)])
        raise _Abort


async def test_the_event_is_written_in_the_snapshot_s_transaction(world: World) -> None:
    a = world.a
    vendor = await _vendor(world, a, f"Outbox {uuid.uuid4().hex[:6]}")

    with pytest.raises(_Abort):
        await _compute_then_abort(world, a, vendor)
    events = "SELECT envelope FROM outbox_events WHERE tenant_id = $1 AND event_type = $2"
    mine = [
        EventEnvelope.model_validate(json.loads(r["envelope"]))
        for r in await world.sql(events, a.tenant, COMPUTED)
    ]
    assert not [e for e in mine if e.payload["vendor_id"] == vendor]  # rolled back together
    assert await _rows(world, a, vendor) == {}
    await _compute(world, a, [vendor])
    mine = [
        EventEnvelope.model_validate(json.loads(r["envelope"]))
        for r in await world.sql(events, a.tenant, COMPUTED)
    ]
    [event] = [e for e in mine if e.payload["vendor_id"] == vendor]
    assert set(event.payload) == {"vendor_id", "periods"}  # IDs only, never a measure
    assert event.payload["periods"] == ["last_90_days", "this_year", "last_year"]
    assert len(await _rows(world, a, vendor)) == 3


async def test_on_time_counts_receipt_lines_against_needed_by_and_skips_orders_without(
    world: World,
) -> None:
    a = world.a
    vendor = await _vendor(world, a, f"On time {uuid.uuid4().hex[:6]}")
    early = await _ordered(world, a, vendor, "2026-03-10")
    await _received(world, a, early, MARCH)  # the same day: on time
    late = await _ordered(world, a, vendor, "2026-03-05")
    await _received(world, a, late, MARCH)
    open_ended = await _ordered(world, a, vendor, None)
    await _received(world, a, open_ended, MARCH)  # no needed-by: left out
    await _compute(world, a, [vendor])
    rows = await _rows(world, a, vendor)
    this_year = rows["this_year"]
    assert (this_year["lines_received"], this_year["on_time_count"]) == (2, 1)
    assert this_year["orders_received"] == 2
    assert str(this_year["on_time_pct"]) == "50.0"
    assert rows["last_90_days"]["on_time_pct"] is None  # March is outside the last 90 days
    assert rows["last_year"]["lines_received"] == 0
    march = next(p for p in this_year["trend"] if p["month"] == "2026-03")
    assert march["on_time_pct"] == "50.0"
    card = (await _card(world, a, vendor)).json()
    shown = next(p for p in card["periods"] if p["period"] == "this_year")
    assert (shown["on_time_pct"], shown["on_time_tone"]) == (50.0, "red")
    ninety = next(p for p in card["periods"] if p["period"] == "last_90_days")
    assert (ninety["on_time_pct"], ninety["on_time_tone"]) == (None, None)  # no data, no tone


async def test_spend_is_counted_invoices_in_the_base_currency_and_hidden_without_costs(
    world: World,
) -> None:
    a = world.a
    vendor = await _vendor(world, a, f"Spend {uuid.uuid4().hex[:6]}")
    order = await _ordered(world, a, vendor, "2026-04-30", _service_line(5, "100"))
    order = await _received(world, a, order, MARCH, quantity=5)
    matched = await _add_invoice(world, a, order, _invoice(order, 5))
    assert matched.status_code == 201, matched.text
    order = (await _order(world, a, order["id"])).json()
    flagged = await _add_invoice(world, a, order, _invoice(order, 1))  # 6 billed of 5: flagged
    assert flagged.status_code == 201, flagged.text
    assert [i["match_state"] for i in flagged.json()["invoices"]] == ["matched", "flagged"]
    # An order in another currency (D-253: never converted) is left out of spend.
    other = await _ordered(world, a, vendor, "2026-04-30", _service_line(1, "999"))
    other = await _received(world, a, other, MARCH)
    assert (await _add_invoice(world, a, other, _invoice(other, 1, "999"))).status_code == 201
    await world.sql(
        "UPDATE purchase_orders SET currency = 'ZZZ' WHERE id = $1", uuid.UUID(other["id"])
    )
    await world.sql(
        "UPDATE po_invoices SET received_on = '2026-03-12' WHERE purchase_order_id = ANY($1)",
        [uuid.UUID(order["id"]), uuid.UUID(other["id"])],
    )  # fmt: skip
    await _compute(world, a, [vendor])
    this_year = (await _rows(world, a, vendor))["this_year"]
    assert str(this_year["spend"]) == "500.00"
    assert this_year["spend_excluded"] == 1  # the other-currency invoice: counted, never added
    assert this_year["currency"] == order["currency"]  # the tenant's base currency
    # The admin sees it; a technician (vendors.view, no cost right) sees it hidden, everywhere.
    seen = next(
        p for p in (await _card(world, a, vendor)).json()["periods"] if p["period"] == "this_year"
    )
    assert (seen["spend"], seen["spend_excluded"], seen["spend_hidden"]) == ("500.00", 1, False)
    hidden = (await _card(world, a, vendor, a.tech_a)).json()["periods"]
    assert all(
        p["spend"] is None
        and p["currency"] is None
        and p["spend_excluded"] is None
        and p["spend_hidden"]
        for p in hidden
    )
    assert all(point["spend"] is None for p in hidden for point in p["trend"])
    listed = await world.call(
        "GET", SCORECARDS, a, a.tech_a, params={"filter": json.dumps(
            {"field": "name", "op": "eq", "value": (await _vendor_name(world, a, vendor))})}
    )  # fmt: skip
    assert listed.status_code == 200, listed.text
    [row] = listed.json()["items"]
    assert row["scorecard"]["spend"] is None
    assert row["scorecard"]["spend_hidden"] is True
    assert row["scorecard"]["spend_excluded"] is None
    for params in ({"sort": "-spend"}, {"filter": '{"field": "spend", "op": "gt", "value": 1}'}):
        probed = await world.call("GET", SCORECARDS, a, a.tech_a, params=params)
        assert probed.status_code in {400, 422}, (params, probed.text)
    assert (await world.call("GET", SCORECARDS, a, a.admin, params={"sort": "-spend"})).is_success


async def _vendor_name(world: World, org: Org, vendor: str) -> str:
    found = await world.call("GET", f"/procurement/vendors/{vendor}", org, org.admin)
    return str(found.json()["name"])


async def test_incidents_count_once_on_the_vendor_s_assets_and_contract_items(
    world: World,
) -> None:
    a = world.a
    vendor = await _vendor(world, a, f"Incidents {uuid.uuid4().hex[:6]}")
    laptop = uuid.UUID((await _asset(world, a, "Laptop 1", vendor_id=vendor))["id"])
    contract = (
        await _add_contract(
            world, a, vendor=vendor, type_id=await _type(world, a),
            starts_on="2026-01-01", ends_on="2026-12-31",
        )
    ).json()  # fmt: skip
    await world.sql(
        "UPDATE contracts SET status = 'active' WHERE id = $1", uuid.UUID(contract["id"])
    )
    router, lapsed_ci = uuid.uuid4(), uuid.uuid4()
    await world.sql(
        "INSERT INTO contract_items (tenant_id, id, contract_id, kind, item_id)"
        " VALUES ($1, gen_random_uuid(), $2, 'ci', $3)",
        a.tenant, uuid.UUID(contract["id"]), router,
    )  # fmt: skip
    # A draft contract's items are not covered.
    draft = (
        await _add_contract(
            world, a, vendor=vendor, type_id=await _type(world, a),
            starts_on="2026-01-01", ends_on="2026-12-31",
        )
    ).json()  # fmt: skip
    await world.sql(
        "INSERT INTO contract_items (tenant_id, id, contract_id, kind, item_id)"
        " VALUES ($1, gen_random_uuid(), $2, 'ci', $3)",
        a.tenant, uuid.UUID(draft["id"]), lapsed_ci,
    )  # fmt: skip
    resolved = ("resolved", "resolved")
    await _incident(world, a, assets=[laptop], cis=[router], raised=MARCH, status=resolved,
                    sla="met")  # on both items: once  # fmt: skip
    await _incident(world, a, cis=[router], raised=MARCH, sla="breached", breached=True)
    await _incident(world, a, assets=[laptop], raised=MARCH)  # open, no SLA outcome yet
    await _incident(world, a, cis=[lapsed_ci], raised=MARCH)  # a draft contract's item
    await _incident(world, a, assets=[laptop], raised=datetime(2025, 5, 1, tzinfo=UTC))
    await _compute(world, a, [vendor])
    rows = await _rows(world, a, vendor)
    this_year = rows["this_year"]
    assert this_year["incidents_total"] == 3
    assert this_year["incidents_resolved"] == 1
    assert (this_year["incidents_with_sla"], this_year["incidents_within_sla"]) == (2, 1)
    assert str(this_year["sla_pct"]) == "50.0"
    assert rows["last_year"]["incidents_total"] == 1  # the laptop's 2025 incident
    assert rows["last_year"]["sla_pct"] is None  # no outcome: no data, never 0 or 100
    march = next(p for p in this_year["trend"] if p["month"] == "2026-03")
    assert march["incidents"] == 3


async def test_inactive_vendors_are_left_out_unless_asked_for(world: World) -> None:
    a = world.a
    active = await _vendor(world, a, f"Active {uuid.uuid4().hex[:6]}")
    resting = await _vendor(world, a, f"Resting {uuid.uuid4().hex[:6]}")
    await world.sql("UPDATE vendors SET is_active = false WHERE id = $1", uuid.UUID(resting))
    computed = {str(v) for v in await _compute(world, a)}
    assert active in computed
    assert resting not in computed
    assert await _rows(world, a, resting) == {}
    names = {
        r["vendor_id"]: r
        for r in (await world.call("GET", SCORECARDS, a, a.admin, params={"limit": 200})).json()[
            "items"
        ]
    }
    assert active in names
    assert resting not in names
    every = await world.call(
        "GET", SCORECARDS, a, a.admin, params={"include_inactive": "true", "limit": 200}
    )
    shown = {r["vendor_id"]: r for r in every.json()["items"]}
    assert shown[resting]["is_active"] is False
    assert shown[resting]["scorecard"] is None  # never computed: "Not calculated yet"
    # Asked for by ID (the vendor's own refresh), an inactive vendor is computed.
    assert [str(v) for v in await _compute(world, a, [resting])] == [resting]


async def test_refresh_needs_vendors_manage_is_audited_and_waits_a_minute(world: World) -> None:
    a = world.a
    vendor = await _vendor(world, a, f"Refresh {uuid.uuid4().hex[:6]}")
    path = f"/procurement/vendors/{vendor}/scorecard/refresh"
    assert problem(await world.call("POST", path, a, a.tech_a))[0] == 403
    done = await world.call("POST", path, a, a.admin)
    assert done.status_code == 200, done.text
    body = done.json()
    assert [p["period"] for p in body["periods"]] == ["last_90_days", "this_year", "last_year"]
    assert body["may_refresh"] is True
    assert problem(await world.call("POST", path, a, a.admin)) == (409, "vendor_scorecard_recent")
    audit = await world.sql(
        "SELECT object_id FROM audit_entries WHERE tenant_id = $1 AND outcome = 'done'"
        " AND action = 'vendor.scorecard_refreshed'",
        a.tenant,
    )
    assert vendor in {str(r["object_id"]) for r in audit}
    assert (await _card(world, a, vendor, a.tech_a)).json()["may_refresh"] is False
    gone = f"/procurement/vendors/{uuid.uuid4()}/scorecard/refresh"
    assert problem(await world.call("POST", gone, a, a.admin)) == (404, "vendor_not_found")


async def test_recomputing_keeps_one_row_per_vendor_and_period(world: World) -> None:
    a = world.a
    vendor = await _vendor(world, a, f"Twice {uuid.uuid4().hex[:6]}")
    await _compute(world, a, [vendor])
    first = await _rows(world, a, vendor)
    later = datetime(2026, 6, 16, 12, tzinfo=UTC)
    await _compute(world, a, [vendor], now=later)
    second = await _rows(world, a, vendor)
    assert set(second) == {"last_90_days", "this_year", "last_year"}
    assert {p: r["id"] for p, r in first.items()} == {p: r["id"] for p, r in second.items()}
    assert all(r["computed_at"] == later for r in second.values())


async def test_the_nightly_run_is_due_once_a_day(world: World) -> None:
    a = world.a
    await _vendor(world, a, f"Nightly {uuid.uuid4().hex[:6]}")
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        assert await service.due(session, NOW) is True
        await service.compute_scorecards(session, NOW)
        assert await service.due(session, NOW) is False
        assert await service.due(session, datetime(2026, 6, 16, 0, 30, tzinfo=UTC)) is True


async def test_a_vendor_s_assets_across_the_port_s_chunks_count_each_incident_once(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lane A's condition 2: work_items chunks the items (its CHUNK); one vendor's assets in
    several chunks still count each incident once for the vendor."""
    monkeypatch.setattr(counts_service, "CHUNK", 2)  # links and records in chunks of 2
    a = world.a
    vendor = await _vendor(world, a, f"Chunked {uuid.uuid4().hex[:6]}")
    assets = [
        uuid.UUID((await _asset(world, a, f"Chunk laptop {n}", vendor_id=vendor))["id"])
        for n in range(5)
    ]
    await _incident(world, a, assets=[assets[0], assets[4]], raised=MARCH)  # first and last chunk
    await _incident(world, a, assets=[assets[1], assets[2]], raised=MARCH)  # across a chunk edge
    await _incident(world, a, assets=[assets[3]], raised=MARCH)
    await _compute(world, a, [vendor])
    assert (await _rows(world, a, vendor))["this_year"]["incidents_total"] == 3


async def test_assets_by_vendor_is_one_grouped_read_with_every_vendor_answered(
    world: World,
) -> None:
    """Lane A's conditions 1 and 3: live = not in the trash (disposed included); every asked
    vendor is a key, an empty list when it names no asset."""
    a = world.a
    named = await _vendor(world, a, f"Named {uuid.uuid4().hex[:6]}")
    bare = await _vendor(world, a, f"Bare {uuid.uuid4().hex[:6]}")
    kept = (await _asset(world, a, "Kept laptop", vendor_id=named))["id"]
    disposed = (await _asset(world, a, "Disposed laptop", vendor_id=named))["id"]
    trashed = (await _asset(world, a, "Trashed laptop", vendor_id=named))["id"]
    moved = await world.sql(
        "UPDATE assets SET state_id = s.id FROM asset_states s WHERE s.tenant_id = $1"
        " AND s.category = 'disposed' AND assets.id = $2 RETURNING assets.id",
        a.tenant, uuid.UUID(disposed),
    )  # fmt: skip
    assert len(moved) == 1
    await world.sql("UPDATE assets SET deleted_at = now() WHERE id = $1", uuid.UUID(trashed))
    unknown = uuid.uuid4()
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        found = await assets_by_vendor(session, [uuid.UUID(named), uuid.UUID(bare), unknown])
    assert set(found) == {uuid.UUID(named), uuid.UUID(bare), unknown}
    assert {str(x) for x in found[uuid.UUID(named)]} == {kept, disposed}
    assert found[uuid.UUID(bare)] == []
    assert found[unknown] == []
    # Another tenant's session never sees them (RLS on the tenant session it reads with).
    async with world.app.state.db.tenant_session(TenantContext(world.b.tenant)) as session:
        assert await assets_by_vendor(session, [uuid.UUID(named)]) == {uuid.UUID(named): []}


async def test_only_counts_reach_the_screen_never_an_asset(world: World) -> None:
    """Lane A's condition 4: a procurement-only reader (vendors.view, no assets.view) gets the
    counts, and no asset ID appears anywhere in the list or the card."""
    a = world.a
    vendor = await _vendor(world, a, f"Counts only {uuid.uuid4().hex[:6]}")
    laptop = (await _asset(world, a, "Counted laptop", vendor_id=vendor))["id"]
    await _incident(world, a, assets=[uuid.UUID(laptop)], raised=MARCH)
    await _compute(world, a, [vendor])
    await _grant(world, a.requester, ["vendors.view"])  # holds no asset right at all
    card = await _card(world, a, vendor, a.requester)
    assert card.status_code == 200, card.text
    shown = next(p for p in card.json()["periods"] if p["period"] == "this_year")
    assert shown["incidents_total"] == 1
    listed = await world.call(
        "GET", SCORECARDS, a, a.requester, params={"include_inactive": "true", "limit": 200}
    )
    assert listed.status_code == 200, listed.text
    for body in (card.text, listed.text):
        assert laptop not in body
        assert laptop.replace("-", "") not in body
