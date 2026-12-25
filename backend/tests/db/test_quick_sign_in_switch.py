"""D-245: a QA tenant's own dev-only quick sign-in switch (Haider 12-25).

Real PostgreSQL with RLS. Only a tenant on the configured list of non-production tenant IDs may
turn it on; off by default; every switch audited; If-Match; 404 unless the dev-only quick
sign-in is on; tenant A can neither read nor write tenant B's switch.
"""

import json
import uuid
from typing import Any

import asyncpg
import pytest

from app.core.tenancy import TenantContext
from app.modules.identity_access.service import quick_sign_in_settings as quick_settings
from tests.app_state import set_state
from tests.db.test_identity_api import World, _admin_rows, world
from tooling import qa_tenants

pytestmark = pytest.mark.db

__all__ = ["world"]  # the fixture, re-used

PATH = "/identity/quick-sign-in"


@pytest.fixture
def dev(world: World, monkeypatch: pytest.MonkeyPatch) -> World:
    """The world with the dev-only quick sign-in on and tenant A (only) on the QA list."""
    settings = world.app.state.settings.model_copy(
        update={"dev_quick_sign_in": True, "qa_tenant_ids": [world.a.tenant]}
    )
    set_state(monkeypatch, world.app.state, "settings", settings)
    return world


async def _put(world: World, org: Any, *, enabled: bool, version: int) -> Any:  # noqa: ANN401 - JSON
    return await world.call(
        "PUT", PATH, org, json={"enabled": enabled}, headers={"If-Match": f'"{version}"'}
    )


async def test_it_does_not_exist_unless_the_dev_quick_sign_in_is_on(world: World) -> None:
    assert (await world.call("GET", PATH, world.a)).status_code == 404
    assert (await _put(world, world.a, enabled=True, version=0)).status_code == 404


async def test_off_by_default_and_only_a_qa_tenant_may_turn_it_on(dev: World) -> None:
    world = dev
    for org, qa in ((world.a, True), (world.b, False)):
        found = await world.call("GET", PATH, org)
        assert found.status_code == 200, found.text
        assert found.json() == {"enabled": False, "qa_tenant": qa, "version": 0}
    refused = await _put(world, world.b, enabled=True, version=0)
    assert refused.status_code == 422, refused.text
    assert refused.json()["errors"][0]["code"] == "quick_sign_in_not_qa_tenant"
    assert (await world.call("GET", PATH, world.b)).json()["enabled"] is False


async def test_every_switch_is_audited_and_follows_if_match(dev: World) -> None:
    world = dev
    a = world.a
    on = await _put(world, a, enabled=True, version=0)
    assert on.status_code == 200, on.text
    assert on.json() == {"enabled": True, "qa_tenant": True, "version": 1}
    assert on.headers["ETag"] == '"1"'
    stale = await _put(world, a, enabled=False, version=0)
    assert stale.status_code == 409, stale.text
    off = await _put(world, a, enabled=False, version=1)
    assert off.status_code == 200, off.text
    same = await _put(world, a, enabled=False, version=2)  # nothing changes: no entry
    assert same.status_code == 200, same.text
    rows = await _admin_rows(
        world.db,
        "SELECT details FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'identity.quick_sign_in_changed' AND outcome = 'done' ORDER BY occurred_at",
        a.tenant,
    )
    details = [json.loads(r["details"]) for r in rows]  # jsonb comes back as text
    changes = [(d["enabled.before"], d["enabled.after"]) for d in details]
    assert changes == [(False, True), (True, False)]


async def test_a_tenant_taken_off_the_list_stops_whatever_its_switch_says(
    dev: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = dev
    a = world.a
    assert (await _put(world, a, enabled=True, version=0)).status_code == 200
    settings = world.app.state.settings
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        assert await quick_settings.enabled_for(session, settings, a.tenant) is True
    off_list = settings.model_copy(update={"qa_tenant_ids": []})
    set_state(monkeypatch, world.app.state, "settings", off_list)
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        assert await quick_settings.enabled_for(session, off_list, a.tenant) is False


async def test_a_tenant_never_reads_or_writes_anothers_switch(dev: World) -> None:
    world = dev
    assert (await _put(world, world.a, enabled=True, version=0)).status_code == 200
    conn = await asyncpg.connect(world.db.app_direct_url)
    try:
        async with conn.transaction():
            await conn.execute(f"SET LOCAL app.tenant_id = '{world.b.tenant}'")
            assert await conn.fetch("SELECT tenant_id FROM quick_sign_in_settings") == []
        async with conn.transaction():
            await conn.execute(f"SET LOCAL app.tenant_id = '{world.b.tenant}'")
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await conn.execute(
                    "INSERT INTO quick_sign_in_settings (tenant_id, enabled) VALUES ($1, true)",
                    world.a.tenant,
                )
        async with conn.transaction():
            await conn.execute(f"SET LOCAL app.tenant_id = '{world.b.tenant}'")
            changed = await conn.execute(
                "UPDATE quick_sign_in_settings SET enabled = false WHERE tenant_id = $1",
                world.a.tenant,
            )
            assert changed == "UPDATE 0"
    finally:
        await conn.close()
    assert (await world.call("GET", PATH, world.a)).json()["enabled"] is True


async def test_the_start_records_its_qa_tenants_availability(dev: World) -> None:
    world = dev
    a = world.a
    assert (await _put(world, a, enabled=True, version=0)).status_code == 200
    await quick_settings.record_availability(world.app.state.db, world.app.state.settings)
    unknown = uuid.uuid4()  # a listed ID that isn't a tenant: logged, never stops the start
    await quick_settings.record_availability(
        world.app.state.db,
        world.app.state.settings.model_copy(update={"qa_tenant_ids": [unknown]}),
    )
    rows = await _admin_rows(
        world.db,
        "SELECT object_id, details FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'identity.quick_sign_in_available'",
        a.tenant,
    )
    found = [(r["object_id"], json.loads(r["details"])["enabled"]) for r in rows]
    assert found == [(str(a.tenant), True)]


async def test_the_dev_tool_switches_listed_tenants_on_once_audited(dev: World) -> None:
    """`make qa-tenants`: the console's service and audit; a second run changes nothing."""
    world = dev
    a = world.a
    ids = [a.tenant]
    for _ in range(2):
        changed = await qa_tenants.switch_on(world.db.app_url, world.app.state.settings, ids)
        assert changed == ([a.tenant] if _ == 0 else [])
    assert (await world.call("GET", PATH, a)).json()["enabled"] is True
    rows = await _admin_rows(
        world.db,
        "SELECT actor_id FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'identity.quick_sign_in_changed'",
        a.tenant,
    )
    assert len(rows) == 1
    # Switched off (for the demo), the dev set-up never turns it back on (lane C, #1085).
    assert (await _put(world, a, enabled=False, version=1)).status_code == 200
    assert await qa_tenants.switch_on(world.db.app_url, world.app.state.settings, ids) == []
    assert (await world.call("GET", PATH, a)).json()["enabled"] is False
