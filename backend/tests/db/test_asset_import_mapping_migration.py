"""Migration 0232: an asset import's field mapping (REQ-AST-053), expand only.

Up adds the nullable `asset_imports.mapping` column (kept a JSON array by its CHECK); down
refuses (rule 5h) while any import has a mapping, as dropping it would change how a checked
file is read on its real run; with none, it goes back cleanly and up again works.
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
    """0232's own parent, so a re-point at its queue turn needs no edit here (lane A, #756)."""
    path = Path(__file__).parents[2] / "migrations" / "versions" / "0232_asset_import_mapping.py"
    spec = importlib.util.spec_from_file_location("migration_0232", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    parent = module.down_revision
    assert isinstance(parent, str)
    return parent


async def _mapped(admin_url: str) -> uuid.UUID:
    conn = await asyncpg.connect(admin_url)
    try:
        tenant = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Mapping', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        job = uuid.uuid4()
        await conn.execute(
            "INSERT INTO asset_imports (id, tenant_id, kind, mode, match_on, file_name,"
            " file_format, mapping) VALUES ($1, $2, 'assets', 'add', 'serial_number',"
            " 'register.csv', 'csv', '[\"name\", \"\", \"serial_number\"]'::jsonb)",
            job,
            tenant,
        )
        # Not an array: refused by the CHECK.
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "INSERT INTO asset_imports (id, tenant_id, kind, mode, match_on, file_name,"
                " file_format, mapping) VALUES ($1, $2, 'assets', 'add', 'serial_number',"
                " 'register.csv', 'csv', '{\"S/N\": \"serial_number\"}'::jsonb)",
                uuid.uuid4(),
                tenant,
            )
        return job
    finally:
        await conn.close()


async def _clear(admin_url: str) -> None:
    conn = await asyncpg.connect(admin_url)
    try:
        await conn.execute("UPDATE asset_imports SET mapping = NULL")
    finally:
        await conn.close()


async def _has_column(admin_url: str) -> bool:
    conn = await asyncpg.connect(admin_url)
    try:
        found = await conn.fetchval(
            "SELECT count(*) FROM information_schema.columns"
            " WHERE table_name = 'asset_imports' AND column_name = 'mapping'"
        )
        return bool(found)
    finally:
        await conn.close()


def test_up_down_up_and_the_downgrade_refuses_while_an_import_has_a_mapping(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to="0232")
    try:
        assert asyncio.run(_has_column(database.admin_url))
        asyncio.run(_mapped(database.admin_url))
        with pytest.raises(Exception, match="field mapping"):
            db_testing.downgrade(database.migrator_url, _down_revision())
        assert asyncio.run(_has_column(database.admin_url))  # nothing was dropped
        asyncio.run(_clear(database.admin_url))
        db_testing.downgrade(database.migrator_url, _down_revision())
        assert not asyncio.run(_has_column(database.admin_url))
        db_testing.migrate(database.migrator_url, "0232")
        assert asyncio.run(_has_column(database.admin_url))
    finally:
        db_testing.destroy(db_config, database)
