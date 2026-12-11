"""Migration 0241 (REQ-SLA-006, the update cadence) never loses data (rule 5h).

Up, down and up again while no tenant uses the `update` kind; once one tenant has an update
window, the downgrade is refused and the columns stay. Behaviour: test_sla_update_cadence.py.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0238"  # 0241's down revision


async def _has_columns(url: str) -> bool:
    conn = await asyncpg.connect(url)
    try:
        found = await conn.fetchval(
            "SELECT count(*) FROM information_schema.columns WHERE table_name = 'work_items'"
            " AND column_name IN ('last_public_update_at', 'update_due_at', 'update_sla_state',"
            " 'update_breached')"
        )
        return int(found) == 4
    finally:
        await conn.close()


async def _kind_checks(url: str) -> dict[str, tuple[bool, bool]]:
    """Each kind CHECK: (validated, allows 'update'), lane B's NOT VALID then VALIDATE."""
    conn = await asyncpg.connect(url)
    try:
        rows = await conn.fetch(
            "SELECT conname, convalidated, pg_get_constraintdef(oid) AS def FROM pg_constraint"
            " WHERE conname IN ('ck_sla_policy_targets_kind_code', 'ck_sla_targets_kind_code',"
            " 'ck_sla_escalation_levels_kind_code')"
        )
        return {r["conname"]: (r["convalidated"], "'update'" in r["def"]) for r in rows}
    finally:
        await conn.close()


async def _version(url: str) -> str:
    conn = await asyncpg.connect(url)
    try:
        return str(await conn.fetchval("SELECT version_num FROM alembic_version"))
    finally:
        await conn.close()


async def _stopped_before_the_stamp(url: str) -> None:
    """As if the upgrade stopped after its first commit: the CHECKs NOT VALID, not stamped."""
    conn = await asyncpg.connect(url)
    try:
        for table in ("sla_policy_targets", "sla_targets", "sla_escalation_levels"):
            name = f"ck_{table}_kind_code"
            await conn.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}")
            await conn.execute(
                f"ALTER TABLE {table} ADD CONSTRAINT {name}"
                " CHECK (kind IN ('first_response', 'resolution', 'update')) NOT VALID"
            )
        await conn.execute("UPDATE alembic_version SET version_num = $1", BEFORE)
    finally:
        await conn.close()


async def _tenant_with_an_update_window(url: str) -> None:
    conn = await asyncpg.connect(url)
    try:
        tenant = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Cadence', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            await conn.execute(
                "INSERT INTO sla_targets (id, tenant_id, record_type, record_id, kind,"
                " target_seconds, state) VALUES ($1, $2, 'incident', $3, 'update', 7200,"
                " 'running')",
                uuid.uuid4(),
                tenant,
                uuid.uuid4(),
            )
    finally:
        await conn.close()


def test_0241_upgrades_downgrades_and_refuses_while_a_tenant_has_an_update_window(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        db_testing.migrate(database.migrator_url, "0241")
        assert asyncio.run(_has_columns(database.admin_url))
        assert asyncio.run(_version(database.admin_url)) == "0241"  # stamped after the block
        # A rerun finishes an upgrade that stopped after its first commit (the coordinator).
        asyncio.run(_stopped_before_the_stamp(database.admin_url))
        db_testing.migrate(database.migrator_url, "0241")
        assert asyncio.run(_version(database.admin_url)) == "0241"
        checks = asyncio.run(_kind_checks(database.admin_url))
        assert len(checks) == 3
        assert all(valid and update for valid, update in checks.values()), checks
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert not asyncio.run(_has_columns(database.admin_url))
        narrowed = asyncio.run(_kind_checks(database.admin_url))
        assert all(valid and not update for valid, update in narrowed.values()), narrowed
        db_testing.migrate(database.migrator_url, "0241")
        asyncio.run(_tenant_with_an_update_window(database.admin_url))
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_has_columns(database.admin_url))
    finally:
        db_testing.destroy(db_config, database)
