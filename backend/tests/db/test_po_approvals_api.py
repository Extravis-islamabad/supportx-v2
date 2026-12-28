"""Purchase order approvals with limits (WP-065 B2; ADR-060). Real Postgres.

The incident world: org A's admin holds every right; the lead and technicians approve. The
coordinator's three money conditions are pinned here:
1. a band matches only in the order's currency: none in it → refused, never converted;
2. after submit an order can't change (edit lock); a changed order is resubmitted as a new round;
3. the band's stages are fixed at submit: changing the limits never re-routes an open round.
Also: routing by total, a real approver approving (never the requester, ADR-060 §5), rejection
→ reopen → resubmit, withdraw cancels the approval, the decided event applied once per round.
"""

import json
import uuid
from typing import Any

import pytest

from app.core.tenancy import TenantContext
from app.modules.procurement.service import po_approvals
from app.modules.work_items import ApprovalSubject, StageSpec, request_approval
from app.shared.events import EventEnvelope
from tests.db import test_incidents_api
from tests.db.test_contracts_api import _grant, _vendor
from tests.db.test_incidents_api import Org, World, field_codes, problem
from tests.db.test_knowledge_api import _match, _new
from tests.db.test_purchase_orders_api import BASE, _act, _raise

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

LIMITS = "/procurement/approval-limits"


def _line(price: str, quantity: int = 1) -> dict[str, Any]:
    return {"kind": "asset", "item_text": "Latitude", "quantity": quantity, "unit_cost": price}


async def _limit(world: World, org: Org, low: str, high: str | None, *approvers: uuid.UUID,
                 currency: str = "USD") -> dict[str, Any]:  # fmt: skip
    made = await world.call(
        "POST", LIMITS, org, org.admin, headers=_new(),
        json={
            "currency": currency, "min_total": low, "max_total": high,
            "stages": [{"approvers": [{"kind": "person", "id": str(a)} for a in approvers]}],
        },
    )  # fmt: skip
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _order(world: World, org: Org, price: str, **body: Any) -> dict[str, Any]:  # noqa: ANN401 - fields
    vendor = await _vendor(world, org, f"Vendor {uuid.uuid4().hex[:8]}")
    made = await _raise(world, org, vendor=vendor, lines=[_line(price)], **body)
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _rows(world: World, org: Org, order: dict[str, Any]) -> list[Any]:
    return await world.sql(
        "SELECT id, approver_id, state, version, round FROM work_item_approvals"
        " WHERE tenant_id = $1 AND subject_kind = 'purchase_order' AND subject_id = $2"
        " ORDER BY round, stage, created_at",
        org.tenant,
        uuid.UUID(order["id"]),
    )


async def _deliver(world: World, org: Org, order: dict[str, Any]) -> None:
    """Run procurement's consumer on every decided event for the order (twice: idempotent)."""
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'work_items.approval.decided' ORDER BY created_at",
        org.tenant,
    )
    for raw in rows:
        envelope = EventEnvelope.model_validate(json.loads(raw["envelope"]))
        if envelope.payload.get("subject_id") != order["id"]:
            continue
        for _ in range(2):
            async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
                await po_approvals.on_decided(envelope, session)


async def _fresh(world: World, org: Org, order: dict[str, Any]) -> dict[str, Any]:
    got = await world.call("GET", f"{BASE}/{order['id']}", org, org.admin)
    return dict(got.json())


async def _decide(
    world: World,
    org: Org,
    user: uuid.UUID,
    row: Any,  # noqa: ANN401 - an asyncpg record
    decision: str,
    **body: Any,  # noqa: ANN401 - JSON
) -> Any:  # noqa: ANN401 - httpx response
    return await world.call(
        "POST", f"/approvals/{row['id']}/decision", org, user,
        json={"decision": decision, **body}, headers=_match(row["version"]),
    )  # fmt: skip


async def test_no_limits_approves_at_once_and_a_band_needs_a_real_approver(world: World) -> None:
    a = world.a
    # Without limits in A, an order is approved at once (as before B2).
    first = await _order(world, a, "10")
    assert (await _act(world, a, first, "submit")).json()["status"] == "approved"
    # A band from 1,000 USD, approved by the lead. The admin raises 5,000 and submits.
    await _limit(world, a, "1000", None, a.lead)
    order = await _order(world, a, "5000")
    submitted = (await _act(world, a, order, "submit")).json()
    assert submitted["status"] == "pending_approval"
    rows = await _rows(world, a, order)
    assert [(r["approver_id"], r["state"]) for r in rows] == [(a.lead, "pending")]
    # A small order, below every band: approved at once (the admins' threshold).
    small = await _order(world, a, "999.99")
    assert (await _act(world, a, small, "submit")).json()["status"] == "approved"
    # The lead approves: the engine's event moves the order (once, whatever the replays).
    assert (await _decide(world, a, a.lead, rows[0], "approve")).status_code == 200
    await _deliver(world, a, order)
    assert (await _fresh(world, a, order))["status"] == "approved"


async def test_the_requester_never_approves_their_own_order(world: World) -> None:
    """ADR-060 §5 through the PO path: the admin named as approver of their own order."""
    a = world.a
    await _limit(world, a, "100", None, a.admin, a.lead)  # the requester among the approvers
    order = await _order(world, a, "500")
    await _act(world, a, order, "submit")
    rows = {r["approver_id"]: r for r in await _rows(world, a, order)}
    assert a.admin not in rows  # money kinds: never a row for the own side
    # Nor can they decide the lead's row for themselves.
    assert (await _decide(world, a, a.admin, rows[a.lead], "approve")).status_code == 403


async def test_the_buyer_who_raises_and_submits_for_someone_else_never_approves(
    world: World,
) -> None:
    """Lane A's #1018 review: the own side is the requester, who raised it and who submits it."""
    a = world.a
    await _limit(world, a, "100", None, a.admin, a.lead)  # the buyer among the approvers
    order = await _order(world, a, "500", requester_id=str(a.requester))
    assert order["requester_id"] == str(a.requester)
    assert (await _act(world, a, order, "submit")).status_code == 200
    rows = {r["approver_id"]: r for r in await _rows(world, a, order)}
    assert a.admin not in rows  # left out at submit
    held = await world.sql(
        "SELECT DISTINCT for_id FROM work_item_approvals WHERE tenant_id = $1 AND subject_id = $2",
        a.tenant,
        uuid.UUID(order["id"]),
    )
    assert [r["for_id"] for r in held] == [a.admin]  # and on the engine's own side
    assert (await _decide(world, a, a.admin, rows[a.lead], "approve")).status_code == 403
    assert (await _decide(world, a, a.lead, rows[a.lead], "approve")).status_code == 200
    await _deliver(world, a, order)
    assert (await _fresh(world, a, order))["status"] == "approved"


async def test_a_stage_only_the_buyer_could_decide_is_refused_at_submit(world: World) -> None:
    a = world.a
    await _limit(world, a, "100", None, a.admin, a.requester)  # only the own side
    order = await _order(world, a, "500", requester_id=str(a.requester))
    refused = await _act(world, a, order, "submit")
    assert problem(refused) == (409, "approval_limits_stage_empty")
    assert (await _fresh(world, a, order))["status"] == "draft"


async def test_whoever_edited_the_draft_never_approves_it(world: World) -> None:
    """The coordinator on #1018: an approver who changed the order's lines is its own side."""
    a = world.a
    await _grant(
        world,
        a.lead,
        ["purchase_orders.view", "purchase_orders.edit", "purchase_orders.view_costs"],
    )
    await _limit(world, a, "100", None, a.lead, a.tech_a)
    order = await _order(world, a, "500")
    line = order["lines"][0]
    edited = await world.call(
        "PATCH", f"{BASE}/{order['id']}/lines/{line['id']}", a, a.lead,
        json={"unit_cost": "450"}, headers=_match(order["version"]),
    )  # fmt: skip
    assert edited.status_code == 200, edited.text
    await _act(world, a, await _fresh(world, a, order), "submit")
    rows = {r["approver_id"] for r in await _rows(world, a, order)}
    assert rows == {a.tech_a}  # the lead edited it: left out


async def test_another_currency_is_refused_never_converted(world: World) -> None:
    """Condition 1: limits in USD only; a PKR order fails closed, labelled, unchanged."""
    a = world.a
    await _limit(world, a, "0", None, a.lead, currency="USD")
    order = await _order(world, a, "5000")
    await world.sql(
        "UPDATE purchase_orders SET currency = 'PKR' WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(order["id"]),
    )
    refused = await _act(world, a, await _fresh(world, a, order), "submit")
    assert problem(refused) == (409, "approval_limits_no_currency")
    assert (await _fresh(world, a, order))["status"] == "draft"


async def test_an_order_can_not_change_after_submit_only_through_draft(world: World) -> None:
    """Condition 2: the edit lock on pending and approved orders, every money field."""
    a = world.a
    await _limit(world, a, "0", None, a.lead)
    order = await _order(world, a, "800")
    pending = (await _act(world, a, order, "submit")).json()
    for status_ in ("pending_approval", "approved"):
        if status_ == "approved":
            await _decide(world, a, a.lead, (await _rows(world, a, order))[0], "approve")
            await _deliver(world, a, order)
            pending = await _fresh(world, a, order)
        assert pending["status"] == status_
        for body in ({"tax_rate": "50"}, {"vendor_id": str(uuid.uuid4())}, {"title": "x"}):
            changed = await world.call(
                "PATCH", f"{BASE}/{order['id']}", a, a.admin, json=body,
                headers=_match(pending["version"]),
            )  # fmt: skip
            assert problem(changed) == (409, "purchase_order_not_editable"), (status_, body)
        line = pending["lines"][0]["id"]
        priced = await world.call(
            "PATCH", f"{BASE}/{order['id']}/lines/{line}", a, a.admin,
            json={"unit_cost": "1", "quantity": 9}, headers=_match(pending["version"]),
        )  # fmt: skip
        assert problem(priced) == (409, "purchase_order_not_editable"), status_


async def test_limits_changed_after_submit_never_reroute_an_open_round(world: World) -> None:
    """Condition 3: the stages were fixed at submit."""
    a = world.a
    band = await _limit(world, a, "0", None, a.lead)
    order = await _order(world, a, "800")
    await _act(world, a, order, "submit")
    changed = await world.call(
        "PATCH", f"{LIMITS}/{band['id']}", a, a.admin,
        json={"stages": [{"approvers": [{"kind": "person", "id": str(a.tech_a)}]}]},
        headers=_match(band["version"]),
    )  # fmt: skip
    assert changed.status_code == 200, changed.text
    rows = await _rows(world, a, order)
    assert [r["approver_id"] for r in rows] == [a.lead]  # unchanged: still the lead
    assert (await _fresh(world, a, order))["status"] == "pending_approval"


async def test_rejected_reopen_resubmit_is_a_new_round_and_withdraw_cancels(world: World) -> None:
    a = world.a
    await _limit(world, a, "0", None, a.lead)
    order = await _order(world, a, "800")
    await _act(world, a, order, "submit")
    first = (await _rows(world, a, order))[0]
    rejected = await _decide(world, a, a.lead, first, "reject", comment="Too expensive")
    assert rejected.status_code == 200, rejected.text
    await _deliver(world, a, order)
    now = await _fresh(world, a, order)
    assert now["status"] == "rejected"
    reopened = (await _act(world, a, now, "reopen")).json()
    assert reopened["status"] == "draft"
    resubmitted = (await _act(world, a, reopened, "submit")).json()
    assert resubmitted["status"] == "pending_approval"
    rounds = {r["round"] for r in await _rows(world, a, order)}
    assert rounds == {1, 2}
    # The old round's late decided event changes nothing now (round 2 is open).
    await _deliver(world, a, order)
    assert (await _fresh(world, a, order))["status"] == "pending_approval"
    # Withdrawn: the open approval ends.
    await _act(world, a, resubmitted, "withdraw")
    states = [r["state"] for r in await _rows(world, a, order) if r["round"] == 2]
    assert states == ["withdrawn"]


async def test_limits_need_the_configure_right_and_never_overlap(world: World) -> None:
    a = world.a
    denied = await world.call("GET", LIMITS, a, a.tech_a)
    assert denied.status_code == 403
    await _limit(world, a, "0", "1000", a.lead, currency="EUR")
    overlap = await world.call(
        "POST", LIMITS, a, a.admin, headers=_new(),
        json={"currency": "EUR", "min_total": "500", "max_total": None,
              "stages": [{"approvers": [{"kind": "person", "id": str(a.lead)}]}]},
    )  # fmt: skip
    assert problem(overlap) == (409, "approval_limit_overlap")
    empty = await world.call(
        "POST", LIMITS, a, a.admin, headers=_new(),
        json={"currency": "EUR", "min_total": "1000", "max_total": "1000",
              "stages": [{"approvers": [{"kind": "person", "id": str(a.lead)}]}]},
    )  # fmt: skip
    assert field_codes(empty) == {"max_total": "approval_limit_range"}


async def test_the_requesters_own_side_attempt_is_audited_once_under_the_po_action(
    world: World,
) -> None:
    """ADR-060 §5: the refusal rolls the decision back; its ONE entry, written after the
    rollback, carries the kind's own action (purchase_order.approval_own_side), outcome refused.

    The PO path never gives the own side a row, so the one way its requester reaches a decision
    is an administrators' row (a stage left to the administrators): opened here through the
    engine for the admin's own order.
    """
    a = world.a
    order = await _order(world, a, "500")
    assert order["requester_id"] == str(a.admin)  # the admin raised it: its own side
    subject = ApprovalSubject(
        kind=po_approvals.KIND,
        id=uuid.UUID(order["id"]),
        title="Laptops",
        display_id="PO-T1",
        requester_id=a.admin,
    )
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        await request_approval(session, a.admin, subject, [StageSpec(())])
    [row] = await _rows(world, a, order)
    assert row["approver_id"] is None  # the administrators': the admin may decide it, by right
    refused = await _decide(world, a, a.admin, row, "approve")
    assert problem(refused) == (403, "approval_own_side")
    # Read after the 403: the entry survived the decision's rollback, once.
    entries = await world.sql(
        "SELECT action, outcome, reason_code, category, module, object_type,"
        " details->>'route_action' AS route, details->>'subject_kind' AS kind,"
        " details->>'subject_id' AS subject FROM audit_entries"
        " WHERE tenant_id = $1 AND object_id = $2 AND outcome <> 'done'",
        a.tenant,
        str(row["id"]),
    )
    assert [tuple(e.values()) for e in entries] == [
        (
            "purchase_order.approval_own_side",
            "refused",
            "approval_own_side",
            "security",
            "procurement",
            "approval",
            "approval.decided",
            "purchase_order",
            order["id"],
        )
    ]
    [still] = await _rows(world, a, order)
    assert still["state"] == "pending"  # never decided, never approved automatically


async def test_the_decided_event_names_the_decider_and_an_old_event_without_it_still_applies(
    world: World,
) -> None:
    """`decided_by` is additive: an event written before it (in the outbox, or replayed) has no
    such field, and procurement's consumer applies it the same, once."""
    a = world.a
    await _limit(world, a, "100", None, a.lead)
    order = await _order(world, a, "500")
    await _act(world, a, order, "submit")
    [row] = await _rows(world, a, order)
    assert (await _decide(world, a, a.lead, row, "approve")).status_code == 200
    [raw] = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'work_items.approval.decided' AND envelope::jsonb->'payload'->>"
        "'subject_id' = $2",
        a.tenant,
        order["id"],
    )
    envelope = json.loads(raw["envelope"])
    assert envelope["payload"]["decided_by"] == str(a.lead)
    del envelope["payload"]["decided_by"]  # as written before the field existed
    old = EventEnvelope.model_validate(envelope)
    for _ in range(2):  # idempotent: a replay changes nothing
        async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
            await po_approvals.on_decided(old, session)
    assert (await _fresh(world, a, order))["status"] == "approved"
