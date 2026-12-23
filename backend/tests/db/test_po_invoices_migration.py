"""Migration 0285 (WP-065 B5): invoices, the invoice_received status, the tolerance, the owner.

- It starts from the checks its parent left (the 0269 lesson, lane B 12-22): both lists it
  rewrites (file links' owner types, purchase orders' statuses) are read from the migration
  itself and compared with the database before it runs, so a re-point never drops a value.
- Up, down and up again: the tables, the settings columns and both checks come and go, and every
  earlier value stays.
- The downgrade refuses while a tenant has an invoice's file (rule 5h). (Its refusal for an
  invoice row or an order in invoice_received needs a whole order with its vendor and people, so
  it is covered by review; the file case runs the same guard.)
"""

import asyncio
import importlib.util
import re
import uuid
from collections.abc import Iterator
from pathlib import Path

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

REVISION = "0285"
_SOURCE = Path(__file__).resolve().parents[2] / "migrations/versions/0285_po_invoices.py"
# Read from the migration itself: it is re-pointed to main's head at its queue turn.
_FOUND = re.search(r'^down_revision[^=]*=\s*"(\d+)"', _SOURCE.read_text(), re.MULTILINE)
assert _FOUND is not None
BEFORE = _FOUND.group(1)
_SPEC = importlib.util.spec_from_file_location("migration_0285", _SOURCE)
assert _SPEC is not None
assert _SPEC.loader is not None
_MIGRATION = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MIGRATION)

# The two checks 0285 rewrites, and what its own lists say each should be before and after it.
CHECKS = {
    "ck_file_links_owner_type": (
        frozenset(_MIGRATION.OWNER_TYPES_BEFORE),
        frozenset(_MIGRATION.OWNER_TYPES_AFTER),
    ),
    "ck_purchase_orders_status_code": (
        frozenset(_MIGRATION.STATUSES_BEFORE),
        frozenset(_MIGRATION.STATUSES_AFTER),
    ),
}
TOLERANCE = ("invoice_tolerance_percent", "invoice_tolerance_amount")


def _listed(check: str) -> frozenset[str]:
    """The quoted values a check lists ("owner_type IN ('a', 'b')" -> {a, b})."""
    return frozenset(re.findall(r"'([^']+)'", check))


def _expected(after: bool) -> dict[str, frozenset[str]]:
    return {name: lists[1] if after else lists[0] for name, lists in CHECKS.items()}


@pytest.fixture
def before(db_config: db_testing.DbTestConfig) -> Iterator[db_testing.ThrowawayDatabase]:
    """A throwaway database migrated to just before 0285."""
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        yield database
    finally:
        db_testing.destroy(db_config, database)


async def _live(url: str) -> dict[str, frozenset[str]]:
    conn = await asyncpg.connect(url)
    try:
        found: dict[str, frozenset[str]] = {}
        for name in CHECKS:
            check = await conn.fetchval(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = $1", name
            )
            found[name] = _listed(check or "")
        return found
    finally:
        await conn.close()


async def _shape(url: str) -> tuple[bool, bool, set[str]]:
    """Whether both invoice tables exist, and which tolerance columns the settings have."""
    conn = await asyncpg.connect(url)
    try:
        invoices = await conn.fetchval("SELECT to_regclass('public.po_invoices') IS NOT NULL")
        lines = await conn.fetchval("SELECT to_regclass('public.po_invoice_lines') IS NOT NULL")
        columns = await conn.fetch(
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_name = 'procurement_settings' AND column_name = ANY($1::text[])",
            list(TOLERANCE),
        )
        return bool(invoices), bool(lines), {r["column_name"] for r in columns}
    finally:
        await conn.close()


async def _an_invoice_file(migrator_url: str) -> None:
    """A tenant with one file linked to a purchase order's invoice (0285's owner type)."""
    tenant = uuid.uuid4()
    conn = await asyncpg.connect(migrator_url)
    try:
        async with conn.transaction():
            await conn.execute(
                "INSERT INTO tenants (id, name, slug, status) VALUES ($1, 'Buyer', $2, 'active')",
                tenant,
                f"buyer-{tenant.hex[:8]}",
            )
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            file_id = uuid.uuid4()
            await conn.execute(
                "INSERT INTO files (id, tenant_id, name, size, sha256, content_type, kind, state,"
                " data_key_id, object_key, stored_size, source)"
                " VALUES ($1, $2, 'invoice.pdf', 1, $3, 'application/pdf', 'other', 'clean',"
                " $4, $5, 1, 'ui')",
                file_id,
                tenant,
                bytes(32),
                uuid.uuid4(),
                f"{tenant}/{file_id}",
            )
            await conn.execute(
                "INSERT INTO file_links (id, tenant_id, file_id, owner_type, owner_id,"
                " record_type, record_id) VALUES ($1, $2, $3, 'purchase_invoice', $4,"
                " 'purchase_order', $5)",
                uuid.uuid4(),
                tenant,
                file_id,
                uuid.uuid4(),
                uuid.uuid4(),
            )
    finally:
        await conn.close()


def test_0285_starts_from_the_checks_its_parent_left(
    before: db_testing.ThrowawayDatabase,
) -> None:
    """Its BEFORE lists are the checks as the chain left them, whatever file numbers say."""
    assert asyncio.run(_live(before.migrator_url)) == _expected(after=False)


def test_0285_up_down_up_keeps_every_earlier_value(
    before: db_testing.ThrowawayDatabase,
) -> None:
    assert asyncio.run(_shape(before.migrator_url)) == (False, False, set())
    db_testing.migrate(before.migrator_url, REVISION)
    assert asyncio.run(_live(before.migrator_url)) == _expected(after=True)
    assert asyncio.run(_shape(before.migrator_url)) == (True, True, set(TOLERANCE))
    db_testing.downgrade(before.migrator_url, BEFORE)
    assert asyncio.run(_live(before.migrator_url)) == _expected(after=False)
    assert asyncio.run(_shape(before.migrator_url)) == (False, False, set())
    db_testing.migrate(before.migrator_url, REVISION)
    assert asyncio.run(_live(before.migrator_url)) == _expected(after=True)


def test_0285_downgrade_refuses_while_an_invoice_has_a_file(
    before: db_testing.ThrowawayDatabase,
) -> None:
    db_testing.migrate(before.migrator_url, REVISION)
    asyncio.run(_an_invoice_file(before.migrator_url))
    with pytest.raises(Exception, match="purchase invoices"):
        db_testing.downgrade(before.migrator_url, BEFORE)
    assert asyncio.run(_live(before.migrator_url)) == _expected(after=True)  # nothing undone
