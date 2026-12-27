"""A purchase order's approval on its own page (WP-065 B2-UI; demo steps 2-3). Real Postgres.

GET /procurement/purchase-orders/{id}/approval reads the engine's latest round through
work_items' `rows_of` port (lane C's review, rule 8): every opened stage with its people, the
stages still to open, and `mine` only when the engine would accept the viewer's decision now. The
buyer sees the stages and never a decision (D-223); a delegate decides for their delegator; a
rejected and resubmitted order shows only its new round. People come as names, never raw IDs
alone (rule d). The order's record channel hears each vote (the ID only).
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.core.tenancy import TenantContext
from app.modules.identity_access import subject_for
from app.modules.procurement.service.realtime import APPROVAL_CHANGED, ROUTES
from app.modules.work_items import approval_rows_of
from app.shared.events import EventEnvelope
from tests.db import test_incidents_api
from tests.db.test_contracts_api import _grant
from tests.db.test_incidents_api import Org, World, problem
from tests.db.test_knowledge_api import _new
from tests.db.test_po_approvals_api import LIMITS, _decide, _deliver, _order, _rows
from tests.db.test_purchase_orders_api import BASE, _act

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

VIEW = ["purchase_orders.view"]


async def _two_stages(world: World, org: Org, first: uuid.UUID, second: uuid.UUID) -> None:
    """One band from 1,000 USD: `first` approves, then `second` (rule any each)."""
    made = await world.call(
        "POST", LIMITS, org, org.admin, headers=_new(),
        json={
            "currency": "USD", "min_total": "1000", "max_total": None,
            "stages": [
                {"approvers": [{"kind": "person", "id": str(first)}], "rule": "any"},
                {"approvers": [{"kind": "person", "id": str(second)}], "rule": "any"},
            ],
        },
    )  # fmt: skip
    assert made.status_code == 201, made.text


async def _panel(world: World, org: Org, order: dict[str, Any], user: uuid.UUID) -> dict[str, Any]:
    got = await world.call("GET", f"{BASE}/{order['id']}/approval", org, user)
    assert got.status_code == 200, got.text
    return dict(got.json())


def _who(panel: dict[str, Any]) -> list[tuple[int, str, list[tuple[str, str]]]]:
    """(number, state, [(name, approver state)]) per stage: what a reader of the panel sees."""
    names = panel["names"]
    return [
        (s["number"], s["state"], [(names[a["person_id"]], a["state"]) for a in s["approvers"]])
        for s in panel["stages"]
    ]


async def _name(world: World, user: uuid.UUID) -> str:
    return str((await world.sql("SELECT display_name FROM users WHERE id = $1", user))[0][0])


async def test_two_stages_show_who_and_where_and_only_the_approver_may_decide(
    world: World,
) -> None:
    a = world.a
    await _grant(world, a.lead, VIEW)
    await _grant(world, a.tech_a, VIEW)
    await _two_stages(world, a, a.lead, a.tech_a)
    order = await _order(world, a, "5000")  # the admin raises it: the buyer
    assert (await _act(world, a, order, "submit")).json()["status"] == "pending_approval"
    lead, tech_a = await _name(world, a.lead), await _name(world, a.tech_a)

    # Stage 1 open, stage 2 planned (its person already named): the buyer sees, never decides.
    buyer = await _panel(world, a, order, a.admin)
    assert buyer["round"] == 1
    assert _who(buyer) == [
        (1, "current", [(lead, "pending")]),
        (2, "waiting", [(tech_a, "waiting")]),
    ]
    assert buyer["mine"] is None
    [row] = await _rows(world, a, order)
    refused = await _decide(world, a, a.admin, row, "approve")  # the server refuses too
    assert problem(refused) == (403, "not_an_approver")
    # The stage-2 person, before their stage opens, may not decide either.
    assert (await _panel(world, a, order, a.tech_a))["mine"] is None

    # The lead's own panel offers their row, exactly what the decision endpoint takes.
    mine = (await _panel(world, a, order, a.lead))["mine"]
    assert mine == {
        "approval_id": str(row["id"]),
        "version": row["version"],
        "comments_required": False,
        "on_behalf_of_id": None,
    }
    assert (await _decide(world, a, a.lead, row, "approve")).status_code == 200

    # Stage 1 done, stage 2 current: tech_a's turn, nothing planned after it.
    after = await _panel(world, a, order, a.admin)
    assert _who(after) == [(1, "done", [(lead, "approved")]), (2, "current", [(tech_a, "pending")])]
    stage_two = [r for r in await _rows(world, a, order) if r["approver_id"] == a.tech_a]
    assert (await _panel(world, a, order, a.tech_a))["mine"]["approval_id"] == str(
        stage_two[0]["id"]
    )
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        viewer = await subject_for(session, a.tenant, a.tech_a)
        engine_round = await approval_rows_of(
            session, "purchase_order", uuid.UUID(order["id"]), viewer
        )
    assert engine_round is not None
    assert engine_round.planned == ()  # the last stage is open: nothing left to plan
    assert [r.stage for r in engine_round.rows] == [1, 2]

    # Stage 2 approves: the order is approved, and so is its last stage.
    assert (await _decide(world, a, a.tech_a, stage_two[0], "approve")).status_code == 200
    await _deliver(world, a, order)
    done = await _panel(world, a, order, a.admin)
    assert [s["state"] for s in done["stages"]] == ["done", "approved"]
    assert all(s["approvers"][0]["decided_at"] for s in done["stages"])


async def test_the_requester_named_as_approver_never_gets_a_decision(world: World) -> None:
    """D-223 / ADR-060 §5: the order's own side is never offered Approve, even when named."""
    a = world.a
    await _grant(world, a.lead, VIEW)
    # Stage 1 names the lead AND tech_b: the lead asked for the order, so B2 leaves them out of
    # the stage (alone on it, the submit would be refused: approval_limits_stage_empty).
    made = await world.call(
        "POST", LIMITS, a, a.admin, headers=_new(),
        json={
            "currency": "USD", "min_total": "1000", "max_total": None,
            "stages": [{"approvers": [
                {"kind": "person", "id": str(a.lead)}, {"kind": "person", "id": str(a.tech_b)},
            ], "rule": "any"}],
        },
    )  # fmt: skip
    assert made.status_code == 201, made.text
    order = await _order(world, a, "5000", requester_id=str(a.lead))  # the lead asked for it
    assert (await _act(world, a, order, "submit")).status_code == 200
    panel = await _panel(world, a, order, a.lead)
    assert panel["mine"] is None  # never offered Approve
    assert [p["person_id"] for p in panel["stages"][0]["approvers"]] == [str(a.tech_b)]


async def test_a_delegate_decides_for_their_delegator(world: World) -> None:
    a = world.a
    await _grant(world, a.tech_c, VIEW)
    now = datetime.now(UTC)
    made = await world.call(
        "POST", "/approval-delegations", a, a.lead, headers=_new(),
        json={
            "delegate_id": str(a.tech_c),
            "starts_at": (now - timedelta(minutes=1)).isoformat(),
            "ends_at": (now + timedelta(days=2)).isoformat(),
        },
    )  # fmt: skip
    assert made.status_code == 201, made.text
    await _two_stages(world, a, a.lead, a.tech_a)
    order = await _order(world, a, "5000")
    await _act(world, a, order, "submit")
    panel = await _panel(world, a, order, a.tech_c)
    [first] = panel["stages"][0]["approvers"]
    assert (first["person_id"], first["on_behalf_of_id"]) == (str(a.tech_c), str(a.lead))
    assert panel["names"][str(a.lead)] == await _name(world, a.lead)  # "on behalf of <name>"
    [row] = await _rows(world, a, order)
    assert panel["mine"] == {
        "approval_id": str(row["id"]),
        "version": row["version"],
        "comments_required": False,
        "on_behalf_of_id": str(a.lead),
    }


async def test_a_rejected_and_resubmitted_order_shows_only_its_new_round(world: World) -> None:
    a = world.a
    await _grant(world, a.lead, VIEW)
    await _two_stages(world, a, a.lead, a.tech_a)
    order = await _order(world, a, "5000")
    await _act(world, a, order, "submit")
    [row] = await _rows(world, a, order)
    assert (await _decide(world, a, a.lead, row, "reject", comment="Too dear")).status_code == 200
    await _deliver(world, a, order)
    rejected = await _panel(world, a, order, a.admin)
    assert [s["state"] for s in rejected["stages"]] == ["rejected", "waiting"]
    assert rejected["stages"][0]["approvers"][0]["state"] == "rejected"
    assert "comment" not in str(rejected)  # never the reason's text
    fresh = (await world.call("GET", f"{BASE}/{order['id']}", a, a.admin)).json()
    reopened = (await _act(world, a, fresh, "reopen")).json()
    assert (await _act(world, a, reopened, "submit")).json()["status"] == "pending_approval"
    again = await _panel(world, a, order, a.admin)
    assert again["round"] == 2
    assert [(s["number"], s["state"]) for s in again["stages"]] == [(1, "current"), (2, "waiting")]
    assert again["stages"][0]["approvers"][0]["state"] == "pending"  # round 1's no is gone


async def test_never_submitted_has_no_round_and_another_tenant_sees_nothing(world: World) -> None:
    a, b = world.a, world.b
    order = await _order(world, a, "10")
    assert await _panel(world, a, order, a.admin) == {
        "round": 0, "stages": [], "mine": None, "names": {}
    }  # fmt: skip
    await _two_stages(world, a, a.lead, a.tech_a)
    big = await _order(world, a, "5000")
    await _act(world, a, big, "submit")
    other = await world.call("GET", f"{BASE}/{big['id']}/approval", b, b.admin)
    assert problem(other) == (404, "purchase_order_not_found")
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        viewer = await subject_for(session, b.tenant, b.admin)
        assert (
            await approval_rows_of(session, "purchase_order", uuid.UUID(big["id"]), viewer) is None
        )
    assert (
        await world.call("GET", f"{BASE}/{big['id']}/approval", a, a.requester)
    ).status_code == 403


async def test_each_vote_reaches_the_order_s_page_with_its_id_only(world: World) -> None:
    """Rule c: the engine's subject event reaches purchase_order:{id} (lane C: a second route)."""
    a = world.a
    await _grant(world, a.lead, VIEW)
    await _two_stages(world, a, a.lead, a.tech_a)
    order = await _order(world, a, "5000")
    await _act(world, a, order, "submit")
    [raw] = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'work_items.approval.subject_changed'"
        " AND envelope->'payload'->>'subject_id' = $2",
        a.tenant,
        order["id"],
    )
    envelope = EventEnvelope.model_validate_json(raw["envelope"])
    routes = [r for r in ROUTES if envelope.event_type in r.event_types]
    assert len(routes) == 1
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        effects = await routes[0].route(envelope, session)
    [published] = effects.publications
    assert published.channel.name == f"t:{a.tenant}:purchase_order:{order['id']}"
    assert (published.type, published.ids, published.fields) == (
        APPROVAL_CHANGED, (order["id"],), ()
    )  # fmt: skip
    assert published.data() == {"type": APPROVAL_CHANGED, "ids": [order["id"]]}
    # Another kind's approval is not this page's.
    other = envelope.model_copy(
        update={"payload": {**envelope.payload, "subject_kind": "disposal"}}
    )
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        assert (await routes[0].route(other, session)).publications == []
