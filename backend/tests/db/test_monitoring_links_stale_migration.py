"""Migration 0252: link staleness and the MonetX kind maps (REQ-CMDB-013/014), expand only.

An existing import link becomes `seen` with no misses (the server defaults fill every row: no
per-tenant data step), and a connection's kind maps start empty (the built-in map, so an upgrade
changes no import). Up, down and up again; the downgrade refuses (rule 5h) while a tenant has a
kind map set, and goes back cleanly once cleared, deleting only ended import links (the old
state). The models match the schema in
tests/db/test_migrations_and_guard.py. The behaviour: tests/db/test_monitoring_integrations.py.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0243"  # 0252's down revision (re-pointed at its queue turn)
AFTER = "0252"
SET_MAP = 'UPDATE monitoring_connections SET link_kinds = \'{"uplink": "depends_on"}\''
ADD_ENDED = (
    "INSERT INTO monitoring_links (id, tenant_id, connection_id, external_id, relationship_id,"
    " state, missed_runs) SELECT gen_random_uuid(), tenant_id, connection_id, 'lnk-ended',"
    " gen_random_uuid(), 'ended', 3 FROM monitoring_links LIMIT 1"
)


async def _columns(url: str) -> set[tuple[str, str]]:
    conn = await asyncpg.connect(url)
    try:
        rows = await conn.fetch(
            "SELECT table_name, column_name FROM information_schema.columns"
            " WHERE (table_name = 'monitoring_links' AND column_name IN"
            " ('state', 'missed_runs', 'last_seen_at'))"
            " OR (table_name = 'cmdb_relationships' AND column_name = 'stale_since')"
            " OR (table_name = 'monitoring_connections' AND column_name IN"
            " ('device_kinds', 'link_kinds'))"
            " OR (table_name = 'monitoring_devices' AND column_name IN"
            " ('pre_end_state_id', 'ended_version', 'seen_again_at'))"
        )
        return {(r["table_name"], r["column_name"]) for r in rows}
    finally:
        await conn.close()


async def _seed(url: str) -> uuid.UUID:
    """One tenant with a connection and an import link made before 0252."""
    conn = await asyncpg.connect(url)
    try:
        tenant, connection = uuid.uuid4(), uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'MonetX links', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            await conn.execute(
                "INSERT INTO monitoring_connections (id, tenant_id, name, base_url)"
                " VALUES ($1, $2, 'MonetX', 'https://m.example.com')",
                connection,
                tenant,
            )
            await conn.execute(
                "INSERT INTO monitoring_links"
                " (id, tenant_id, connection_id, external_id, relationship_id)"
                " VALUES ($1, $2, $3, 'lnk-1', $4)",
                uuid.uuid4(),
                tenant,
                connection,
                uuid.uuid4(),
            )
        return tenant
    finally:
        await conn.close()


async def _as_tenant(url: str, tenant: uuid.UUID, sql: str) -> list[asyncpg.Record]:
    conn = await asyncpg.connect(url)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            return list(await conn.fetch(sql))
    finally:
        await conn.close()


def test_0252_fills_existing_rows_round_trips_and_refuses_while_data_needs_it(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    url = database.admin_url
    try:
        assert asyncio.run(_columns(url)) == set()
        tenant = asyncio.run(_seed(url))
        db_testing.migrate(database.migrator_url, AFTER)
        assert len(asyncio.run(_columns(url))) == 9  # the nine new columns
        links = asyncio.run(
            _as_tenant(url, tenant, "SELECT state, missed_runs, last_seen_at FROM monitoring_links")
        )
        assert [(r["state"], r["missed_runs"], r["last_seen_at"]) for r in links] == [
            ("seen", 0, None)
        ]
        maps = asyncio.run(
            _as_tenant(url, tenant, "SELECT device_kinds, link_kinds FROM monitoring_connections")
        )
        assert [(r["device_kinds"], r["link_kinds"]) for r in maps] == [("{}", "{}")]
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_columns(url)) == set()
        db_testing.migrate(database.migrator_url, AFTER)
        # A kind map is the admin's own data: down refuses until it is cleared.
        asyncio.run(_as_tenant(url, tenant, SET_MAP))
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        assert len(asyncio.run(_columns(url))) == 9  # the refusal changed nothing
        asyncio.run(_as_tenant(url, tenant, "UPDATE monitoring_connections SET link_kinds = '{}'"))
        # An ended import link goes on the way down (the import deleted it before 0252); a
        # current one stays.
        asyncio.run(_as_tenant(url, tenant, ADD_ENDED))
        db_testing.downgrade(database.migrator_url, BEFORE)  # the clean down
        assert asyncio.run(_columns(url)) == set()
        left = asyncio.run(_as_tenant(url, tenant, "SELECT external_id FROM monitoring_links"))
        assert [r["external_id"] for r in left] == ["lnk-1"]
    finally:
        db_testing.destroy(db_config, database)
