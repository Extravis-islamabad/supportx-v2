"""Migration 0296 (ADR-055: skipped claims) never loses data (rule 5h).

Up, down and up again while no claim is skipped; existing claims read `applied`; the CHECK
refuses an unknown outcome; the downgrade is refused once a tenant holds a skipped claim.
The behaviour: tests/events/test_read_only_consumers.py.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0208"  # 0296's down revision (placeholder number; re-pointed at its queue turn)
AFTER = "0296"


async def _columns(url: str) -> set[str]:
    conn = await asyncpg.connect(url)
    try:
        rows = await conn.fetch(
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_name = 'processed_events'"
        )
        return {r["column_name"] for r in rows}
    finally:
        await conn.close()


async def _tenant(url: str) -> uuid.UUID:
    conn = await asyncpg.connect(url)
    try:
        tenant = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Claims', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        return tenant
    finally:
        await conn.close()


async def _claim(url: str, tenant: uuid.UUID, outcome: str | None = None) -> str:
    """Insert a claim in the tenant (outcome None: the column's default); its stored outcome."""
    conn = await asyncpg.connect(url)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            event = uuid.uuid4()
            if outcome is None:
                await conn.execute(
                    "INSERT INTO processed_events (tenant_id, consumer, event_id)"
                    " VALUES ($1, 'probe__claims', $2)",
                    tenant,
                    event,
                )
            else:
                await conn.execute(
                    "INSERT INTO processed_events (tenant_id, consumer, event_id, outcome,"
                    " event_type) VALUES ($1, 'probe__claims', $2, $3, 'probe.item.happened')",
                    tenant,
                    event,
                    outcome,
                )
            return str(
                await conn.fetchval(
                    "SELECT outcome FROM processed_events WHERE event_id = $1", event
                )
            )
    finally:
        await conn.close()


def test_0296_upgrades_downgrades_and_refuses_while_a_claim_is_skipped(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        tenant = asyncio.run(_tenant(database.admin_url))
        db_testing.migrate(database.migrator_url, AFTER)
        assert {"outcome", "event_type"} <= asyncio.run(_columns(database.admin_url))
        assert asyncio.run(_claim(database.admin_url, tenant)) == "applied"  # the default
        with pytest.raises(asyncpg.CheckViolationError):
            asyncio.run(_claim(database.admin_url, tenant, "replayed"))
        db_testing.downgrade(database.migrator_url, BEFORE)  # only applied claims: allowed
        assert not {"outcome", "event_type"} & asyncio.run(_columns(database.admin_url))
        db_testing.migrate(database.migrator_url, AFTER)
        assert asyncio.run(_claim(database.admin_url, tenant, "skipped_read_only")) == (
            "skipped_read_only"
        )
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        assert "outcome" in asyncio.run(_columns(database.admin_url))
    finally:
        db_testing.destroy(db_config, database)
