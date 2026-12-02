"""Migration 0299 (knowledge reminders; placeholder number) never loses data.

Up, down and up again while no tenant has a reminder row; refused once one does (rule 5h). The
table forces RLS from the start. The behaviour: tests/db/test_kb_reminders.py.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

REVISION = "0299"  # PLACEHOLDER: renumbered with the coordinator's number
BEFORE = "0208"  # its down revision


async def _state(url: str) -> tuple[bool, bool]:
    """Whether the table exists, and whether it forces RLS."""
    conn = await asyncpg.connect(url)
    try:
        row = await conn.fetchrow(
            "SELECT relrowsecurity AND relforcerowsecurity AS forced FROM pg_class"
            " WHERE oid = to_regclass('kb_reminders')"
        )
        return row is not None, bool(row and row["forced"])
    finally:
        await conn.close()


async def _with_a_reminder(url: str) -> None:
    conn = await asyncpg.connect(url)
    try:
        tenant, topic, article, owner = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Reminders', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            await conn.execute(
                "INSERT INTO users (id, tenant_id, display_name, first_name, user_type)"
                " VALUES ($1, $2, 'Owner', 'Owner', 'technician')",
                owner,
                tenant,
            )
            await conn.execute(
                "INSERT INTO kb_types (tenant_id, code, review_months) VALUES ($1, 'how_to', 12)",
                tenant,
            )
            await conn.execute(
                "INSERT INTO kb_topics (id, tenant_id, depth, names)"
                ' VALUES ($1, $2, 1, \'{"en": "T"}\')',
                topic,
                tenant,
            )
            await conn.execute(
                "INSERT INTO kb_articles (id, tenant_id, display_id, topic_id, type_code, owner_id)"
                " VALUES ($1, $2, 'KB-1', $3, 'how_to', $4)",
                article,
                tenant,
                topic,
                owner,
            )
            await conn.execute(
                "INSERT INTO kb_reminders (id, tenant_id, article_id, kind, for_date, sent_on)"
                " VALUES ($1, $2, $3, 'review_soon', current_date + 14, current_date)",
                uuid.uuid4(),
                tenant,
                article,
            )
    finally:
        await conn.close()


def test_0299_upgrades_downgrades_and_refuses_while_a_reminder_exists(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        assert asyncio.run(_state(database.admin_url)) == (False, False)
        db_testing.migrate(database.migrator_url, REVISION)
        assert asyncio.run(_state(database.admin_url)) == (True, True)
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_state(database.admin_url)) == (False, False)
        db_testing.migrate(database.migrator_url, REVISION)
        asyncio.run(_with_a_reminder(database.admin_url))
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_state(database.admin_url)) == (True, True)
    finally:
        db_testing.destroy(db_config, database)
