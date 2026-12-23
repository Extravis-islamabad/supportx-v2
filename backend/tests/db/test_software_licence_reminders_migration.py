"""Migration 0282 (WP-065 L6): software licence expiry reminders.

Up, down and up again; the table forces RLS and the app may only add rows; refused while a
tenant has a reminder (rule 5h); the shared file CHECKs main's head defines (0269) survive every
step unchanged.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0269"  # 0282's down revision (main's head at its queue turn, after #988)


# Shared CHECKs other migrations rewrite (0269 added the owner 'import_run' and the source
# 'import'; the owner 'software_licence' is L5's):
# 0282 must leave them exactly as main's head has them (the coordinator, 12-23).
SHARED_CHECKS = ("ck_file_links_owner_type", "ck_files_source")


async def _checks(url: str) -> dict[str, str]:
    conn = await asyncpg.connect(url)
    try:
        rows = await conn.fetch(
            "SELECT conname, pg_get_constraintdef(oid) AS definition FROM pg_constraint"
            " WHERE conname = ANY($1::text[])",
            list(SHARED_CHECKS),
        )
        return {r["conname"]: r["definition"] for r in rows}
    finally:
        await conn.close()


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
        earlier = asyncio.run(_checks(database.admin_url))
        assert set(earlier) == set(SHARED_CHECKS)
        assert "'software_licence'" in earlier["ck_file_links_owner_type"]
        assert "'import_run'" in earlier["ck_file_links_owner_type"]
        assert "'import'" in earlier["ck_files_source"]
        db_testing.migrate(database.migrator_url, "0282")
        assert asyncio.run(_checks(database.admin_url)) == earlier
        assert asyncio.run(_forced(database.admin_url)) is True
        assert asyncio.run(_app_grants(database.admin_url)) == {"SELECT", "INSERT"}
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_forced(database.admin_url)) is None
        assert asyncio.run(_checks(database.admin_url)) == earlier
        db_testing.migrate(database.migrator_url, "0282")
        assert asyncio.run(_checks(database.admin_url)) == earlier
        asyncio.run(_a_reminder(database.admin_url))
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
    finally:
        db_testing.destroy(db_config, database)
