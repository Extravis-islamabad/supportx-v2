"""A merge moves the duplicate's open loan and bookings to the asset kept (REQ-AST-052, R1).

No migration. The duplicate's open loan and live bookings (booked, not yet ended) move in the
merge's transaction, with history, outbox events and the borrower's channel; the survivor goes in
use, held by the borrower. Refused with nothing changed when the survivor is lent too, or when
something would be double-booked. Returned loans and past or cancelled bookings stay behind.

The incident world: org A's admin holds everything; requesters have no asset permission.
"""

import json
import uuid
from datetime import datetime
from typing import Any

import pytest

from app.core.tenancy import TenantContext
from app.modules.assets.service import merge
from app.modules.assets.service.realtime import (
    ASSET_CHANGED,
    BOOKINGS_CHANGED,
    LOANS_CHANGED,
    MINE_CHANGED,
    ROUTES,
)
from app.modules.identity_access import subject_for
from app.shared.events import EventEnvelope
from app.shared.realtime import Channel, broadcast, personal, record
from tests.db import test_incidents_api
from tests.db.test_asset_bookings_api import _book, _day, _projector
from tests.db.test_asset_bulk_merge_import_api import _asset as _org_asset
from tests.db.test_asset_bulk_merge_import_api import _fresh, _merge
from tests.db.test_asset_holders_api import _hold
from tests.db.test_asset_loans_api import _loan
from tests.db.test_asset_moves_api import _states
from tests.db.test_incidents_api import Org, World, problem

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

BASE = "/assets"


async def _preview(world: World, keep: dict[str, Any], dupe: dict[str, Any]) -> dict[str, Any]:
    a = world.a
    shown = await world.call(
        "GET", f"{BASE}/merge-preview", a, a.admin,
        params={"first": keep["id"], "second": dupe["id"]},
    )  # fmt: skip
    assert shown.status_code == 200, shown.text
    body = dict(shown.json())
    assert body["survivor"]["id"] == keep["id"]  # neither discovered: the order asked for
    return body


async def _both(world: World, keep: dict[str, Any], dupe: dict[str, Any]) -> Any:  # noqa: ANN401 - httpx response
    a = world.a
    return await _merge(
        world, a, a.admin, await _fresh(world, a, keep), await _fresh(world, a, dupe)
    )


async def _audit(world: World, survivor_id: str) -> dict[str, Any]:
    rows = await world.sql(
        "SELECT details FROM audit_entries WHERE tenant_id = $1 AND action = 'asset.merged'"
        " AND object_id = $2",
        world.a.tenant,
        survivor_id,
    )
    assert len(rows) == 1
    details = rows[0]["details"]
    return dict(json.loads(details) if isinstance(details, str) else details)


async def _outbox(world: World, event_type: str, aggregate_id: str) -> list[dict[str, Any]]:
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1 AND event_type = $2"
        " AND aggregate_id = $3",
        world.a.tenant,
        event_type,
        aggregate_id,
    )
    return [
        json.loads(r["envelope"]) if isinstance(r["envelope"], str) else r["envelope"] for r in rows
    ]


async def _published(
    world: World, envelope: dict[str, Any]
) -> set[tuple[Channel, str, tuple[str, ...]]]:
    parsed = EventEnvelope.model_validate(envelope)
    route = next(r for r in ROUTES if parsed.event_type in r.event_types)
    async with world.app.state.db.tenant_session(TenantContext(world.a.tenant)) as session:
        effects = await route.route(parsed, session)
    return {(p.channel, p.type, tuple(p.ids)) for p in effects.publications}


async def _merges(world: World, dupe: dict[str, Any]) -> int:
    rows = await world.sql(
        "SELECT count(*) AS n FROM asset_merges WHERE tenant_id = $1 AND merged_id = $2",
        world.a.tenant,
        uuid.UUID(dupe["id"]),
    )
    return int(rows[0]["n"])


async def test_an_open_loan_moves_and_the_borrower_holds_the_survivor(world: World) -> None:
    a = world.a
    states = await _states(world, a)
    keep = await _projector(world, "Merge keep loan")
    dupe = await _projector(world, "Merge dupe loan")
    made = await _loan(world, [dupe], a.requester)
    assert made.status_code == 201, made.text
    loan = made.json()
    # The preview says it moves, and nothing is in the way.
    shown = await _preview(world, keep, dupe)
    assert (shown["moving"], shown["refusal"]) == ({"loans": 1, "bookings": 0}, None)
    done = await _both(world, keep, dupe)
    assert done.status_code == 201, done.text
    assert (done.json()["moved"]["loans"], done.json()["moved"]["bookings"]) == (1, 0)
    # The loan item now names the survivor; due date and state kept.
    items = await world.sql(
        "SELECT asset_id, returned_at FROM asset_loan_items WHERE tenant_id = $1 AND loan_id = $2",
        a.tenant,
        uuid.UUID(loan["id"]),
    )
    assert [(str(r["asset_id"]), r["returned_at"]) for r in items] == [(keep["id"], None)]
    register = (await world.call("GET", f"{BASE}/loans", a, a.admin)).json()
    moved = next(x for x in register if x["id"] == loan["id"])
    assert (moved["status"], moved["due_at"], moved["outstanding"]) == (
        "open", loan["due_at"], [keep["id"]],
    )  # fmt: skip
    # The borrower's "my assets": the survivor, due back when the loan was; never the duplicate.
    mine = {m["id"]: m for m in (await world.call("GET", f"{BASE}/mine", a, a.requester)).json()}
    assert mine[keep["id"]]["loan_due_at"] == loan["due_at"]
    assert dupe["id"] not in mine
    survivor = await _fresh(world, a, keep)
    assert (survivor["state_id"], survivor["owner_user_id"]) == (states["in_use"], str(a.requester))
    # History on the loan, the moved event through the outbox, live to the borrower.
    lines = await world.sql(
        "SELECT field, new_value FROM field_changes WHERE tenant_id = $1 AND record_type ="
        " 'asset_loan' AND record_id = $2",
        a.tenant,
        uuid.UUID(loan["id"]),
    )
    assert "asset_merged" in {r["field"] for r in lines}
    events = await _outbox(world, "assets.loan.moved", loan["id"])
    assert len(events) == 1
    payload = events[0]["payload"]
    assert (payload["from_asset_id"], payload["to_asset_id"]) == (dupe["id"], keep["id"])
    assert await _published(world, events[0]) == {
        (broadcast(a.tenant), LOANS_CHANGED, (loan["id"],)),
        (personal(a.tenant, a.requester), MINE_CHANGED, (loan["id"],)),
    }
    details = await _audit(world, keep["id"])
    assert (details["loans_moved"], details["bookings_moved"]) == (1, 0)
    # The moved loan comes back as any loan does: the survivor returns to stock.
    back = await world.call(
        "POST", f"{BASE}/loans/{loan['id']}/returns", a, a.admin, json={"asset_ids": [keep["id"]]}
    )
    assert back.status_code == 200, back.text
    assert back.json()["status"] == "closed"
    assert (await _fresh(world, a, keep))["state_id"] == states["in_stock"]


async def test_the_duplicate_holds_no_one_after_the_merge_nor_after_a_restore(
    world: World,
) -> None:
    """Its holder is cleared as a return clears it, without the automatic move to stock."""
    a = world.a
    states = await _states(world, a)
    keep = await _projector(world, "Merge keep unheld")
    dupe = await _projector(world, "Merge dupe unheld")
    assert (await _loan(world, [dupe], a.requester)).status_code == 201
    assert (await _both(world, keep, dupe)).status_code == 201
    dupe_id = uuid.UUID(dupe["id"])
    rows = await world.sql(
        "SELECT owner_user_id, department_id, state_id, deleted_at FROM assets"
        " WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        dupe_id,
    )
    row = rows[0]
    assert (row["owner_user_id"], row["department_id"]) == (None, None)
    assert str(row["state_id"]) == states["in_use"]  # as the loan left it: no move to stock
    assert row["deleted_at"] is not None
    open_holdings = await world.sql(
        "SELECT count(*) AS n FROM asset_assignments WHERE tenant_id = $1 AND asset_id = $2"
        " AND ended_at IS NULL AND deleted_at IS NULL",
        a.tenant,
        dupe_id,
    )
    assert open_holdings[0]["n"] == 0
    lines = await world.sql(
        "SELECT field, source FROM field_changes WHERE tenant_id = $1 AND record_type = 'asset'"
        " AND record_id = $2 AND field = 'owner_user_id'",
        a.tenant,
        dupe_id,
    )
    assert len(lines) >= 2  # given on the loan, cleared by the merge (its request's source)

    async def mine() -> set[str]:
        found = await world.call("GET", f"{BASE}/mine", a, a.requester)
        assert found.status_code == 200, found.text
        return {m["id"] for m in found.json()}

    assert await mine() == {keep["id"]}
    restored = await world.call(
        "POST", f"{BASE}/{dupe['id']}/restore", a, a.admin, params={"confirm_merged": "true"}
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["owner_user_id"] is None
    assert await mine() == {keep["id"]}  # never a second "held" copy


async def test_live_bookings_move_and_past_or_cancelled_ones_stay(world: World) -> None:
    a = world.a
    keep = await _projector(world, "Merge keep booking")
    dupe = await _projector(world, "Merge dupe booking")
    later = await _book(world, keep, _day(20), _day(20, 17))  # the survivor's own, no clash
    assert later.status_code == 201, later.text
    ahead = [(await _book(world, dupe, _day(d), _day(d, 17))).json() for d in (3, 5)]
    past = (await _book(world, dupe, _day(7), _day(7, 17))).json()
    cancelled = (await _book(world, dupe, _day(9), _day(9, 17))).json()
    await world.sql(
        "UPDATE asset_bookings SET starts_at = now() - interval '2 days',"
        " ends_at = now() - interval '1 day' WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(past["id"]),
    )
    await world.sql(
        "UPDATE asset_bookings SET status = 'cancelled' WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(cancelled["id"]),
    )
    shown = await _preview(world, keep, dupe)
    assert (shown["moving"], shown["refusal"]) == ({"loans": 0, "bookings": 2}, None)
    done = await _both(world, keep, dupe)
    assert done.status_code == 201, done.text
    assert done.json()["moved"]["bookings"] == 2
    rows = await world.sql(
        "SELECT id, asset_id, version FROM asset_bookings WHERE tenant_id = $1 AND id = ANY($2)",
        a.tenant,
        [uuid.UUID(b["id"]) for b in (*ahead, past, cancelled)],
    )
    where = {str(r["id"]): str(r["asset_id"]) for r in rows}
    assert {where[b["id"]] for b in ahead} == {keep["id"]}
    assert (where[past["id"]], where[cancelled["id"]]) == (dupe["id"], dupe["id"])  # history
    listed = (await world.call("GET", f"{BASE}/bookings?asset_id={keep['id']}", a, a.admin)).json()
    assert {b["id"] for b in ahead} <= {b["id"] for b in listed}
    for booking in ahead:
        events = await _outbox(world, "assets.booking.moved", booking["id"])
        assert len(events) == 1
        assert await _published(world, events[0]) == {
            (broadcast(a.tenant), BOOKINGS_CHANGED, (booking["id"],)),
            (record(a.tenant, "asset", uuid.UUID(keep["id"])), ASSET_CHANGED, (keep["id"],)),
            (personal(a.tenant, a.requester), MINE_CHANGED, (booking["id"],)),
        }
        lines = await world.sql(
            "SELECT field FROM field_changes WHERE tenant_id = $1 AND record_type ="
            " 'asset_booking' AND record_id = $2",
            a.tenant,
            uuid.UUID(booking["id"]),
        )
        assert "asset_merged" in {r["field"] for r in lines}
    details = await _audit(world, keep["id"])
    assert (details["loans_moved"], details["bookings_moved"]) == (0, 2)


async def test_a_booking_clash_refuses_the_merge_with_nothing_changed(world: World) -> None:
    a = world.a
    keep = await _projector(world, "Merge keep clash")
    dupe = await _projector(world, "Merge dupe clash")
    theirs = (await _book(world, keep, _day(3), _day(3, 17))).json()
    mine = (await _book(world, dupe, _day(3, 13), _day(3, 15))).json()
    shown = await _preview(world, keep, dupe)
    assert shown["refusal"]["code"] == "asset_merge_booking_clash"
    assert shown["refusal"]["params"]["booking_id"] == theirs["id"]
    before = (await _fresh(world, a, keep), await _fresh(world, a, dupe))
    refused = await _both(world, keep, dupe)
    assert problem(refused) == (409, "asset_merge_booking_clash")
    params = refused.json()["params"]
    assert (params["asset"], params["booking_id"]) == (keep["tag"], theirs["id"])
    # Nothing changed: both assets as they were, the booking on the duplicate, no merge, no event.
    assert (await _fresh(world, a, keep))["version"] == before[0]["version"]
    assert (await _fresh(world, a, dupe))["version"] == before[1]["version"]
    rows = await world.sql(
        "SELECT asset_id FROM asset_bookings WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(mine["id"]),
    )
    assert str(rows[0]["asset_id"]) == dupe["id"]
    assert await _merges(world, dupe) == 0
    assert await _outbox(world, "assets.booking.moved", mine["id"]) == []


async def test_a_moving_loan_over_the_survivors_booking_and_the_other_way_round(
    world: World,
) -> None:
    a = world.a
    # The duplicate is lent for a week; the survivor is booked inside it.
    keep = await _projector(world, "Merge keep lent clash")
    dupe = await _projector(world, "Merge dupe lent clash")
    booked = (await _book(world, keep, _day(2), _day(2, 17))).json()
    assert (await _loan(world, [dupe], a.requester)).status_code == 201
    refused = await _both(world, keep, dupe)
    assert problem(refused) == (409, "asset_merge_booking_clash")
    assert refused.json()["params"]["booking_id"] == booked["id"]
    # The survivor is lent for a week; the duplicate is booked inside it.
    lent = await _projector(world, "Merge keep lent")
    other = await _projector(world, "Merge dupe booked")
    loan = (await _loan(world, [lent], a.requester)).json()
    assert (await _book(world, other, _day(2), _day(2, 17))).status_code == 201
    shown = await _preview(world, lent, other)
    assert shown["refusal"]["code"] == "asset_merge_loan_clash"
    refused = await _both(world, lent, other)
    assert problem(refused) == (409, "asset_merge_loan_clash")
    assert refused.json()["params"]["loan"] == loan["display_id"]
    assert await _merges(world, other) == 0


async def test_the_survivor_lent_too_refuses_the_merge(world: World) -> None:
    a = world.a
    keep = await _projector(world, "Merge keep both lent")
    dupe = await _projector(world, "Merge dupe both lent")
    first = (await _loan(world, [keep], a.requester)).json()
    second = (await _loan(world, [dupe], a.requester2)).json()
    shown = await _preview(world, keep, dupe)
    assert shown["refusal"]["code"] == "asset_merge_both_on_loan"
    refused = await _both(world, keep, dupe)
    assert problem(refused) == (409, "asset_merge_both_on_loan")
    assert refused.json()["params"]["asset"] == keep["tag"]
    assert refused.json()["params"]["merged"] == dupe["tag"]
    rows = await world.sql(
        "SELECT loan_id, asset_id FROM asset_loan_items WHERE tenant_id = $1 AND loan_id = ANY($2)",
        a.tenant,
        [uuid.UUID(first["id"]), uuid.UUID(second["id"])],
    )
    assert {(str(r["loan_id"]), str(r["asset_id"])) for r in rows} == {
        (first["id"], keep["id"]),
        (second["id"], dupe["id"]),
    }
    assert await _merges(world, dupe) == 0


class _Undo(Exception):
    """Raised to roll the merge's transaction back."""


async def _merge_then_undo(world: World, keep: dict[str, Any], dupe: dict[str, Any]) -> None:
    """Merge in one transaction, then roll it all back."""
    a = world.a
    async with world.app.state.db.tenant_session(TenantContext(a.tenant, a.admin)) as session:
        subject = await subject_for(session, a.tenant, a.admin)
        await merge.merge(
            session, subject, uuid.UUID(keep["id"]), uuid.UUID(dupe["id"]),
            survivor_version=keep["version"], merged_version=dupe["version"], choices={},
            source="api",
        )  # fmt: skip
        raise _Undo


async def test_the_moves_and_their_events_are_one_transaction_with_the_merge(
    world: World,
) -> None:
    """The moves and their outbox events share the merge's transaction: rolled back, neither
    is left (the events themselves are checked on a committed merge below)."""
    a = world.a
    keep = await _projector(world, "Merge keep tx")
    dupe = await _projector(world, "Merge dupe tx")
    loan = (await _loan(world, [dupe], a.requester)).json()
    booking = (await _book(world, dupe, _day(30), _day(30, 17))).json()
    keep, dupe = await _fresh(world, a, keep), await _fresh(world, a, dupe)
    with pytest.raises(_Undo):
        await _merge_then_undo(world, keep, dupe)
    assert await _outbox(world, "assets.loan.moved", loan["id"]) == []
    assert await _outbox(world, "assets.booking.moved", booking["id"]) == []
    items = await world.sql(
        "SELECT asset_id FROM asset_loan_items WHERE tenant_id = $1 AND loan_id = $2",
        a.tenant,
        uuid.UUID(loan["id"]),
    )
    assert [str(r["asset_id"]) for r in items] == [dupe["id"]]
    assert await _merges(world, dupe) == 0


async def _other_tenant_hold(world: World, org: Org) -> tuple[dict[str, Any], dict[str, Any]]:
    """Tenant B: a loanable asset with an open loan and one booked ahead (B's own API)."""
    lent = await _org_asset(world, org, "B lent")
    booked = await _org_asset(world, org, "B booked")
    done = await world.call(
        "POST", f"{BASE}/loanable", org, org.admin,
        json={"asset_ids": [lent["id"], booked["id"]], "loanable": True},
    )  # fmt: skip
    assert done.status_code == 200, done.text
    loan = await world.call(
        "POST", f"{BASE}/loans", org, org.admin,
        json={
            "borrower_id": str(org.requester), "asset_ids": [lent["id"]],
            "due_at": _day(7).isoformat(),
        },
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )  # fmt: skip
    assert loan.status_code == 201, loan.text
    booking = await world.call(
        "POST", f"{BASE}/bookings", org, org.admin,
        json={
            "asset_id": booked["id"], "borrower_id": str(org.requester),
            "starts_at": _day(3).isoformat(), "ends_at": _day(3, 17).isoformat(),
        },
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )  # fmt: skip
    assert booking.status_code == 201, booking.text
    return loan.json(), booking.json()


async def test_another_tenants_loans_and_bookings_are_never_touched(world: World) -> None:
    a, b = world.a, world.b
    loan_b, booking_b = await _other_tenant_hold(world, b)
    before = await world.sql(
        "SELECT 'item' AS kind, asset_id, version FROM asset_loan_items"
        " WHERE tenant_id = $1 AND loan_id = $2"
        " UNION ALL SELECT 'booking', asset_id, version FROM asset_bookings"
        " WHERE tenant_id = $1 AND id = $3",
        b.tenant,
        uuid.UUID(loan_b["id"]),
        uuid.UUID(booking_b["id"]),
    )
    keep = await _projector(world, "Merge keep A")
    dupe = await _projector(world, "Merge dupe A")
    assert (await _loan(world, [dupe], a.requester)).status_code == 201
    assert (await _book(world, dupe, _day(10), _day(10, 17))).status_code == 201  # after the loan
    assert (await _both(world, keep, dupe)).status_code == 201
    after = await world.sql(
        "SELECT 'item' AS kind, asset_id, version FROM asset_loan_items"
        " WHERE tenant_id = $1 AND loan_id = $2"
        " UNION ALL SELECT 'booking', asset_id, version FROM asset_bookings"
        " WHERE tenant_id = $1 AND id = $3",
        b.tenant,
        uuid.UUID(loan_b["id"]),
        uuid.UUID(booking_b["id"]),
    )
    assert [tuple(r) for r in after] == [tuple(r) for r in before]
    # Tenant A's merge never sees B's asset: a merge across tenants is not found (RLS).
    shown = await world.call(
        "GET", f"{BASE}/merge-preview", a, a.admin,
        params={"first": keep["id"], "second": loan_b["outstanding"][0]},
    )  # fmt: skip
    assert problem(shown) == (404, "asset_not_found")


# --- lane A's review: "my assets", acknowledgements, a survivor held by someone else -----------


async def _mine(world: World, user: uuid.UUID) -> list[dict[str, Any]]:
    found = await world.call("GET", f"{BASE}/mine", world.a, user)
    assert found.status_code == 200, found.text
    return list(found.json())


async def _asks_acknowledgement(world: World) -> None:
    """The projectors' type (laptop) asks the holder to acknowledge (seeded on first use)."""
    await world.sql(
        "UPDATE asset_product_types SET ack_required = true WHERE tenant_id = $1"
        " AND api_name = 'laptop'",
        world.a.tenant,
    )


async def _pending_acks(world: World, asset: dict[str, Any]) -> list[dict[str, Any]]:
    rows = await world.sql(
        "SELECT id, status, version, deleted_at, updated_by FROM asset_acknowledgements"
        " WHERE tenant_id = $1 AND asset_id = $2 ORDER BY created_at",
        world.a.tenant,
        uuid.UUID(asset["id"]),
    )
    return [dict(r) for r in rows]


async def test_my_assets_shows_the_survivor_once_with_the_moved_loans_due_and_overdue(
    world: World,
) -> None:
    a = world.a
    keep = await _projector(world, "Mine keep overdue")
    dupe = await _projector(world, "Mine dupe overdue")
    loan = (await _loan(world, [dupe], a.requester)).json()
    # Already past due when merged.
    await world.sql(
        "UPDATE asset_loans SET starts_at = now() - interval '3 days',"
        " due_at = now() - interval '1 hour' WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(loan["id"]),
    )
    due = (
        await world.sql(
            "SELECT due_at FROM asset_loans WHERE tenant_id = $1 AND id = $2",
            a.tenant,
            uuid.UUID(loan["id"]),
        )
    )[0]["due_at"]
    assert (await _both(world, keep, dupe)).status_code == 201
    rows = [m for m in await _mine(world, a.requester) if m["id"] in {keep["id"], dupe["id"]}]
    assert [m["id"] for m in rows] == [keep["id"]]  # once, never the trashed duplicate
    assert datetime.fromisoformat(rows[0]["loan_due_at"]) == due
    assert rows[0]["loan_overdue"] is True
    # The survivor already held by the same borrower: the loan moves, no holder change, one row.
    held = await _projector(world, "Mine keep held")
    given = await _hold(world, await _fresh(world, a, held), "user", a.requester)
    assert given.status_code == 200, given.text
    other = await _projector(world, "Mine dupe held")
    assert (await _loan(world, [other], a.requester)).status_code == 201
    holdings_before = await world.sql(
        "SELECT count(*) AS n FROM asset_assignments WHERE tenant_id = $1 AND asset_id = $2",
        a.tenant,
        uuid.UUID(held["id"]),
    )
    assert (await _both(world, held, other)).status_code == 201
    holdings_after = await world.sql(
        "SELECT count(*) AS n FROM asset_assignments WHERE tenant_id = $1 AND asset_id = $2",
        a.tenant,
        uuid.UUID(held["id"]),
    )
    assert holdings_after[0]["n"] == holdings_before[0]["n"]  # no new holding
    ids = [m["id"] for m in await _mine(world, a.requester)]
    assert ids.count(held["id"]) == 1
    assert other["id"] not in ids
    row = next(m for m in await _mine(world, a.requester) if m["id"] == held["id"])
    assert row["loan_due_at"] is not None


async def test_the_duplicates_pending_acknowledgement_is_withdrawn(world: World) -> None:
    a = world.a
    keep = await _projector(world, "Ack keep")
    dupe = await _projector(world, "Ack dupe")
    await _asks_acknowledgement(world)  # the type exists once the first asset is made
    assert (await _loan(world, [dupe], a.requester)).status_code == 201
    before = await _pending_acks(world, dupe)
    assert [(x["status"], x["deleted_at"]) for x in before] == [("pending", None)]
    assert (await _both(world, keep, dupe)).status_code == 201
    after = await _pending_acks(world, dupe)
    assert len(after) == 1
    gone = after[0]
    assert gone["id"] == before[0]["id"]
    assert gone["status"] == "pending"  # withdrawn, never answered: soft-deleted
    assert gone["deleted_at"] is not None
    assert gone["version"] == before[0]["version"] + 1
    assert gone["updated_by"] == a.admin
    rows = await _mine(world, a.requester)
    assert dupe["id"] not in {m["id"] for m in rows}
    # The survivor's new holding asks on its own.
    survivor = next(m for m in rows if m["id"] == keep["id"])
    assert survivor["acknowledgement"]["status"] == "pending"
    assert survivor["acknowledgement"]["id"] != str(gone["id"])


async def test_a_duplicate_held_without_a_loan_is_cleared_and_its_question_withdrawn(
    world: World,
) -> None:
    """Lane A's #755 review: the holder and the pending question go even with no loan, so a
    restore never brings back a held copy or its question."""
    a = world.a
    keep = await _projector(world, "Held-only keep")
    dupe = await _projector(world, "Held-only dupe")
    await _asks_acknowledgement(world)  # the type exists once the first asset is made
    given = await _hold(world, await _fresh(world, a, dupe), "user", a.requester)
    assert given.status_code == 200, given.text
    before = await _pending_acks(world, dupe)
    assert [(x["status"], x["deleted_at"]) for x in before] == [("pending", None)]
    assert (await _both(world, keep, dupe)).status_code == 201
    after = await _pending_acks(world, dupe)
    assert [x["deleted_at"] is not None for x in after] == [True]
    rows = await world.sql(
        "SELECT owner_user_id FROM assets WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(dupe["id"]),
    )
    assert [r["owner_user_id"] for r in rows] == [None]
    assert dupe["id"] not in {m["id"] for m in await _mine(world, a.requester)}


async def test_a_survivor_held_by_someone_else_refuses_the_merge(world: World) -> None:
    a = world.a
    keep = await _projector(world, "Held keep")
    given = await _hold(world, await _fresh(world, a, keep), "user", a.requester2)
    assert given.status_code == 200, given.text
    dupe = await _projector(world, "Held dupe")
    loan = (await _loan(world, [dupe], a.requester)).json()
    shown = await _preview(world, keep, dupe)
    assert shown["refusal"] == {
        "code": "asset_merge_survivor_held",
        "params": {"asset": keep["tag"], "holder_kind": "user"},
    }
    before = (await _fresh(world, a, keep), await _fresh(world, a, dupe))
    refused = await _both(world, keep, dupe)
    assert problem(refused) == (409, "asset_merge_survivor_held")
    assert refused.json()["params"] == {"asset": keep["tag"], "holder_kind": "user"}
    now = (await _fresh(world, a, keep), await _fresh(world, a, dupe))
    assert [x["version"] for x in now] == [x["version"] for x in before]
    assert now[0]["owner_user_id"] == str(a.requester2)  # never taken from them
    items = await world.sql(
        "SELECT asset_id FROM asset_loan_items WHERE tenant_id = $1 AND loan_id = $2",
        a.tenant,
        uuid.UUID(loan["id"]),
    )
    assert [str(r["asset_id"]) for r in items] == [dupe["id"]]
    assert await _merges(world, dupe) == 0


async def test_the_merge_tells_the_borrower_live_and_both_histories_name_it(
    world: World,
) -> None:
    a = world.a
    keep = await _projector(world, "Live keep")
    dupe = await _projector(world, "Live dupe")
    await _asks_acknowledgement(world)  # the type exists once the first asset is made
    loan = (await _loan(world, [dupe], a.requester)).json()
    booking = (await _book(world, dupe, _day(10), _day(10, 17))).json()  # after the loan
    ack = (await _pending_acks(world, dupe))[0]
    assert (await _both(world, keep, dupe)).status_code == 201
    mine_channel = personal(a.tenant, a.requester)
    loan_moved = await _outbox(world, "assets.loan.moved", loan["id"])
    assert len(loan_moved) == 1
    assert loan_moved[0]["payload"]["borrower_id"] == str(a.requester)
    booking_moved = await _outbox(world, "assets.booking.moved", booking["id"])
    assert len(booking_moved) == 1
    withdrawn = [
        e
        for e in await _outbox(world, "assets.acknowledgement.changed", str(ack["id"]))
        if e["aggregate_version"] == ack["version"] + 1
    ]
    assert len(withdrawn) == 1
    for envelope in (loan_moved[0], booking_moved[0], withdrawn[0]):
        told = await _published(world, envelope)
        assert any(c == mine_channel and t == MINE_CHANGED for c, t, _ in told), envelope
    # History on both assets names the merge: the other asset, as the holder change's reason.
    kept = await world.sql(
        "SELECT field, reason FROM field_changes WHERE tenant_id = $1 AND record_type = 'asset'"
        " AND record_id = $2",
        a.tenant,
        uuid.UUID(keep["id"]),
    )
    assert ("owner_user_id", dupe["tag"]) in {(r["field"], r["reason"]) for r in kept}
    assert "merged_from" in {r["field"] for r in kept}
    gone = await world.sql(
        "SELECT field, reason FROM field_changes WHERE tenant_id = $1 AND record_type = 'asset'"
        " AND record_id = $2",
        a.tenant,
        uuid.UUID(dupe["id"]),
    )
    assert ("owner_user_id", keep["tag"]) in {(r["field"], r["reason"]) for r in gone}
    assert "merged_into" in {r["field"] for r in gone}
