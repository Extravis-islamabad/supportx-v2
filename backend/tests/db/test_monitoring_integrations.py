"""MonetX connections, topology import and CI health (WP-053 S6; migration 0207).

Real PostgreSQL on the incident world (two new organisations per test: rule 5h), MonetX as the
in-process stand-in (tests/monetx_fake.py) behind the client's transport. Covers:
- rule 5a: the four tables are isolated per tenant;
- the token never comes back (`has_secret` only); If-Match; Idempotency-Key; audited;
- the import: new devices become CIs, the CMDB's source precedence keeps a person's edit,
  stale after one missed run, ended (end-of-life state, never deleted) after three, and only
  links the import made are ever removed;
- health: only CIs the reader may see; one MonetX read for many readers (single flight); the
  breaker answers `unknown` with `monitoring_unreachable`; without the licence feature every CI
  is `unmonitored` and MonetX is never asked; an address egress refuses is
  `monitoring_address_blocked`;
- the health event carries the state code only;
- a read-only tenant's topology import is skipped by the schedule and resumes on restore
  (D-201, ADR-055: it changes CIs in the background, so it pauses).
"""

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.core.errors import EntitlementRequired
from app.core.tenancy import TenantContext
from app.modules import licensing
from app.modules.monitoring_integrations.domain.monitoring import ADDRESS_BLOCKED
from app.modules.monitoring_integrations.infra.models import MonitoredDevice
from app.modules.monitoring_integrations.infra.monetx_client import (
    EgressTransport,
    MonitoringUnavailableError,
)
from app.modules.monitoring_integrations.service import connections, health, topology
from app.shared.egress import Allowance
from app.shared.files.keyring import KeyRing
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_files_api import audit_actions
from tests.db.test_incidents_api import Org, World, field_codes
from tests.db.test_users_api import seed_users
from tests.monetx_fake import FakeMonetX
from tests.read_only import make_read_only

__all__ = ["module_world", "shared_world"]  # the fixtures, re-used
pytestmark = [pytest.mark.db, MODULE_LOOP]

BASE = "/monitoring/connections"
TOKEN = f"fake-monetx-{uuid.uuid4().hex}"  # a stand-in's value, made per run
TABLES = (
    "monitoring_connections",
    "monitoring_topology_runs",
    "monitoring_devices",
    "monitoring_links",
)


@pytest.fixture
async def monetx(world: World) -> AsyncIterator[FakeMonetX]:
    """A stand-in MonetX for every connection, a key ring for the token, a fresh cache."""
    fake = FakeMonetX()
    settings = world.app.state.settings
    world.app.state.settings = settings.model_copy(
        update={"files_keys": SecretStr(KeyRing.generate())}
    )
    connections.set_transport_factory(lambda _row, _token, _settings: fake)
    health.use_cache(None)
    yield fake
    connections.set_transport_factory(None)
    health.use_cache(None)
    world.app.state.settings = settings


async def _add(world: World, org: Org, **body: Any) -> httpx.Response:  # noqa: ANN401 - JSON
    values = {"name": "Alpha MonetX", "base_url": "https://monetx.example.com", "token": TOKEN}
    return await world.call(
        "POST",
        BASE,
        org,
        org.admin,
        json=values | body,
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )


async def _import(world: World, org: Org) -> int:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        return await topology.run_tenant(session, world.app.state.settings)


async def _devices(world: World, org: Org) -> dict[str, MonitoredDevice]:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        rows = await session.scalars(select(MonitoredDevice))
        return {r.external_id: r for r in rows}


async def _ci(world: World, org: Org, ci_id: uuid.UUID) -> dict[str, Any]:
    found = await world.call("GET", f"/cmdb/cis/{ci_id}", org, org.admin)
    assert found.status_code == 200, found.text
    return dict(found.json())


async def _run_now(world: World, org: Org, connection_id: str) -> None:
    asked = await world.call("POST", f"{BASE}/{connection_id}/runs", org, org.admin)
    assert asked.status_code == 202, asked.text


# --- tenant isolation (rule a) --------------------------------------------------------------------


async def _seed_all_four(world: World, org: Org) -> None:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        connection = uuid.uuid4()
        params = {"t": org.tenant, "c": connection}
        await session.execute(
            text(
                "INSERT INTO monitoring_connections (id, tenant_id, name, base_url) "
                "VALUES (:c, :t, :n, 'https://m.example.com')"
            ),
            {**params, "n": f"RLS {connection.hex[:8]}"},
        )
        await session.execute(
            text(
                "INSERT INTO monitoring_topology_runs (id, tenant_id, connection_id, started_at) "
                "VALUES (:i, :t, :c, now())"
            ),
            {**params, "i": uuid.uuid4()},
        )
        await session.execute(
            text(
                "INSERT INTO monitoring_devices (id, tenant_id, connection_id, external_id, ci_id) "
                "VALUES (:i, :t, :c, 'd1', :ci)"
            ),
            {**params, "i": uuid.uuid4(), "ci": uuid.uuid4()},
        )
        await session.execute(
            text(
                "INSERT INTO monitoring_links "
                "(id, tenant_id, connection_id, external_id, relationship_id) "
                "VALUES (:i, :t, :c, 'l1', :r)"
            ),
            {**params, "i": uuid.uuid4(), "r": uuid.uuid4()},
        )


@pytest.mark.parametrize("table", TABLES)
async def test_tenant_b_neither_sees_nor_changes_tenant_as_rows(world: World, table: str) -> None:
    await _seed_all_four(world, world.a)
    async with world.app.state.db.tenant_session(TenantContext(world.a.tenant)) as session:
        assert (await session.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one() > 0  # noqa: S608 - fixed table names
    async with world.app.state.db.tenant_session(TenantContext(world.b.tenant)) as session:
        params = {"a": world.a.tenant}
        seen = await session.execute(
            text(f"SELECT count(*) FROM {table} WHERE tenant_id = :a"),  # noqa: S608 - fixed table names
            params,
        )
        assert seen.scalar_one() == 0
        # Every table is updated, never deleted, by the app (links too since 0252).
        changed = await session.execute(
            text(f"UPDATE {table} SET updated_at = now() WHERE tenant_id = :a"),  # noqa: S608
            params,
        )
        assert changed.rowcount == 0


async def test_tenant_b_cannot_write_a_connection_for_tenant_a(world: World) -> None:
    with pytest.raises(DBAPIError):
        async with world.app.state.db.tenant_session(TenantContext(world.b.tenant)) as session:
            await session.execute(
                text(
                    "INSERT INTO monitoring_connections (id, tenant_id, name, base_url) "
                    "VALUES (:i, :a, 'Sneaky', 'https://m.example.com')"
                ),
                {"i": uuid.uuid4(), "a": world.a.tenant},
            )


async def test_a_device_cannot_point_at_another_tenants_connection(world: World) -> None:
    await _seed_all_four(world, world.a)
    async with world.app.state.db.tenant_session(TenantContext(world.a.tenant)) as session:
        theirs = (
            await session.execute(text("SELECT id FROM monitoring_connections LIMIT 1"))
        ).scalar_one()
    with pytest.raises(DBAPIError):
        async with world.app.state.db.tenant_session(TenantContext(world.b.tenant)) as session:
            await session.execute(
                text(
                    "INSERT INTO monitoring_devices "
                    "(id, tenant_id, connection_id, external_id, ci_id) "
                    "VALUES (:i, :b, :c, 'd9', :ci)"
                ),
                {"i": uuid.uuid4(), "b": world.b.tenant, "c": theirs, "ci": uuid.uuid4()},
            )


# --- connections ----------------------------------------------------------------------------------


async def test_plain_http_is_refused_on_save_unless_a_listed_dev_host(world: World) -> None:
    """Lane C's QA (12-15): an http:// address saved silently, then every read failed as
    "unreachable". The token never travels in clear, so the save refuses it with its own code;
    only a host the installation lists by name (a dev receiver) takes plain http."""
    a = world.a
    refused = await _add(world, a, base_url="http://monetx.example.com")
    assert refused.status_code == 422, refused.text
    assert field_codes(refused) == {"base_url": "monitoring_base_url_insecure"}


async def test_the_token_never_comes_back_and_changes_need_if_match(
    world: World, monetx: FakeMonetX
) -> None:
    del monetx
    created = await _add(world, world.a)
    assert created.status_code == 201, created.text
    assert TOKEN not in created.text
    out = created.json()
    assert out["has_secret"] is True
    one = await world.call("GET", f"{BASE}/{out['id']}", world.a, world.a.admin)
    assert TOKEN not in one.text
    listed = await world.call("GET", BASE, world.a, world.a.admin)
    assert TOKEN not in listed.text
    body = {"name": "Renamed", "base_url": "https://monetx.example.com"}
    stale = await world.call(
        "PUT",
        f"{BASE}/{out['id']}",
        world.a,
        world.a.admin,
        json=body,
        headers={"If-Match": '"99"'},
    )
    assert stale.status_code == 409, stale.text
    changed = await world.call(
        "PUT",
        f"{BASE}/{out['id']}",
        world.a,
        world.a.admin,
        json=body,
        headers={"If-Match": f'"{out["version"]}"'},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["has_secret"] is True  # no token sent: the old one is kept
    actions = await audit_actions(world, world.a)
    assert {"monitoring.connection_created", "monitoring.connection_changed"} <= set(actions)


async def test_only_monitoring_managers_reach_connections(world: World, monetx: FakeMonetX) -> None:
    del monetx
    denied = await world.call("GET", BASE, world.a, world.a.tech_a)
    assert denied.status_code == 403, denied.text


async def test_another_tenant_gets_404(world: World, monetx: FakeMonetX) -> None:
    del monetx
    created = (await _add(world, world.a)).json()
    found = await world.call("GET", f"{BASE}/{created['id']}", world.b, world.b.admin)
    assert found.status_code == 404, found.text


async def test_a_connection_test_reads_once_and_reports_a_code(
    world: World, monetx: FakeMonetX
) -> None:
    created = (await _add(world, world.a)).json()
    ok = await world.call("GET", f"{BASE}/{created['id']}/test", world.a, world.a.admin)
    assert ok.json() == {"ok": True, "reason": None}
    monetx.fail = "monitoring_refused"
    refused = await world.call("GET", f"{BASE}/{created['id']}/test", world.a, world.a.admin)
    assert refused.json() == {"ok": False, "reason": "monitoring_refused"}


async def test_an_address_egress_blocks_is_refused(world: World) -> None:
    """Egress (not a deployment-mode branch, rule f) blocks a private address."""
    transport = EgressTransport(
        base_url="https://10.0.0.5",
        token=TOKEN,
        allowance=Allowance(),  # SaaS opens no private range (installation configuration only)
        tenant_id=world.a.tenant,
    )
    with pytest.raises(MonitoringUnavailableError) as caught:
        await transport.read("/api/v1/devices", {"limit": "1"})
    assert caught.value.code == ADDRESS_BLOCKED


async def test_without_the_feature_a_connection_cannot_be_added(
    world: World, monetx: FakeMonetX, monkeypatch: pytest.MonkeyPatch
) -> None:
    del monetx

    async def refuse(_tenant: uuid.UUID, _feature: object) -> None:
        raise EntitlementRequired(params={"feature": "monetx_integration"})

    monkeypatch.setattr(licensing, "require_feature", refuse)
    refused = await _add(world, world.a)
    assert refused.status_code == 403, refused.text


# --- topology import ------------------------------------------------------------------------------


async def test_the_import_makes_cis_keeps_a_persons_edit_and_never_deletes(
    world: World, monetx: FakeMonetX
) -> None:
    a = world.a
    monetx.devices = [
        {"id": "d1", "name": "core-sw-1", "kind": "switch"},
        {"id": "d2", "name": "app-01", "kind": "vm"},
    ]
    created = (await _add(world, a)).json()
    await _run_now(world, a, created["id"])
    assert await _import(world, a) == 1
    devices = await _devices(world, a)
    assert set(devices) == {"d1", "d2"}
    switch = await _ci(world, a, devices["d1"].ci_id)
    assert switch["name"] == "core-sw-1"
    assert switch["source"] == "monetx"

    # A person renames it: a manual edit outranks monetx by default (S4 precedence).
    edited = await world.call(
        "PATCH",
        f"/cmdb/cis/{switch['id']}",
        a,
        a.admin,
        json={"name": "Core switch"},
        headers={"If-Match": f'"{switch["version"]}"'},
    )
    assert edited.status_code == 200, edited.text
    monetx.devices = [{"id": "d1", "name": "core-sw-1-renamed", "kind": "switch"}]
    await _run_now(world, a, created["id"])
    await _import(world, a)
    assert (await _ci(world, a, devices["d1"].ci_id))["name"] == "Core switch"

    # d2 missed one run: stale. Two more: ended, its CI end-of-life, still there.
    assert (await _devices(world, a))["d2"].state == "stale"
    for _ in range(2):
        await _run_now(world, a, created["id"])
        await _import(world, a)
    d2 = (await _devices(world, a))["d2"]
    assert (d2.state, d2.missed_runs) == ("ended", 3)
    ci = await _ci(world, a, d2.ci_id)
    states = await world.call("GET", "/cmdb/ci-states", a, a.admin)
    category = {s["id"]: s["category"] for s in states.json()["items"]}
    assert category[ci["state_id"]] == "end_of_life"


async def test_a_read_only_tenants_topology_is_skipped_then_runs_on_restore(
    world: World, monetx: FakeMonetX, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = world.a
    monetx.devices = [{"id": "d1", "name": "core-sw-ro", "kind": "switch"}]
    created = (await _add(world, a)).json()
    await _run_now(world, a, created["id"])
    db, settings = world.app.state.db, world.app.state.settings
    with monkeypatch.context() as patch:
        make_read_only(patch, world.app.state.entitlements, a.tenant)
        await topology.topology_schedule(db, settings)
        assert await _devices(world, a) == {}  # skipped: nothing read, no CI made
    await topology.topology_schedule(db, settings)  # restored: the waiting run goes ahead
    assert set(await _devices(world, a)) == {"d1"}


async def test_only_links_the_import_made_are_ever_removed(
    world: World, monetx: FakeMonetX
) -> None:
    a = world.a
    monetx.devices = [
        {"id": "d1", "name": "edge-1", "kind": "router"},
        {"id": "d2", "name": "edge-2", "kind": "router"},
        {"id": "d3", "name": "edge-3", "kind": "router"},
    ]
    monetx.links = [{"id": "l12", "from": "d1", "to": "d2"}]
    created = (await _add(world, a)).json()
    await _run_now(world, a, created["id"])
    await _import(world, a)
    devices = await _devices(world, a)

    # A person draws d2 → d3 by hand.
    types = await world.call("GET", "/cmdb/relationship-types", a, a.admin)
    connected = next(t for t in types.json()["items"] if t["code"] == "connected_to")
    drawn = await world.call(
        "POST",
        f"/cmdb/cis/{devices['d2'].ci_id}/relationships",
        a,
        a.admin,
        json={"type_id": connected["id"], "targets": [str(devices["d3"].ci_id)]},
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert drawn.status_code == 201, drawn.text

    # MonetX drops l12 and never knew d2 → d3: only l12 ends, after three imports (0252).
    monetx.links = []
    for _ in range(3):
        await _run_now(world, a, created["id"])
        await _import(world, a)
    live = await _live_links(world, a)
    assert (str(devices["d2"].ci_id), str(devices["d3"].ci_id)) in live  # drawn by hand: kept
    assert (str(devices["d1"].ci_id), str(devices["d2"].ci_id)) not in live  # the import's: ended


async def _live_links(world: World, org: Org) -> dict[tuple[str, str], tuple[str, Any]]:
    """(from, to) → (relationship ID, stale_since) of every live relationship."""
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        return {
            (str(f), str(t)): (str(i), stale)
            for i, f, t, stale in await session.execute(
                text(
                    "SELECT id, from_ci_id, to_ci_id, stale_since FROM cmdb_relationships"
                    " WHERE deleted_at IS NULL"
                )
            )
        }


async def _link_history(world: World, org: Org, ci_id: uuid.UUID) -> list[tuple[str, str]]:
    rows = await world.sql(
        "SELECT kind, field FROM field_changes WHERE tenant_id = $1 AND record_type = 'ci'"
        " AND record_id = $2 AND field LIKE 'relationship%' ORDER BY occurred_at, id",
        org.tenant,
        ci_id,
    )
    return [(r["kind"], r["field"]) for r in rows]


async def _links_world(world: World, monetx: FakeMonetX) -> tuple[str, dict[str, MonitoredDevice]]:
    monetx.devices = [
        {"id": "sw", "name": "switch-1", "kind": "switch"},
        {"id": "srv", "name": "payroll-1", "kind": "server"},
    ]
    monetx.links = [{"id": "lnk-3", "from": "sw", "to": "srv"}]
    created = (await _add(world, world.a)).json()
    await _run_now(world, world.a, created["id"])
    await _import(world, world.a)
    return created["id"], await _devices(world, world.a)


async def _again(world: World, connection: str) -> None:
    await _run_now(world, world.a, connection)
    await _import(world, world.a)


async def test_a_link_blip_keeps_the_same_relationship_stale_then_current(  # REQ-CMDB-014 AC1
    world: World, monetx: FakeMonetX
) -> None:
    connection, devices = await _links_world(world, monetx)
    pair = (str(devices["sw"].ci_id), str(devices["srv"].ci_id))
    (first, stale) = (await _live_links(world, world.a))[pair]
    assert stale is None
    link = monetx.links
    monetx.links = []
    for misses in (1, 2):  # shorter than three: stale, never ended
        await _again(world, connection)
        rid, stale = (await _live_links(world, world.a))[pair]
        assert (rid, stale is not None) == (first, True), misses
    monetx.links = link
    await _again(world, connection)
    assert (await _live_links(world, world.a))[pair] == (first, None)  # the same, current
    history = await _link_history(world, world.a, devices["srv"].ci_id)
    assert history == [
        ("child_added", "relationship"),
        ("child_changed", "relationship_not_seen"),
        ("child_changed", "relationship_seen_again"),
    ]  # never removed and added again
    rows = await world.sql(
        "SELECT state, missed_runs FROM monitoring_links WHERE tenant_id = $1", world.a.tenant
    )
    assert [(r["state"], r["missed_runs"]) for r in rows] == [("seen", 0)]  # the count reset


async def test_a_link_ends_after_three_and_comes_back_as_the_same_relationship(
    world: World, monetx: FakeMonetX
) -> None:
    connection, devices = await _links_world(world, monetx)
    pair = (str(devices["sw"].ci_id), str(devices["srv"].ci_id))
    first, _ = (await _live_links(world, world.a))[pair]
    link = monetx.links
    monetx.links = []
    for _ in range(3):
        await _again(world, connection)
    assert pair not in await _live_links(world, world.a)  # ended: soft-deleted
    rows = await world.sql(
        "SELECT state, missed_runs FROM monitoring_links WHERE tenant_id = $1", world.a.tenant
    )
    assert [(r["state"], r["missed_runs"]) for r in rows] == [("ended", 3)]  # the row is kept
    await _again(world, connection)  # a fourth miss counts nothing more
    monetx.links = link
    await _again(world, connection)
    assert (await _live_links(world, world.a))[pair] == (first, None)  # restored, not new
    assert await _link_history(world, world.a, devices["sw"].ci_id) == [
        ("child_added", "relationship"),
        ("child_changed", "relationship_not_seen"),
        ("child_removed", "relationship_ended"),
        ("child_added", "relationship_restored"),
    ]
    events = await world.sql(
        "SELECT envelope->'payload'->>'action' AS action FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'cmdb.relationship.changed' ORDER BY created_at",
        world.a.tenant,
    )
    assert [e["action"] for e in events] == ["added", "stale", "removed", "added"]  # all live


async def test_link_kinds_map_onto_relationship_types_and_default_to_a_network_link(
    world: World, monetx: FakeMonetX
) -> None:
    monetx.devices = [{"id": f"d{i}", "name": f"node-{i}", "kind": "switch"} for i in range(1, 5)]
    monetx.links = [
        {"id": "none", "from": "d1", "to": "d2"},  # MonetX sends no kind
        {"id": "odd", "from": "d2", "to": "d3", "kind": "lacp"},  # a kind nobody mapped
        {"id": "up", "from": "d3", "to": "d4", "kind": "uplink"},
    ]
    created = (await _add(world, world.a, link_kinds={"uplink": "depends_on"})).json()
    assert created["link_kinds"] == {"uplink": "depends_on"}, created
    await _run_now(world, world.a, created["id"])
    await _import(world, world.a)
    rows = await world.sql(
        "SELECT t.code FROM cmdb_relationships r JOIN cmdb_relationship_types t ON t.id = r.type_id"
        " WHERE r.tenant_id = $1 AND r.deleted_at IS NULL ORDER BY t.code",
        world.a.tenant,
    )
    assert [r["code"] for r in rows] == ["depends_on", "network_link", "network_link"]


async def test_a_device_kind_map_applies_from_the_next_import_and_is_checked(
    world: World, monetx: FakeMonetX
) -> None:
    monetx.devices = [{"id": "r1", "name": "edge-r1", "kind": "router"}]
    created = (await _add(world, world.a)).json()
    assert created["device_kinds"] == {}
    assert created["built_in_device_kinds"]["router"] == "network_device"  # the effective map
    await _run_now(world, world.a, created["id"])
    await _import(world, world.a)
    refused = await world.call(
        "PUT",
        f"{BASE}/{created['id']}",
        world.a,
        world.a.admin,
        json={"name": created["name"], "base_url": created["base_url"],
              "device_kinds": {"router": "toaster", "Switch": "server"}},
        headers={"If-Match": f'"{created["version"]}"'},
    )  # fmt: skip
    assert refused.status_code == 422, refused.text
    assert set(field_codes(refused)) == {"device_kinds"}  # codes only, per field
    saved = await world.call(
        "PUT",
        f"{BASE}/{created['id']}",
        world.a,
        world.a.admin,
        json={"name": created["name"], "base_url": created["base_url"],
              "device_kinds": {"router": "server"}},
        headers={"If-Match": f'"{created["version"]}"'},
    )  # fmt: skip
    assert saved.status_code == 200, saved.text
    # A save that doesn't send the maps keeps them.
    kept = await world.call(
        "PUT",
        f"{BASE}/{created['id']}",
        world.a,
        world.a.admin,
        json={"name": created["name"], "base_url": created["base_url"]},
        headers={"If-Match": f'"{saved.json()["version"]}"'},
    )
    assert kept.json()["device_kinds"] == {"router": "server"}, kept.text
    old = (await _devices(world, world.a))["r1"]
    monetx.devices.append({"id": "r2", "name": "edge-r2", "kind": "router"})
    await _run_now(world, world.a, created["id"])
    await _import(world, world.a)
    new = (await _devices(world, world.a))["r2"]
    types = {
        str(r["id"]): r["api_name"]
        for r in await world.sql(
            "SELECT c.id, t.api_name FROM cmdb_cis c JOIN cmdb_ci_types t ON t.id = c.type_id"
            " WHERE c.tenant_id = $1",
            world.a.tenant,
        )
    }
    assert types[str(old.ci_id)] == "network_device"  # never retyped
    assert types[str(new.ci_id)] == "server"  # the next import uses the map


# --- health ---------------------------------------------------------------------------------------


async def _monitored(world: World, monetx: FakeMonetX) -> dict[str, MonitoredDevice]:
    monetx.devices = [
        {"id": "d1", "name": "db-01", "kind": "server"},
        {"id": "d2", "name": "db-02", "kind": "server"},
    ]
    monetx.health = {
        "d1": {"status": "critical", "problem_count": 2, "since": "2026-11-25T10:00:00+00:00"},
        "d2": {"status": "ok", "problem_count": 0},
    }
    created = (await _add(world, world.a)).json()
    await _run_now(world, world.a, created["id"])
    await _import(world, world.a)
    return await _devices(world, world.a)


def _ids(devices: dict[str, MonitoredDevice]) -> list[tuple[str, str]]:
    return [("ci_ids", str(d.ci_id)) for d in devices.values()]


async def test_health_maps_states_and_one_read_serves_many_readers(
    world: World, monetx: FakeMonetX
) -> None:
    devices = await _monitored(world, monetx)
    before = monetx.reads_of("/api/v1/health")
    for _ in range(3):
        found = await world.call(
            "GET", "/monitoring/health", world.a, world.a.admin, params=_ids(devices)
        )
        assert found.status_code == 200, found.text
    states = {i["ci_id"]: (i["state"], i["problem_count"]) for i in found.json()["items"]}
    assert states[str(devices["d1"].ci_id)] == ("down", 2)
    assert states[str(devices["d2"].ci_id)] == ("up", 0)
    assert monetx.reads_of("/api/v1/health") - before == 1  # cached 15 s, single flight


async def test_health_leaves_out_cis_the_reader_may_not_see(
    world: World, monetx: FakeMonetX
) -> None:
    devices = await _monitored(world, monetx)
    unseen = uuid.uuid4()
    found = await world.call(
        "GET",
        "/monitoring/health",
        world.b,
        world.b.admin,
        params=[*_ids(devices), ("ci_ids", str(unseen))],
    )
    assert found.status_code == 200, found.text
    assert found.json()["items"] == []  # another tenant's CIs and unknown IDs: absent


async def test_an_open_breaker_answers_unknown_without_asking(
    world: World, monetx: FakeMonetX
) -> None:
    devices = await _monitored(world, monetx)
    monetx.fail = "monitoring_unreachable"
    health.use_cache(None)  # a clean start (it also resets the breakers)
    for _ in range(3):  # the threshold; each read misses the cache, the breaker kept
        health._CACHE[0] = health.MemoryCache()  # noqa: SLF001 - an empty cache only
        await world.call("GET", "/monitoring/health", world.a, world.a.admin, params=_ids(devices))
    asked = monetx.reads_of("/api/v1/health")
    health._CACHE[0] = health.MemoryCache()  # noqa: SLF001 - an empty cache, the breaker kept
    found = await world.call(
        "GET", "/monitoring/health", world.a, world.a.admin, params=_ids(devices)
    )
    assert {(i["state"], i["reason"]) for i in found.json()["items"]} == {
        ("unknown", "monitoring_unreachable")
    }
    assert monetx.reads_of("/api/v1/health") == asked


async def test_without_the_feature_every_ci_is_unmonitored_and_monetx_is_not_asked(
    world: World, monetx: FakeMonetX, monkeypatch: pytest.MonkeyPatch
) -> None:
    devices = await _monitored(world, monetx)

    async def lapsed(_tenant: uuid.UUID, _feature: object) -> bool:
        return False

    monkeypatch.setattr(licensing, "has_feature", lapsed)
    before = len(monetx.reads)
    found = await world.call(
        "GET", "/monitoring/health", world.a, world.a.admin, params=_ids(devices)
    )
    assert {i["state"] for i in found.json()["items"]} == {"unmonitored"}
    assert len(monetx.reads) == before


async def test_a_change_of_health_emits_the_state_code_only(
    world: World, monetx: FakeMonetX
) -> None:
    devices = await _monitored(world, monetx)
    await world.call("GET", "/monitoring/health", world.a, world.a.admin, params=_ids(devices))
    monetx.health["d1"] = {"status": "up", "problem_count": 0}
    async with world.app.state.db.tenant_session(TenantContext(world.a.tenant)) as session:
        assert await health.refresh_tenant(session, world.app.state.settings) >= 1
    rows = await world.sql(
        "SELECT envelope->'payload' AS payload FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'monitoring_integrations.health.changed' ORDER BY created_at",
        world.a.tenant,
    )
    emitted = [json.loads(r["payload"]) for r in rows]
    assert emitted, "a change of health is an event"
    for data in emitted:  # IDs and the state code, nothing MonetX said beyond it
        assert set(data) <= {"event_id", "ci_id", "state", "occurred_at", "tenant_id"}, data


# --- the public secret store is owner-scoped (lane A's and lane C's S6 reviews) --------------


async def test_another_owners_secret_never_opens_even_by_its_reference(
    world: World, monetx: FakeMonetX
) -> None:
    """A mailbox's secret, read through the public store by its known ref: nothing."""
    del monetx
    from app.modules import integrations  # noqa: PLC0415 - the public store under test
    from app.modules.integrations.service import secrets as own_secrets  # noqa: PLC0415
    from app.modules.integrations.service.connections import key_ring  # noqa: PLC0415

    connection = (await _add(world, world.a)).json()
    settings = world.app.state.settings
    ring = key_ring(settings)
    assert ring is not None
    async with world.app.state.db.tenant_session(TenantContext(world.a.tenant)) as session:
        mailbox = uuid.uuid4()
        mailbox_ref = await own_secrets.put_owned(
            session,
            ring,
            owner_kind=own_secrets.OWNER_MAILBOX,
            owner_id=mailbox,
            role="client_secret",
            secret_type="client_secret",
            value=f"mailbox-{uuid.uuid4().hex}",
        )
        connection_id = uuid.UUID(connection["id"])
        # The mailbox's ref, asked for as monitoring's: nothing opens, nothing is described.
        assert (
            await integrations.read_connector_secret(
                session, settings, mailbox_ref,
                owner_kind="monitoring_connection", owner_id=connection_id,
            )
            is None
        )  # fmt: skip
        assert (
            await integrations.connector_secret_info(
                session, mailbox_ref, owner_kind="monitoring_connection", owner_id=connection_id
            )
            is None
        )
        # Integrations' own kinds are refused outright, on every call.
        for call in (
            integrations.store_connector_secret(
                session, settings, owner_kind=own_secrets.OWNER_MAILBOX, owner_id=mailbox,
                role="client_secret", secret_type="client_secret", value="x",
            ),
            integrations.forget_connector_secrets(
                session, owner_kind=own_secrets.OWNER_MAILBOX, owner_id=mailbox
            ),
            integrations.read_connector_secret(
                session, settings, mailbox_ref, owner_kind=own_secrets.OWNER_MAILBOX,
                owner_id=mailbox,
            ),
        ):  # fmt: skip
            with pytest.raises(ValueError, match="not an external connector"):
                await call
        # The mailbox's secret is still there and still its own.
        assert await own_secrets.read_owned(session, ring, mailbox_ref) is not None


# --- set-up goes through monitoring.manage, not a connector right (the coordinator's Q2) -----


async def _given_only(world: World, user: uuid.UUID, permissions: list[str]) -> None:
    created = await world.call(
        "POST", "/roles", world.a, world.a.admin,
        json={
            "name": f"Monitoring set-up {uuid.uuid4().hex[:6]}",
            "permissions": [{"permission": p, "scope": "all"} for p in permissions],
        },
    )  # fmt: skip
    assert created.status_code == 201, created.text
    assigned = await world.call(
        "PUT", f"/users/{user}/roles/{created.json()['id']}", world.a, world.a.admin
    )
    assert assigned.status_code in {200, 204}, assigned.text


async def _add_as(world: World, person: uuid.UUID) -> httpx.Response:
    return await world.call(
        "POST", BASE, world.a, person,
        json={"name": f"MonetX {uuid.uuid4().hex[:6]}", "base_url": "https://monetx.example.com",
              "token": TOKEN},
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )  # fmt: skip


def _monetx(catalogue: list[dict[str, Any]]) -> dict[str, Any]:
    (kind,) = [k for k in catalogue if k["code"] == "monetx"]
    return kind


async def test_a_connector_admin_without_monitoring_manage_cannot_set_monetx_up(
    world: World, monetx: FakeMonetX
) -> None:
    del monetx
    person = world.a.tech_b
    await _given_only(world, person, ["integrations.manage_email", "integrations.manage_identity"])
    seen = await world.call("GET", "/integrations/catalogue", world.a, person)
    assert seen.status_code == 200, seen.text
    kind = _monetx(seen.json())
    assert (kind["can_manage"], kind["manage_reason"]) == (False, "no_permission")
    assert (await _add_as(world, person)).status_code == 403


async def test_monitoring_manage_sets_monetx_up(world: World, monetx: FakeMonetX) -> None:
    del monetx
    [person] = await seed_users(world.db, world.a.tenant, [{"user_type": "technician"}])
    await _given_only(world, person, ["monitoring.manage", "integrations.view"])
    seen = await world.call("GET", "/integrations/catalogue", world.a, person)
    assert seen.status_code == 200, seen.text
    assert _monetx(seen.json())["can_manage"] is True
    added = await _add_as(world, person)
    assert added.status_code == 201, added.text


# --- open problems on the CI page and the stale hint (lane C's MonetX QA, 12-15) ------------------


async def _stored_problem(
    world: World, device: MonitoredDevice, external: str, state: str, severity: str
) -> None:
    async with world.app.state.db.tenant_session(TenantContext(world.a.tenant)) as session:
        await session.execute(
            text(
                "INSERT INTO monitoring_problems (id, tenant_id, connection_id, external_id,"
                " version, state, severity, device_ids, decision, opened_at, seen_at)"
                " VALUES (:i, :t, :c, :e, 1, :s, :v, CAST(:d AS jsonb), 'noted',"
                " now() - interval '1 hour', now())"
            ),
            {
                "i": uuid.uuid4(),
                "t": world.a.tenant,
                "c": device.connection_id,
                "e": external,
                "s": state,
                "v": severity,
                "d": json.dumps([device.external_id]),
            },
        )


async def test_a_cis_open_problems_show_with_live_titles_never_stored(
    world: World, monetx: FakeMonetX
) -> None:
    devices = await _monitored(world, monetx)
    d1 = devices["d1"]
    await _stored_problem(world, d1, "p-open", "open", "critical")
    await _stored_problem(world, d1, "p-gone", "recovered", "minor")
    title = f"CPU above 95% <b>{uuid.uuid4().hex[:6]}</b>"
    monetx.problems = [_live("p-open", title)]
    found = await world.call(
        "GET", "/monitoring/health/problems", world.a, world.a.admin, params={"ci_id": d1.ci_id}
    )
    assert found.status_code == 200, found.text
    body = found.json()
    assert body["titles_unavailable"] is False
    assert [(p["external_id"], p["severity"], p["title"]) for p in body["items"]] == [
        ("p-open", "critical", title)  # the recovered one is not open; the title as sent
    ]
    assert any(p == "/api/v1/problems" and q.get("device_ids") == "d1" for p, q in monetx.reads)
    stored = await world.sql(
        "SELECT count(*) AS n FROM monitoring_problems WHERE tenant_id = $1"
        " AND row_to_json(monitoring_problems)::text LIKE '%' || $2 || '%'",
        world.a.tenant,
        title,
    )
    assert stored[0]["n"] == 0  # read live, never kept
    # MonetX unreachable: the stored part still shows, without titles, never an error.
    monetx.fail = "monitoring_unreachable"
    found = await world.call(
        "GET", "/monitoring/health/problems", world.a, world.a.admin, params={"ci_id": d1.ci_id}
    )
    assert found.status_code == 200, found.text
    assert found.json()["titles_unavailable"] is True
    assert [(p["external_id"], p["title"]) for p in found.json()["items"]] == [("p-open", None)]
    # Another tenant's reader: 404, as for any CI it may not see.
    other = await world.call(
        "GET", "/monitoring/health/problems", world.b, world.b.admin, params={"ci_id": d1.ci_id}
    )
    assert other.status_code == 404, other.text


def _live(external: str, title: str, *, state: str = "open") -> dict[str, Any]:
    return {
        "id": external,
        "version": 1,
        "state": state,
        "severity": "critical",
        "title": title,
        "device_ids": ["d1"],
        "opened_at": "2026-12-15T08:00:00+00:00",
    }


async def test_open_problems_come_live_even_with_no_webhook_row(  # lane C, #955
    world: World, monetx: FakeMonetX
) -> None:
    devices = await _monitored(world, monetx)  # MonetX says d1 is down with problems
    d1 = devices["d1"]
    monetx.problems = [_live("p-live", "Link down"), _live("p-old", "Fixed", state="recovered")]
    found = await world.call(
        "GET", "/monitoring/health/problems", world.a, world.a.admin, params={"ci_id": d1.ci_id}
    )
    assert found.status_code == 200, found.text
    body = found.json()
    assert [(p["external_id"], p["severity"], p["state"], p["title"]) for p in body["items"]] == [
        ("p-live", "critical", "open", "Link down")  # no stored row needed; recovered left out
    ]
    assert body["titles_unavailable"] is False
    # A stored row MonetX's answer doesn't name has recovered (a missed webhook): left out.
    await _stored_problem(world, d1, "p-stored", "open", "minor")
    found = await world.call(
        "GET", "/monitoring/health/problems", world.a, world.a.admin, params={"ci_id": d1.ci_id}
    )
    assert [p["external_id"] for p in found.json()["items"]] == ["p-live"]
    # MonetX unreachable: the stored row stands in (no title), never an error.
    monetx.fail = "monitoring_unreachable"
    found = await world.call(
        "GET", "/monitoring/health/problems", world.a, world.a.admin, params={"ci_id": d1.ci_id}
    )
    assert found.status_code == 200, found.text
    assert found.json()["titles_unavailable"] is True
    assert [(p["external_id"], p["title"]) for p in found.json()["items"]] == [("p-stored", None)]


async def test_a_stale_device_says_since_when_and_tells_its_screens(
    world: World, monetx: FakeMonetX
) -> None:
    devices = await _monitored(world, monetx)
    seen_at = devices["d1"].last_seen_at
    monetx.devices = [d for d in monetx.devices if d["id"] != "d1"]  # d1 missed once: stale
    await _run_now(world, world.a, str(devices["d1"].connection_id))
    await _import(world, world.a)
    found = await world.call(
        "GET", "/monitoring/health", world.a, world.a.admin, params=_ids(devices)
    )
    since = {i["ci_id"]: i["not_seen_since"] for i in found.json()["items"]}
    assert since[str(devices["d2"].ci_id)] is None
    assert since[str(devices["d1"].ci_id)] is not None
    assert seen_at is not None
    assert since[str(devices["d1"].ci_id)].startswith(seen_at.isoformat()[:19])
    rows = await world.sql(
        "SELECT envelope->'payload' AS payload FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'monitoring_integrations.device.seen_changed'",
        world.a.tenant,
    )
    emitted = [json.loads(r["payload"]) for r in rows]
    assert [(e["ci_id"], e["state"]) for e in emitted] == [(str(devices["d1"].ci_id), "stale")]


# --- a device that returns after the import ended its CI (the coordinator's ruling E, 0252) ------


async def _ended_router(world: World, monetx: FakeMonetX) -> tuple[str, MonitoredDevice]:
    monetx.devices = [{"id": "r9", "name": "edge-r9", "kind": "router"}]
    created = (await _add(world, world.a)).json()
    await _run_now(world, world.a, created["id"])
    await _import(world, world.a)
    monetx.devices = []
    for _ in range(3):  # stale, stale, ended: the CI is retired by the import
        await _run_now(world, world.a, created["id"])
        await _import(world, world.a)
    return created["id"], (await _devices(world, world.a))["r9"]


async def _state_code(world: World, ci_id: uuid.UUID) -> str:
    rows = await world.sql(
        "SELECT s.api_name FROM cmdb_cis c JOIN cmdb_ci_states s ON s.id = c.state_id"
        " WHERE c.tenant_id = $1 AND c.id = $2",
        world.a.tenant,
        ci_id,
    )
    return str(rows[0]["api_name"])


async def _back(world: World, monetx: FakeMonetX, connection: str) -> MonitoredDevice:
    monetx.devices = [{"id": "r9", "name": "edge-r9", "kind": "router"}]
    await _run_now(world, world.a, connection)
    await _import(world, world.a)
    return (await _devices(world, world.a))["r9"]


async def _seen_again(world: World, ci_id: uuid.UUID) -> Any:  # noqa: ANN401 - JSON value
    found = await world.call(
        "GET", "/monitoring/health", world.a, world.a.admin, params=[("ci_ids", str(ci_id))]
    )
    assert found.status_code == 200, found.text
    return found.json()["items"][0]["seen_again_since"]


async def test_a_returning_device_restores_its_ci_when_nobody_changed_the_state(
    world: World, monetx: FakeMonetX
) -> None:
    connection, device = await _ended_router(world, monetx)
    assert await _state_code(world, device.ci_id) == "retired"
    back = await _back(world, monetx, connection)
    assert await _state_code(world, device.ci_id) == "in_use"  # the state it had, not a default
    assert (back.state, back.pre_end_state_id, back.seen_again_at) == ("seen", None, None)
    history = await world.sql(
        "SELECT field, source FROM field_changes WHERE tenant_id = $1 AND record_type = 'ci'"
        " AND record_id = $2 AND field = 'monitored_restored'",
        world.a.tenant,
        device.ci_id,
    )
    assert [(r["field"], r["source"]) for r in history] == [("monitored_restored", "integration")]
    events = await world.sql(
        "SELECT 1 FROM outbox_events WHERE tenant_id = $1 AND event_type = 'cmdb.ci.updated'"
        " AND envelope->'payload'->>'ci_id' = $2",
        world.a.tenant,
        str(device.ci_id),
    )
    assert events  # the screens hear of it
    assert await _seen_again(world, device.ci_id) is None


async def test_a_returning_device_never_overrides_a_persons_change_it_shows_a_hint(
    world: World, monetx: FakeMonetX
) -> None:
    connection, device = await _ended_router(world, monetx)
    ci = await _ci(world, world.a, device.ci_id)
    states = await world.call("GET", "/cmdb/ci-states", world.a, world.a.admin)
    ids = {s["api_name"]: s["id"] for s in states.json()["items"]}
    # A person moves it out of retired and back: the state still reads "retired", but it is
    # theirs now, so the import never puts it back.
    version = ci["version"]
    for state in ("under_maintenance", "retired"):
        saved = await world.call(
            "PATCH",
            f"/cmdb/cis/{device.ci_id}",
            world.a,
            world.a.admin,
            json={"state_id": ids[state]},
            headers={"If-Match": f'"{version}"'},
        )
        assert saved.status_code == 200, saved.text
        version = saved.json()["version"]
    await _back(world, monetx, connection)
    assert await _state_code(world, device.ci_id) == "retired"  # a person decides
    assert await _seen_again(world, device.ci_id) is not None  # "Seen in MonetX again since"
    # Once a person brings it back into use, the hint goes at the next import.
    saved = await world.call(
        "PATCH",
        f"/cmdb/cis/{device.ci_id}",
        world.a,
        world.a.admin,
        json={"state_id": ids["in_use"]},
        headers={"If-Match": f'"{version}"'},
    )
    assert saved.status_code == 200, saved.text
    await _back(world, monetx, connection)
    assert await _seen_again(world, device.ci_id) is None


async def test_a_ci_ended_before_0252_takes_the_hint_never_a_null_state(
    world: World, monetx: FakeMonetX
) -> None:
    connection, device = await _ended_router(world, monetx)
    await world.sql(  # as a CI the import ended before 0252: no earlier state kept
        "UPDATE monitoring_devices SET pre_end_state_id = NULL, ended_version = NULL"
        " WHERE tenant_id = $1 AND id = $2",
        world.a.tenant,
        device.id,
    )
    await _back(world, monetx, connection)
    assert await _state_code(world, device.ci_id) == "retired"
    assert await _seen_again(world, device.ci_id) is not None


async def test_an_existing_tenant_gets_the_new_network_link_type(world: World) -> None:
    """ensure_types adds a built-in the tenant lacks (Haider 12-15: network_link, MonetX's links),
    so a tenant made before this release has it too; its other types are left as they are."""
    first = await world.call("GET", "/cmdb/relationship-types", world.a, world.a.admin)
    assert first.status_code == 200, first.text
    assert "network_link" in {t["code"] for t in first.json()["items"]}
    await world.sql(  # as a tenant from before this release: the type never made
        "DELETE FROM cmdb_relationship_types WHERE tenant_id = $1 AND code = 'network_link'",
        world.a.tenant,
    )
    again = await world.call("GET", "/cmdb/relationship-types", world.a, world.a.admin)
    codes = [t["code"] for t in again.json()["items"]]
    assert codes.count("network_link") == 1
    assert codes.count("connected_to") == 1  # never made twice
