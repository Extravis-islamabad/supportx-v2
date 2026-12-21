"""Migration 0282 (WP-065 L6): software licence expiry reminders.

Up, down and up again; the table forces RLS and the app may only add rows; refused while a
tenant has a reminder (rule 5h).
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0281"  # 0282's down revision (re-pointed with it at its queue turn)


async def _app_grants(url: str) -> set[str]:
    conn = await asyncpg.connect(url)
    try:
        rows = await conn.fetch(
            "SELECT privilege_type FROM information_schema.role_table_grants"
            " WHERE table_name = 'software_licence_reminders' AND grantee = 'supportx_app'"
        )
        return {r["privilege_type"] for r in rows}
    finally:
        await conn.close()


async def _forced(url: str) -> bool | None:
    conn = await asyncpg.connect(url)
    try:
        found = await conn.fetchval(
            "SELECT relforcerowsecurity FROM pg_class WHERE relname = 'software_licence_reminders'"
        )
        return None if found is None else bool(found)
    finally:
        await conn.close()


async def _a_reminder(url: str) -> None:
    conn = await asyncpg.connect(url)
    try:
        tenant = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Reminders', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            stype, new, old, kind, licence = (uuid.uuid4() for _ in range(5))
            await conn.execute(
                "INSERT INTO software_types (id, tenant_id, meaning, system)"
                " VALUES ($1, $2, 'unidentified', true)",
                stype, tenant,
            )  # fmt: skip
            for title, name in ((new, "Office 2024"), (old, "Office 2021")):
                await conn.execute(
                    "INSERT INTO software_titles (id, tenant_id, name, type_id)"
                    " VALUES ($1, $2, $3, $4)",
                    title, tenant, name, stype,
                )  # fmt: skip
            await conn.execute(
                "INSERT INTO software_licence_types (id, tenant_id, code, system, tracked_by,"
                " allowance) VALUES ($1, $2, 'volume', true, 'computer', 'volume')",
                kind, tenant,
            )  # fmt: skip
            await conn.execute(
                "INSERT INTO software_licences (id, tenant_id, display_id, title_id,"
                " licence_type_id, quantity) VALUES ($1, $2, 'LIC-1', $3, $4, 5)",
                licence, tenant, new, kind,
            )  # fmt: skip
            await conn.execute(
                "INSERT INTO software_licence_reminders (id, tenant_id, licence_id, expires_on,"
                " days) VALUES ($1, $2, $3, '2027-03-31', 30)",
                uuid.uuid4(), tenant, licence,
            )  # fmt: skip
    finally:
        await conn.close()


def test_0282_up_down_up_forced_rls_append_only_and_refused_while_held(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        db_testing.migrate(database.migrator_url, "0282")
        assert asyncio.run(_forced(database.admin_url)) is True
        assert asyncio.run(_app_grants(database.admin_url)) == {"SELECT", "INSERT"}
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_forced(database.admin_url)) is None
        db_testing.migrate(database.migrator_url, "0282")
        asyncio.run(_a_reminder(database.admin_url))
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
    finally:
        db_testing.destroy(db_config, database)
