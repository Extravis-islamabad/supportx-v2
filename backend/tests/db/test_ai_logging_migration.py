"""Migration 0214 (WP-059a S4): the downgrade refuses while a tenant holds anything 0214 added.

Rule 5h: a downgrade never drops a tenant's data or silently undoes its choice. Each of these
refuses on its own, tenant by tenant: a new outcome, a rating or edit ratio, a row of who a call
is about (erasure clears the calls about a person through it), and text storage switched off
(dropping the column would start storing masked prompts and answers again). With none of them,
0214 goes down and up again. The behaviour itself: tests/db/test_ai_logging.py.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0214-1"  # 0214's down revision, whichever main's head it is re-pointed onto


Statement = tuple[str, tuple[object, ...]]


async def _run(url: str, tenant: uuid.UUID, *statements: Statement) -> None:
    conn = await asyncpg.connect(url)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            for sql, args in statements:
                await conn.execute(sql, *args)
    finally:
        await conn.close()


async def _tenant_with_a_call(url: str) -> tuple[uuid.UUID, uuid.UUID]:
    """A tenant with its AI settings and one plain call (nothing 0214 added)."""
    tenant, call = uuid.uuid4(), uuid.uuid4()
    conn = await asyncpg.connect(url)
    try:
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'AI log', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
    finally:
        await conn.close()
    await _run(
        url,
        tenant,
        ("INSERT INTO ai_settings (tenant_id) VALUES ($1)", (tenant,)),
        (
            (
                "INSERT INTO ai_calls (id, tenant_id, feature, provider, model, status, outcome)"
                " VALUES ($1, $2, 'summarise', 'local', 'small', 'ok', 'accepted')"
            ),
            (call, tenant),
        ),
    )
    return tenant, call


def test_0214_downgrade_refuses_while_a_tenant_holds_what_it_added(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to="0214")
    try:
        url = database.admin_url
        tenant, call = asyncio.run(_tenant_with_a_call(url))
        person = uuid.uuid4()
        held: tuple[tuple[Statement, Statement, str], ...] = (
            (
                ("UPDATE ai_calls SET outcome = 'rejected' WHERE id = $1", (call,)),
                ("UPDATE ai_calls SET outcome = 'accepted' WHERE id = $1", (call,)),
                "AI outcomes 0214 added",
            ),
            (
                ("UPDATE ai_calls SET rating = -1 WHERE id = $1", (call,)),
                ("UPDATE ai_calls SET rating = NULL WHERE id = $1", (call,)),
                "rated or edited",
            ),
            (
                ("UPDATE ai_calls SET edit_ratio = 40 WHERE id = $1", (call,)),
                ("UPDATE ai_calls SET edit_ratio = NULL WHERE id = $1", (call,)),
                "rated or edited",
            ),
            (
                (
                    "INSERT INTO ai_call_people VALUES ($1, $2, $3)",
                    (tenant, call, person),
                ),
                ("DELETE FROM ai_call_people WHERE call_id = $1", (call,)),
                "linked to people",
            ),
            (
                ("UPDATE ai_settings SET store_text = false", ()),
                ("UPDATE ai_settings SET store_text = true", ()),
                "keeps no AI call text",
            ),
        )
        for hold, clear, reason in held:
            asyncio.run(_run(url, tenant, hold))
            with pytest.raises(Exception, match=f"downgrade refused: tenant {tenant} .*{reason}"):
                db_testing.downgrade(database.migrator_url, BEFORE)
            asyncio.run(_run(url, tenant, clear))
        # Nothing 0214 added is held: down, and up again.
        db_testing.downgrade(database.migrator_url, BEFORE)
        db_testing.migrate(database.migrator_url, "0214")
    finally:
        db_testing.destroy(db_config, database)
