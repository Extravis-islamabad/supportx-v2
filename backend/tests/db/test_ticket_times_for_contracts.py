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
from tests.db.test_incidents_api import BASE, CONSOLE, World
from tests.db.test_knowledge_api import _match
from tests.db.test_service_requests_api import SR, an_item, raise_request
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
    assert (ticket.status_category, ticket.ended_at, ticket.ended_unresolved) == (
        "open",
        None,
        False,
    )
    assert (ticket.response_sla_state, ticket.response_breached) == ("met", False)
    assert (ticket.resolution_sla_state, ticket.resolution_breached) == ("met", True)
    # Half-open on created_at: a window ending at the ticket's creation leaves it out, and one
    # starting there takes it.
    created = ticket.created_at
    before = await _times(world, a.tenant, ids[:1], created - timedelta(hours=1), created)
    assert before == {ids[0]: []}
    after = await _times(world, a.tenant, ids[:1], created, created + timedelta(seconds=1))
    assert [t.id for t in after[ids[0]]] == [ticket.id]


async def test_how_each_ticket_ended_through_real_moves(world: World) -> None:
    a = world.a
    tag = uuid.uuid4().hex[:6]
    vendor = await _vendor(world, f"Ended Ltd {tag}")
    contract = await _contract(world, vendor, f"Ended support {tag}")
    key = uuid.UUID(contract["id"])
    # Canceled: no closed_at is stamped, so it ended at the cancel (its last status change).
    canceled = await _linked(world, contract)
    canceled = (
        await world.act(a, a.tech_a, await world.fresh(a, canceled), "cancel", "duplicate")
    ).json()
    assert canceled["status_category"] == "canceled"
    # Resolved, then closed: resolved before the close, so not unresolved.
    closed = await _linked(world, contract)
    closed = (await world.act(a, a.tech_a, await world.fresh(a, closed), "resolve")).json()
    closed = (await world.act(a, a.tech_a, closed, "close")).json()
    assert closed["status_category"] == "closed"
    # A request rejected while awaiting approval: closed (status "rejected") without a
    # resolution; closing stamps resolved_at with the closing instant.
    await world.sql("UPDATE users SET manager_id = $1 WHERE id = $2", a.tech_a, a.requester)
    made_item = await an_item(world, a, approval={"approvers": [{"kind": "requested_for_manager"}]})
    made = await raise_request(
        world, a, a.requester, catalog_item_id=made_item["id"], answers={"model": "air"}
    )
    assert made.status_code == 201, made.text
    request = made.json()
    linked = await world.call(
        "POST",
        f"{SR}/{request['id']}/contracts",
        a,
        a.admin,
        json={"contract_ids": [contract["id"]]},
        headers=CONSOLE,
    )
    assert linked.status_code == 201, linked.text
    [entry] = (await world.call("GET", f"{SR}/{request['id']}/approvals", a, a.tech_a)).json()[
        "items"
    ]
    rejected = await world.call(
        "POST",
        f"{SR}/{request['id']}/approvals/{entry['id']}/decision",
        a,
        a.tech_a,
        json={"decision": "reject", "comment": "Not in budget"},
        headers={"If-Match": f'"{entry["version"]}"', **CONSOLE},
    )
    assert rejected.status_code == 200, rejected.text
    now = datetime.now(UTC)
    found = await _times(world, a.tenant, [key], now - timedelta(hours=1), now + timedelta(hours=1))
    by_id = {t.id: t for t in found[key]}
    stamps = {
        row["id"]: row
        for row in await world.sql(
            "SELECT id, status_changed_at, closed_at, resolved_at FROM work_items"
            " WHERE id = ANY($1::uuid[])",
            list(by_id),
        )
    }
    gone = by_id[uuid.UUID(canceled["id"])]
    assert stamps[gone.id]["closed_at"] is None  # a cancel never stamps closed_at
    assert (gone.status_category, gone.ended_unresolved) == ("canceled", True)
    assert gone.ended_at == stamps[gone.id]["status_changed_at"]
    done = by_id[uuid.UUID(closed["id"])]
    assert (done.status_category, done.ended_unresolved) == ("closed", False)
    assert stamps[done.id]["closed_at"] is not None
    assert done.ended_at == stamps[done.id]["closed_at"]
    assert done.resolved_at is not None
    assert done.resolved_at < stamps[done.id]["closed_at"]
    refused = by_id[uuid.UUID(request["id"])]
    assert (refused.type, refused.status_category, refused.ended_unresolved) == (
        "service_request",
        "closed",
        True,
    )
    assert stamps[refused.id]["closed_at"] is not None
    assert refused.ended_at == stamps[refused.id]["closed_at"]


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
