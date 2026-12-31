"""Migration 9014 (placeholder; B8, D-229): contract service targets, and their scorecard column.

Up, down and up again while empty; the CHECKs hold (1 to 8,760 hours, response never after
resolution, the snapshot an object); existing rows stay NULL; once a contract has a target the
downgrade is refused (rule 5h). On the stacked branch 9014 merges two heads (9008, 9035), so "down"
is one step back (`-1`), to both of them; at its turn it has a single parent.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

REVISION = "9014"
BACK = "-1"  # one step back: to 9014's down revision(s)
COLUMNS = {"response_target_hours", "resolution_target_hours"}


async def _columns(url: str) -> set[str]:
    conn = await asyncpg.connect(url)
    try:
        rows = await conn.fetch(
            "SELECT table_name || '.' || column_name AS name FROM information_schema.columns"
            " WHERE (table_name = 'contracts' AND column_name LIKE '%target_hours')"
            " OR (table_name = 'vendor_scorecards' AND column_name = 'service_targets')"
        )
        return {r["name"] for r in rows}
    finally:
        await conn.close()


ALL = {f"contracts.{c}" for c in COLUMNS} | {"vendor_scorecards.service_targets"}


async def _contract(
    url: str, targets: dict[str, int] | None = None, *, before: bool = False
) -> uuid.UUID:
    """A contract in a new tenant (as the admin, so RLS doesn't apply), with these targets.

    `before`: the schema before 9014, without the target columns.
    """
    conn = await asyncpg.connect(url)
    try:
        tenant, owner, vendor, kind, contract = (uuid.uuid4() for _ in range(5))
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Targets', $2)",
            tenant, f"t-{tenant.hex[:12]}",
        )  # fmt: skip
        await conn.execute(
            "INSERT INTO users (id, tenant_id, display_name, first_name, user_type)"
            " VALUES ($1, $2, 'Omar', 'Omar', 'technician')",
            owner, tenant,
        )  # fmt: skip
        await conn.execute(
            "INSERT INTO vendors (id, tenant_id, name) VALUES ($1, $2, 'Dell')", vendor, tenant
        )
        await conn.execute(
            "INSERT INTO contract_types (id, tenant_id, api_name) VALUES ($1, $2, 'warranty')",
            kind, tenant,
        )  # fmt: skip
        if before:
            await conn.execute(
                "INSERT INTO contracts (id, tenant_id, display_id, name, type_id, vendor_id,"
                " owner_id, term, starts_on, currency)"
                " VALUES ($1, $2, 'CON-1', 'Warranty', $3, $4, $5, 'open', '2027-01-01', 'PKR')",
                contract, tenant, kind, vendor, owner,
            )  # fmt: skip
            return contract
        await conn.execute(
            "INSERT INTO contracts (id, tenant_id, display_id, name, type_id, vendor_id, owner_id,"
            " term, starts_on, currency, response_target_hours, resolution_target_hours)"
            " VALUES ($1, $2, 'CON-1', 'Warranty', $3, $4, $5, 'open', '2027-01-01', 'PKR',"
            " $6, $7)",
            contract, tenant, kind, vendor, owner,
            (targets or {}).get("response_target_hours"),
            (targets or {}).get("resolution_target_hours"),
        )  # fmt: skip
        return contract
    finally:
        await conn.close()


async def _targets_of(url: str, contract: uuid.UUID) -> tuple[int | None, int | None]:
    conn = await asyncpg.connect(url)
    try:
        row = await conn.fetchrow(
            "SELECT response_target_hours, resolution_target_hours FROM contracts WHERE id = $1",
            contract,
        )
        assert row is not None
        return row["response_target_hours"], row["resolution_target_hours"]
    finally:
        await conn.close()


def test_9014_adds_targets_that_hold_their_rules_and_refuses_to_drop_entered_ones(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to="heads")
    try:
        db_testing.downgrade(database.migrator_url, BACK)
        assert asyncio.run(_columns(database.admin_url)) == set()
        old = asyncio.run(_contract(database.admin_url, before=True))  # from before 9014
        db_testing.migrate(database.migrator_url, REVISION)
        assert asyncio.run(_columns(database.admin_url)) == ALL
        assert asyncio.run(_targets_of(database.admin_url, old)) == (None, None)  # never 0
        for bad in (
            {"response_target_hours": 0},
            {"resolution_target_hours": 8761},
            {"response_target_hours": 9, "resolution_target_hours": 8},
        ):
            with pytest.raises(asyncpg.CheckViolationError):
                asyncio.run(_contract(database.admin_url, bad))
        db_testing.downgrade(database.migrator_url, BACK)  # nothing entered yet: allowed
        assert asyncio.run(_columns(database.admin_url)) == set()
        db_testing.migrate(database.migrator_url, REVISION)
        asyncio.run(
            _contract(
                database.admin_url, {"response_target_hours": 4, "resolution_target_hours": 4}
            )
        )
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BACK)
        assert asyncio.run(_columns(database.admin_url)) == ALL
    finally:
        db_testing.destroy(db_config, database)
