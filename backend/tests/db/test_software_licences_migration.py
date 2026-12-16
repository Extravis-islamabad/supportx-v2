"""Migration 0254 (WP-065 L2): software licence types and licences.

Up, down and up again; built-in licence types alone never block the downgrade (seeded rows);
once a tenant holds a licence, the downgrade is refused (rule 5h) and the tables stay.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0253"  # 0254's down revision (re-pointed with it at its queue turn)
TABLES = ("software_licence_types", "software_licences")


async def _tables(url: str) -> set[str]:
    conn = await asyncpg.connect(url)
    try:
        rows = await conn.fetch(
            "SELECT table_name FROM information_schema.tables WHERE table_name = ANY($1::text[])",
            list(TABLES),
        )
        return {r["table_name"] for r in rows}
    finally:
        await conn.close()


async def _tenant_with(url: str, *, licence: bool) -> None:
    """A tenant with one built-in licence type and (`licence`) a title with a licence."""
    conn = await asyncpg.connect(url)
    try:
        tenant = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Licences', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            kind = uuid.uuid4()
            await conn.execute(
                "INSERT INTO software_licence_types (id, tenant_id, code, system, tracked_by,"
                " allowance) VALUES ($1, $2, 'single', true, 'computer', 'single')",
                kind,
                tenant,
            )
            if licence:
                unidentified, title = uuid.uuid4(), uuid.uuid4()
                await conn.execute(
                    "INSERT INTO software_types (id, tenant_id, meaning, system)"
                    " VALUES ($1, $2, 'unidentified', true)",
                    unidentified,
                    tenant,
                )
                await conn.execute(
                    "INSERT INTO software_titles (id, tenant_id, name, type_id)"
                    " VALUES ($1, $2, 'Office', $3)",
                    title,
                    tenant,
                    unidentified,
                )
                await conn.execute(
                    "INSERT INTO software_licences (id, tenant_id, display_id, title_id,"
                    " licence_type_id) VALUES ($1, $2, 'LIC-1', $3, $4)",
                    uuid.uuid4(),
                    tenant,
                    title,
                    kind,
                )
    finally:
        await conn.close()


def test_0254_up_down_up_and_refused_while_a_tenant_holds_a_licence(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        db_testing.migrate(database.migrator_url, "0254")
        assert asyncio.run(_tables(database.admin_url)) == set(TABLES)
        asyncio.run(_tenant_with(database.admin_url, licence=False))
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_tables(database.admin_url)) == set()
        db_testing.migrate(database.migrator_url, "0254")
        asyncio.run(_tenant_with(database.admin_url, licence=True))
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_tables(database.admin_url)) == set(TABLES)
    finally:
        db_testing.destroy(db_config, database)
