"""Migration 0253 (WP-065 L1): the software catalogue's five tables.

Up, down and up again; built-in types alone never block the downgrade (they're seeded rows);
once a tenant holds a title, the downgrade is refused (rule 5h) and the tables stay.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0245"  # 0253's down revision (re-pointed with it at its queue turn)
TABLES = (
    "software_manufacturers",
    "software_categories",
    "software_types",
    "software_titles",
    "software_suite_members",
)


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


async def _tenant_with(url: str, *, title: bool) -> None:
    """A tenant with the six built-in types, and (`title`) one title of its own."""
    conn = await asyncpg.connect(url)
    try:
        tenant = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Software', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            kinds = ("managed", "prohibited", "freeware", "shareware", "excluded", "unidentified")
            ids = {}
            for meaning in kinds:
                ids[meaning] = uuid.uuid4()
                await conn.execute(
                    "INSERT INTO software_types (id, tenant_id, meaning, system)"
                    " VALUES ($1, $2, $3, true)",
                    ids[meaning],
                    tenant,
                    meaning,
                )
            if title:
                await conn.execute(
                    "INSERT INTO software_titles (id, tenant_id, name, type_id)"
                    " VALUES ($1, $2, 'Office', $3)",
                    uuid.uuid4(),
                    tenant,
                    ids["unidentified"],
                )
    finally:
        await conn.close()


def test_0253_up_down_up_and_refused_while_a_tenant_holds_a_title(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        db_testing.migrate(database.migrator_url, "0253")
        assert asyncio.run(_tables(database.admin_url)) == set(TABLES)
        # Built-in types alone are seeded rows, not anyone's work: the downgrade goes through.
        asyncio.run(_tenant_with(database.admin_url, title=False))
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_tables(database.admin_url)) == set()
        db_testing.migrate(database.migrator_url, "0253")
        asyncio.run(_tenant_with(database.admin_url, title=True))
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_tables(database.admin_url)) == set(TABLES)
    finally:
        db_testing.destroy(db_config, database)
