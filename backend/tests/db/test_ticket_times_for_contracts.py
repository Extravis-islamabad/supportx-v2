"""The ticket times behind contract service targets (B8, lane B's 9014; agreed 29 Dec).

`ticket_times_for_contracts` (work_items, registered with procurement): each contract's live-linked
tickets created in the window, with times and SLA codes only. The incident world
(tests/db/test_incidents_api.py); contracts through lane B's procurement API, links through
#1141's API.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.core.tenancy import TenantContext
from app.modules.procurement.service.ticket_times_port import TicketTimes, ticket_times
from app.modules.work_items import TimesRefused, ticket_times_for_contracts
from tests.db import test_incidents_api
from tests.db.test_incidents_api import BASE, World
from tests.db.test_knowledge_api import _match
from tests.db.test_work_item_vendor_links_api import _contract, _link, _listed, _vendor

pytestmark = [pytest.mark.db, pytest.mark.valkey]
world = test_incidents_api.world  # the incident world fixture, reused


async def _times(
    world: World, tenant: uuid.UUID, contracts: list[uuid.UUID], since: datetime, until: datetime
) -> dict[uuid.UUID, list[TicketTimes]]:
    async with world.app.state.db.tenant_session(TenantContext(tenant)) as session:
        found = await ticket_times_for_contracts(session, contracts, since=since, until=until)
    return {k: list(v) for k, v in found.items()}


async def _linked(world: World, contract: dict[str, Any]) -> dict[str, Any]:
    a = world.a
    item = await world.create(a, a.admin)
    made = await _link(world, item, "contracts", [contract["id"]], a.tech_a)
    assert made.status_code == 201, made.text
    return item


async def test_each_contract_reads_its_live_linked_tickets_in_the_window(world: World) -> None:
    a = world.a
    # The port procurement calls is this one (registered at import, so never unavailable).
    assert ticket_times() is ticket_times_for_contracts
    tag = uuid.uuid4().hex[:6]
    vendor = await _vendor(world, f"Times Ltd {tag}")
    first = await _contract(world, vendor, f"Desk support {tag}")
    second = await _contract(world, vendor, f"Server support {tag}")
    shared = await _linked(world, first)
    added = await _link(world, shared, "contracts", [second["id"]], a.tech_a)
    assert added.status_code == 201, added.text
    unlinked = await _linked(world, first)
    deleted = await _linked(world, first)
    merged = await _linked(world, first)
    (row,) = await _listed(world, unlinked, "contracts", a.admin)
    gone = await world.call(
        "DELETE",
        f"{BASE}/{unlinked['id']}/contracts/{row['id']}",
        a,
        a.tech_a,
        headers=_match(row["version"]),
    )
    assert gone.status_code == 204, gone.text
    await world.sql(
        "UPDATE work_items SET deleted_at = now() WHERE id = $1", uuid.UUID(deleted["id"])
    )
    await world.sql(
        "UPDATE work_items SET status = 'merged' WHERE id = $1", uuid.UUID(merged["id"])
    )
    # A late resolution: the state is "met", the sticky flag says it was breached.
    responded = datetime.now(UTC)
    await world.sql(
        "UPDATE work_items SET first_responded_at = $2, first_response_sla_state = 'met',"
        " resolution_sla_state = 'met', resolution_breached = true WHERE id = $1",
        uuid.UUID(shared["id"]),
        responded,
    )
    now = datetime.now(UTC)
    unknown = uuid.uuid4()
    ids = [uuid.UUID(first["id"]), uuid.UUID(second["id"]), unknown]
    found = await _times(world, a.tenant, ids, now - timedelta(hours=1), now + timedelta(hours=1))
    # Every asked contract is a key; the shared ticket is under both; the unlinked, deleted and
    # merged ones are under none.
    assert set(found) == set(ids)
    assert [t.id for t in found[ids[0]]] == [uuid.UUID(shared["id"])]
    assert [t.id for t in found[ids[1]]] == [uuid.UUID(shared["id"])]
    assert found[unknown] == []
    (ticket,) = found[ids[0]]
    assert ticket.type == "incident"
    assert ticket.first_responded_at == responded
    assert ticket.resolved_at is None
    assert (ticket.status_category, ticket.closed_at) == ("open", None)
    assert (ticket.response_sla_state, ticket.response_breached) == ("met", False)
    assert (ticket.resolution_sla_state, ticket.resolution_breached) == ("met", True)
    # Half-open on created_at: a window ending at the ticket's creation leaves it out, and one
    # starting there takes it.
    created = ticket.created_at
    before = await _times(world, a.tenant, ids[:1], created - timedelta(hours=1), created)
    assert before == {ids[0]: []}
    after = await _times(world, a.tenant, ids[:1], created, created + timedelta(seconds=1))
    assert [t.id for t in after[ids[0]]] == [ticket.id]
    # Canceled without a resolution: no resolved_at, so the caller judges it at closed_at.
    closed = datetime.now(UTC)
    await world.sql(
        "UPDATE work_items SET status_category = 'canceled', closed_at = $2 WHERE id = $1",
        ticket.id,
        closed,
    )
    (ended,) = (await _times(world, a.tenant, ids[:1], created, now + timedelta(hours=1)))[ids[0]]
    assert (ended.status_category, ended.closed_at, ended.resolved_at) == ("canceled", closed, None)


async def test_another_tenant_never_reads_a_contracts_tickets(world: World) -> None:
    a, b = world.a, world.b
    vendor = await _vendor(world, f"Isolated Ltd {uuid.uuid4().hex[:6]}")
    contract = await _contract(world, vendor, "Isolated support")
    await _linked(world, contract)
    now = datetime.now(UTC)
    window = (now - timedelta(hours=1), now + timedelta(hours=1))
    key = uuid.UUID(contract["id"])
    assert len((await _times(world, a.tenant, [key], *window))[key]) == 1
    assert await _times(world, b.tenant, [key], *window) == {key: []}


async def test_a_naive_or_empty_window_is_refused(world: World) -> None:
    a = world.a
    now = datetime.now(UTC)
    for since, until, reason in (
        (now.replace(tzinfo=None), now + timedelta(hours=1), "naive_window"),
        (now, now, "empty_window"),
        (now, now - timedelta(hours=1), "empty_window"),
    ):
        with pytest.raises(TimesRefused) as refused:
            await _times(world, a.tenant, [uuid.uuid4()], since, until)
        assert refused.value.reason == reason
