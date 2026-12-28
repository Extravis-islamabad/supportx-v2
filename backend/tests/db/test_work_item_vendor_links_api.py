"""Vendors and contracts linked to tickets (BID-035; the coordinator's conditions, 2026-12-28).

The incident world (tests/db/test_incidents_api.py): org A's admin holds everything; technicians
hold vendors.view and contracts.view by default; the "no rights" person is requester2 given a
custom role with only incidents.view and incidents.edit at `all` (no vendor or contract right).
Vendors and contracts are made through lane B's procurement API; work items only ever see their
IDs and read them through procurement's public interface.
"""

import json
import uuid
from typing import Any
from unittest import mock

import pytest
from sqlalchemy import text

from app.core.tenancy import TenantContext
from app.modules.procurement.service import vendors as vendor_service
from app.modules.work_items.service.realtime import ROUTES as WI_ROUTES
from tests.db import test_incidents_api
from tests.db.test_cmdb_relationships import _given
from tests.db.test_contracts_api import _add as _add_contract
from tests.db.test_contracts_api import _type
from tests.db.test_incidents_api import BASE, World, field_codes
from tests.db.test_knowledge_api import _match
from tests.db.test_portal_incidents_api import PORTAL, report

pytestmark = [pytest.mark.db, pytest.mark.valkey]
world = test_incidents_api.world  # the incident world fixture, reused
VENDORS = "/procurement/vendors"
CONTRACTS = "/procurement/contracts"


def _new() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


async def _vendor(world: World, name: str) -> dict[str, Any]:
    made = await world.call(
        "POST", VENDORS, world.a, world.a.admin, json={"name": name}, headers=_new()
    )
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _contract(world: World, vendor: dict[str, Any], name: str) -> dict[str, Any]:
    made = await _add_contract(
        world, world.a, vendor=vendor["id"], type_id=await _type(world, world.a), name=name
    )
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _link(
    world: World, item: dict[str, Any], kind: str, ids: list[str], user: uuid.UUID
) -> Any:  # noqa: ANN401 - httpx response
    return await world.call(
        "POST",
        f"{BASE}/{item['id']}/{kind}",
        world.a,
        user,
        json={f"{kind[:-1]}_ids": ids},
        headers=_new(),
    )


async def _listed(
    world: World, item: dict[str, Any], kind: str, user: uuid.UUID
) -> list[dict[str, Any]]:
    found = await world.call("GET", f"{BASE}/{item['id']}/{kind}", world.a, user)
    assert found.status_code == 200, found.text
    return list(found.json()["items"])


async def _events(world: World, item: dict[str, Any], event_type: str) -> list[dict[str, Any]]:
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE aggregate_id = $1 AND event_type = $2"
        " ORDER BY id",
        item["id"],
        event_type,
    )
    return [json.loads(r["envelope"])["payload"] for r in rows]


async def test_a_ticket_links_and_unlinks_vendors_and_contracts_with_history_and_events(
    world: World,
) -> None:
    a = world.a
    tag = uuid.uuid4().hex[:6]
    vendor = await _vendor(world, f"Printers Ltd {tag}")
    contract = await _contract(world, vendor, f"Printer support {tag}")
    item = await world.create(a, a.admin)
    linked = await _link(world, item, "vendors", [vendor["id"]], a.tech_a)
    assert linked.status_code == 201, linked.text
    again = await _link(world, item, "vendors", [vendor["id"]], a.tech_a)  # left as it is
    assert [x["vendor_id"] for x in again.json()["items"]] == [vendor["id"]]
    added = await _link(world, item, "contracts", [contract["id"]], a.tech_a)
    assert added.status_code == 201, added.text
    (row,) = added.json()["items"]
    assert (row["display_id"], row["name"], row["gone"], row["restricted"]) == (
        contract["display_id"],
        f"Printer support {tag}",
        False,
        False,
    )
    assert "cost" not in row  # never a contract's cost
    (vrow,) = await _listed(world, item, "vendors", a.admin)
    gone = await world.call(
        "DELETE",
        f"{BASE}/{item['id']}/vendors/{vrow['id']}",
        a,
        a.tech_a,
        headers=_match(vrow["version"]),
    )
    assert gone.status_code == 204, gone.text
    assert await _listed(world, item, "vendors", a.admin) == []
    history = (await world.call("GET", f"{BASE}/{item['id']}/history", a, a.admin)).json()
    lines = [(c["field"], c["old"], c["new"]) for i in history["items"] for c in i["changes"]]
    assert ("vendor", None, f"Printers Ltd {tag}") in lines
    assert ("vendor", f"Printers Ltd {tag}", None) in lines
    assert ("contract", None, f"{contract['display_id']} Printer support {tag}") in lines
    vendor_events = await _events(world, item, "work_items.vendor_link.changed")
    assert [e["change"] for e in vendor_events] == ["added", "removed"]
    assert all(set(e) >= {"work_item_id", "vendor_id"} and "name" not in e for e in vendor_events)
    assert [
        e["change"] for e in await _events(world, item, "work_items.contract_link.changed")
    ] == ["added"]


async def test_an_inactive_vendor_is_not_linked(world: World) -> None:
    a = world.a
    vendor = await _vendor(world, f"Old supplier {uuid.uuid4().hex[:6]}")
    off = await world.call(
        "PATCH",
        f"{VENDORS}/{vendor['id']}",
        a,
        a.admin,
        json={"is_active": False},
        headers=_match(vendor["version"]),
    )
    assert off.status_code == 200, off.text
    item = await world.create(a, a.admin)
    refused = await _link(world, item, "vendors", [vendor["id"]], a.admin)
    assert refused.status_code == 422, refused.text
    assert field_codes(refused) == {"vendor_ids": "vendor_inactive"}


async def test_without_vendor_or_contract_rights_nothing_is_linked_and_names_stay_safe(
    world: World,
) -> None:
    """Condition 1: no vendors.view / contracts.view, no linking; a contract reads restricted."""
    a = world.a
    tag = uuid.uuid4().hex[:6]
    vendor = await _vendor(world, f"Rights vendor {tag}")
    contract = await _contract(world, vendor, f"Rights contract {tag}")
    item = await world.create(a, a.admin)
    assert (await _link(world, item, "contracts", [contract["id"]], a.admin)).status_code == 201
    grants = [("incidents.view", "all"), ("incidents.edit", "all")]
    await _given(world, a, a.requester2, f"Incidents only {tag}", grants)
    nobody = a.requester2  # may edit the incident; holds neither vendors.view nor contracts.view
    for kind, ids in (("vendors", [vendor["id"]]), ("contracts", [contract["id"]])):
        refused = await _link(world, item, kind, ids, nobody)
        assert refused.status_code == 403, refused.text
    (seen,) = await _listed(world, item, "contracts", nobody)
    assert (seen["restricted"], seen["display_id"], seen["name"]) == (True, None, None)


async def test_a_removed_vendor_or_contract_reads_removed_never_an_id(world: World) -> None:
    """Condition 4: soft-deleted on procurement's side, the link stays and says so."""
    a = world.a
    tag = uuid.uuid4().hex[:6]
    vendor = await _vendor(world, f"Gone vendor {tag}")
    contract = await _contract(world, vendor, f"Gone contract {tag}")
    item = await world.create(a, a.admin)
    assert (await _link(world, item, "contracts", [contract["id"]], a.admin)).status_code == 201
    await world.sql(
        "UPDATE contracts SET deleted_at = now() WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(contract["id"]),
    )
    (row,) = await _listed(world, item, "contracts", a.admin)
    assert (row["gone"], row["display_id"], row["name"]) == (True, None, None)
    # A vendor linked to a live ticket can't be trashed (procurement's usage port) ...
    other = await _vendor(world, f"Kept vendor {tag}")
    assert (await _link(world, item, "vendors", [other["id"]], a.admin)).status_code == 201
    refused = await world.call(
        "DELETE", f"{VENDORS}/{other['id']}", a, a.admin, headers=_match(other["version"])
    )
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "vendor_in_use"
    # ... and one removed some other way still reads removed on the ticket, never its ID.
    await world.sql(
        "UPDATE vendors SET deleted_at = now() WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(other["id"]),
    )
    (vrow,) = await _listed(world, item, "vendors", a.admin)
    assert (vrow["gone"], vrow["name"]) == (True, None)


async def test_the_portal_never_shows_linked_vendors_or_contracts(world: World) -> None:
    """Condition 2: not in the portal record, its API, or the requester's realtime channel."""
    a = world.a
    tag = uuid.uuid4().hex[:6]
    vendor = await _vendor(world, f"Portal vendor {tag}")
    made = await report(world, a, a.requester)
    assert made.status_code == 201, made.text
    item = made.json()
    assert (await _link(world, item, "vendors", [vendor["id"]], a.admin)).status_code == 201
    portal = await world.call("GET", f"{PORTAL}/{item['id']}", a, a.requester)
    assert portal.status_code == 200, portal.text
    assert vendor["id"] not in portal.text
    assert f"Portal vendor {tag}" not in portal.text
    staff = await world.call("GET", f"{BASE}/{item['id']}/vendors", a, a.requester)
    assert staff.status_code == 403, staff.text
    route = next(r for r in WI_ROUTES if "work_items.vendor_link.changed" in r.event_types)
    (event,) = await _events(world, item, "work_items.vendor_link.changed")
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE aggregate_id = $1 AND event_type = $2",
        item["id"],
        "work_items.vendor_link.changed",
    )
    from app.shared.events import EventEnvelope  # noqa: PLC0415 - this test only

    envelope = EventEnvelope.model_validate(json.loads(rows[0]["envelope"]))
    # The handler reads no session: the record's staff channel only, never the portal's.
    effects = await route.route(envelope, None)  # type: ignore[arg-type]  # no session needed
    channels = [p.channel for p in effects.publications]
    assert channels
    assert {c.kind for c in channels} == {"wi"}  # never "portal_wi"
    assert event["vendor_id"] == vendor["id"]


async def test_links_are_isolated_by_rls(world: World) -> None:
    a, b = world.a, world.b
    vendor = await _vendor(world, f"RLS vendor {uuid.uuid4().hex[:6]}")
    item = await world.create(a, a.admin)
    assert (await _link(world, item, "vendors", [vendor["id"]], a.admin)).status_code == 201
    # Tenant B's own session (the app role, under RLS): it sees none of A's links.
    database = world.app.state.db
    async with database.tenant_session(TenantContext(b.tenant, b.admin)) as session:
        seen = await session.scalar(text("SELECT count(*) FROM work_item_vendors"))
    assert seen == 0


async def test_vendor_refs_answers_every_id_live_inactive_gone_unknown_and_other_tenants(
    world: World,
) -> None:
    """Lane B's conditions for procurement's new read (rule 8)."""
    a, b = world.a, world.b
    tag = uuid.uuid4().hex[:6]
    live = await _vendor(world, f"Live {tag}")
    idle = await _vendor(world, f"Idle {tag}")
    await world.call(
        "PATCH",
        f"{VENDORS}/{idle['id']}",
        a,
        a.admin,
        json={"is_active": False},
        headers=_match(idle["version"]),
    )
    trashed = await _vendor(world, f"Trashed {tag}")
    await world.sql(
        "UPDATE vendors SET deleted_at = now() WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(trashed["id"]),
    )
    theirs = await world.call(
        "POST", VENDORS, b, b.admin, json={"name": f"Theirs {tag}"}, headers=_new()
    )
    unknown = uuid.uuid4()
    ids = [uuid.UUID(x) for x in (live["id"], idle["id"], trashed["id"], theirs.json()["id"])] + [
        unknown
    ]
    database = world.app.state.db
    with mock.patch.object(vendor_service, "REFS_BATCH", 2):  # more than one batch
        async with database.tenant_session(TenantContext(a.tenant, a.admin)) as session:
            refs = await vendor_service.vendor_refs(session, ids)
    assert set(refs) == set(ids)
    assert (refs[ids[0]].name, refs[ids[0]].active, refs[ids[0]].gone) == (
        f"Live {tag}",
        True,
        False,
    )
    assert (refs[ids[1]].active, refs[ids[1]].gone) == (False, False)
    for gone in ids[2:]:
        assert (refs[gone].gone, refs[gone].name, refs[gone].active) == (True, None, False)
