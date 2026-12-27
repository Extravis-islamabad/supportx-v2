"""Disposal approval (WP-065 B9; D-232, REQ-AST-064; migration 0299). Real Postgres.

The incident world: org A's admin holds every right; the lead (incidents.* only) and the
technicians approve. The seeded type tree has `computer` → `laptop`; `furniture` is unrelated.
Pinned here: the setting off is today's one step exactly; on (all, or a type's subtree) every path
into a disposed state is refused without an approved request (lane A's item 3); the requester
never approves, directly or through a group, and a sole approver who is the requester routes to
the administrators (D-223); approved → disposed with the approved values, locked, and the final
approver (Q2 (a)); rejected leaves the asset as it was, in its history; withdraw; the guards at
request and at completion; one approval covers the components; void on another disposal, a trash
or a restore; RLS; the outbox in the same transaction.
"""

import json
import uuid
from typing import Any

import pytest
from sqlalchemy import text

from app.core.tenancy import TenantContext
from app.modules.assets import register_disposal_guard, unregister_disposal_guard
from app.modules.assets.service import disposal_requests
from app.modules.assets.service.bulk_jobs import run_asset_bulk_jobs
from app.shared.events import EventEnvelope
from tests.db import test_incidents_api
from tests.db.test_asset_bulk_merge_import_api import _bulk, _run
from tests.db.test_asset_moves_api import _move, _states
from tests.db.test_assets_api import _add, _product, _types, asset_manager
from tests.db.test_incidents_api import Org, World, field_codes, problem
from tests.db.test_knowledge_api import _match, _new

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

BASE = "/assets"
SETTINGS = "/assets/settings/disposal-approval"
RECORD = {"disposed_on": "2026-11-01", "method": "recycling", "reason": "End of life"}


# --- helpers ----------------------------------------------------------------------------------


def _stage(
    *people: uuid.UUID, groups: tuple[uuid.UUID, ...] = (), rule: str = "any"
) -> dict[str, Any]:
    return {"people": [str(p) for p in people], "groups": [str(g) for g in groups], "rule": rule}


async def _setting(world: World, org: Org, **body: Any) -> dict[str, Any]:  # noqa: ANN401 - JSON
    got = await world.call("GET", SETTINGS, org, org.admin)
    assert got.status_code == 200, got.text
    saved = await world.call(
        "PATCH", SETTINGS, org, org.admin, json=body, headers=_match(got.json()["version"])
    )
    assert saved.status_code == 200, saved.text
    return dict(saved.json())


async def _retired(
    world: World,
    name: str,
    api_name: str = "laptop",
    **values: Any,  # noqa: ANN401 - JSON
) -> dict[str, Any]:
    """A new asset moved to retired: the seeded life cycle reaches disposed only from there."""
    a = world.a
    states = await _states(world, a)
    product = await _product(world, a, api_name, f"{name} {uuid.uuid4().hex[:6]}")
    made = await _add(world, a, {"name": name, "product_id": product, **values})
    assert made.status_code == 201, made.text
    moved = await _move(world, a, made.json(), states["retired"], "Worn out")
    assert moved.status_code == 200, moved.text
    return dict(moved.json())


async def _fresh(world: World, asset: dict[str, Any]) -> dict[str, Any]:
    found = await world.call("GET", f"{BASE}/{asset['id']}", world.a, world.a.admin)
    assert found.status_code == 200, found.text
    return dict(found.json())


async def _dispose(world: World, asset: dict[str, Any], body: dict[str, Any]) -> Any:  # noqa: ANN401 - httpx response
    a = world.a
    return await world.call(
        "POST", f"{BASE}/{asset['id']}/dispose", a, a.admin, json=body,
        headers=_match(asset["version"]),
    )  # fmt: skip


async def _raise(
    world: World,
    asset: dict[str, Any],
    user: uuid.UUID | None = None,
    **body: Any,  # noqa: ANN401 - JSON
) -> Any:  # noqa: ANN401 - httpx response
    a = world.a
    return await world.call(
        "POST", f"{BASE}/{asset['id']}/disposal-requests", a, user or a.admin,
        json={**RECORD, **body}, headers=_new(),
    )  # fmt: skip


async def _card(
    world: World, asset: dict[str, Any], user: uuid.UUID | None = None
) -> dict[str, Any]:
    a = world.a
    got = await world.call("GET", f"{BASE}/{asset['id']}/disposal-request", a, user or a.admin)
    assert got.status_code == 200, got.text
    return dict(got.json())


async def _step(world: World, asset: dict[str, Any], request: dict[str, Any], action: str) -> Any:  # noqa: ANN401 - httpx response
    a = world.a
    return await world.call(
        "POST", f"{BASE}/{asset['id']}/disposal-requests/{request['id']}/{action}", a, a.admin,
        headers=_match(request["version"]),
    )  # fmt: skip


async def _rows(world: World, request: dict[str, Any]) -> list[Any]:
    return await world.sql(
        "SELECT id, approver_id, state, version, round, route_reason FROM work_item_approvals"
        " WHERE tenant_id = $1 AND subject_kind = 'asset_disposal' AND subject_id = $2"
        " ORDER BY round, stage, created_at",
        world.a.tenant,
        uuid.UUID(request["id"]),
    )


async def _decide(
    world: World,
    user: uuid.UUID,
    row: Any,  # noqa: ANN401 - an asyncpg record
    decision: str,
    **body: Any,  # noqa: ANN401 - JSON
) -> Any:  # noqa: ANN401 - httpx response
    return await world.call(
        "POST", f"/approvals/{row['id']}/decision", world.a, user,
        json={"decision": decision, **body}, headers=_match(row["version"]),
    )  # fmt: skip


async def _deliver(world: World, request: dict[str, Any]) -> None:
    """Run the assets consumer on every decided event for the request (twice: idempotent)."""
    a = world.a
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'work_items.approval.decided' ORDER BY created_at",
        a.tenant,
    )
    for raw in rows:
        envelope = EventEnvelope.model_validate(json.loads(raw["envelope"]))
        if envelope.payload.get("subject_id") != request["id"]:
            continue
        for _ in range(2):
            async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
                await disposal_requests.on_decided(envelope, session)


async def _approved(world: World, asset: dict[str, Any], approver: uuid.UUID) -> dict[str, Any]:
    """Raise as the admin, approve as `approver`, deliver: the card's request, approved."""
    raised = await _raise(world, asset)
    assert raised.status_code == 201, raised.text
    (row,) = await _rows(world, raised.json())
    assert (await _decide(world, approver, row, "approve")).status_code == 200
    await _deliver(world, raised.json())
    request = (await _card(world, asset))["request"]
    assert request["status"] == "approved", request
    return dict(request)


async def _events(world: World, event_type: str) -> list[dict[str, Any]]:
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1 AND event_type = $2"
        " ORDER BY created_at",
        world.a.tenant,
        event_type,
    )
    return [json.loads(r["envelope"]) for r in rows]


# --- the setting -------------------------------------------------------------------------------


async def test_the_card_says_whether_approval_is_needed_before_any_request(world: World) -> None:
    """The page reads it before the first click (the screens' gap 1): no request is a 200 with
    `request` None, never a 404, and `approval_required` follows the setting."""
    a = world.a
    asset = await _retired(world, "No request yet")
    card = await _card(world, asset)
    assert card["request"] is None
    assert card["approval_required"] is False
    assert card["stages"] == []
    await _setting(world, a, mode="all", stages=[_stage(a.lead)])
    card = await _card(world, asset)
    assert card["request"] is None
    assert card["approval_required"] is True


async def test_the_setting_is_off_by_default_and_off_is_today_s_one_step(world: World) -> None:
    a = world.a
    got = await world.call("GET", SETTINGS, a, a.admin)
    assert got.status_code == 200, got.text
    assert (got.json()["mode"], got.json()["stages"], got.json()["product_type_ids"]) == (
        "off", [], [],
    )  # fmt: skip
    asset = await _retired(world, "Off")
    # Nothing to request while the setting is off.
    assert problem(await _raise(world, asset)) == (409, "asset_disposal_approval_not_required")
    done = await _dispose(world, asset, RECORD)
    assert done.status_code == 200, done.text


async def test_the_setting_is_checked_and_needs_config_assets(world: World) -> None:
    a = world.a
    version = (await world.call("GET", SETTINGS, a, a.admin)).json()["version"]

    async def patch(body: dict[str, Any], user: uuid.UUID | None = None) -> Any:  # noqa: ANN401 - httpx response
        return await world.call(
            "PATCH", SETTINGS, a, user or a.admin, json=body, headers=_match(version)
        )

    assert field_codes(await patch({"mode": "all"})) == {"stages": "asset_disposal_no_stages"}
    assert field_codes(await patch({"mode": "all", "stages": [_stage(a.lead), _stage()]})) == {
        "stages.1": "asset_disposal_stage_no_approvers"
    }
    assert field_codes(await patch({"mode": "product_types", "stages": [_stage(a.lead)]})) == {
        "product_type_ids": "asset_disposal_no_product_types"
    }
    unknown = await patch(
        {
            "mode": "product_types",
            "stages": [_stage(a.lead)],
            "product_type_ids": [str(uuid.uuid4())],
        }
    )
    assert field_codes(unknown) == {"product_type_ids": "invalid_choice"}
    assert problem(await patch({"mode": "all", "stages": [_stage(a.lead)]}, a.tech_a))[0] == 403
    saved = await patch({"mode": "all", "stages": [_stage(a.lead)], "owner_first": True})
    assert saved.status_code == 200, saved.text
    assert saved.json()["version"] == version + 1
    assert problem(await patch({"mode": "off"})) == (409, "version_conflict")  # the old version
    audit = await world.sql(
        "SELECT count(*) AS n FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'asset.settings_changed' AND outcome = 'done'",
        a.tenant,
    )
    assert audit[0]["n"] >= 1


async def test_on_for_one_type_its_child_type_inherits_and_others_dispose_directly(
    world: World,
) -> None:
    a = world.a
    types = await _types(world, a)
    await _setting(
        world, a, mode="product_types", stages=[_stage(a.lead)],
        product_type_ids=[types["computer"]["id"]],
    )  # fmt: skip
    laptop = await _retired(world, "Child type")  # laptop sits under computer
    assert problem(await _dispose(world, laptop, RECORD)) == (409, "asset_disposal_needs_approval")
    desk = await _retired(world, "Unrelated", api_name="furniture")
    assert (await _dispose(world, desk, RECORD)).status_code == 200


# --- the one check: every path into disposed ---------------------------------------------------


async def test_every_path_into_disposed_is_refused_without_an_approved_request(
    world: World,
) -> None:
    a = world.a
    states = await _states(world, a)
    await _setting(world, a, mode="all", stages=[_stage(a.lead)])
    asset = await _retired(world, "Every path", site_id=str(a.s1))
    # The move itself.
    moved = await _move(world, a, asset, states["disposed"], "Gone")
    assert problem(moved) == (409, "asset_disposal_needs_approval")
    # The one-step disposal.
    assert problem(await _dispose(world, asset, RECORD)) == (409, "asset_disposal_needs_approval")
    # A bulk move, right away.
    bulk = await world.call(
        "POST", f"{BASE}/bulk-moves", a, a.admin,
        json={"items": [{"asset_id": asset["id"], "version": asset["version"]}],
              "to_state_id": states["disposed"], "reason": "Gone"},
    )  # fmt: skip
    assert bulk.status_code == 200, bulk.text
    assert [(r["moved"], r["code"]) for r in bulk.json()] == [
        (False, "asset_disposal_needs_approval")
    ]
    # A bulk job's move.
    job = await _bulk(
        world, a, a.admin,
        {"action": "move", "asset_ids": [asset["id"]],
         "changes": {"to_state_id": states["disposed"], "reason": "Gone"}},
    )  # fmt: skip
    assert job.status_code == 202, job.text
    await _run(world, run_asset_bulk_jobs)
    done = (await world.call("GET", f"{BASE}/bulk-jobs/{job.json()['id']}", a, a.admin)).json()
    assert [(r["outcome"], r["code"]) for r in done["results"]] == [
        ("skipped", "asset_disposal_needs_approval")
    ]
    # An audit's state fix.
    audit = (
        await world.call(
            "POST", f"{BASE}/audits", a, a.admin, headers=_new(),
            json={"name": "B9", "kind": "technician", "auditor_ids": [str(a.tech_a)],
                  "site_ids": [str(a.s1)]},
        )
    ).json()  # fmt: skip
    started = await world.call(
        "POST", f"{BASE}/audits/{audit['id']}/start", a, a.admin, headers=_match(audit["version"])
    )
    assert started.status_code == 200, started.text
    scanned = await world.call(
        "POST", f"{BASE}/audits/{audit['id']}/scans", a, a.tech_a, headers=_new(),
        json={"code": asset["tag"], "seen_site_id": str(a.s2)},
    )  # fmt: skip
    assert scanned.status_code == 201, scanned.text
    items = (await world.call("GET", f"{BASE}/audits/{audit['id']}/items", a, a.admin)).json()
    (item,) = [i for i in items if i["asset_id"] == asset["id"]]
    fixed = await world.call(
        "POST", f"{BASE}/audits/{audit['id']}/fixes", a, a.admin, headers=_new(),
        json={"fix": "change_state", "item_ids": [item["id"]], "state_id": states["disposed"]},
    )  # fmt: skip
    assert fixed.json()["outcomes"] == [
        {"item_id": item["id"], "applied": False, "code": "asset_disposal_needs_approval"}
    ]
    # A take-back never picks a disposed state (only in stock or in repair), and a PATCH never
    # sets the state at all.
    patched = await world.call(
        "PATCH", f"{BASE}/{asset['id']}", a, a.admin, json={"state_id": states["disposed"]},
        headers=_match(asset["version"]),
    )  # fmt: skip
    assert patched.status_code == 422, patched.text
    after = await _fresh(world, asset)
    assert after["state_id"] == states["retired"]


async def test_set_holder_never_reaches_a_disposed_state(world: World) -> None:
    """The holder change's picked state is in stock or in repair only (AST-015 AC2)."""
    a = world.a
    states = await _states(world, a)
    await _setting(world, a, mode="all", stages=[_stage(a.lead)])
    product = await _product(world, a, "laptop", f"Held {uuid.uuid4().hex[:6]}")
    asset = (await _add(world, a, {"name": "Held", "product_id": product})).json()
    given = await world.call(
        "PUT", f"{BASE}/{asset['id']}/holder", a, a.admin,
        json={"kind": "user", "id": str(a.requester)}, headers=_match(asset["version"]),
    )  # fmt: skip
    assert given.status_code == 200, given.text
    back = await world.call(
        "POST", f"{BASE}/{asset['id']}/holder/take-back", a, a.admin,
        json={"then_state_id": states["disposed"]}, headers=_match(given.json()["version"]),
    )  # fmt: skip
    assert field_codes(back) == {"then_state_id": "asset_take_back_state_not_allowed"}
    assert (await _fresh(world, asset))["state_id"] != states["disposed"]


# --- request → approve → dispose ---------------------------------------------------------------


async def test_approved_disposes_with_the_locked_values_and_the_final_approver(
    world: World,
) -> None:
    a = world.a
    states = await _states(world, a)
    await _setting(world, a, mode="all", stages=[_stage(a.lead)])
    asset = await _retired(world, "Approved")
    raised = await _raise(world, asset, cost="12.50", currency="USD")
    assert raised.status_code == 201, raised.text
    request = raised.json()
    assert (request["status"], request["round"], request["cost"]) == ("pending", 1, "12.50")
    assert (await _fresh(world, asset))["state_id"] == states["retired"]  # unchanged
    # One open request per asset.
    assert problem(await _raise(world, asset)) == (409, "asset_disposal_request_open")
    # The outbox, in the same transaction: the raised event carries IDs and the status only.
    (raised_event,) = await _events(world, "assets.disposal_request.raised")
    assert raised_event["payload"] == {
        "request_id": request["id"], "asset_id": asset["id"], "status": "pending",
    }  # fmt: skip
    # The lead approves; the engine's event moves the request (once, whatever the replays).
    (row,) = await _rows(world, request)
    assert row["approver_id"] == a.lead
    assert (await _decide(world, a.lead, row, "approve")).status_code == 200
    await _deliver(world, request)
    card = await _card(world, asset)
    assert (card["request"]["status"], card["request"]["decided_by"]) == ("approved", str(a.lead))
    assert [s["state"] for s in card["stages"]] == ["approved"]
    # The approved request is carried out: its values, its approver.
    done = await _step(world, asset, card["request"], "complete")
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "completed"
    after = await _fresh(world, asset)
    assert after["state_id"] == states["disposed"]
    record = (await world.call("GET", f"{BASE}/{asset['id']}/disposal", a, a.admin)).json()
    assert (record["cost"], record["currency"], record["approved_by"], record["reason"]) == (
        "12.50", "USD", str(a.lead), "End of life",
    )  # fmt: skip
    assert done.json()["disposal_id"] == record["id"]
    assert len(await _events(world, "assets.disposal_request.completed")) == 1
    audit = await world.sql(
        "SELECT details FROM audit_entries WHERE tenant_id = $1 AND action = 'asset.disposed'"
        " AND outcome = 'done'",
        a.tenant,
    )
    assert len(audit) == 1


async def test_an_approved_request_still_disposes_after_the_setting_is_turned_off(
    world: World,
) -> None:
    """Lane A's item 4: disposed as approved, and the audit entry says so."""
    a = world.a
    await _setting(world, a, mode="all", stages=[_stage(a.lead)])
    asset = await _retired(world, "Turned off")
    request = await _approved(world, asset, a.lead)
    await _setting(world, a, mode="off")
    done = await _step(world, asset, request, "complete")
    assert done.status_code == 200, done.text
    audit = await world.sql(
        "SELECT details FROM audit_entries WHERE tenant_id = $1 AND action = 'asset.disposed'"
        " AND outcome = 'done'",
        a.tenant,
    )
    details = (
        json.loads(audit[0]["details"])
        if isinstance(audit[0]["details"], str)
        else audit[0]["details"]
    )
    assert details.get("approval_no_longer_required") is True


async def test_a_pending_request_cannot_be_completed(world: World) -> None:
    a = world.a
    await _setting(world, a, mode="all", stages=[_stage(a.lead)])
    asset = await _retired(world, "Too early")
    request = (await _raise(world, asset)).json()
    assert problem(await _step(world, asset, request, "complete")) == (
        409, "asset_disposal_request_not_approved",
    )  # fmt: skip


# --- money: never self-approved ----------------------------------------------------------------


async def test_the_requester_never_approves_their_own_request(world: World) -> None:
    a = world.a
    await _setting(world, a, mode="all", stages=[_stage(a.admin, a.lead)])
    asset = await _retired(world, "Own")
    request = (await _raise(world, asset)).json()  # the admin asks, and is named an approver
    rows = {r["approver_id"]: r for r in await _rows(world, request)}
    assert set(rows) == {a.lead}  # never a row for the own side
    # Nor can they decide the lead's row for themselves.
    assert (await _decide(world, a.admin, rows[a.lead], "approve")).status_code == 403


async def test_the_requester_in_the_approving_group_never_approves(world: World) -> None:
    a = world.a
    await asset_manager(world, a, a.tech_a)  # tech_a manages assets and sits in GA
    await _setting(world, a, mode="all", stages=[_stage(groups=(a.ga,))])
    asset = await _retired(world, "Group")
    raised = await _raise(world, asset, a.tech_a)
    assert raised.status_code == 201, raised.text
    rows = {r["approver_id"] for r in await _rows(world, raised.json())}
    assert rows == {a.tech_c}  # GA without the requester


async def test_a_sole_approver_who_is_the_requester_goes_to_the_administrators(
    world: World,
) -> None:
    a = world.a
    await _setting(world, a, mode="all", stages=[_stage(a.admin)])
    asset = await _retired(world, "Sole")
    raised = await _raise(world, asset)
    assert raised.status_code == 201, raised.text  # never refused, never approved
    (row,) = await _rows(world, raised.json())
    assert (row["approver_id"], row["route_reason"], row["state"]) == (
        None, "self_approval_blocked", "pending",
    )  # fmt: skip
    assert (await _card(world, asset))["request"]["status"] == "pending"


async def test_the_inbox_shows_the_cost_only_with_view_financials(world: World) -> None:
    a = world.a
    await asset_manager(world, a, a.tech_b)  # the asset manager holds assets.view_financials
    await _setting(world, a, mode="all", stages=[_stage(a.lead, a.tech_b, rule="all")])
    asset = await _retired(world, "Costly")
    request = (await _raise(world, asset, cost="99.00", currency="USD")).json()

    async def summary(user: uuid.UUID) -> dict[str, Any]:
        mine = await world.call("GET", "/approvals/subjects/mine", a, user)
        assert mine.status_code == 200, mine.text
        (card,) = [i for i in mine.json()["items"] if i["subject_id"] == request["id"]]
        return dict(card["summary"])

    seen = await summary(a.tech_b)
    assert (seen["amount"], seen["currency"]) == ("99.00", "USD")
    assert seen["console_link"] == f"/assets/{asset['id']}"
    assert [line["key"] for line in seen["lines"]] == [
        "assets.disposal_summary.reason",
        "assets.disposal_summary.method.recycling",
    ]
    hidden = await summary(a.lead)  # no assets.view_financials
    assert (hidden["amount"], hidden["currency"]) == (None, None)


async def test_the_card_blanks_the_cost_without_view_financials(world: World) -> None:
    """Lane A's #1134 note: the card's GET blanks the cost on the server, not only in the UI."""
    a = world.a
    await _setting(world, a, mode="all", stages=[_stage(a.lead)])
    asset = await _retired(world, "Costly card")
    await _raise(world, asset, cost="99.00", currency="USD")
    seen = await _card(world, asset)  # the admin holds every right, view_financials too
    assert (seen["request"]["cost"], seen["request"]["currency"]) == ("99.00", "USD")
    assert seen["request"]["cost_hidden"] is False
    hidden = await _card(world, asset, a.lead)  # assets.view, no assets.view_financials
    assert (hidden["request"]["cost"], hidden["request"]["currency"]) == (None, None)
    assert hidden["request"]["cost_hidden"] is True


# --- rejected, withdrawn ------------------------------------------------------------------------


async def test_rejected_leaves_the_asset_unchanged_with_its_history(world: World) -> None:
    a = world.a
    states = await _states(world, a)
    await _setting(world, a, mode="all", stages=[_stage(a.lead)])
    asset = await _retired(world, "Rejected")
    request = (await _raise(world, asset)).json()
    (row,) = await _rows(world, request)
    assert (await _decide(world, a.lead, row, "reject", comment="Still useful")).status_code == 200
    await _deliver(world, request)
    assert (await _card(world, asset))["request"]["status"] == "rejected"
    after = await _fresh(world, asset)
    assert (after["state_id"], after["version"]) == (states["retired"], asset["version"])
    history = (await world.call("GET", f"{BASE}/{asset['id']}/history", a, a.admin)).json()
    lines = [
        (c["old"], c["new"])
        for item in history["items"]
        for c in item["changes"]
        if c["field"] == "disposal_request"
    ]
    assert ("pending", "rejected") in lines
    assert (None, "pending") in lines
    # A new request may follow; its line runs from the earlier one's status, so the page reads
    # "Disposal requested again" (lane C's #1134 wording).
    assert (await _raise(world, asset)).status_code == 201
    history = (await world.call("GET", f"{BASE}/{asset['id']}/history", a, a.admin)).json()
    lines = [
        (c["old"], c["new"])
        for item in history["items"]
        for c in item["changes"]
        if c["field"] == "disposal_request"
    ]
    assert ("rejected", "pending") in lines


async def test_withdraw_cancels_the_round(world: World) -> None:
    a = world.a
    await _setting(world, a, mode="all", stages=[_stage(a.lead)])
    asset = await _retired(world, "Withdrawn")
    request = (await _raise(world, asset)).json()
    stale = await _step(world, asset, {**request, "version": request["version"] + 1}, "withdraw")
    assert problem(stale) == (409, "version_conflict")
    # A D-157 technician (no assets.manage) never withdraws.
    by_tech = await world.call(
        "POST", f"{BASE}/{asset['id']}/disposal-requests/{request['id']}/withdraw", a, a.tech_a,
        headers=_match(request["version"]),
    )  # fmt: skip
    assert problem(by_tech)[0] == 403
    done = await _step(world, asset, request, "withdraw")
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "withdrawn"
    assert [r["state"] for r in await _rows(world, request)] == ["withdrawn"]
    again = await _step(world, asset, done.json(), "withdraw")
    assert problem(again) == (409, "asset_disposal_request_closed")


async def test_withdrawing_an_approved_request_is_audited(world: World) -> None:
    """Lane A's #1134 note 2: an approved request withdrawn leaves an audit entry, not only the
    asset's history line (an approval of money undone is a privileged action)."""
    a = world.a
    await _setting(world, a, mode="all", stages=[_stage(a.lead)])
    asset = await _retired(world, "Approved then withdrawn")
    request = await _approved(world, asset, a.lead)
    done = await _step(world, asset, request, "withdraw")
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "withdrawn"
    audit = await world.sql(
        "SELECT count(*) AS n FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'asset.disposal_request_withdrawn' AND outcome = 'done'"
        " AND object_id = $2",
        a.tenant,
        asset["id"],
    )
    assert audit[0]["n"] == 1


async def test_a_technician_never_raises_a_request(world: World) -> None:
    a = world.a
    await _setting(world, a, mode="all", stages=[_stage(a.lead)])
    asset = await _retired(world, "Not yours")
    assert problem(await _raise(world, asset, a.tech_a))[0] == 403


# --- guards, components ------------------------------------------------------------------------


async def test_a_guard_holds_the_asset_at_request_and_at_completion(world: World) -> None:
    a = world.a
    await _setting(world, a, mode="all", stages=[_stage(a.lead)])
    asset = await _retired(world, "Guarded")

    async def on_loan(_session: object, asset_id: uuid.UUID) -> str | None:
        return "asset_on_loan" if str(asset_id) == asset["id"] else None

    register_disposal_guard(on_loan)
    try:
        assert problem(await _raise(world, asset)) == (409, "asset_on_loan")
    finally:
        unregister_disposal_guard(on_loan)
    request = await _approved(world, asset, a.lead)
    register_disposal_guard(on_loan)
    try:
        assert problem(await _step(world, asset, request, "complete")) == (409, "asset_on_loan")
    finally:
        unregister_disposal_guard(on_loan)
    assert (await _card(world, asset))["request"]["status"] == "approved"  # still waiting
    assert (await _step(world, asset, request, "complete")).status_code == 200


async def test_one_approval_covers_the_fitted_components(world: World) -> None:
    a = world.a
    states = await _states(world, a)
    await _setting(world, a, mode="all", stages=[_stage(a.lead)])
    rack = await _retired(world, "Rack")
    shelf = await _retired(world, "Shelf")
    fitted = await world.call(
        "PUT", f"{BASE}/{shelf['id']}/holder", a, a.admin,
        json={"kind": "asset", "id": rack["id"]}, headers=_match(shelf["version"]),
    )  # fmt: skip
    assert fitted.status_code == 200, fitted.text
    asked = await _raise(world, rack)
    assert problem(asked) == (409, "asset_has_components")
    raised = await _raise(world, rack, components="dispose")
    assert raised.status_code == 201, raised.text
    (row,) = await _rows(world, raised.json())
    assert (await _decide(world, a.lead, row, "approve")).status_code == 200
    await _deliver(world, raised.json())
    request = (await _card(world, rack))["request"]
    assert (await _step(world, rack, request, "complete")).status_code == 200
    assert (await _fresh(world, rack))["state_id"] == states["disposed"]
    assert (await _fresh(world, shelf))["state_id"] == states["disposed"]


# --- void ---------------------------------------------------------------------------------------


async def test_disposed_another_way_voids_the_open_request(world: World) -> None:
    a = world.a
    await _setting(world, a, mode="all", stages=[_stage(a.lead)])
    asset = await _retired(world, "Other way")
    request = (await _raise(world, asset)).json()
    await _setting(world, a, mode="off")
    assert (await _dispose(world, asset, RECORD)).status_code == 200
    assert (await _card(world, asset))["request"]["status"] == "voided"
    assert [r["state"] for r in await _rows(world, request)] == ["withdrawn"]  # round cancelled
    assert len(await _events(world, "assets.disposal_request.voided")) == 1


async def test_trash_and_restore_void_the_open_request(world: World) -> None:
    a = world.a
    await _setting(world, a, mode="all", stages=[_stage(a.lead)])
    trashed = await _retired(world, "Trashed")
    assert (await _raise(world, trashed)).status_code == 201
    gone = await world.call(
        "DELETE", f"{BASE}/{trashed['id']}", a, a.admin, headers=_match(trashed["version"])
    )
    assert gone.status_code == 204, gone.text
    status = await world.sql(
        "SELECT status FROM asset_disposal_requests WHERE tenant_id = $1 AND asset_id = $2",
        a.tenant,
        uuid.UUID(trashed["id"]),
    )
    assert [r["status"] for r in status] == ["voided"]
    # Trashed another way (as a bulk delete does, outside this hook): the restore voids it.
    restored = await _retired(world, "Restored")
    assert (await _raise(world, restored)).status_code == 201
    await world.sql(
        "UPDATE assets SET deleted_at = now() WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(restored["id"]),
    )
    back = await world.call("POST", f"{BASE}/{restored['id']}/restore", a, a.admin)
    assert back.status_code == 200, back.text
    assert (await _card(world, restored))["request"]["status"] == "voided"


# --- RLS -----------------------------------------------------------------------------------------


async def test_requests_and_listed_types_are_isolated_by_rls(world: World) -> None:
    a, b = world.a, world.b
    types = await _types(world, a)
    await _setting(
        world, a, mode="product_types", stages=[_stage(a.lead)],
        product_type_ids=[types["computer"]["id"]],
    )  # fmt: skip
    asset = await _retired(world, "Only A")
    assert (await _raise(world, asset)).status_code == 201
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        for table in ("asset_disposal_requests", "asset_disposal_approval_types"):
            assert await session.scalar(text(f"SELECT count(*) FROM {table}")) == 0  # noqa: S608 - fixed names
        assert (
            await session.execute(text("UPDATE asset_disposal_requests SET reason = 'x'"))
        ).rowcount == 0
        assert (
            await session.execute(text("DELETE FROM asset_disposal_approval_types"))
        ).rowcount == 0
    # B's admin can't read A's request through the API either.
    seen = await world.call("GET", f"{BASE}/{asset['id']}/disposal-request", b, b.admin)
    assert problem(seen) == (404, "asset_not_found")
    # And B's setting is its own: still off.
    assert (await world.call("GET", SETTINGS, b, b.admin)).json()["mode"] == "off"
