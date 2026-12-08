"""Old notifications are removed automatically (WP-056 S2a; REQ-NTF-003 AC3, REQ-NTF-028 AC3).

Entries after 90 days, finished deliveries after 180; a delivery still on its way is never removed
by age alone (lane B); only the tenant whose turn it is (RLS); one audit entry with the counts.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.modules.notifications.service import retention
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import Org, World

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, re-used

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


async def _entry(world: World, org: Org, days: int) -> uuid.UUID:
    entry = uuid.uuid4()
    await world.sql(
        "INSERT INTO notifications (id, tenant_id, user_id, event_code, record_type, record_id,"
        " display_id, title, link, created_at) VALUES ($1, $2, $3, 'incident.created', 'incident',"
        " gen_random_uuid(), 'INC-1', 'x', '/x', $4)",
        entry,
        org.tenant,
        org.requester,
        NOW - timedelta(days=days),
    )
    return entry


async def _delivery(world: World, org: Org, days: int, state: str) -> uuid.UUID:
    delivery = uuid.uuid4()
    await world.sql(
        "INSERT INTO notification_deliveries (id, tenant_id, event_id, event_code, record_type,"
        " record_id, display_id, user_id, reasons, channel, state, created_at) VALUES ($1, $2,"
        " gen_random_uuid(), 'incident.created', 'incident', gen_random_uuid(), 'INC-1', $3,"
        " '{requester}', 'email', $4, $5)",
        delivery,
        org.tenant,
        org.requester,
        state,
        NOW - timedelta(days=days),
    )
    return delivery


async def _left(world: World, table: str, ids: list[uuid.UUID]) -> set[uuid.UUID]:
    rows = await world.sql(f"SELECT id FROM {table} WHERE id = ANY($1)", ids)  # noqa: S608 - fixed names
    return {r["id"] for r in rows}


async def test_old_entries_and_finished_deliveries_go_and_nothing_else(world: World) -> None:
    a, b = world.a, world.b
    old_entry, young_entry = await _entry(world, a, 91), await _entry(world, a, 89)
    old_sent = await _delivery(world, a, 181, "sent")
    old_failed = await _delivery(world, a, 200, "failed")
    old_suppressed = await _delivery(world, a, 181, "suppressed")
    old_queued = await _delivery(world, a, 400, "queued")  # still on its way: kept
    old_waiting = await _delivery(world, a, 400, "waiting")  # waiting for mail set-up: kept
    young_sent = await _delivery(world, a, 179, "sent")
    other_entry = await _entry(world, b, 365)
    other_delivery = await _delivery(world, b, 365, "sent")

    entries, deliveries = await retention.purge_tenant(world.app.state.db, a.tenant, NOW)

    assert entries >= 1
    assert deliveries >= 3
    assert await _left(world, "notifications", [old_entry, young_entry, other_entry]) == {
        young_entry,
        other_entry,  # another tenant's: not this tenant's turn
    }
    assert await _left(
        world,
        "notification_deliveries",
        [old_sent, old_failed, old_suppressed, old_queued, old_waiting, young_sent, other_delivery],
    ) == {old_queued, old_waiting, young_sent, other_delivery}
    audited = await world.sql(
        "SELECT details FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'notification.retention_purged' ORDER BY occurred_at DESC LIMIT 1",
        a.tenant,
    )
    assert audited
    details = json.loads(audited[0]["details"])  # asyncpg returns JSONB as text
    assert details == {
        "entries": entries,
        "deliveries": deliveries,
        "entry_days": 90,
        "delivery_days": 180,
    }
    # Rule c: one event per tenant run, counts only, so open centres refetch (lane B).
    events = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'notifications.entries.purged' ORDER BY id DESC LIMIT 1",
        a.tenant,
    )
    payload = json.loads(events[0]["envelope"])["payload"]
    assert payload == {"entries": entries, "deliveries": deliveries}


async def test_a_run_with_nothing_old_writes_no_audit_entry(world: World) -> None:
    b = world.b
    before = await world.sql(
        "SELECT count(*) AS n FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'notification.retention_purged'",
        b.tenant,
    )
    young = await _entry(world, b, 1)
    long_ago = NOW - timedelta(days=3650)  # nothing is older than this "now"
    assert await retention.purge_tenant(world.app.state.db, b.tenant, long_ago) == (0, 0)
    after = await world.sql(
        "SELECT count(*) AS n FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'notification.retention_purged'",
        b.tenant,
    )
    assert after[0]["n"] == before[0]["n"]
    assert await _left(world, "notifications", [young]) == {young}
