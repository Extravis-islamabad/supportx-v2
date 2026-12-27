"""Migration 0271 (WP-065 B7, D-231): purchase orders name their cost centre by ID.

The backfill is exact only, never fuzzy (the coordinator, 2026-12-16): an order's text names a
centre by its code (trimmed, case aside) or by the English name of exactly one live centre of
the same tenant. Everything else keeps its text and stays unset: an ambiguous name, a close
miss, a retired-and-removed centre, another tenant's code. The downgrade drops the column and
every order keeps its text (rule 5h).
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0254"  # 0271's down revision (re-pointed at its queue turn)


async def _seed(url: str) -> dict[str, uuid.UUID]:
    """Two tenants; centres in A, a same-code centre in B; one order per case, in A."""
    conn = await asyncpg.connect(url)
    ids: dict[str, uuid.UUID] = {}
    try:
        for tenant_key in ("a", "b"):
            tenant = ids[tenant_key] = uuid.uuid4()
            await conn.execute(
                "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Costs', $2)",
                tenant,
                f"t-{tenant.hex[:12]}",
            )
        a, b = ids["a"], ids["b"]
        user, vendor = ids["user"], ids["vendor"] = uuid.uuid4(), uuid.uuid4()
        await conn.execute(
            "INSERT INTO users (id, tenant_id, display_name, first_name, user_type)"
            " VALUES ($1, $2, 'Omar', 'Omar', 'technician')",
            user,
            a,
        )
        await conn.execute(
            "INSERT INTO vendors (id, tenant_id, name) VALUES ($1, $2, 'Dell')", vendor, a
        )
        centres = {
            "it": ("CC-4100", "Information Technology", a, False),
            "fin": ("CC-2000", "Finance", a, False),
            "hr": ("CC-3000", " Human  Resources", a, False),  # spaces folded on both sides
            "twin1": ("CC-7001", "Operations", a, False),
            "twin2": ("CC-7002", "Operations", a, False),  # the same English name: ambiguous
            "gone": ("CC-9000", "Old projects", a, True),  # removed: never matched
            "other": ("CC-5500", "Elsewhere", b, False),  # tenant B's code
        }
        for key, (code, name, tenant, deleted) in centres.items():
            ids[key] = uuid.uuid4()
            await conn.execute(
                "INSERT INTO cost_centres (id, tenant_id, code, names, deleted_at)"
                " VALUES ($1, $2, $3, jsonb_build_object('en', $4::text),"
                "  CASE WHEN $5 THEN now() END)",
                ids[key],
                tenant,
                code,
                name,
                deleted,
            )
        orders = {
            "by_code": "  cc-4100 ",  # trimmed, case aside
            "by_name": "finance",  # the one live centre with that English name
            "spaced_name": "human resources",
            "ambiguous": "Operations",  # two centres: names none
            "close_miss": "CC-41OO",  # letter O, not zero: never fuzzy
            "removed": "CC-9000",
            "other_tenant": "CC-5500",
            "empty": None,
        }
        for number, (key, text) in enumerate(orders.items(), start=1):
            ids[f"po_{key}"] = uuid.uuid4()
            await conn.execute(
                "INSERT INTO purchase_orders"
                " (id, tenant_id, display_id, title, vendor_id, requester_id, currency,"
                "  cost_centre)"
                " VALUES ($1, $2, $3, 'Laptops', $4, $5, 'PKR', $6)",
                ids[f"po_{key}"],
                a,
                f"PO-{number}",
                vendor,
                user,
                text,
            )
        return ids
    finally:
        await conn.close()


async def _orders(url: str, tenant: uuid.UUID) -> dict[uuid.UUID, tuple[uuid.UUID | None, str]]:
    conn = await asyncpg.connect(url)
    try:
        columns = await conn.fetch(
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_name = 'purchase_orders' AND column_name = 'cost_centre_id'"
        )
        chosen = "cost_centre_id" if columns else "NULL::uuid"
        rows = await conn.fetch(
            f"SELECT id, {chosen} AS chosen, cost_centre FROM purchase_orders"  # noqa: S608 - fixed text
            " WHERE tenant_id = $1",
            tenant,
        )
        return {r["id"]: (r["chosen"], r["cost_centre"]) for r in rows}
    finally:
        await conn.close()


def test_0271_backfills_exact_matches_only_and_downgrades_keeping_every_text(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        ids = asyncio.run(_seed(database.admin_url))
        before = asyncio.run(_orders(database.admin_url, ids["a"]))
        db_testing.migrate(database.migrator_url, "0271")
        after = asyncio.run(_orders(database.admin_url, ids["a"]))
        cases = [
            *("by_code", "by_name", "spaced_name", "ambiguous"),
            *("close_miss", "removed", "other_tenant", "empty"),
        ]
        chosen = {key: after[ids[f"po_{key}"]][0] for key in cases}
        assert chosen == {
            "by_code": ids["it"],
            "by_name": ids["fin"],
            "spaced_name": ids["hr"],
            "ambiguous": None,
            "close_miss": None,
            "removed": None,
            "other_tenant": None,
            "empty": None,
        }
        # The text is never rewritten by the backfill: what a person typed stays.
        assert {k: v[1] for k, v in after.items()} == {k: v[1] for k, v in before.items()}
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_orders(database.admin_url, ids["a"])) == before
        db_testing.migrate(database.migrator_url, "0271")  # and up again
        assert asyncio.run(_orders(database.admin_url, ids["a"])) == after
    finally:
        db_testing.destroy(db_config, database)
