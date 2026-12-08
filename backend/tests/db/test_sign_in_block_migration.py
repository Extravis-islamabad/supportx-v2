"""Migration 0236: SupportX's own sign-in block (D-209), expand only.

Up adds the block's columns and its checks; down refuses (rule 5h) while any tenant has a blocked
person, since dropping the columns would let them sign in again, and goes back cleanly with none.
"""

import asyncio
import importlib.util
import uuid
from pathlib import Path

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db


def _down_revision() -> str:
    """0236's own parent, so a re-point at its queue turn needs no edit here."""
    path = Path(__file__).parents[2] / "migrations" / "versions" / "0236_sign_in_block.py"
    spec = importlib.util.spec_from_file_location("migration_0236", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    parent = module.down_revision
    assert isinstance(parent, str)
    return parent


async def _blocked(admin_url: str, *, lift: bool = False) -> None:
    conn = await asyncpg.connect(admin_url)
    try:
        if lift:
            await conn.execute(
                "UPDATE users SET sign_in_blocked_at = NULL, sign_in_block_reason_text = NULL"
            )
            return
        tenant = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Block', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        person = uuid.uuid4()
        await conn.execute(
            "INSERT INTO users (id, tenant_id, email, first_name, display_name, user_type,"
            " created_at, updated_at, version, sign_in_blocked_at, sign_in_block_reason_text)"
            " VALUES ($1, $2, $3, 'Blocked', 'Blocked', 'technician', now(), now(), 1, now(),"
            " 'Stolen laptop')",
            person,
            tenant,
            f"{person.hex[:8]}@block.test",
        )
        # A block has its time and a reason, or neither.
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "UPDATE users SET sign_in_block_reason_text = NULL WHERE id = $1", person
            )
    finally:
        await conn.close()


async def _has_columns(admin_url: str) -> bool:
    conn = await asyncpg.connect(admin_url)
    try:
        found = await conn.fetchval(
            "SELECT count(*) FROM information_schema.columns"
            " WHERE table_name = 'users' AND column_name LIKE 'sign_in_block%'"
        )
    finally:
        await conn.close()
    return int(found) == 5


def test_up_down_up_and_the_downgrade_refuses_while_someone_is_blocked(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to="0236")
    try:
        assert asyncio.run(_has_columns(database.admin_url))
        asyncio.run(_blocked(database.admin_url))
        with pytest.raises(Exception, match="blocked from signing in"):
            db_testing.downgrade(database.migrator_url, _down_revision())
        assert asyncio.run(_has_columns(database.admin_url))  # nothing was dropped
        asyncio.run(_blocked(database.admin_url, lift=True))
        db_testing.downgrade(database.migrator_url, _down_revision())
        assert not asyncio.run(_has_columns(database.admin_url))
        db_testing.migrate(database.migrator_url, "0236")
        assert asyncio.run(_has_columns(database.admin_url))
    finally:
        db_testing.destroy(db_config, database)
