"""Migration 9001 (item 34, VMQA-84 S1): vendor details, up, down and up again.

- Each tenant's live vendors with a contact on the old columns get it as their primary contact
  (the data step runs with app.tenant_id set: business tables force RLS); a vendor with none
  gets no contact; a trashed vendor is left alone.
- The downgrade refuses while any tenant has details someone entered (rule 5h), and goes
  through once they are gone; a second upgrade applies cleanly.
"""

import asyncio
import uuid
from collections.abc import Iterator

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0295"  # 9001's down revision, re-pointed with it at its queue turn


@pytest.fixture
def before(db_config: db_testing.DbTestConfig) -> Iterator[db_testing.ThrowawayDatabase]:
    """A throwaway database migrated to just before 9001."""
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        yield database
    finally:
        db_testing.destroy(db_config, database)


async def _seed(url: str) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID]:
    """A tenant with a vendor that has a contact, one without, and a trashed one with."""
    tenant, with_contact, without, trashed = (uuid.uuid4() for _ in range(4))
    conn = await asyncpg.connect(url)
    try:
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Vendors', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            await conn.execute(
                "INSERT INTO vendors (id, tenant_id, name, contact_person, email, phone)"
                " VALUES ($1, $2, 'Acme', 'Sara Khan', 'sara@acme.test', '+92 51 1')",
                with_contact,
                tenant,
            )
            await conn.execute(
                "INSERT INTO vendors (id, tenant_id, name) VALUES ($1, $2, 'Plain')",
                without,
                tenant,
            )
            await conn.execute(
                "INSERT INTO vendors (id, tenant_id, name, email, deleted_at)"
                " VALUES ($1, $2, 'Gone', 'old@gone.test', now())",
                trashed,
                tenant,
            )
    finally:
        await conn.close()
    return tenant, with_contact, without, trashed


async def _contacts(url: str, tenant: uuid.UUID) -> list[asyncpg.Record]:
    conn = await asyncpg.connect(url)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            return list(
                await conn.fetch(
                    "SELECT vendor_id, name, email, phone, is_primary FROM vendor_contacts"
                    " WHERE tenant_id = $1",
                    tenant,
                )
            )
    finally:
        await conn.close()


async def _definer(url: str) -> list[asyncpg.Record]:
    """The history-erasure function: a SECURITY DEFINER the app role may run, PUBLIC may not."""
    conn = await asyncpg.connect(url)
    try:
        return list(
            await conn.fetch(
                "SELECT p.prosecdef,"
                " has_function_privilege('supportx_app', p.oid, 'EXECUTE') AS app,"
                " has_function_privilege('public', p.oid, 'EXECUTE') AS everyone"
                " FROM pg_proc p WHERE p.proname = 'procurement_erase_vendor_contact_history'"
            )
        )
    finally:
        await conn.close()


async def _run(url: str, tenant: uuid.UUID, sql: str) -> None:
    conn = await asyncpg.connect(url)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            await conn.execute(sql)
    finally:
        await conn.close()


def test_9001_copies_each_vendors_contact_and_downgrades_only_when_nothing_was_entered(
    before: db_testing.ThrowawayDatabase,
) -> None:
    url = before.migrator_url
    tenant, with_contact, _without, _trashed = asyncio.run(_seed(url))
    db_testing.migrate(url, "9001")
    found = asyncio.run(_contacts(url, tenant))
    assert [
        (r["vendor_id"], r["name"], r["email"], r["phone"], r["is_primary"]) for r in found
    ] == [(with_contact, "Sara Khan", "sara@acme.test", "+92 51 1", True)]
    # Option (a): the history-erasure definer, for the app role only.
    assert [tuple(r) for r in asyncio.run(_definer(url))] == [(True, True, False)]
    # Copies alone are not anyone's work: the downgrade goes through.
    db_testing.downgrade(url, BEFORE)
    assert asyncio.run(_definer(url)) == []
    db_testing.migrate(url, "9001")
    assert len(asyncio.run(_contacts(url, tenant))) == 1  # copied again, once
    # A detail someone entered (an internal vendor) holds the downgrade (rule 5h).
    asyncio.run(_run(url, tenant, "UPDATE vendors SET kind = 'internal'"))
    with pytest.raises(Exception, match="downgrade refused"):
        db_testing.downgrade(url, BEFORE)
    asyncio.run(_run(url, tenant, "UPDATE vendors SET kind = 'external'"))
    db_testing.downgrade(url, BEFORE)
    db_testing.migrate(url, "9001")
