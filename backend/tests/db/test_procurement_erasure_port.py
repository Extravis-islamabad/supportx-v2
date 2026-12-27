"""Procurement's erasure port (ADR-052 §4; WP-054 S1).

An erased person no longer owns any contract: live and trashed ones pass to the successor, with
field history (reason `erased_on_request`) and a change event. A covered item's `added_by` is an
audit column: it keeps the ID, which points at the person's anonymised row (ADR-052 step 5). A
second full run changes nothing and counts zero; another tenant and other people are untouched.
"""

import uuid
from typing import Any

import pytest

from app.modules.procurement.service.person_data import PORT
from tests.db import test_incidents_api
from tests.db.test_contracts_api import BASE, _add, _type, _vendor
from tests.db.test_erasure_ports_lane_a import _erase
from tests.db.test_incidents_api import Org, World
from tests.db.test_knowledge_api import _match

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused


async def _owned(world: World, org: Org, owner: uuid.UUID, name: str) -> dict[str, Any]:
    vendor, warranty = await _vendor(world, org, f"Vendor {name}"), await _type(world, org)
    made = await _add(world, org, vendor=vendor, type_id=warranty, name=name, owner_id=str(owner))
    assert made.status_code == 201, made.text
    contract: dict[str, Any] = made.json()
    return contract


async def _item_added_by(world: World, org: Org, contract_id: str, person: uuid.UUID) -> None:
    """A covered item the person added (written straight to the table: no resolver needed)."""
    await world.sql(
        "INSERT INTO contract_items (id, tenant_id, contract_id, kind, item_id, added_by)"
        " VALUES ($1, $2, $3, 'asset', $4, $5)",
        uuid.uuid4(),
        org.tenant,
        uuid.UUID(contract_id),
        uuid.uuid4(),
        person,
    )


async def _row(world: World, org: Org, contract_id: str) -> Any:  # noqa: ANN401 - a DB row
    (row,) = await world.sql(
        "SELECT owner_id, version FROM contracts WHERE tenant_id = $1 AND id = $2",
        org.tenant,
        uuid.UUID(contract_id),
    )
    return row


async def test_their_contracts_pass_to_the_successor_trashed_ones_too(world: World) -> None:
    a = world.a
    live = await _owned(world, a, a.tech_b, "Live S1 erasure")
    trashed = await _owned(world, a, a.tech_b, "Trashed S1 erasure")
    gone = await world.call(
        "DELETE", f"{BASE}/{trashed['id']}", a, a.admin, headers=_match(trashed["version"])
    )
    assert gone.status_code == 204, gone.text
    await _item_added_by(world, a, live["id"], a.tech_b)
    trashed_version = (await _row(world, a, trashed["id"]))["version"]

    counts = await _erase(world, a.tenant, a.tech_b, PORT)

    assert counts == {"contract_owners_handed_over": 2}
    row = await _row(world, a, live["id"])
    assert row["owner_id"] == a.admin  # the successor (the runner names the tenant admin)
    assert row["version"] == live["version"] + 1
    assert (await _row(world, a, trashed["id"]))["owner_id"] == a.admin
    assert (await _row(world, a, trashed["id"]))["version"] == trashed_version + 1
    history = await world.sql(
        "SELECT field, source, reason FROM field_changes WHERE tenant_id = $1 AND record_id = $2"
        " AND reason IS NOT NULL",
        a.tenant,
        uuid.UUID(live["id"]),
    )
    assert [(h["field"], h["source"], h["reason"]) for h in history] == [
        ("owner_id", "system", "erased_on_request")
    ]
    events = await world.sql(
        "SELECT 1 FROM outbox_events WHERE tenant_id = $1 AND event_type = $2"
        " AND envelope::text LIKE '%' || $3 || '%' AND envelope::text LIKE '%owner_id%'",
        a.tenant,
        "procurement.contract.changed",
        live["id"],
    )
    assert events
    # An audit column: the ID stays and points at the person's anonymised row (ADR-052 step 5).
    (item,) = await world.sql(
        "SELECT added_by FROM contract_items WHERE tenant_id = $1 AND contract_id = $2",
        a.tenant,
        uuid.UUID(live["id"]),
    )
    assert item["added_by"] == a.tech_b
    # Idempotent: a second full run changes nothing and counts zero.
    assert sum((await _erase(world, a.tenant, a.tech_b, PORT)).values()) == 0
    assert (await _row(world, a, live["id"]))["version"] == live["version"] + 1


async def test_another_tenant_and_other_people_are_untouched(world: World) -> None:
    a, b = world.a, world.b
    theirs = await _owned(world, b, b.tech_b, "Tenant B S1 erasure")
    someone_else = await _owned(world, a, a.tech_a, "Someone else S1 erasure")
    await _erase(world, a.tenant, b.tech_b, PORT)  # tenant A's session cannot reach tenant B
    await _erase(world, a.tenant, a.tech_b, PORT)  # nobody else's contract names a.tech_b
    assert (await _row(world, b, theirs["id"]))["owner_id"] == b.tech_b
    other = await _row(world, a, someone_else["id"])
    assert other["owner_id"] == a.tech_a
    assert other["version"] == someone_else["version"]
