"""Purchase order approval limits: their admin paths, stages by group and role, and the inbox card.

WP-065 B2 (ADR-060). Real Postgres. The routing and decisions are pinned in
test_po_approvals_api.py; here, the rest of po_approvals:
- a stage named by a GROUP resolves to its active members and one named by a ROLE to its
  holders, at submit;
- the approver's inbox card (GET /approvals/subjects/mine) shows the order's title, vendor,
  needed-by date, total and currency, and the console link: the D-184 context, nothing else;
- the bands' list, change and removal need purchase_orders.configure; a stale version is a
  409, an unknown band a 404, a change that changes nothing keeps the version;
- the decided-event consumer ignores another kind's decisions and a cancelled round.
"""

import uuid
from datetime import UTC, date, datetime
from typing import Any

import pytest

from app.core.tenancy import TenantContext
from app.modules.procurement.service import po_approvals
from app.shared.events import EventEnvelope
from tests.db import test_incidents_api
from tests.db.test_contracts_api import _grant, _vendor
from tests.db.test_incidents_api import World, problem, unit
from tests.db.test_knowledge_api import _match, _new
from tests.db.test_po_approvals_api import LIMITS, _line, _rows
from tests.db.test_purchase_orders_api import _act, _raise

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused


async def _band(world: World, approvers: list[dict[str, str]], low: str = "1000") -> dict[str, Any]:
    a = world.a
    made = await world.call(
        "POST", LIMITS, a, a.admin, headers=_new(),
        json={"currency": "USD", "min_total": low, "max_total": None,
              "stages": [{"approvers": approvers, "rule": "any"}]},
    )  # fmt: skip
    assert made.status_code == 201, made.text
    return dict(made.json())


async def test_a_group_or_a_role_on_a_stage_resolves_to_its_people_at_submit(
    world: World,
) -> None:
    a = world.a
    approvers = await unit(world, a, "groups", "PO approvers", [a.tech_a, a.tech_b])
    role = await world.call(
        "POST", "/roles", a, a.admin,
        json={"name": f"PO checker {uuid.uuid4().hex[:6]}",
              "permissions": [{"permission": "purchase_orders.view", "scope": "all"}]},
    )  # fmt: skip
    assert role.status_code == 201, role.text
    held = await world.call("PUT", f"/users/{a.tech_c}/roles/{role.json()['id']}", a, a.admin)
    assert held.status_code in {200, 204}, held.text
    await _band(
        world,
        [{"kind": "group", "id": str(approvers)}, {"kind": "role", "id": role.json()["id"]}],
    )
    vendor = await _vendor(world, a, f"Vendor {uuid.uuid4().hex[:8]}")
    order = (await _raise(world, a, vendor=vendor, lines=[_line("5000")])).json()
    assert (await _act(world, a, order, "submit")).json()["status"] == "pending_approval"
    rows = await _rows(world, a, order)
    assert {r["approver_id"] for r in rows} == {a.tech_a, a.tech_b, a.tech_c}


async def test_the_approvers_inbox_card_is_the_orders_d184_context(world: World) -> None:
    a = world.a
    await _band(world, [{"kind": "person", "id": str(a.lead)}])
    vendor = await _vendor(world, a, f"Dell {uuid.uuid4().hex[:6]}")
    needed = date(2027, 1, 15).isoformat()
    order = (
        await _raise(world, a, vendor=vendor, lines=[_line("5000")], title="Branch laptops",
                     needed_by=needed)
    ).json()  # fmt: skip
    await _act(world, a, order, "submit")
    mine = await world.call("GET", "/approvals/subjects/mine", a, a.lead)
    assert mine.status_code == 200, mine.text
    [card] = [i for i in mine.json()["items"] if i["subject_id"] == order["id"]]
    summary = card["summary"]
    assert (summary["title"], summary["icon"]) == ("Branch laptops", "cart")
    assert summary["console_link"] == f"/purchasing/orders/{order['id']}"
    assert (summary["amount"], summary["currency"]) == (order["total"], order["currency"])
    assert [line["key"] for line in summary["lines"]] == [
        "procurement.approval_summary.vendor",
        "procurement.approval_summary.needed_by",
    ]
    assert summary["lines"][1]["params"] == {"date": needed}
    # Someone who is no approver of it gets no card for it.
    others = (await world.call("GET", "/approvals/subjects/mine", a, a.tech_b)).json()["items"]
    assert all(i["subject_id"] != order["id"] for i in others)


async def test_bands_are_listed_changed_and_removed_by_configure_only(world: World) -> None:
    a = world.a
    band = await _band(world, [{"kind": "person", "id": str(a.lead)}])
    url = f"{LIMITS}/{band['id']}"
    # Without purchase_orders.configure: neither the list nor a change.
    await _grant(world, a.tech_a, ["purchase_orders.view"])
    assert problem(await world.call("GET", LIMITS, a, a.tech_a))[0] == 403
    listed = await world.call("GET", LIMITS, a, a.admin)
    assert [b["id"] for b in listed.json()["items"]] == [band["id"]]
    # A change that changes nothing keeps the version; a stale one is refused.
    same = await world.call(
        "PATCH", url, a, a.admin, json={"min_total": band["min_total"]},
        headers=_match(band["version"]),
    )  # fmt: skip
    assert same.status_code == 200, same.text
    assert same.json()["version"] == band["version"]
    moved = await world.call(
        "PATCH", url, a, a.admin, json={"min_total": "2000"}, headers=_match(band["version"])
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["min_total"] == "2000.00"
    stale = await world.call(
        "PATCH", url, a, a.admin, json={"min_total": "3000"}, headers=_match(band["version"])
    )
    assert problem(stale)[0] == 409
    gone = await world.call("DELETE", url, a, a.admin, headers=_match(band["version"]))
    assert problem(gone)[0] == 409  # removing with an old version is refused too
    removed = await world.call("DELETE", url, a, a.admin, headers=_match(moved.json()["version"]))
    assert removed.status_code == 204, removed.text
    again = await world.call("PATCH", url, a, a.admin, json={"min_total": "1"}, headers=_match(9))
    assert problem(again) == (404, "approval_limit_not_found")
    assert (await world.call("GET", LIMITS, a, a.admin)).json()["items"] == []


async def test_the_consumer_ignores_another_kind_and_a_cancelled_round(world: World) -> None:
    a = world.a
    await _band(world, [{"kind": "person", "id": str(a.lead)}])
    vendor = await _vendor(world, a, f"Vendor {uuid.uuid4().hex[:8]}")
    order = (await _raise(world, a, vendor=vendor, lines=[_line("5000")])).json()
    await _act(world, a, order, "submit")

    def decided(kind: str, outcome: str) -> EventEnvelope:
        return EventEnvelope.model_validate(
            {
                "event_id": str(uuid.uuid4()),
                "event_type": "work_items.approval.decided",
                "schema_version": 1,
                "occurred_at": datetime.now(UTC).isoformat(),
                "tenant_id": str(a.tenant),
                "aggregate_type": "approval_subject",
                "aggregate_id": order["id"],
                "aggregate_version": 1,
                "actor": {"type": "system", "id": "work_items"},
                "payload": {
                    "subject_kind": kind,
                    "subject_id": order["id"],
                    "outcome": outcome,
                    "round": 1,
                },
            }
        )

    for envelope in (decided("disposal", "approved"), decided("purchase_order", "canceled")):
        async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
            await po_approvals.on_decided(envelope, session)
    still = await world.call("GET", f"/procurement/purchase-orders/{order['id']}", a, a.admin)
    assert still.json()["status"] == "pending_approval"  # neither moved it
