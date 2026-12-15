"""Contracts over HTTP (WP-054 S1; REQ-CON-001..005, 012, 015).

The incident world: org A has an admin (every permission) and technicians (contracts.view and
vendors.view only); org B is there for isolation. Covered items are resolved through a stand-in
resolver here (assets' and the CMDB's real ones are tested by those modules' ref tests).
"""

import json
import uuid
from collections.abc import Iterator, Mapping, Sequence
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import text

from app.core.tenancy import TenantContext
from app.modules.identity_access import subject_for
from app.modules.procurement import CoveredItem
from app.modules.procurement.service import contracts as contract_service
from app.modules.procurement.service.realtime import (
    CHANNELS,
    CONTRACT_CHANGED,
    CONTRACT_KIND,
    ROUTES,
)
from app.shared.events import EventEnvelope
from app.shared.realtime import Channel, ChannelRequest
from tests.db import test_incidents_api
from tests.db.test_incidents_api import Org, World, field_codes, problem
from tests.db.test_knowledge_api import _match, _new

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

BASE = "/procurement/contracts"


@pytest.fixture
def items() -> Iterator[dict[uuid.UUID, CoveredItem]]:
    """A stand-in asset resolver: the IDs in the dict exist, hidden ones are marked hidden."""
    known: dict[uuid.UUID, CoveredItem] = {}

    async def resolve(
        session: object, subject: object, ids: Sequence[uuid.UUID]
    ) -> Mapping[uuid.UUID, CoveredItem]:
        del session, subject
        return {i: known[i] for i in ids if i in known}

    real = contract_service._RESOLVERS.get("asset")  # noqa: SLF001 - swapped for the test
    contract_service.register_item_resolver("asset", resolve)
    yield known
    if real is None:
        contract_service.unregister_item_resolver("asset")
    else:
        contract_service.register_item_resolver("asset", real)


async def _vendor(world: World, org: Org, name: str = "Acme") -> str:
    made = await world.call(
        "POST", "/procurement/vendors", org, org.admin, json={"name": name}, headers=_new()
    )
    assert made.status_code == 201, made.text
    vendor_id: str = made.json()["id"]
    return vendor_id


async def _type(world: World, org: Org, code: str = "warranty") -> str:
    types = await world.call("GET", "/procurement/contract-types", org, org.admin)
    assert types.status_code == 200, types.text
    type_id: str = next(t["id"] for t in types.json() if t["api_name"] == code)
    return type_id


async def _add(
    world: World,
    org: Org,
    *,
    vendor: str,
    type_id: str,
    user: uuid.UUID | None = None,
    **body: Any,  # noqa: ANN401 - the request's other fields
) -> Any:  # noqa: ANN401 - httpx response
    payload = {
        "name": "Laptop warranty",
        "vendor_id": vendor,
        "type_id": type_id,
        "term": "fixed",
        "starts_on": "2027-01-01",
        "ends_on": "2027-12-31",
        **body,
    }
    return await world.call("POST", BASE, org, user or org.admin, json=payload, headers=_new())


async def _act(world: World, org: Org, contract: dict[str, Any], action: str, **kw: Any) -> Any:  # noqa: ANN401 - httpx response, body fields
    user = kw.pop("user", org.admin)
    return await world.call(
        "POST",
        f"{BASE}/{contract['id']}/{action}",
        org,
        user,
        json=kw,
        headers=_match(contract["version"]),
    )


async def test_a_contract_is_added_read_changed_and_numbered_from_one(world: World) -> None:
    a = world.a
    vendor, warranty = await _vendor(world, a), await _type(world, a)
    made = await _add(world, a, vendor=vendor, type_id=warranty, cost="1200.50")
    assert made.status_code == 201, made.text
    contract = made.json()
    assert contract["display_id"] == "CON-1"  # REQ-CON-001 AC3
    assert contract["status"] == "draft"
    assert contract["owner_id"] == str(a.admin)  # the creator by default
    assert contract["currency"] == "USD"  # the tenant's base currency, stored on the row
    assert contract["cost"] == "1200.50"
    got = await world.call("GET", f"{BASE}/{contract['id']}", a, a.tech_a)
    assert got.status_code == 200, got.text
    assert got.headers["ETag"] == '"1"'
    assert {s["action"]: s["reason"] for s in got.json()["actions"]} == {
        "activate": "no_permission",  # a technician reads but may not act
        "cancel": "no_permission",
    }
    # Its references by name, never by ID (rule d): the owner and the vendor.
    names = got.json()["names"]
    assert names[str(a.admin)]["label"]
    assert names[vendor] == {"label": "Acme", "restricted": False, "gone": False}
    listed = await world.call("GET", BASE, a, a.tech_a, params={"view": "all"})
    row = next(c for c in listed.json()["items"] if c["id"] == contract["id"])
    assert row["names"][vendor]["label"] == "Acme"
    changed = await world.call(
        "PATCH",
        f"{BASE}/{contract['id']}",
        a,
        a.admin,
        json={"support_details": "Call 0800 111"},
        headers=_match(contract["version"]),
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["version"] == 2
    stale = await world.call(
        "PATCH",
        f"{BASE}/{contract['id']}",
        a,
        a.admin,
        json={"comments": "late"},
        headers=_match(contract["version"]),
    )
    assert problem(stale) == (409, "version_conflict")


async def test_a_contract_needs_its_fields_and_a_period_that_holds(world: World) -> None:
    a = world.a
    vendor, warranty = await _vendor(world, a), await _type(world, a)
    no_end = await _add(world, a, vendor=vendor, type_id=warranty, ends_on=None)
    assert field_codes(no_end) == {"ends_on": "contract_end_required"}
    backwards = await _add(world, a, vendor=vendor, type_id=warranty, ends_on="2026-06-01")
    assert field_codes(backwards) == {"ends_on": "contract_end_before_start"}
    open_with_end = await _add(world, a, vendor=vendor, type_id=warranty, term="open")
    assert field_codes(open_with_end) == {"ends_on": "contract_open_term_has_end"}
    unknown = await _add(world, a, vendor=str(uuid.uuid4()), type_id=warranty)
    assert field_codes(unknown) == {"vendor_id": "vendor_not_found"}
    stranger = await _add(world, a, vendor=vendor, type_id=warranty, owner_id=str(a.requester))
    assert field_codes(stranger) == {"owner_id": "owner_not_allowed"}  # can't read contracts
    fine = await _add(world, a, vendor=vendor, type_id=warranty, term="open", ends_on=None)
    assert fine.status_code == 201, fine.text


async def test_view_only_cannot_add_change_cancel_or_delete(world: World) -> None:
    """REQ-CON-015 AC1: the API refuses a view-only role's writes."""
    a = world.a
    vendor, warranty = await _vendor(world, a), await _type(world, a)
    assert problem(await _add(world, a, vendor=vendor, type_id=warranty, user=a.tech_a))[0] == 403
    contract = (await _add(world, a, vendor=vendor, type_id=warranty)).json()
    edit = await world.call(
        "PATCH",
        f"{BASE}/{contract['id']}",
        a,
        a.tech_a,
        json={"name": "Mine"},
        headers=_match(contract["version"]),
    )
    assert problem(edit)[0] == 403
    assert problem(await _act(world, a, contract, "cancel", user=a.tech_a))[0] == 403
    trash = await world.call(
        "DELETE", f"{BASE}/{contract['id']}", a, a.tech_a, headers=_match(contract["version"])
    )
    assert problem(trash)[0] == 403
    assert problem(await world.call("GET", f"{BASE}?view=trash", a, a.tech_a))[0] == 403


async def test_activate_then_cancel_with_a_reason_and_a_closed_contract_stays_closed(
    world: World,
) -> None:
    a = world.a
    vendor, warranty = await _vendor(world, a), await _type(world, a)
    contract = (await _add(world, a, vendor=vendor, type_id=warranty)).json()
    active = await _act(world, a, contract, "activate")
    assert active.status_code == 200, active.text
    assert active.json()["status"] == "active"
    again = await _act(world, a, active.json(), "activate")
    assert problem(again) == (409, "contract_action_not_allowed")
    canceled = await _act(world, a, active.json(), "cancel", reason="Vendor went out of business")
    assert canceled.status_code == 200, canceled.text
    assert canceled.json()["status"] == "canceled"
    reasons = await world.sql(
        "SELECT reason FROM field_changes WHERE record_type = 'contract' AND record_id = $1"
        " AND field = 'status' ORDER BY occurred_at",
        uuid.UUID(contract["id"]),
    )
    assert reasons[-1]["reason"] == "Vendor went out of business"
    closed = await world.call(
        "PATCH",
        f"{BASE}/{contract['id']}",
        a,
        a.admin,
        json={"name": "Revived"},
        headers=_match(canceled.json()["version"]),
    )
    assert problem(closed) == (409, "contract_closed")


async def test_an_active_contract_expires_after_its_end_date_automatically(world: World) -> None:
    """REQ-CON-003 AC1: expired the day after its end date, with an automatic history entry."""
    a = world.a
    vendor, warranty = await _vendor(world, a), await _type(world, a)
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        today = await contract_service.tenant_today(session)
    yesterday = today - timedelta(days=1)
    contract = (
        await _add(
            world,
            a,
            vendor=vendor,
            type_id=warranty,
            starts_on=(today - timedelta(days=30)).isoformat(),
            ends_on=yesterday.isoformat(),
        )
    ).json()
    contract = (await _act(world, a, contract, "activate")).json()
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        assert await contract_service.expire_due(session, today) == 1
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        assert await contract_service.expire_due(session, today) == 0  # once only
    got = (await world.call("GET", f"{BASE}/{contract['id']}", a, a.admin)).json()
    assert got["status"] == "expired"
    sources = await world.sql(
        "SELECT source FROM field_changes WHERE record_type = 'contract' AND record_id = $1"
        " AND field = 'status' ORDER BY occurred_at",
        uuid.UUID(contract["id"]),
    )
    assert sources[-1]["source"] == "system"  # automatic
    recent = await world.call("GET", f"{BASE}?view=expired_recently", a, a.admin)
    assert [c["id"] for c in recent.json()["items"]] == [contract["id"]]
    soon = await world.call("GET", f"{BASE}?view=expiring_soon", a, a.admin)
    assert soon.json()["items"] == []


async def test_covered_items_are_added_paged_removed_and_hidden_ones_refused(
    world: World, items: dict[uuid.UUID, CoveredItem]
) -> None:
    a = world.a
    vendor, warranty = await _vendor(world, a), await _type(world, a)
    contract = (await _add(world, a, vendor=vendor, type_id=warranty)).json()
    laptops = [uuid.uuid4() for _ in range(30)]
    for n, laptop in enumerate(laptops):
        items[laptop] = CoveredItem(laptop, f"AST-{n}", f"Laptop {n}")
    secret = uuid.uuid4()
    items[secret] = CoveredItem(secret, None, None, hidden=True)

    async def change(body: dict[str, Any]) -> Any:  # noqa: ANN401 - httpx response
        nonlocal contract
        done = await world.call(
            "POST",
            f"{BASE}/{contract['id']}/items",
            a,
            a.admin,
            json=body,
            headers=_match(contract["version"]),
        )
        if done.status_code == 200:
            contract = done.json()
        return done

    refused = await change({"kind": "asset", "add": [str(secret)]})
    assert field_codes(refused) == {"add": "record_not_found"}  # never named, never added
    added = await change({"kind": "asset", "add": [str(i) for i in laptops]})
    assert added.status_code == 200, added.text
    first = await world.call("GET", f"{BASE}/{contract['id']}/items?limit=25", a, a.tech_a)
    page = first.json()
    assert len(page["items"]) == 25  # paged, never all at once
    assert page["next_cursor"]
    rest = await world.call(
        "GET", f"{BASE}/{contract['id']}/items?limit=25&cursor={page['next_cursor']}", a, a.tech_a
    )
    assert len(rest.json()["items"]) == 5
    assert rest.json()["next_cursor"] is None
    covering = await world.call(
        "GET", f"{BASE}?covers_kind=asset&covers_id={laptops[0]}", a, a.tech_a
    )
    assert [c["id"] for c in covering.json()["items"]] == [contract["id"]]  # the asset's tab
    # Lane C's #934 review: a reader narrowed by ADR-053 (laptop 1 is hidden from them now) can't
    # uncover it by removing it: refused with a count only, and the count in history doesn't move.
    items[laptops[1]] = CoveredItem(laptops[1], None, None, hidden=True)
    narrowed = await change({"kind": "asset", "remove": [str(laptops[1])]})
    assert field_codes(narrowed) == {"remove": "record_not_found"}
    assert narrowed.json()["errors"][0]["params"] == {"count": 1}
    items[laptops[1]] = CoveredItem(laptops[1], "AST-1", "Laptop 1")
    removed = await change({"kind": "asset", "remove": [str(laptops[0])]})
    assert removed.status_code == 200, removed.text
    history = await world.sql(
        "SELECT field, old_value, new_value FROM field_changes WHERE record_type = 'contract'"
        " AND record_id = $1 AND field = 'covered_assets' ORDER BY occurred_at",
        uuid.UUID(contract["id"]),
    )
    pairs = [(json.loads(h["old_value"]), json.loads(h["new_value"])) for h in history]
    assert pairs == [(0, 30), (30, 29)]


async def test_parents_never_loop_and_a_parent_with_children_stays_out_of_the_trash(
    world: World,
) -> None:
    a = world.a
    vendor, warranty = await _vendor(world, a), await _type(world, a)
    parent = (await _add(world, a, vendor=vendor, type_id=warranty, name="Master")).json()
    child = (
        await _add(world, a, vendor=vendor, type_id=warranty, name="Site", parent_id=parent["id"])
    ).json()
    loop = await world.call(
        "PATCH",
        f"{BASE}/{parent['id']}",
        a,
        a.admin,
        json={"parent_id": child["id"]},
        headers=_match(parent["version"]),
    )
    assert field_codes(loop) == {"parent_id": "contract_parent_loop"}
    refused = await world.call(
        "DELETE", f"{BASE}/{parent['id']}", a, a.admin, headers=_match(parent["version"])
    )
    assert problem(refused) == (409, "contract_has_children")
    gone = await world.call(
        "DELETE", f"{BASE}/{child['id']}", a, a.admin, headers=_match(child["version"])
    )
    assert gone.status_code == 204, gone.text
    trash = await world.call("GET", f"{BASE}?view=trash", a, a.admin)
    assert [c["id"] for c in trash.json()["items"]] == [child["id"]]
    # A trashed contract's channel: only those who may see the trash (lane C's #934 review).
    spec = next(c for c in CHANNELS if c.kind == CONTRACT_KIND)

    async def joins(user: uuid.UUID) -> bool:
        async with world.app.state.db.tenant_session(TenantContext(a.tenant, user_id=user)) as s:
            subject = await subject_for(s, a.tenant, user)
            request = ChannelRequest(
                Channel(a.tenant, CONTRACT_KIND, child["id"]), a.tenant, user, subject, s
            )
            return await spec.authorize(request) is not None

    assert not await joins(a.tech_a)  # contracts.view only
    assert await joins(a.admin)  # contracts.delete
    back = await world.call(
        "POST",
        f"{BASE}/{child['id']}/restore",
        a,
        a.admin,
        json={},
        headers=_match(child["version"] + 1),
    )
    assert back.status_code == 200, back.text
    # A vendor a live contract names is in use (it can't be deleted).
    vendor_row = (await world.call("GET", f"/procurement/vendors/{vendor}", a, a.admin)).json()
    in_use = await world.call(
        "DELETE",
        f"/procurement/vendors/{vendor}",
        a,
        a.admin,
        headers=_match(vendor_row["version"]),
    )
    assert problem(in_use) == (409, "vendor_in_use")


async def test_saves_keep_history_events_audit_and_reach_screens(world: World) -> None:
    a = world.a
    vendor, warranty = await _vendor(world, a), await _type(world, a)
    contract = (await _add(world, a, vendor=vendor, type_id=warranty)).json()
    await _act(world, a, contract, "activate")
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'procurement.contract.changed' ORDER BY created_at",
        a.tenant,
    )
    envelopes = [EventEnvelope.model_validate(json.loads(r["envelope"])) for r in rows]
    # IDs, the status code and field names only (§8.2): never the name or the cost.
    assert all(
        set(e.payload) == {"contract_id", "action", "status", "changed_fields"} for e in envelopes
    )
    assert [e.payload["action"] for e in envelopes] == ["created", "status_changed"]
    audit = await world.sql(
        "SELECT action FROM audit_entries WHERE tenant_id = $1 AND outcome = 'done'"
        " AND action LIKE 'contract.%' ORDER BY occurred_at",
        a.tenant,
    )
    assert [r["action"] for r in audit] == ["contract.created", "contract.status_changed"]
    route = next(r for r in ROUTES if envelopes[-1].event_type in r.event_types)
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        effects = await route.route(envelopes[-1], session)
    names = {p.channel.name for p in effects.publications}
    assert f"t:{a.tenant}:contract:{contract['id']}" in names
    assert all(p.type == CONTRACT_CHANGED for p in effects.publications)
    [own] = [p for p in effects.publications if p.channel.name.endswith(contract["id"])]
    assert own.ids == (contract["id"],)  # the list's messages coalesce, without IDs


TYPES = "/procurement/contract-types"


async def test_admins_keep_types_with_a_colour_and_a_used_type_stays(world: World) -> None:
    """REQ-CON-002: types with a colour (AC1); a type in use is never removed (AC2); a retired
    one is refused for new contracts only; contracts.configure is needed for every change."""
    a = world.a
    types = (await world.call("GET", TYPES, a, a.tech_a)).json()
    warranty = next(t for t in types if t["api_name"] == "warranty")
    assert warranty["colour"] == "green"  # Appendix A's seeds
    assert next(t for t in types if t["api_name"] == "support")["colour"] == "teal"
    body = {"api_name": "hosting", "names": {"en": "Hosting", "ar": "استضافة"}, "colour": "blue"}
    # View only: no change to types.
    refused = await world.call("POST", TYPES, a, a.tech_a, json=body, headers=_new())
    assert problem(refused)[0] == 403
    made = await world.call("POST", TYPES, a, a.admin, json=body, headers=_new())
    assert made.status_code == 201, made.text
    hosting = made.json()
    assert hosting["colour"] == "blue"
    assert hosting["names"] == {"en": "Hosting", "ar": "استضافة"}
    twice = await world.call("POST", TYPES, a, a.admin, json=body, headers=_new())
    assert problem(twice) == (409, "contract_type_exists")
    bad = await world.call(
        "POST", TYPES, a, a.admin, json={**body, "api_name": "x2", "colour": "pink"}, headers=_new()
    )
    assert bad.status_code == 422
    # A built-in keeps its label: its names never change, its colour may.
    renamed = await world.call(
        "PATCH",
        f"{TYPES}/{warranty['id']}",
        a,
        a.admin,
        json={"names": {"en": "Guarantee"}},
        headers=_match(warranty["version"]),
    )
    assert field_codes(renamed) == {"names": "contract_type_built_in"}
    # A contract of the type, then the type retired: kept there, refused for a new contract.
    vendor = await _vendor(world, a, "Hosting Co")
    kept = await _add(world, a, vendor=vendor, type_id=hosting["id"], name="Web hosting")
    assert kept.status_code == 201, kept.text
    retired = await world.call(
        "PATCH",
        f"{TYPES}/{hosting['id']}",
        a,
        a.admin,
        json={"is_active": False, "colour": "teal"},
        headers=_match(hosting["version"]),
    )
    assert retired.status_code == 200, retired.text
    assert retired.json()["is_active"] is False
    assert retired.json()["version"] == hosting["version"] + 1
    again = await world.call("GET", f"{BASE}/{kept.json()['id']}", a, a.admin)
    assert again.json()["type_id"] == hosting["id"]
    fresh = await _add(world, a, vendor=vendor, type_id=hosting["id"], name="More hosting")
    assert field_codes(fresh).get("type_id") == "contract_type_inactive"
    # In use: never removed (AC2), even retired; a built-in neither; an unused own type is.
    used = await world.call(
        "DELETE", f"{TYPES}/{hosting['id']}", a, a.admin, headers=_match(retired.json()["version"])
    )
    assert problem(used) == (409, "contract_type_in_use")
    builtin = await world.call(
        "DELETE", f"{TYPES}/{warranty['id']}", a, a.admin, headers=_match(warranty["version"])
    )
    assert problem(builtin) == (409, "contract_type_built_in")
    spare = await world.call(
        "POST",
        TYPES,
        a,
        a.admin,
        json={"api_name": "spare_parts", "names": {"en": "Spare parts"}},
        headers=_new(),
    )
    assert spare.status_code == 201, spare.text
    gone = await world.call(
        "DELETE", f"{TYPES}/{spare.json()['id']}", a, a.admin, headers=_match(1)
    )
    assert gone.status_code == 204, gone.text
    after = (await world.call("GET", TYPES, a, a.admin)).json()
    assert "spare_parts" not in {t["api_name"] for t in after}
    # Audited, and the screens hear of it.
    audits = await world.sql(
        "SELECT action FROM audit_entries WHERE tenant_id = $1 AND action LIKE 'contract_type.%'",
        a.tenant,
    )
    assert {r["action"] for r in audits} >= {
        "contract_type.created",
        "contract_type.updated",
        "contract_type.deleted",
    }
    events = await world.sql(
        "SELECT 1 FROM outbox_events WHERE tenant_id = $1 AND event_type = $2",
        a.tenant,
        "procurement.contract_type.changed",
    )
    assert events


async def test_view_only_cannot_change_or_remove_a_type_and_a_trashed_use_still_counts(
    world: World,
) -> None:
    """Lane C's #934 review: PATCH and DELETE of a type need contracts.configure too, and a type
    whose only contract is in the trash is still in use (the trash can be restored)."""
    a = world.a
    made = await world.call(
        "POST",
        TYPES,
        a,
        a.admin,
        json={"api_name": "colocation", "names": {"en": "Colocation"}},
        headers=_new(),
    )
    assert made.status_code == 201, made.text
    kind = made.json()
    changed = await world.call(
        "PATCH",
        f"{TYPES}/{kind['id']}",
        a,
        a.tech_a,
        json={"colour": "red"},
        headers=_match(kind["version"]),
    )
    assert problem(changed)[0] == 403
    removed = await world.call(
        "DELETE", f"{TYPES}/{kind['id']}", a, a.tech_a, headers=_match(kind["version"])
    )
    assert problem(removed)[0] == 403
    vendor = await _vendor(world, a, "Colo Co")
    contract = (await _add(world, a, vendor=vendor, type_id=kind["id"], name="Rack space")).json()
    trashed = await world.call(
        "DELETE", f"{BASE}/{contract['id']}", a, a.admin, headers=_match(contract["version"])
    )
    assert trashed.status_code == 204, trashed.text
    used = await world.call(
        "DELETE", f"{TYPES}/{kind['id']}", a, a.admin, headers=_match(kind["version"])
    )
    assert problem(used) == (409, "contract_type_in_use")


async def test_a_contracts_cost_needs_its_own_right(world: World) -> None:
    """D-164 item 1 (the coordinator, #934): `contracts.view_costs` is the one right for a
    contract's money. Without it the cost is absent on read (never null or 0), refused on write
    (403) and never filtered or sorted on; with it, it shows."""
    a = world.a
    vendor, warranty = await _vendor(world, a), await _type(world, a)
    made = await _add(world, a, vendor=vendor, type_id=warranty, cost="1250.50")
    assert made.status_code == 201, made.text
    contract = made.json()
    assert contract["cost"] == "1250.50"  # the admin holds every right
    # A technician sees contracts (its default) but not their cost.
    one = await world.call("GET", f"{BASE}/{contract['id']}", a, a.tech_a)
    assert one.status_code == 200, one.text
    assert "cost" not in one.json()
    listed = await world.call("GET", BASE, a, a.tech_a)
    assert listed.status_code == 200, listed.text
    assert all("cost" not in item for item in listed.json()["items"])
    # Not even through the list: no sort or filter on cost.
    for params in ({"sort": "cost"}, {"filter": '{"field": "cost", "op": "gt", "value": 1000}'}):
        probed = await world.call("GET", BASE, a, a.tech_a, params=params)
        assert probed.status_code in {400, 422}, (params, probed.text)
    # Someone who may add and change contracts, without the cost right: a cost is refused.
    await _grant(world, a.tech_a, ["contracts.create", "contracts.edit"])
    refused = await _add(
        world, a, vendor=vendor, type_id=warranty, user=a.tech_a, cost="99", name="Mine"
    )
    assert problem(refused)[0] == 403
    allowed = await _add(world, a, vendor=vendor, type_id=warranty, user=a.tech_a, name="Mine")
    assert allowed.status_code == 201, allowed.text
    assert "cost" not in allowed.json()
    changed = await world.call(
        "PATCH",
        f"{BASE}/{contract['id']}",
        a,
        a.tech_a,
        json={"cost": "1"},
        headers=_match(contract["version"]),
    )
    assert problem(changed)[0] == 403
    kept = await world.call("GET", f"{BASE}/{contract['id']}", a, a.admin)
    assert kept.json()["cost"] == "1250.50"  # unchanged
    # Given the right, it shows.
    await _grant(world, a.tech_a, ["contracts.view_costs"])
    seen = await world.call("GET", f"{BASE}/{contract['id']}", a, a.tech_a)
    assert seen.json()["cost"] == "1250.50"


async def _grant(world: World, user: uuid.UUID, permissions: list[str]) -> None:
    created = await world.call(
        "POST", "/roles", world.a, world.a.admin,
        json={
            "name": f"Contracts {uuid.uuid4().hex[:6]}",
            "permissions": [{"permission": p, "scope": "all"} for p in permissions],
        },
    )  # fmt: skip
    assert created.status_code == 201, created.text
    assigned = await world.call(
        "PUT", f"/users/{user}/roles/{created.json()['id']}", world.a, world.a.admin
    )
    assert assigned.status_code in {200, 204}, assigned.text


async def test_contracts_are_isolated_by_rls(world: World) -> None:
    a, b = world.a, world.b
    vendor, warranty = await _vendor(world, a), await _type(world, a)
    contract = (await _add(world, a, vendor=vendor, type_id=warranty)).json()
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        for table in ("contracts", "contract_items", "contract_types"):
            assert await session.scalar(text(f"SELECT count(*) FROM {table}")) == 0  # noqa: S608 - fixed names
        assert (await session.execute(text("UPDATE contracts SET name = 'x'"))).rowcount == 0
    assert problem(await world.call("GET", f"{BASE}/{contract['id']}", b, b.admin)) == (
        404,
        "contract_not_found",
    )
    # B can't point its contract at A's vendor (a same-tenant foreign key, and not found).
    b_type = await _type(world, b)
    stolen = await _add(world, b, vendor=vendor, type_id=b_type)
    assert field_codes(stolen) == {"vendor_id": "vendor_not_found"}
    assert (await _add(world, b, vendor=await _vendor(world, b), type_id=b_type)).json()[
        "display_id"
    ] == "CON-1"  # B's own counter
