"""A low stock makes a draft purchase order (BID-029; lane B's maker, placeholder migration 9010).

Procurement's half, called directly the way assets' port will call it: in a tenant session (the
alert's transaction), the session the caller's. The incident world: org A buys, org B is there
for isolation. Covered: the vendor passed, the fallback to the latest order's vendor, a
vendor-less draft that can't leave draft without one, no second open order for the same stock
(a new one once received or canceled), the requester skipping disabled and erased people, no
requester → a reason and an audit entry, not licensed → a reason, the cost carried only in the
order's currency, the outbox event with its source, RLS and the one-draft index, and the
migration up, down (refused while a vendor-less order exists) and up again.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import asyncpg
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import TenantContext
from app.modules import licensing
from app.modules.procurement import DraftOutcome, make_stock_draft
from app.modules.procurement.infra.models import PurchaseOrder, PurchaseOrderLine
from app.modules.procurement.service import stock_drafts
from app.shared.events import EventEnvelope
from tests.db import test_incidents_api
from tests.db.test_contracts_api import _vendor
from tests.db.test_incidents_api import Org, World, field_codes, quick_units
from tests.db.test_knowledge_api import _match
from tests.db.test_purchase_orders_api import BASE, _act, _raise
from tooling import db_testing

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

BEFORE = "0295"  # 9010's down revision (a placeholder until its queue turn)
AFTER = "9010"


@asynccontextmanager
async def _alert(world: World, org: Org) -> AsyncIterator[AsyncSession]:
    """A tenant transaction like the alert's (no person acting): committed at the end."""
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        yield session


async def _make(
    world: World,
    org: Org,
    *,
    stock_id: uuid.UUID | None = None,
    consumable_id: uuid.UUID | None = None,
    vendor_id: str | uuid.UUID | None = None,
    site_id: uuid.UUID | None = None,
    quantity: Decimal = Decimal("2.2"),
    unit_cost: Decimal | None = None,
    candidates: tuple[uuid.UUID, ...] | None = None,
    rule_id: uuid.UUID | None = None,
) -> DraftOutcome:
    async with _alert(world, org) as session:
        return await make_stock_draft(
            session,
            consumable_id=consumable_id or uuid.uuid4(),
            item_text="Toner HP 26A",
            vendor_id=None if vendor_id is None else uuid.UUID(str(vendor_id)),
            site_id=site_id,
            quantity=quantity,
            unit_cost=unit_cost,
            requester_candidates=(org.admin,) if candidates is None else candidates,
            rule_id=rule_id or uuid.uuid4(),
            stock_id=stock_id or uuid.uuid4(),
        )


async def _order(world: World, org: Org, order_id: uuid.UUID | None) -> dict[str, Any]:
    assert order_id is not None
    got = await world.call("GET", f"{BASE}/{order_id}", org, org.admin)
    assert got.status_code == 200, got.text
    return dict(got.json())


async def test_a_draft_is_made_with_the_passed_vendor_site_and_whole_units(world: World) -> None:
    a = world.a
    vendor = await _vendor(world, a, "HP Pakistan")
    (site,) = await quick_units(world, a, [("site", "Lahore head office", [])])
    consumable, rule, stock = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    made = await _make(
        world, a, vendor_id=vendor, site_id=site, consumable_id=consumable, rule_id=rule,
        stock_id=stock, candidates=(a.tech_a, a.admin),
    )  # fmt: skip
    assert made.created is True
    assert made.reason is None
    order = await _order(world, a, made.order_id)
    assert order["status"] == "draft"
    assert order["vendor_id"] == vendor
    assert order["requester_id"] == str(a.tech_a)  # the first active candidate
    assert order["deliver_site_id"] == str(site)
    assert order["title"] == "Restock: Toner HP 26A at Lahore head office"
    assert order["display_id"] == "PO-1"  # the normal sequence
    assert order["created_by"] is None  # the system made it
    (line,) = order["lines"]
    assert (line["kind"], line["product_id"], line["item_text"], line["quantity"]) == (
        "consumable",
        str(consumable),
        "Toner HP 26A",
        3,  # 2.2 rounded up: lines are whole units
    )
    rows = await world.sql(
        "SELECT source_stock_rule_id, source_stock_id FROM purchase_orders"
        " WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        made.order_id,
    )
    assert (rows[0]["source_stock_rule_id"], rows[0]["source_stock_id"]) == (rule, stock)


async def test_without_a_site_the_title_names_the_item_only(world: World) -> None:
    a = world.a
    made = await _make(world, a, vendor_id=await _vendor(world, a))
    assert (await _order(world, a, made.order_id))["title"] == "Restock: Toner HP 26A"


async def test_the_vendor_falls_back_to_the_latest_order_for_that_consumable(world: World) -> None:
    a = world.a
    consumable = uuid.uuid4()
    older, latest = await _vendor(world, a, "Old supplier"), await _vendor(world, a, "Newer")
    for vendor in (older, latest):
        line = {"kind": "consumable", "item_text": "Toner", "quantity": 5,
                "product_id": str(consumable)}  # fmt: skip
        assert (await _raise(world, a, vendor=vendor, lines=[line])).status_code == 201
    made = await _make(world, a, consumable_id=consumable)  # no vendor passed
    assert (await _order(world, a, made.order_id))["vendor_id"] == latest
    # A passed vendor that is no longer live is not used either: the fallback answers.
    gone = await _vendor(world, a, "Closed down")
    await world.sql("UPDATE vendors SET deleted_at = now() WHERE id = $1", uuid.UUID(gone))
    other = await _make(world, a, consumable_id=consumable, vendor_id=gone)
    assert (await _order(world, a, other.order_id))["vendor_id"] == latest


async def test_with_no_vendor_anywhere_a_vendor_less_draft_waits_for_the_buyer(
    world: World,
) -> None:
    a = world.a
    made = await _make(world, a)
    order = await _order(world, a, made.order_id)
    assert order["vendor_id"] is None
    states = {s["action"]: s["reason"] for s in order["actions"]}
    assert states["submit"] == "purchase_order_vendor_required"
    assert states["cancel"] is None  # not wanted: it can be cancelled without a vendor
    refused = await _act(world, a, order, "submit")
    assert field_codes(refused) == {"vendor_id": "purchase_order_vendor_required"}
    # The list shows it (the UI says "No vendor yet"); a vendor filter simply doesn't match it.
    listed = await world.call("GET", BASE, a, a.admin)
    assert listed.status_code == 200, listed.text
    assert order["id"] in {o["id"] for o in listed.json()["items"]}
    vendor = await _vendor(world, a, "Chosen later")
    filtered = await world.call(
        "GET", BASE, a, a.admin,
        params={"filter": json.dumps({"field": "vendor_id", "op": "eq", "value": vendor})},
    )  # fmt: skip
    assert filtered.status_code == 200, filtered.text
    assert order["id"] not in {o["id"] for o in filtered.json()["items"]}
    # The buyer chooses the vendor on the draft, then it can be submitted.
    chosen = await world.call(
        "PATCH", f"{BASE}/{order['id']}", a, a.admin,
        json={"vendor_id": vendor}, headers=_match(order["version"]),
    )  # fmt: skip
    assert chosen.status_code == 200, chosen.text
    assert chosen.json()["vendor_id"] == vendor
    # It still needs a unit price (none was passed): the usual rule, not the vendor's.
    states = {s["action"]: s["reason"] for s in chosen.json()["actions"]}
    assert states["submit"] == "purchase_order_line_cost_missing"
    # Trashing a vendor-less draft is allowed (status unchanged).
    other = await _order(world, a, (await _make(world, a)).order_id)
    trashed = await world.call(
        "DELETE", f"{BASE}/{other['id']}", a, a.admin, headers=_match(other["version"])
    )
    assert trashed.status_code in {200, 204}, trashed.text


async def test_the_database_refuses_a_vendor_less_order_out_of_draft(world: World) -> None:
    a = world.a
    made = await _make(world, a)
    with pytest.raises(asyncpg.CheckViolationError):
        await world.sql(
            "UPDATE purchase_orders SET status = 'pending_approval'"
            " WHERE tenant_id = $1 AND id = $2",
            a.tenant,
            made.order_id,
        )


async def test_a_vendor_less_draft_nobody_wants_is_cancelled_without_a_vendor(
    world: World,
) -> None:
    a = world.a
    made = await _make(world, a)
    order = await _order(world, a, made.order_id)
    cancelled = await _act(world, a, order, "cancel", reason="Not needed")
    assert cancelled.status_code == 200, cancelled.text
    after = await _order(world, a, made.order_id)
    assert (after["status"], after["vendor_id"]) == ("canceled", None)


async def test_an_open_order_for_the_stock_is_answered_never_a_second_one(world: World) -> None:
    a = world.a
    vendor = await _vendor(world, a)
    stock = uuid.uuid4()
    first = await _make(world, a, stock_id=stock, vendor_id=vendor)
    again = await _make(world, a, stock_id=stock, vendor_id=vendor)
    assert again == DraftOutcome(first.order_id, created=False, reason=None)
    # Still open while waiting for approval, approved, ordered or partly received.
    for status in ("pending_approval", "approved", "ordered", "partly_received"):
        await world.sql(
            "UPDATE purchase_orders SET status = $3 WHERE tenant_id = $1 AND id = $2",
            a.tenant, first.order_id, status,
        )  # fmt: skip
        assert (await _make(world, a, stock_id=stock)).order_id == first.order_id
    # Received: the next alert makes a new draft.
    await world.sql(
        "UPDATE purchase_orders SET status = 'received' WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        first.order_id,
    )
    second = await _make(world, a, stock_id=stock, vendor_id=vendor)
    assert second.created is True
    assert second.order_id != first.order_id
    # Canceled: the same.
    order = await _order(world, a, second.order_id)
    assert (await _act(world, a, order, "cancel", reason="Not needed")).status_code == 200
    third = await _make(world, a, stock_id=stock, vendor_id=vendor)
    assert third.created is True
    assert third.order_id not in {first.order_id, second.order_id}
    # Rejected: not on its way to the supplier, so it no longer holds the stock's drafts.
    await world.sql(
        "UPDATE purchase_orders SET status = 'rejected', vendor_id = $3"
        " WHERE tenant_id = $1 AND id = $2",
        a.tenant, third.order_id, uuid.UUID(vendor),
    )  # fmt: skip
    fourth = await _make(world, a, stock_id=stock, vendor_id=vendor)
    assert fourth.created is True
    assert fourth.order_id != third.order_id
    # Reopening the rejected one now would make two live orders for one stock: refused in words
    # (the screen shows Reopen disabled with the reason), never the index's 500 (lane A's review).
    rejected = await _order(world, a, third.order_id)
    states = {s["action"]: s["reason"] for s in rejected["actions"]}
    assert states["reopen"] == "purchase_order_restock_reordered"
    reopened = await _act(world, a, rejected, "reopen")
    assert reopened.status_code == 409, reopened.text
    assert reopened.json()["params"]["reason"] == "purchase_order_restock_reordered"
    # Once the newer one is gone (cancelled), the rejected one may be reopened again.
    newer = await _order(world, a, fourth.order_id)
    assert (await _act(world, a, newer, "cancel", reason="Not needed")).status_code == 200
    rejected = await _order(world, a, third.order_id)
    assert (await _act(world, a, rejected, "reopen")).status_code == 200


async def test_the_requester_is_the_first_active_person(world: World) -> None:
    a = world.a
    vendor = await _vendor(world, a)
    await world.sql("UPDATE users SET status = 'disabled' WHERE id = $1", a.tech_a)
    # Erased: disabled and removed (identity_access's erasure).
    await world.sql(
        "UPDATE users SET status = 'disabled', deleted_at = now() WHERE id = $1", a.tech_b
    )
    made = await _make(world, a, vendor_id=vendor, candidates=(a.tech_a, a.tech_b, a.tech_c))
    assert (await _order(world, a, made.order_id))["requester_id"] == str(a.tech_c)
    # Never a person of another tenant.
    other = await _make(world, a, vendor_id=vendor, candidates=(world.b.admin, a.lead))
    assert (await _order(world, a, other.order_id))["requester_id"] == str(a.lead)


async def test_no_active_requester_makes_no_order_and_is_audited(world: World) -> None:
    a = world.a
    await world.sql("UPDATE users SET status = 'disabled' WHERE id = $1", a.tech_a)
    rule, stock = uuid.uuid4(), uuid.uuid4()
    made = await _make(world, a, candidates=(a.tech_a,), rule_id=rule, stock_id=stock)
    assert made == DraftOutcome(None, created=False, reason="stock_draft_no_requester")
    assert not await world.sql(
        "SELECT 1 FROM purchase_orders WHERE tenant_id = $1 AND source_stock_id = $2",
        a.tenant,
        stock,
    )
    audit = await world.sql(
        "SELECT outcome, reason_code, actor_type, details FROM audit_entries"
        " WHERE tenant_id = $1 AND action = 'purchase_order.created_from_stock'",
        a.tenant,
    )
    assert [(r["outcome"], r["reason_code"], r["actor_type"]) for r in audit] == [
        ("refused", "stock_draft_no_requester", "system")
    ]
    assert json.loads(audit[0]["details"]) == {"rule_id": str(rule), "stock_id": str(stock)}


async def test_not_licensed_makes_nothing(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    async def unlicensed(_tenant: uuid.UUID, feature: object) -> bool:
        return feature != "procurement"

    monkeypatch.setattr(licensing, "has_feature", unlicensed)
    stock = uuid.uuid4()
    made = await _make(world, world.a, stock_id=stock)
    assert made == DraftOutcome(None, created=False, reason="stock_draft_not_licensed")
    assert not await world.sql(
        "SELECT 1 FROM purchase_orders WHERE tenant_id = $1 AND source_stock_id = $2",
        world.a.tenant,
        stock,
    )


async def test_the_cost_is_carried_only_in_the_order_s_currency(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D-253: the passed cost is in the asset base currency; a hand-made order's currency here."""
    a = world.a
    vendor = await _vendor(world, a)
    same = await _order(
        world, a, (await _make(world, a, vendor_id=vendor, unit_cost=Decimal(4500))).order_id
    )
    assert same["currency"] == "USD"  # what a person's new order gets (the base currency)
    assert same["lines"][0]["unit_cost"] == "4500.00"
    assert same["total"] == "13500.00"  # 3 x 4500, totalled like create_order

    # Both are the tenant's base currency today (D-253); a cost in another currency is simulated
    # here, as REQ-PUR-019 / D-253 option (c) will make possible.
    async def euros(_session: AsyncSession) -> str:
        return "EUR"

    monkeypatch.setattr(stock_drafts, "asset_cost_currency", euros)
    other = await _order(
        world, a, (await _make(world, a, vendor_id=vendor, unit_cost=Decimal(4500))).order_id
    )
    assert other["currency"] == "USD"
    assert other["lines"][0]["unit_cost"] is None  # left for the buyer, never mixed
    assert other["total"] == "0.00"


async def test_the_created_event_says_stock_rule_and_the_audit_holds_ids_only(
    world: World,
) -> None:
    a = world.a
    vendor = await _vendor(world, a)
    by_hand = (await _raise(world, a, vendor=vendor)).json()
    rule, stock = uuid.uuid4(), uuid.uuid4()
    made = await _make(world, a, vendor_id=vendor, rule_id=rule, stock_id=stock)
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'procurement.purchase_order.changed' ORDER BY created_at",
        a.tenant,
    )
    envelopes = [EventEnvelope.model_validate(json.loads(r["envelope"])) for r in rows]
    by_order = {e.payload["purchase_order_id"]: e.payload for e in envelopes}
    assert by_order[str(made.order_id)]["action"] == "created"
    assert by_order[str(made.order_id)]["source"] == "stock_rule"
    assert by_order[by_hand["id"]]["source"] is None
    assert all(
        set(e.payload) == {"purchase_order_id", "action", "status", "changed_fields", "source"}
        for e in envelopes
    )
    audit = await world.sql(
        "SELECT outcome, actor_type, actor_id, object_type, object_id, details FROM audit_entries"
        " WHERE tenant_id = $1 AND action = 'purchase_order.created_from_stock'",
        a.tenant,
    )
    assert len(audit) == 1
    entry = audit[0]
    assert (entry["outcome"], entry["actor_type"], entry["actor_id"]) == ("done", "system", None)
    assert (entry["object_type"], entry["object_id"]) == ("purchase_order", str(made.order_id))
    assert json.loads(entry["details"]) == {"rule_id": str(rule), "stock_id": str(stock)}
    # The history says the system made it.
    history = await world.sql(
        "SELECT source FROM field_changes WHERE tenant_id = $1 AND record_id = $2",
        a.tenant,
        made.order_id,
    )
    assert {r["source"] for r in history} == {"system"}


async def test_another_tenant_sees_nothing_and_has_its_own_draft_per_stock(world: World) -> None:
    a, b = world.a, world.b
    stock = uuid.uuid4()
    made = await _make(world, a, stock_id=stock)
    hidden = await world.call("GET", f"{BASE}/{made.order_id}", b, b.admin)
    assert hidden.status_code == 404
    async with _alert(world, b) as session:
        assert (
            await session.scalar(select(PurchaseOrder).where(PurchaseOrder.id == made.order_id))
            is None
        )
        assert (
            await session.scalar(
                select(PurchaseOrderLine).where(
                    PurchaseOrderLine.purchase_order_id == made.order_id
                )
            )
            is None
        )
    # The same stock ID in another tenant is that tenant's own (the index starts with tenant_id),
    # and A's open draft is never B's answer.
    theirs = await _make(world, b, stock_id=stock)
    assert theirs.created is True
    assert theirs.order_id != made.order_id


async def test_the_index_allows_one_live_draft_per_stock(world: World) -> None:
    a = world.a
    stock = uuid.uuid4()
    made = await _make(world, a, stock_id=stock)
    copy = (
        "INSERT INTO purchase_orders (id, tenant_id, display_id, title, requester_id, currency,"
        " source_stock_id, status, deleted_at)"
        " VALUES ($1, $2, $3, 'Restock', $4, 'USD', $5, $6, $7)"
    )
    with pytest.raises(asyncpg.UniqueViolationError):
        await world.sql(copy, uuid.uuid4(), a.tenant, "PO-900", a.admin, stock, "draft", None)
    # In the trash, or no longer a draft: not counted.
    gone = datetime(2026, 12, 29, tzinfo=UTC)
    await world.sql(copy, uuid.uuid4(), a.tenant, "PO-901", a.admin, stock, "draft", gone)
    vendor = uuid.UUID(await _vendor(world, a))
    await world.sql(
        "INSERT INTO purchase_orders (id, tenant_id, display_id, title, vendor_id, requester_id,"
        " currency, source_stock_id, status) VALUES ($1, $2, 'PO-902', 'Restock', $3, $4, 'USD',"
        " $5, 'ordered')",
        uuid.uuid4(), a.tenant, vendor, a.admin, stock,
    )  # fmt: skip
    assert made.created is True


async def test_a_race_on_the_index_answers_the_draft_already_made(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another transaction's draft lands between the check and the insert: no second order."""
    a = world.a
    stock = uuid.uuid4()
    first = await _make(world, a, stock_id=stock)
    real = stock_drafts.open_order_for
    calls = 0

    async def missed_once(session: AsyncSession, stock_id: uuid.UUID) -> uuid.UUID | None:
        nonlocal calls
        calls += 1
        return None if calls == 1 else await real(session, stock_id)

    monkeypatch.setattr(stock_drafts, "open_order_for", missed_once)
    again = await _make(world, a, stock_id=stock)
    assert again == DraftOutcome(first.order_id, created=False, reason=None)


# --- the migration --------------------------------------------------------------------------------


async def _seed(url: str) -> dict[str, uuid.UUID]:
    """One tenant with a vendor, a person and an order (before 9010: the vendor required)."""
    conn = await asyncpg.connect(url)
    ids = {k: uuid.uuid4() for k in ("tenant", "user", "vendor", "order")}
    try:
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Stock', $2)",
            ids["tenant"],
            f"t-{ids['tenant'].hex[:12]}",
        )
        await conn.execute(
            "INSERT INTO users (id, tenant_id, display_name, first_name, user_type)"
            " VALUES ($1, $2, 'Omar', 'Omar', 'technician')",
            ids["user"],
            ids["tenant"],
        )
        await conn.execute(
            "INSERT INTO vendors (id, tenant_id, name) VALUES ($1, $2, 'HP')",
            ids["vendor"],
            ids["tenant"],
        )
        await conn.execute(
            "INSERT INTO purchase_orders"
            " (id, tenant_id, display_id, title, vendor_id, requester_id, currency)"
            " VALUES ($1, $2, 'PO-1', 'Toner', $3, $4, 'PKR')",
            ids["order"],
            ids["tenant"],
            ids["vendor"],
            ids["user"],
        )
        return ids
    finally:
        await conn.close()


async def _fetch(url: str, statement: str, *args: Any) -> list[asyncpg.Record]:  # noqa: ANN401 - asyncpg args
    conn = await asyncpg.connect(url)
    try:
        return list(await conn.fetch(statement, *args))
    finally:
        await conn.close()


def test_9010_up_down_up_and_a_refused_downgrade_while_an_order_has_no_vendor(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        ids = asyncio.run(_seed(database.admin_url))
        db_testing.migrate(database.migrator_url, AFTER)
        columns = asyncio.run(
            _fetch(
                database.admin_url,
                "SELECT column_name, is_nullable FROM information_schema.columns"
                " WHERE table_name = 'purchase_orders' AND column_name IN"
                " ('vendor_id', 'source_stock_rule_id', 'source_stock_id')",
            )
        )
        assert {r["column_name"]: r["is_nullable"] for r in columns} == {
            "vendor_id": "YES",
            "source_stock_rule_id": "YES",
            "source_stock_id": "YES",
        }
        index = asyncio.run(
            _fetch(
                database.admin_url,
                "SELECT indexdef FROM pg_indexes"
                " WHERE indexname = 'uq_purchase_orders_stock_draft'",
            )
        )
        assert "(tenant_id, source_stock_id)" in index[0]["indexdef"]
        assert "WHERE" in index[0]["indexdef"]
        # Down with every order naming a vendor: allowed, and nothing a person entered is lost.
        db_testing.downgrade(database.migrator_url, BEFORE)
        kept = asyncio.run(
            _fetch(database.admin_url, "SELECT vendor_id, title FROM purchase_orders")
        )
        assert [(r["vendor_id"], r["title"]) for r in kept] == [(ids["vendor"], "Toner")]
        db_testing.migrate(database.migrator_url, AFTER)  # and up again
        # A vendor-less draft (a low stock's): the downgrade is refused (rule 5h).
        asyncio.run(
            _fetch(
                database.admin_url,
                "INSERT INTO purchase_orders"
                " (id, tenant_id, display_id, title, requester_id, currency, source_stock_id)"
                " VALUES ($1, $2, 'PO-2', 'Restock: Toner', $3, 'PKR', $4)",
                uuid.uuid4(),
                ids["tenant"],
                ids["user"],
                uuid.uuid4(),
            )
        )
        with pytest.raises(Exception, match=f"downgrade refused: tenant {ids['tenant']}"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        still = asyncio.run(_fetch(database.admin_url, "SELECT count(*) AS n FROM purchase_orders"))
        assert still[0]["n"] == 2
    finally:
        db_testing.destroy(db_config, database)
