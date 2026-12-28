"""Purchase orders over HTTP (WP-065 B1; parity 07 PUR-005..008).

The incident world: org A has an admin (every permission) and technicians, who hold no purchase
order right by default (each test grants what it needs); org B is there for isolation.
"""

import json
import uuid
from collections.abc import Iterator, Sequence
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import TenantContext
from app.modules.identity_access import Subject, subject_for
from app.modules.procurement import (
    ProductKind,
    contract_refs,
    purchase_order_lines,
    register_product_check,
)
from app.modules.procurement.service import receivers
from app.modules.procurement.service.realtime import ORDER_CHANGED, RECEIVABLE_CHANGED, ROUTES
from app.shared.events import EventEnvelope
from tests.db import test_incidents_api
from tests.db.test_contracts_api import _add as _add_contract
from tests.db.test_contracts_api import _grant, _type, _vendor
from tests.db.test_cost_centres_api import _centre
from tests.db.test_incidents_api import Org, World, field_codes, problem
from tests.db.test_knowledge_api import _match, _new

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

BASE = "/procurement/purchase-orders"
LAPTOPS = {"kind": "asset", "item_text": "Dell Latitude 5450 laptop", "quantity": 20}


async def _raise(
    world: World,
    org: Org,
    *,
    vendor: str,
    user: uuid.UUID | None = None,
    **body: Any,  # noqa: ANN401 - the request's other fields
) -> Any:  # noqa: ANN401 - httpx response
    payload = {"title": "Laptops for the Lahore branch refresh", "vendor_id": vendor, **body}
    return await world.call("POST", BASE, org, user or org.admin, json=payload, headers=_new())


async def _act(world: World, org: Org, order: dict[str, Any], action: str, **kw: Any) -> Any:  # noqa: ANN401 - httpx response, body fields
    user = kw.pop("user", org.admin)
    return await world.call(
        "POST",
        f"{BASE}/{order['id']}/{action}",
        org,
        user,
        json=kw,
        headers=_match(order["version"]),
    )


async def test_an_order_with_lines_is_raised_totalled_and_numbered_from_one(world: World) -> None:
    """The bid's order: four lines of 20, PKR prices, 18 % sales tax (D-229's mock 09)."""
    a = world.a
    vendor = await _vendor(world, a, "Dell Technologies")
    lines = [
        {**LAPTOPS, "unit_cost": "350000"},
        {"kind": "asset", "item_text": "Monitor", "quantity": 20, "unit_cost": "65000"},
        {"kind": "asset", "item_text": "WD19S dock", "quantity": 20, "unit_cost": "52000"},
        {"kind": "service", "item_text": "ProSupport 3y", "quantity": 20, "unit_cost": "27000"},
    ]  # fmt: skip
    await _centre(world, a, "CC-4100")  # 0271: an order names a real cost centre
    made = await _raise(world, a, vendor=vendor, tax_rate="18", cost_centre="CC-4100", lines=lines)
    assert made.status_code == 201, made.text
    order = made.json()
    assert order["display_id"] == "PO-1"
    assert order["status"] == "draft"
    assert order["requester_id"] == str(a.admin)  # the creator by default
    assert order["currency"] == "USD"  # the tenant's base currency, stored on the row
    assert (order["subtotal"], order["tax_amount"], order["total"]) == (
        "9880000.00",
        "1778400.00",
        "11658400.00",
    )
    assert [ln["line_total"] for ln in order["lines"]] == [
        "7000000.00",
        "1300000.00",
        "1040000.00",
        "540000.00",
    ]
    assert [ln["received_quantity"] for ln in order["lines"]] == [0, 0, 0, 0]
    assert order["names"][vendor]["label"] == "Dell Technologies"
    got = await world.call("GET", f"{BASE}/{order['id']}", a, a.admin)
    assert got.headers["ETag"] == '"1"'
    assert {s["action"]: s["allowed"] for s in got.json()["actions"]} == {
        "submit": True,
        "withdraw": False,
        "reopen": False,  # B2: only a rejected order reopens
        "mark_ordered": False,
        "close": False,
        "cancel": True,
    }
    listed = await world.call("GET", BASE, a, a.admin, params={"view": "open"})
    assert order["id"] in {o["id"] for o in listed.json()["items"]}
    assert "lines" not in listed.json()["items"][0] or listed.json()["items"][0]["lines"] == []


async def test_a_draft_s_lines_change_with_the_order_s_version(world: World) -> None:
    a = world.a
    order = (await _raise(world, a, vendor=await _vendor(world, a), tax_rate="10")).json()
    added = await world.call(
        "POST", f"{BASE}/{order['id']}/lines", a, a.admin,
        json={**LAPTOPS, "unit_cost": "100.50"}, headers=_match(order["version"]),
    )  # fmt: skip
    assert added.status_code == 200, added.text
    order = added.json()
    assert order["version"] == 2
    assert order["total"] == "2211.00"  # 20 x 100.50 = 2010, plus 10 %
    line = order["lines"][0]
    stale = await world.call(
        "PATCH", f"{BASE}/{order['id']}/lines/{line['id']}", a, a.admin,
        json={"quantity": 5}, headers=_match(1),
    )  # fmt: skip
    assert problem(stale)[0] == 409  # the order's version guards its lines
    changed = await world.call(
        "PATCH", f"{BASE}/{order['id']}/lines/{line['id']}", a, a.admin,
        json={"quantity": 5}, headers=_match(order["version"]),
    )  # fmt: skip
    assert changed.status_code == 200, changed.text
    order = changed.json()
    assert order["total"] == "552.75"  # 502.50 + 50.25
    removed = await world.call(
        "DELETE", f"{BASE}/{order['id']}/lines/{line['id']}", a, a.admin,
        headers=_match(order["version"]),
    )  # fmt: skip
    assert removed.status_code == 200, removed.text
    assert removed.json()["lines"] == []
    assert removed.json()["total"] == "0.00"


async def test_submit_approves_with_no_stages_then_ordered_and_closed_orders_stay_closed(
    world: World,
) -> None:
    a = world.a
    order = (await _raise(world, a, vendor=await _vendor(world, a))).json()
    empty = await _act(world, a, order, "submit")
    assert problem(empty) == (409, "purchase_order_action_refused")
    order = (
        await world.call(
            "POST", f"{BASE}/{order['id']}/lines", a, a.admin,
            json=LAPTOPS, headers=_match(order["version"]),
        )
    ).json()  # fmt: skip
    no_cost = await _act(world, a, order, "submit")
    assert problem(no_cost) == (409, "purchase_order_action_refused")
    line = order["lines"][0]
    order = (
        await world.call(
            "PATCH", f"{BASE}/{order['id']}/lines/{line['id']}", a, a.admin,
            json={"unit_cost": "1"}, headers=_match(order["version"]),
        )
    ).json()  # fmt: skip
    submitted = await _act(world, a, order, "submit")
    assert submitted.status_code == 200, submitted.text
    order = submitted.json()
    # No approval stages until B2: approved at once, as the system's own step.
    assert order["status"] == "approved"
    history = await world.sql(
        "SELECT new_value, source FROM field_changes WHERE tenant_id = $1 AND record_id = $2"
        " AND record_type = 'purchase_order' AND kind = 'status' ORDER BY record_version",
        a.tenant,
        uuid.UUID(order["id"]),
    )
    assert [json.loads(r["new_value"]) for r in history] == ["pending_approval", "approved"]
    assert history[0]["source"] != "system"
    assert history[1]["source"] == "system"
    patched = await world.call(
        "PATCH", f"{BASE}/{order['id']}", a, a.admin,
        json={"title": "Changed"}, headers=_match(order["version"]),
    )  # fmt: skip
    assert problem(patched) == (409, "purchase_order_not_editable")
    order = (await _act(world, a, order, "mark_ordered")).json()
    assert order["status"] == "ordered"
    no_reason = await _act(world, a, order, "cancel")
    assert field_codes(no_reason) == {"reason": "required"}
    canceled = await _act(world, a, order, "cancel", reason="Vendor can't deliver")
    assert canceled.json()["status"] == "canceled"
    again = await _act(world, a, canceled.json(), "submit")
    assert problem(again) == (409, "purchase_order_action_not_allowed")
    trashed = await world.call(
        "DELETE", f"{BASE}/{order['id']}", a, a.admin, headers=_match(canceled.json()["version"])
    )
    assert trashed.status_code == 204, trashed.text


async def test_fields_point_at_what_may_be_used_and_a_contract_is_the_vendor_s(
    world: World,
) -> None:
    a = world.a
    dell, hp = await _vendor(world, a, "Dell"), await _vendor(world, a, "HP")
    contract = (await _add_contract(world, a, vendor=hp, type_id=await _type(world, a))).json()
    wrong = await _raise(world, a, vendor=dell, contract_id=contract["id"])
    assert field_codes(wrong) == {"contract_id": "purchase_order_contract_vendor"}
    right = await _raise(world, a, vendor=hp, contract_id=contract["id"])
    assert right.status_code == 201, right.text
    names = right.json()["names"]
    assert names[contract["id"]]["label"].startswith("CON-")
    unknown = await _raise(world, a, vendor=dell, deliver_site_id=str(uuid.uuid4()))
    assert field_codes(unknown) == {"deliver_site_id": "unknown_value"}
    bad_line = await _raise(world, a, vendor=dell, lines=[{**LAPTOPS, "quantity": 0}])
    assert problem(bad_line)[0] == 422


async def test_rights_are_purchasing_s_own_and_view_only_cannot_change(world: World) -> None:
    a = world.a
    vendor = await _vendor(world, a)
    order = (await _raise(world, a, vendor=vendor, lines=[LAPTOPS])).json()
    # A technician holds no purchasing right by default.
    assert problem(await world.call("GET", BASE, a, a.tech_a))[0] == 403
    await _grant(world, a.tech_a, ["purchase_orders.view"])
    got = await world.call("GET", f"{BASE}/{order['id']}", a, a.tech_a)
    assert got.status_code == 200, got.text
    assert {s["reason"] for s in got.json()["actions"]} == {"no_permission"}
    assert problem(await _raise(world, a, vendor=vendor, user=a.tech_a))[0] == 403
    assert problem(await _act(world, a, order, "cancel", reason="x", user=a.tech_a))[0] == 403
    trash = await world.call(
        "DELETE", f"{BASE}/{order['id']}", a, a.tech_a, headers=_match(order["version"])
    )
    assert problem(trash)[0] == 403


async def test_an_orders_money_needs_its_own_right(world: World) -> None:
    """D-164: purchase_orders.view_costs is the one right for an order's money: absent on read
    (never null or 0), refused on write (403) and never filtered or sorted on."""
    a = world.a
    vendor = await _vendor(world, a)
    order = (
        await _raise(world, a, vendor=vendor, tax_rate="18", lines=[{**LAPTOPS, "unit_cost": "9"}])
    ).json()
    await _grant(world, a.tech_a, ["purchase_orders.view", "purchase_orders.create",
                                   "purchase_orders.edit"])  # fmt: skip
    one = (await world.call("GET", f"{BASE}/{order['id']}", a, a.tech_a)).json()
    for money in ("subtotal", "tax_amount", "total"):
        assert money not in one
    assert one["tax_rate"] == "18.00"  # a rate, not money
    assert all("unit_cost" not in ln and "line_total" not in ln for ln in one["lines"])
    listed = (await world.call("GET", BASE, a, a.tech_a)).json()
    assert all("total" not in item for item in listed["items"])
    for params in ({"sort": "-total"}, {"filter": '{"field": "total", "op": "gt", "value": 1}'}):
        probed = await world.call("GET", BASE, a, a.tech_a, params=params)
        assert probed.status_code in {400, 422}, (params, probed.text)
    refused = await _raise(
        world, a, vendor=vendor, user=a.tech_a, lines=[{**LAPTOPS, "unit_cost": "1"}]
    )
    assert problem(refused)[0] == 403
    mine = (await _raise(world, a, vendor=vendor, user=a.tech_a, lines=[LAPTOPS])).json()
    cleared = await world.call(
        "PATCH", f"{BASE}/{mine['id']}/lines/{mine['lines'][0]['id']}", a, a.tech_a,
        json={"unit_cost": None}, headers=_match(mine["version"]),
    )  # fmt: skip
    assert problem(cleared)[0] == 403  # even clearing a price needs the right
    # The history never holds an amount: a price change is recorded without its value.
    await world.call(
        "PATCH", f"{BASE}/{order['id']}/lines/{order['lines'][0]['id']}", a, a.admin,
        json={"unit_cost": "11"}, headers=_match(order["version"]),
    )  # fmt: skip
    rows = await world.sql(
        "SELECT field, old_value, new_value FROM field_changes"
        " WHERE tenant_id = $1 AND record_id = $2",
        a.tenant,
        uuid.UUID(order["id"]),
    )
    values = {r[k] for r in rows for k in ("old_value", "new_value")}  # JSONB as text
    for amount in ("9", "9.00", "11", "11.00", "180", "212.40"):
        assert json.dumps(amount) not in values  # no price or total, as text or number
        assert amount not in values
    assert "line.unit_cost" in {r["field"] for r in rows}  # that it changed, without the value
    await _grant(world, a.tech_a, ["purchase_orders.view_costs"])
    seen = (await world.call("GET", f"{BASE}/{order['id']}", a, a.tech_a)).json()
    assert seen["lines"][0]["unit_cost"] == "11.00"


async def test_saves_keep_events_audit_and_reach_screens(world: World) -> None:
    a = world.a
    order = (await _raise(world, a, vendor=await _vendor(world, a))).json()
    await _act(world, a, order, "cancel", reason="Not needed")
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'procurement.purchase_order.changed' ORDER BY created_at",
        a.tenant,
    )
    envelopes = [EventEnvelope.model_validate(json.loads(r["envelope"])) for r in rows]
    assert all(
        set(e.payload) == {"purchase_order_id", "action", "status", "changed_fields"}
        for e in envelopes
    )
    assert [e.payload["action"] for e in envelopes] == ["created", "status_changed"]
    audit = await world.sql(
        "SELECT action FROM audit_entries WHERE tenant_id = $1 AND outcome = 'done'"
        " AND action LIKE 'purchase_order.%' ORDER BY occurred_at",
        a.tenant,
    )
    assert [r["action"] for r in audit] == [
        "purchase_order.created",
        "purchase_order.status_changed",
    ]
    route = next(r for r in ROUTES if envelopes[-1].event_type in r.event_types)
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        effects = await route.route(envelopes[-1], session)
    names = {p.channel.name for p in effects.publications}
    assert f"t:{a.tenant}:purchase_order:{order['id']}" in names
    # The order's own screens get ORDER_CHANGED; a status an order leaves the receiving path by
    # (canceled here) also signals the receive-only screens (B3-3), with the ID and version only.
    assert {p.type for p in effects.publications} == {ORDER_CHANGED, RECEIVABLE_CHANGED}
    assert f"t:{a.tenant}:receivable_order:{order['id']}" in names
    assert all(p.fields == () for p in effects.publications if p.type == RECEIVABLE_CHANGED)


async def test_the_ports_give_lines_and_contracts_as_the_reader_may_see_them(
    world: World,
) -> None:
    """Lane A's ports (rule e): a line's order and quantities, its price only with the money
    right; a contract's dates, never its cost; unknown IDs gone, no right restricted."""
    a = world.a
    vendor = await _vendor(world, a)
    order = (await _raise(world, a, vendor=vendor, lines=[{**LAPTOPS, "unit_cost": "5"}])).json()
    line_id = uuid.UUID(order["lines"][0]["id"])
    contract = (await _add_contract(world, a, vendor=vendor, type_id=await _type(world, a))).json()
    missing = uuid.uuid4()
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        admin = await subject_for(session, a.tenant, a.admin)
        tech = await subject_for(session, a.tenant, a.tech_a)
        lines = await purchase_order_lines(session, admin, [line_id, missing])
        assert lines[line_id].purchase_order_display_id == order["display_id"]
        assert (lines[line_id].quantity, lines[line_id].received_quantity) == (20, 0)
        assert str(lines[line_id].unit_cost) == "5.00"
        assert lines[missing].gone
        assert lines[line_id].product_id is None
        # Any number of IDs is answered (read in batches), never silently cut.
        many = [uuid.uuid4() for _ in range(1_500)] + [line_id]
        assert len(await purchase_order_lines(session, admin, many)) == 1_501
        assert (await purchase_order_lines(session, tech, [line_id]))[line_id].restricted
        refs = await contract_refs(session, admin, [uuid.UUID(contract["id"]), missing])
        found = refs[uuid.UUID(contract["id"])]
        assert (found.display_id, found.status) == (contract["display_id"], "draft")
        assert not hasattr(found, "cost")
        assert refs[missing].gone


async def test_purchase_orders_are_isolated_by_rls(world: World) -> None:
    a, b = world.a, world.b
    vendor = await _vendor(world, a)
    order = (await _raise(world, a, vendor=vendor, lines=[LAPTOPS])).json()
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        for table in ("purchase_orders", "purchase_order_lines"):
            assert await session.scalar(text(f"SELECT count(*) FROM {table}")) == 0  # noqa: S608 - fixed names
        assert (await session.execute(text("UPDATE purchase_orders SET title = 'x'"))).rowcount == 0
        assert (
            await session.execute(text("UPDATE purchase_order_lines SET quantity = 1"))
        ).rowcount == 0
    assert problem(await world.call("GET", f"{BASE}/{order['id']}", b, b.admin)) == (
        404,
        "purchase_order_not_found",
    )
    stolen = await _raise(world, b, vendor=vendor)
    assert field_codes(stolen) == {"vendor_id": "vendor_not_found"}
    own = await _raise(world, b, vendor=await _vendor(world, b))
    assert own.json()["display_id"] == "PO-1"  # B's own counter


# --- PO-PRODUCT-CHECK: a line's product is checked when it is saved -----------------------------


class _Checks:
    """Fake product checks per kind: each answers with its `known` IDs and records its calls."""

    def __init__(self) -> None:
        self.known: dict[ProductKind, set[uuid.UUID]] = {}
        self.calls: dict[ProductKind, list[list[uuid.UUID]]] = {}
        self.subjects: list[Subject] = []

    def register(self, kind: ProductKind, *known: uuid.UUID) -> None:
        self.known[kind] = set(known)
        self.calls[kind] = []

        async def check(
            session: AsyncSession, subject: Subject, ids: Sequence[uuid.UUID]
        ) -> frozenset[uuid.UUID]:
            del session  # the fake reads nothing
            self.calls[kind].append(list(ids))
            self.subjects.append(subject)
            return frozenset(ids) & frozenset(self.known[kind])

        register_product_check(kind, check)


@pytest.fixture
def checks() -> Iterator[_Checks]:
    """No check registered at the start; whatever was (assets', later) is put back after."""
    saved = dict(receivers._PRODUCT_CHECKS)  # noqa: SLF001 - the registry under test
    receivers._PRODUCT_CHECKS.clear()  # noqa: SLF001
    yield _Checks()
    receivers._PRODUCT_CHECKS.clear()  # noqa: SLF001
    receivers._PRODUCT_CHECKS.update(saved)  # noqa: SLF001


async def _order_count(world: World, org: Org, vendor: str) -> int:
    rows = await world.sql(
        "SELECT count(*) AS n FROM purchase_orders WHERE tenant_id = $1 AND vendor_id = $2",
        org.tenant,
        uuid.UUID(vendor),
    )
    return int(rows[0]["n"])


async def _patch_line(
    world: World,
    org: Org,
    order: dict[str, Any],
    index: int,
    **body: Any,  # noqa: ANN401 - body fields
) -> Any:  # noqa: ANN401 - httpx response
    line = order["lines"][index]
    return await world.call(
        "PATCH", f"{BASE}/{order['id']}/lines/{line['id']}", org, org.admin,
        json=body, headers=_match(order["version"]),
    )  # fmt: skip


async def test_an_unknown_product_is_refused_on_its_line_and_nothing_is_saved(
    world: World, checks: _Checks
) -> None:
    a = world.a
    known, unknown = uuid.uuid4(), uuid.uuid4()
    checks.register("asset", known)
    vendor = await _vendor(world, a)
    lines = [
        {"kind": "service", "item_text": "Installation", "quantity": 1},
        {**LAPTOPS, "product_id": str(known)},
        {**LAPTOPS, "product_id": str(unknown)},
    ]
    refused = await _raise(world, a, vendor=vendor, lines=lines)
    assert field_codes(refused) == {"lines.2.product_id": "purchase_order_product_unknown"}
    assert await _order_count(world, a, vendor) == 0
    made = await _raise(world, a, vendor=vendor, lines=lines[:2])
    assert made.status_code == 201, made.text
    assert made.json()["lines"][1]["product_id"] == str(known)
    assert checks.subjects[-1].user_id == a.admin  # the check sees who is saving
    # Adding a line: the same check, the field is the line's own.
    order = made.json()
    added = await world.call(
        "POST", f"{BASE}/{order['id']}/lines", a, a.admin,
        json={**LAPTOPS, "product_id": str(unknown)}, headers=_match(order["version"]),
    )  # fmt: skip
    assert field_codes(added) == {"product_id": "purchase_order_product_unknown"}
    got = (await world.call("GET", f"{BASE}/{order['id']}", a, a.admin)).json()
    assert (got["version"], len(got["lines"])) == (order["version"], 2)


async def test_an_unchanged_product_stays_but_a_changed_one_is_checked(
    world: World, checks: _Checks
) -> None:
    """As vendor_problem's `current`: a product since hidden or retired stays on its line."""
    a = world.a
    title, other = uuid.uuid4(), uuid.uuid4()
    checks.register("software", title)
    checks.register("consumable")
    software = {"kind": "software", "item_text": "Office 365 E3", "quantity": 5}
    made = await _raise(
        world, a, vendor=await _vendor(world, a), lines=[{**software, "product_id": str(title)}]
    )
    assert made.status_code == 201, made.text
    order = made.json()
    checks.known["software"].clear()  # the title was retired since
    # The console sends the line's product back unchanged with the quantity: it still saves.
    kept = await _patch_line(world, a, order, 0, quantity=6, product_id=str(title))
    assert kept.status_code == 200, kept.text
    order = kept.json()
    assert (order["lines"][0]["quantity"], order["lines"][0]["product_id"]) == (6, str(title))
    assert checks.calls["software"] == [[title]]  # only the create's
    changed = await _patch_line(world, a, order, 0, product_id=str(other))
    assert field_codes(changed) == {"product_id": "purchase_order_product_unknown"}
    # A new kind with the same product is a change: it must suit the new kind.
    rekinded = await _patch_line(world, a, order, 0, kind="consumable")
    assert field_codes(rekinded) == {"product_id": "purchase_order_product_unknown"}
    assert checks.calls["consumable"] == [[title]]
    got = (await world.call("GET", f"{BASE}/{order['id']}", a, a.admin)).json()
    assert (got["lines"][0]["kind"], got["lines"][0]["product_id"]) == ("software", str(title))


async def test_with_no_check_registered_any_product_saves_as_before(
    world: World, checks: _Checks
) -> None:
    del checks  # registered none
    a = world.a
    made = await _raise(
        world, a, vendor=await _vendor(world, a),
        lines=[{**LAPTOPS, "product_id": str(uuid.uuid4())}],
    )  # fmt: skip
    assert made.status_code == 201, made.text


async def test_a_service_line_names_no_product(world: World, checks: _Checks) -> None:
    del checks
    a = world.a
    service = {"kind": "service", "item_text": "ProSupport 3y", "quantity": 1}
    vendor = await _vendor(world, a)
    refused = await _raise(
        world, a, vendor=vendor, lines=[{**service, "product_id": str(uuid.uuid4())}]
    )
    assert field_codes(refused) == {"lines.0.product_id": "purchase_order_service_no_product"}
    product = uuid.uuid4()
    order = (
        await _raise(world, a, vendor=vendor, lines=[{**LAPTOPS, "product_id": str(product)}])
    ).json()
    # Turning an asset line into a service while it keeps its product is refused too.
    turned = await _patch_line(world, a, order, 0, kind="service")
    assert field_codes(turned) == {"product_id": "purchase_order_service_no_product"}
    cleared = await _patch_line(world, a, order, 0, kind="service", product_id=None)
    assert cleared.status_code == 200, cleared.text


async def test_each_kind_s_check_runs_once_with_only_new_or_changed_products(
    world: World, checks: _Checks
) -> None:
    a = world.a
    laptop, monitor, toner, office = (uuid.uuid4() for _ in range(4))
    checks.register("asset", laptop, monitor)
    checks.register("consumable", toner)
    checks.register("software", office)
    lines = [
        {**LAPTOPS, "product_id": str(laptop)},
        {**LAPTOPS, "item_text": "Spare laptops", "product_id": str(laptop)},
        {"kind": "asset", "item_text": "Monitor", "quantity": 20, "product_id": str(monitor)},
        {"kind": "consumable", "item_text": "Toner", "quantity": 10, "product_id": str(toner)},
        {"kind": "software", "item_text": "Office", "quantity": 5, "product_id": str(office)},
        {"kind": "service", "item_text": "Installation", "quantity": 1},
        {"kind": "asset", "item_text": "Free-text cables", "quantity": 3},
    ]  # fmt: skip
    made = await _raise(world, a, vendor=await _vendor(world, a), lines=lines)
    assert made.status_code == 201, made.text
    assert checks.calls == {
        "asset": [[laptop, monitor]],  # once, each product once
        "consumable": [[toner]],
        "software": [[office]],
    }
    order = made.json()
    # Only the quantity changes (the product sent back as it is): no check runs.
    patched = await _patch_line(world, a, order, 3, quantity=12, product_id=str(toner))
    assert patched.status_code == 200, patched.text
    assert [len(c) for c in checks.calls.values()] == [1, 1, 1]
    # A changed product: only its kind's check, with only that product.
    order = patched.json()
    moved = await _patch_line(world, a, order, 1, product_id=str(monitor))
    assert moved.status_code == 200, moved.text
    assert checks.calls["asset"] == [[laptop, monitor], [monitor]]
    assert [len(checks.calls[k]) for k in ("consumable", "software")] == [1, 1]
