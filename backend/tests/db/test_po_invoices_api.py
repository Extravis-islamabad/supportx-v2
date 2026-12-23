"""A purchase order's invoices and the three-way match over HTTP (WP-065 B5, 0285). Real Postgres.

The incident world: org A's admin holds every right; org B is there for isolation. Orders have a
service line (nothing to make on receiving), raised, approved at once, ordered and received.

- PUR-012 AC1: 3 billed where 2 were received is flagged; a matching invoice on a received order
  moves it to invoice received (PUR-011 AC1) and removing it moves it back.
- PUR-012 AC2: accepting a flagged invoice keeps who, when and why; never by who entered it;
  only a flagged one.
- Rights: no invoices without purchase_orders.view_costs (404); entering needs .edit.
- The tolerance is a per-tenant setting, 0 by default (the coordinator's B5 condition 3).
- The payment reminder is sent once, never twice (condition 2).
- Events and the audit carry no amount (condition 4); the order's If-Match; Idempotency-Key.
- RLS: another tenant sees and touches no invoice.
"""

import json
import re
import uuid
from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import text

from app.core.tenancy import TenantContext
from app.modules.procurement.service import invoices as invoice_service
from app.shared.events import EventEnvelope
from tests.db import test_incidents_api
from tests.db.test_contracts_api import _grant
from tests.db.test_incidents_api import Org, World, field_codes, problem
from tests.db.test_knowledge_api import _match, _new
from tests.db.test_po_receiving_api import _ordered, _receive
from tests.db.test_purchase_orders_api import BASE

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

SETUP = {
    "kind": "service",
    "item_text": "On-site setup, per day",
    "quantity": 5,
    "unit_cost": "100",
}
TODAY = date.today()  # noqa: DTZ011 - test data dates only; the reminder takes `today` explicitly


async def _received(world: World, org: Org, received: int = 5) -> dict[str, Any]:
    """An order of 5 setup days at 100 with `received` of them taken in."""
    order = await _ordered(world, org, SETUP)
    got = await _receive(
        world, org, order, [{"line_id": order["lines"][0]["id"], "quantity": received}]
    )
    assert got.status_code == 201, got.text
    return dict(got.json()["order"])


def _invoice(
    order: dict[str, Any],
    quantity: int,
    unit: str = "100",
    **extra: Any,  # noqa: ANN401 - other body fields
) -> dict[str, Any]:
    amount = str(int(quantity) * float(unit))
    return {
        "number": f"INV-{uuid.uuid4().hex[:6]}",
        "received_on": TODAY.isoformat(),
        "amount": extra.pop("amount", amount),
        "lines": [{"line_id": order["lines"][0]["id"], "quantity": quantity, "unit_cost": unit}],
        **extra,
    }


async def _add(
    world: World,
    org: Org,
    order: dict[str, Any],
    body: dict[str, Any],
    *,
    user: uuid.UUID | None = None,
    version: int | None = None,
) -> Any:  # noqa: ANN401 - httpx response
    return await world.call(
        "POST",
        f"{BASE}/{order['id']}/invoices",
        org,
        user or org.admin,
        json=body,
        headers={**_new(), **_match(order["version"] if version is None else version)},
    )


async def _order(world: World, org: Org, order_id: str, user: uuid.UUID | None = None) -> Any:  # noqa: ANN401 - httpx response
    return await world.call("GET", f"{BASE}/{order_id}", org, user or org.admin)


async def _decide(
    world: World,
    org: Org,
    order_id: str,
    invoice_id: str,
    verb: str,
    reason: str,
    user: uuid.UUID,
) -> Any:  # noqa: ANN401 - httpx response
    version = (await _order(world, org, order_id)).json()["version"]
    return await world.call(
        "POST",
        f"{BASE}/{order_id}/invoices/{invoice_id}/{verb}",
        org,
        user,
        json={"reason": reason},
        headers=_match(version),
    )


async def test_three_billed_where_two_were_received_is_flagged(world: World) -> None:  # AC1
    a = world.a
    order = await _received(world, a, received=2)
    assert order["status"] == "partly_received"
    made = await _add(world, a, order, _invoice(order, 3))
    assert made.status_code == 201, made.text
    [flagged] = made.json()["invoices"]
    assert (flagged["match_state"], flagged["match_reasons"]) == ("flagged", ["over_invoiced"])
    assert made.json()["invoiced_total"] == "300.00"
    assert made.json()["outstanding"] == "200.00"
    assert (await _order(world, a, order["id"])).json()["status"] == "partly_received"


async def test_invoiced_while_partly_received_reaches_invoice_received_on_the_last_delivery(
    world: World,
) -> None:  # AC1 (lane A's review): receiving applies the invoice rule too
    a = world.a
    order = await _received(world, a, received=2)
    assert order["status"] == "partly_received"
    made = await _add(world, a, order, _invoice(order, 2))
    assert made.status_code == 201, made.text
    assert (await _order(world, a, order["id"])).json()["status"] == "partly_received"
    rest = await _receive(
        world,
        a,
        (await _order(world, a, order["id"])).json(),
        [{"line_id": order["lines"][0]["id"], "quantity": 3}],
    )
    assert rest.status_code == 201, rest.text
    assert rest.json()["order"]["status"] == "invoice_received"


async def test_a_matching_invoice_moves_a_received_order_and_back(world: World) -> None:
    a = world.a
    order = await _received(world, a)
    assert order["status"] == "received"
    made = await _add(world, a, order, _invoice(order, 5))
    assert made.status_code == 201, made.text
    [invoice] = made.json()["invoices"]
    assert (invoice["match_state"], invoice["match_reasons"]) == ("matched", [])
    now = (await _order(world, a, order["id"])).json()
    assert now["status"] == "invoice_received"  # PUR-011 AC1
    assert made.headers["ETag"] == f'"{now["version"]}"'
    removed = await world.call(
        "DELETE",
        f"{BASE}/{order['id']}/invoices/{invoice['id']}",
        a,
        a.admin,
        headers=_match(now["version"]),
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()["invoices"] == []
    assert (await _order(world, a, order["id"])).json()["status"] == "received"
    # invoice_received closes like received
    again = await _add(world, a, (await _order(world, a, order["id"])).json(), _invoice(order, 5))
    assert again.status_code == 201, again.text


async def test_the_invoice_that_tips_a_line_over_is_flagged_not_the_one_before(
    world: World,
) -> None:
    a = world.a
    order = await _received(world, a, received=2)
    first = await _add(world, a, order, _invoice(order, 2))
    assert first.json()["invoices"][0]["match_state"] == "matched"
    order = (await _order(world, a, order["id"])).json()
    second = await _add(world, a, order, _invoice(order, 1))
    states = [i["match_state"] for i in second.json()["invoices"]]
    assert states == ["matched", "flagged"]


async def test_accepting_keeps_who_when_and_why_and_never_by_who_entered_it(  # AC2
    world: World,
) -> None:
    a = world.a
    order = await _received(world, a)
    made = await _add(world, a, order, _invoice(order, 5, "110"))  # 10% over the order's price
    [flagged] = made.json()["invoices"]
    assert flagged["match_reasons"] == ["price_off"]
    assert flagged["may_accept"] is False  # the admin entered it
    own = await _decide(world, a, order["id"], flagged["id"], "accept", "Agreed rate", a.admin)
    assert problem(own) == (403, "invoice_self_accept")
    blank = await _decide(world, a, order["id"], flagged["id"], "accept", "   ", a.tech_a)
    assert blank.status_code in {403, 422}  # no right yet, or no reason
    await _grant(
        world,
        a.tech_a,
        ["purchase_orders.view", "purchase_orders.view_costs", "purchase_orders.match_invoices"],
    )
    done = await _decide(
        world, a, order["id"], flagged["id"], "accept", "Rate agreed by e-mail", a.tech_a
    )
    assert done.status_code == 200, done.text
    [accepted] = done.json()["invoices"]
    assert accepted["match_state"] == "accepted"
    assert accepted["decided_by"] == str(a.tech_a)
    assert accepted["decision_reason"] == "Rate agreed by e-mail"
    assert accepted["decided_at"] is not None
    late = await _decide(world, a, order["id"], flagged["id"], "dispute", "No", a.tech_a)
    assert problem(late) == (409, "invoice_not_flagged")


async def test_whoever_last_changed_what_it_bills_never_accepts_it(world: World) -> None:
    a = world.a  # lane A's review: the entrant rule alone let an editor accept their own change
    order = await _received(world, a)
    [entered] = (await _add(world, a, order, _invoice(order, 5))).json()["invoices"]
    assert entered["match_state"] == "matched"
    await _grant(
        world,
        a.tech_a,
        [
            "purchase_orders.view",
            "purchase_orders.view_costs",
            "purchase_orders.edit",
            "purchase_orders.match_invoices",
        ],
    )
    version = (await _order(world, a, order["id"])).json()["version"]
    body = _invoice(order, 5, "110")
    changed = await world.call(
        "PUT",
        f"{BASE}/{order['id']}/invoices/{entered['id']}",
        a,
        a.tech_a,
        json={**body, "number": entered["number"]},
        headers=_match(version),
    )
    assert changed.status_code == 200, changed.text
    [flagged] = changed.json()["invoices"]
    assert (flagged["match_state"], flagged["may_accept"]) == ("flagged", False)
    own = await _decide(world, a, order["id"], flagged["id"], "accept", "Fine", a.tech_a)
    assert problem(own) == (403, "invoice_self_accept")
    entrant = await _decide(world, a, order["id"], flagged["id"], "accept", "Fine", a.admin)
    assert problem(entrant) == (403, "invoice_self_accept")  # the admin entered it
    disputed = await _decide(world, a, order["id"], flagged["id"], "dispute", "Why?", a.tech_a)
    assert disputed.status_code == 200, disputed.text


async def test_the_entrant_may_dispute_their_own_flagged_invoice(world: World) -> None:
    a = world.a
    order = await _received(world, a)
    [flagged] = (await _add(world, a, order, _invoice(order, 5, amount="999.00"))).json()[
        "invoices"
    ]
    assert flagged["match_reasons"] == ["amount_off"]
    sent_back = await _decide(
        world, a, order["id"], flagged["id"], "dispute", "Wrong total", a.admin
    )
    assert sent_back.status_code == 200, sent_back.text
    assert sent_back.json()["invoices"][0]["match_state"] == "disputed"


async def test_invoices_need_the_cost_right_and_entering_needs_edit(world: World) -> None:
    a = world.a
    order = await _received(world, a)
    await _add(world, a, order, _invoice(order, 5))
    await _grant(world, a.tech_b, ["purchase_orders.view"])
    hidden = await world.call("GET", f"{BASE}/{order['id']}/invoices", a, a.tech_b)
    assert problem(hidden) == (404, "purchase_order_invoice_not_found")
    await _grant(world, a.tech_c, ["purchase_orders.view", "purchase_orders.view_costs"])
    seen = await world.call("GET", f"{BASE}/{order['id']}/invoices", a, a.tech_c)
    assert seen.status_code == 200, seen.text
    assert len(seen.json()["invoices"]) == 1
    order = (await _order(world, a, order["id"])).json()
    refused = await _add(world, a, order, _invoice(order, 1), user=a.tech_c)
    assert refused.status_code == 403, refused.text


async def test_the_orders_if_match_and_idempotency_key_guard_entries(world: World) -> None:
    a = world.a
    order = await _received(world, a)
    stale = await _add(world, a, order, _invoice(order, 5), version=order["version"] - 1)
    assert stale.status_code == 409, stale.text
    body = _invoice(order, 5)
    key = _new()
    headers = {**key, **_match(order["version"])}
    first = await world.call(
        "POST", f"{BASE}/{order['id']}/invoices", a, a.admin, json=body, headers=headers
    )
    again = await world.call(
        "POST", f"{BASE}/{order['id']}/invoices", a, a.admin, json=body, headers=headers
    )
    assert (first.status_code, again.status_code) == (201, 201)
    assert len(again.json()["invoices"]) == 1  # the replay, not a second invoice


async def test_input_problems_are_field_errors_and_a_number_once_per_order(world: World) -> None:
    a = world.a
    order = await _received(world, a)
    body = _invoice(order, 5, due_on=(TODAY - timedelta(days=1)).isoformat())
    refused = await _add(world, a, order, body)
    assert field_codes(refused)["due_on"] == "invoice_due_before_received"
    reminder = await _add(world, a, order, _invoice(order, 5, remind=True))
    assert field_codes(reminder)["remind"] == "invoice_reminder_needs_due_date"
    first = await _add(world, a, order, _invoice(order, 2, number="INV-77"))
    assert first.status_code == 201, first.text
    order = (await _order(world, a, order["id"])).json()
    taken = await _add(world, a, order, _invoice(order, 2, number=" inv-77 "))
    assert field_codes(taken)["number"] == "invoice_number_taken"
    not_received = await _ordered(world, a, SETUP)  # ordered, nothing received yet
    early = await _add(world, a, not_received, _invoice(not_received, 1))
    assert problem(early) == (409, "purchase_order_not_invoiceable")


async def test_the_tolerance_is_per_tenant_and_zero_by_default(world: World) -> None:
    a, b = world.a, world.b
    for org in (a, b):
        got = await world.call("GET", "/procurement/settings", org, org.admin)
        assert got.status_code == 200, got.text
        assert (
            got.json()["invoice_tolerance_percent"],
            got.json()["invoice_tolerance_amount"],
        ) == (
            "0.00",
            "0.00",
        )
    order = await _received(world, a)
    one_off = await _add(world, a, order, _invoice(order, 5, "101"))  # 1% over
    assert one_off.json()["invoices"][0]["match_reasons"] == ["price_off"]
    settings = await world.call("GET", "/procurement/settings", a, a.admin)
    saved = await world.call(
        "PATCH",
        "/procurement/settings",
        a,
        a.admin,
        json={"invoice_tolerance_percent": "2"},
        headers=_match(settings.json()["version"]),
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["invoice_tolerance_percent"] == "2.00"
    order = (await _order(world, a, order["id"])).json()
    within = await _add(world, a, order, _invoice(order, 1, "101", amount="101.00"))
    assert within.status_code == 201, within.text
    assert within.json()["invoices"][-1]["match_reasons"] == ["over_invoiced"]  # 6 of 5, price ok
    untouched = await world.call("GET", "/procurement/settings", b, b.admin)
    assert untouched.json()["invoice_tolerance_percent"] == "0.00"  # tenant B keeps its own
    bad = await world.call(
        "PATCH",
        "/procurement/settings",
        a,
        a.admin,
        json={"invoice_tolerance_percent": "101"},
        headers=_match(saved.json()["version"]),
    )
    assert bad.status_code == 422, bad.text


async def test_the_payment_reminder_is_sent_once_never_twice(world: World) -> None:
    a = world.a
    order = await _received(world, a)
    due = TODAY + timedelta(days=3)
    made = await _add(world, a, order, _invoice(order, 5, due_on=due.isoformat(), remind=True))
    assert made.status_code == 201, made.text
    later = TODAY + timedelta(days=10)
    order = (await _order(world, a, order["id"])).json()
    not_yet = await _add(
        world, a, order, _invoice(order, 1, "100", due_on=later.isoformat(), remind=True)
    )
    assert not_yet.status_code == 201, not_yet.text
    for _ in range(2):  # the same day twice: one send
        async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
            await invoice_service.remind_payments_due(session, TODAY)
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'procurement.invoice.payment_due'",
        a.tenant,
    )
    envelopes = [EventEnvelope.model_validate(json.loads(r["envelope"])) for r in rows]
    assert len(envelopes) == 1
    assert envelopes[0].payload["invoice_id"] == made.json()["invoices"][0]["id"]
    assert envelopes[0].payload["days"] == 3
    assert set(envelopes[0].payload) == {"invoice_id", "purchase_order_id", "days"}
    listed = await world.call("GET", f"{BASE}/{order['id']}/invoices", a, a.admin)
    assert listed.json()["invoices"][0]["reminded_on"] == TODAY.isoformat()


_ID_OR_TIME = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
    r"|\d{4}-\d{2}-\d{2}T[\d:.]+(Z|[+-]\d{2}:\d{2})?"
)


async def test_events_and_the_audit_carry_no_amount(world: World) -> None:
    a = world.a
    order = await _received(world, a)
    await _add(world, a, order, _invoice(order, 5, "120"))
    rows = await world.sql(
        "SELECT event_type, envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type LIKE 'procurement.%' ORDER BY created_at",
        a.tenant,
    )
    invoice_events = [
        EventEnvelope.model_validate(json.loads(r["envelope"]))
        for r in rows
        if r["event_type"] == "procurement.invoice.changed"
    ]
    assert invoice_events
    assert all(
        set(e.payload)
        == {"invoice_id", "purchase_order_id", "action", "match_state", "match_reasons"}
        for e in invoice_events
    )
    # IDs and times can hold any digits: take them out, then look for the amounts as numbers.
    flat = _ID_OR_TIME.sub("", json.dumps([json.loads(r["envelope"]) for r in rows]))
    assert not re.search(r"(?<![\w.])(600|120)(\.0+)?(?![\w.])", flat), flat
    audit = await world.sql(
        "SELECT action FROM audit_entries WHERE tenant_id = $1 AND outcome = 'done'"
        " AND action LIKE 'purchase_order.invoice_%'",
        a.tenant,
    )
    assert [r["action"] for r in audit] == ["purchase_order.invoice_added"]


async def test_another_tenant_sees_and_touches_no_invoice(world: World) -> None:
    a, b = world.a, world.b
    order = await _received(world, a)
    made = await _add(world, a, order, _invoice(order, 5))
    [invoice] = made.json()["invoices"]
    theirs = await world.call("GET", f"{BASE}/{order['id']}/invoices", b, b.admin)
    assert theirs.status_code == 404
    gone = await world.call(
        "DELETE",
        f"{BASE}/{order['id']}/invoices/{invoice['id']}",
        b,
        b.admin,
        headers=_match(order["version"] + 1),
    )
    assert gone.status_code == 404
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        assert await session.scalar(text("SELECT count(*) FROM po_invoices")) == 0
        assert await session.scalar(text("SELECT count(*) FROM po_invoice_lines")) == 0
    rows = await world.sql("SELECT count(*) AS n FROM po_invoices WHERE tenant_id = $1", a.tenant)
    assert rows[0]["n"] == 1
