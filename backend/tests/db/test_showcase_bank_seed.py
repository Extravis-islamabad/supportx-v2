"""Northwind Islamic Bank's seed (D-242), run once through the API against a throwaway database.

The demo's tenant must come out demo-ready (Haider 12-21, the coordinator's script):
- its people with their jobs, PKR and Karachi time, its cost centres, products and contracts;
- never a purchase order or a receipt: PO-2027-0001 and RCV-1 are the live demo's;
- no unread notification for any demo persona. The one the demo opens on stage (step 7) is the
  Dell contract's renewal reminder, which the reminder job sends later, inside its window; the
  seed itself leaves every bell empty;
- a second run adds nothing (rule 5h: idempotent, nothing updated or deleted).
"""

import asyncio
import os
from collections.abc import Iterator
from typing import Any

import asyncpg
import httpx
import pytest
from sqlalchemy import select

from app.core.database import Database
from app.core.modules import ModuleRegistry, discover_modules
from app.modules.identity_access import build_catalogue
from app.modules.identity_access.infra.models import User
from app.modules.system.service import files as system_files
from app.shared.files.keyring import KeyRing
from conftest import make_settings
from tests.db.test_audit_exports import s3_config
from tests.db.test_showcase_seed import FakeKeycloak
from tooling import db_testing
from tooling import showcase_bank as bank
from tooling import showcase_branding as branding
from tooling import showcase_procurement as procurement
from tooling import showcase_seed as seed

PASSWORD = "Northwind-Pass-2026!"


def _storage() -> dict[str, object]:
    """Real S3-compatible storage for the branding logo (the bucket is made on first upload),
    a key ring, and no scanner required: the upload opens as "not scanned", as on an install
    without one. Skipped unless S3 is reachable, failed when required (as the files tests)."""
    found = s3_config()
    if found is None:
        reason = "S3 storage is not configured (SUPPORTX_TEST_S3_ENDPOINT)"
        if os.environ.get("SUPPORTX_REQUIRE_S3_TESTS") == "1":
            pytest.fail(f"S3 tests are required here but {reason}")
        pytest.skip(reason)
    endpoint, access_key, secret_key = found
    return {
        "object_storage_endpoint": endpoint,
        "object_storage_access_key": access_key,
        "object_storage_secret_key": secret_key,
        "object_storage_bucket": "sx-test-bank-seed",
        "files_keys": KeyRing.generate(),
        "files_scan_required": False,
    }


async def _run(database: db_testing.ThrowawayDatabase, keycloak: FakeKeycloak) -> seed.Report:
    settings = make_settings(
        database_url=database.app_url,
        migration_database_url=database.migrator_url,
        **_storage(),
    )
    target = seed.KeycloakTarget("http://kc", "admin", "pw", PASSWORD)
    report = seed.Report()
    report.tenant = await seed.ensure_tenant(database.migrator_url, seed.BANK)
    transport = httpx.MockTransport(keycloak.handle)
    async with httpx.AsyncClient(base_url="http://kc", transport=transport) as client:
        found = await seed.ensure_keycloak(client, target, seed.BANK)
    report.keycloak = found.made

    # The branding step's logo is scanned like any upload; here the scan sweep runs in process
    # (what the worker does), with the test settings' fake scanner.
    def sweep(_api: object) -> branding.WaitClean:
        async def wait(_file_id: str) -> None:
            database = Database.from_settings(settings)
            assert database is not None
            try:
                await system_files.scan_sweep(database, settings)
            finally:
                await database.dispose()

        return wait

    waited, seed.BRANDING_WAIT = seed.BRANDING_WAIT, sweep
    try:
        await seed.fill(settings, found.subjects, report, profile=seed.BANK)
    finally:
        seed.BRANDING_WAIT = waited
    return report


async def _tenant_conn(migrator_url: str) -> asyncpg.Connection:
    """The migrator, with the bank's tenant set: business tables force RLS, so without it every
    count reads 0 and a "none" check would pass for the wrong reason."""
    conn = await asyncpg.connect(migrator_url)
    await conn.execute("SELECT set_config('app.tenant_id', $1, false)", str(seed.BANK.tenant_id))
    return conn


async def _counts(migrator_url: str) -> dict[str, int]:
    """The bank tenant's rows the demo needs (by tenant: the migrator bypasses RLS)."""
    tables = (
        "users",
        "cost_centres",
        "asset_products",
        "software_titles",
        "software_manufacturers",
        "contracts",
        "purchase_orders",
        "po_receipts",
        "notifications",
        "po_approval_limits",
    )
    conn = await _tenant_conn(migrator_url)
    try:
        counts = {
            t: await conn.fetchval(
                f"SELECT count(*) FROM {t} WHERE tenant_id = $1",  # noqa: S608 - fixed names above
                seed.BANK.tenant_id,
            )
            for t in tables
        }
        counts["unread"] = await conn.fetchval(
            "SELECT count(*) FROM notifications WHERE tenant_id = $1 AND read_at IS NULL",
            seed.BANK.tenant_id,
        )
        counts["active_contracts"] = await conn.fetchval(
            "SELECT count(*) FROM contracts WHERE tenant_id = $1 AND status = 'active'",
            seed.BANK.tenant_id,
        )
        return counts
    finally:
        await conn.close()


async def _title_maker(migrator_url: str) -> str | None:
    """The seeded software title's maker, by name."""
    conn = await _tenant_conn(migrator_url)
    try:
        name: str | None = await conn.fetchval(
            "SELECT m.name FROM software_titles t JOIN software_manufacturers m"
            " ON m.tenant_id = t.tenant_id AND m.id = t.manufacturer_id"
            " WHERE t.tenant_id = $1 AND t.name = $2",
            seed.BANK.tenant_id,
            bank.OFFICE.name,
        )
        return name
    finally:
        await conn.close()


async def _people(migrator_url: str) -> dict[str, str | None]:
    conn = await _tenant_conn(migrator_url)
    try:
        rows = await conn.fetch(
            "SELECT email, job_title FROM users WHERE tenant_id = $1", seed.BANK.tenant_id
        )
        return {r["email"]: r["job_title"] for r in rows}
    finally:
        await conn.close()


async def _settings(migrator_url: str) -> tuple[str, str | None]:
    conn = await _tenant_conn(migrator_url)
    try:
        row = await conn.fetchrow(
            "SELECT base_currency, time_zone FROM tenant_settings WHERE tenant_id = $1",
            seed.BANK.tenant_id,
        )
        assert row is not None
        return row["base_currency"], row["time_zone"]
    finally:
        await conn.close()


@pytest.fixture(scope="module")
def bank_seeded(
    db_config: db_testing.DbTestConfig,
) -> Iterator[tuple[db_testing.ThrowawayDatabase, FakeKeycloak, seed.Report]]:
    database = db_testing.create(db_config)
    try:
        keycloak = FakeKeycloak()
        first = asyncio.run(_run(database, keycloak))
        yield database, keycloak, first
    finally:
        db_testing.destroy(db_config, database)


def test_the_bank_comes_out_demo_ready(
    bank_seeded: tuple[db_testing.ThrowawayDatabase, FakeKeycloak, seed.Report],
) -> None:
    database, keycloak, first = bank_seeded
    counts = asyncio.run(_counts(database.migrator_url))
    assert counts["users"] == len(seed.BANK.sign_ins)
    assert counts["cost_centres"] == len(bank.COST_CENTRES)
    assert (counts["asset_products"], counts["software_titles"]) == (1, 1)
    # Bid items 2 and 45: the title names its maker, on the Manufacturers tab (VMQA-72).
    assert counts["software_manufacturers"] == 1
    assert asyncio.run(_title_maker(database.migrator_url)) == bank.OFFICE.manufacturer
    assert counts["contracts"] == counts["active_contracts"] == len(bank.CONTRACTS)
    # Demo step 2: an order is routed by its amount, never approved at once (WP-065 B2).
    assert counts["po_approval_limits"] == len(bank.APPROVAL_BANDS)
    # Every persona with their job on their profile, never as their name.
    assert asyncio.run(_people(database.migrator_url)) == dict(seed.BANK.sign_in_titles)
    assert asyncio.run(_settings(database.migrator_url)) == ("PKR", "Asia/Karachi")
    assert keycloak.passwords == dict.fromkeys(keycloak.users, PASSWORD)
    assert all(m.endswith(f"@{bank.DOMAIN}") for m in seed.BANK.sign_in_places)
    assert first.po_numbering is True


def test_the_demos_order_and_receipt_are_left_to_the_demo(
    bank_seeded: tuple[db_testing.ThrowawayDatabase, FakeKeycloak, seed.Report],
) -> None:
    database, _, _ = bank_seeded
    counts = asyncio.run(_counts(database.migrator_url))
    assert (counts["purchase_orders"], counts["po_receipts"]) == (0, 0)


def test_no_demo_persona_has_an_unread_notification(
    bank_seeded: tuple[db_testing.ThrowawayDatabase, FakeKeycloak, seed.Report],
) -> None:
    """The coordinator 12-21: on stage, the contract manager's ONLY unread is the renewal reminder
    (sent later by the reminder job); the seed itself leaves every demo persona's bell empty."""
    database, _, _ = bank_seeded
    assert asyncio.run(_counts(database.migrator_url))["unread"] == 0


def test_a_second_run_adds_nothing(
    bank_seeded: tuple[db_testing.ThrowawayDatabase, FakeKeycloak, seed.Report],
) -> None:
    database, keycloak, _ = bank_seeded
    before = asyncio.run(_counts(database.migrator_url))
    again = asyncio.run(_run(database, keycloak))
    assert asyncio.run(_counts(database.migrator_url)) == before
    assert again.purchasing == []
    assert again.made == []
    assert again.po_numbering is False


def test_the_bank_shows_its_own_brand_and_a_second_run_keeps_it(
    bank_seeded: tuple[db_testing.ThrowawayDatabase, FakeKeycloak, seed.Report],
) -> None:
    """Haider 12-25: the invented logo and copper colour, saved through Branding, once."""
    database, _, first = bank_seeded
    assert any(line.startswith("branding:") for line in first.purchasing)

    async def saved() -> asyncpg.Record:
        conn = await _tenant_conn(database.migrator_url)
        try:
            row = await conn.fetchrow(
                "SELECT primary_colour, logo_file_id, product_name FROM tenant_branding"
                " WHERE tenant_id = $1",
                seed.BANK.tenant_id,
            )
            assert row is not None
            return row
        finally:
            await conn.close()

    row = asyncio.run(saved())
    assert str(row["primary_colour"]).lower() == branding.COLOUR.lower()
    assert row["logo_file_id"] is not None


def test_the_laptop_product_has_a_life_and_an_older_one_gains_it_once(
    bank_seeded: tuple[db_testing.ThrowawayDatabase, FakeKeycloak, seed.Report],
) -> None:
    """VMQA-81: the demo's received laptops depreciate (they inherit the product's life)."""
    database, keycloak, _ = bank_seeded

    async def life(*, clear: bool = False) -> int | None:
        conn = await _tenant_conn(database.migrator_url)
        try:
            if clear:  # as a product made before this fix (this test's own DB)
                await conn.execute(
                    "UPDATE asset_products SET useful_life_years = NULL"
                    " WHERE tenant_id = $1 AND name = $2",
                    seed.BANK.tenant_id,
                    bank.LAPTOP.name,
                )
            found: int | None = await conn.fetchval(
                "SELECT useful_life_years FROM asset_products WHERE tenant_id = $1 AND name = $2",
                seed.BANK.tenant_id,
                bank.LAPTOP.name,
            )
            return found
        finally:
            await conn.close()

    assert asyncio.run(life()) == bank.LAPTOP.life_years
    assert asyncio.run(life(clear=True)) is None
    again = asyncio.run(_run(database, keycloak))
    assert asyncio.run(life()) == bank.LAPTOP.life_years
    assert [line for line in again.purchasing if "-year life" in line] != []


def test_a_title_seeded_before_makers_gets_its_maker_once(
    bank_seeded: tuple[db_testing.ThrowawayDatabase, FakeKeycloak, seed.Report],
) -> None:
    """VMQA-72: a stack seeded before makers keeps its title and only gains the empty maker."""
    database, keycloak, _ = bank_seeded

    async def clear_maker() -> None:  # as the title was before this fix (this test's own DB)
        conn = await _tenant_conn(database.migrator_url)
        try:
            await conn.execute(
                "UPDATE software_titles SET manufacturer_id = NULL"
                " WHERE tenant_id = $1 AND name = $2",
                seed.BANK.tenant_id,
                bank.OFFICE.name,
            )
        finally:
            await conn.close()

    asyncio.run(clear_maker())
    before = asyncio.run(_counts(database.migrator_url))
    again = asyncio.run(_run(database, keycloak))
    assert asyncio.run(_title_maker(database.migrator_url)) == bank.OFFICE.manufacturer
    assert asyncio.run(_counts(database.migrator_url)) == before  # the maker is reused, not added
    assert [line for line in again.purchasing if "given its maker" in line] != []
    assert asyncio.run(_run(database, keycloak)).purchasing == []  # and only once


# Every money right in the catalogue (each module's *.view_costs and the assets' financials), so
# a right added later is covered too (lane C, #1115).
PRICE_RIGHTS = frozenset(
    p
    for p in build_catalogue(ModuleRegistry.from_specs(discover_modules())).permissions
    if p.endswith(".view_costs") or p == "assets.view_financials"
)


async def _role_rights(migrator_url: str, name: str) -> frozenset[str]:
    conn = await _tenant_conn(migrator_url)
    try:
        rows = await conn.fetch(
            "SELECT p.permission FROM role_permissions p"
            " JOIN roles r ON r.tenant_id = p.tenant_id AND r.id = p.role_id"
            " WHERE r.tenant_id = $1 AND r.name = $2",
            seed.BANK.tenant_id,
            name,
        )
        return frozenset(r["permission"] for r in rows)
    finally:
        await conn.close()


def test_d254_the_buyer_sees_purchase_costs_only_and_the_storekeeper_no_prices(
    bank_seeded: tuple[db_testing.ThrowawayDatabase, FakeKeycloak, seed.Report],
) -> None:
    """D-254: purchase prices for the buyer, never book values or contract costs; none in stores."""
    database, _, _ = bank_seeded
    assert {"purchase_orders.view_costs", "contracts.view_costs", "assets.view_financials"} <= (
        PRICE_RIGHTS
    )
    buyer = asyncio.run(_role_rights(database.migrator_url, procurement.BUYER))
    assert buyer & PRICE_RIGHTS == {"purchase_orders.view_costs"}
    storekeeper = asyncio.run(_role_rights(database.migrator_url, bank.STOREKEEPER.name))
    assert storekeeper
    assert not storekeeper & PRICE_RIGHTS


# --- Haider 12-27: the bank's business people have no technician role -------------------------

# The technician screens (D-129: a staff scope opens their menus); a requester's own records
# (scope `own`) stay, for raising their own requests in the portal.
ITSM_VIEWS = (
    "incidents.view",
    "requests.view",
    "problems.view",
    "changes.view",
    "releases.view",
    "cmdb.view",
)
# What each journey needs (the demo script's steps).
JOURNEYS = {
    seed.BANK_BUYER.email: ("purchase_orders.create", "assets.view", "software.view", "sites.view"),
    seed.BANK_STOREKEEPER.email: (
        "purchase_orders.receive",
        "sites.view",
        "assets.view",
        "software.view",
        "contracts.view",  # Haider 12-30 (D1)
    ),
    seed.BANK_CONTRACT_MANAGER.email: ("contracts.edit", "assets.view"),
    seed.BANK_FINANCE.email: (
        "purchase_orders.view",
        "purchase_orders.view_costs",
        "sites.view",  # Haider 12-30 (D1): stage 2 sees the order's site and contract
        "contracts.view",
    ),
}


async def _scopes(database: db_testing.ThrowawayDatabase, email: str) -> dict[str, Any]:
    """The persona's broadest scope for each right that matters here (the API's own compile)."""
    from app.core.tenancy import TenantContext  # noqa: PLC0415 - this test only
    from app.modules.identity_access import subject_for  # noqa: PLC0415 - this test only

    settings = make_settings(
        database_url=database.app_url, migration_database_url=database.migrator_url
    )
    db = Database.from_settings(settings)
    assert db is not None
    # Inside the app's lifespan: the compile asks the entitlements service it starts.
    try:
        async with (
            seed.console_api(settings, {}),
            db.tenant_session(TenantContext(seed.BANK.tenant_id)) as session,
        ):
            user = await session.scalar(
                select(User.id).where(User.tenant_id == seed.BANK.tenant_id, User.email == email)
            )
            assert user is not None, email
            subject = await subject_for(session, seed.BANK.tenant_id, user)
            wanted = {*ITSM_VIEWS, *JOURNEYS[email]}
            return {p: subject.broadest_scope(p) for p in wanted}
    finally:
        await db.dispose()


def test_the_business_people_see_no_technician_screens_but_their_own_journey(
    bank_seeded: tuple[db_testing.ThrowawayDatabase, FakeKeycloak, seed.Report],
) -> None:
    database, _, _ = bank_seeded
    for person in seed.BANK_BUSINESS_PEOPLE:
        scopes = asyncio.run(_scopes(database, person.email))
        staff = {p: s for p in ITSM_VIEWS if (s := scopes[p]) not in (None, "own")}
        assert staff == {}, (person.email, staff)
        missing = [p for p in JOURNEYS[person.email] if scopes[p] is None]
        assert missing == [], (person.email, missing)


async def _holders_of(migrator_url: str, key: str) -> set[str]:
    conn = await _tenant_conn(migrator_url)
    try:
        rows = await conn.fetch(
            "SELECT u.email FROM user_roles ur JOIN roles r ON r.id = ur.role_id"
            " JOIN users u ON u.id = ur.user_id WHERE r.tenant_id = $1 AND r.key = $2",
            seed.BANK.tenant_id,
            key,
        )
        return {r["email"] for r in rows}
    finally:
        await conn.close()


async def _as_before(migrator_url: str) -> None:
    """The stack as seeded before 12-27: the storekeeper holds the technician role again, and
    their role lacks assets.view (this test's own copy)."""
    conn = await _tenant_conn(migrator_url)
    try:
        await conn.execute(
            "INSERT INTO user_roles (tenant_id, user_id, role_id)"
            " SELECT $1, u.id, r.id FROM users u, roles r"
            " WHERE u.tenant_id = $1 AND r.tenant_id = $1 AND u.email = $2 AND r.key = 'technician'"
            " ON CONFLICT DO NOTHING",
            seed.BANK.tenant_id,
            seed.BANK_STOREKEEPER.email,
        )
        await conn.execute(
            "DELETE FROM role_permissions p USING roles r WHERE p.role_id = r.id"
            " AND r.tenant_id = $1 AND r.name = $2 AND p.permission = 'assets.view'",
            seed.BANK.tenant_id,
            bank.STOREKEEPER.name,
        )
    finally:
        await conn.close()


def test_a_stack_seeded_before_loses_the_technician_role_and_gains_the_rights_once(
    bank_seeded: tuple[db_testing.ThrowawayDatabase, FakeKeycloak, seed.Report],
) -> None:
    database, keycloak, _ = bank_seeded
    business = {p.email for p in seed.BANK_BUSINESS_PEOPLE}
    assert not asyncio.run(_holders_of(database.migrator_url, "technician")) & business
    asyncio.run(_as_before(database.migrator_url))
    again = asyncio.run(_run(database, keycloak))
    assert f"technician role removed from {seed.BANK_STOREKEEPER.email}" in again.purchasing
    assert any(line.startswith(f"role {bank.STOREKEEPER.name} gained") for line in again.purchasing)
    assert not asyncio.run(_holders_of(database.migrator_url, "technician")) & business
    # The approver, the asset manager and the admin keep theirs.
    assert {seed.BANK_APPROVER.email, seed.BANK_ASSET_MANAGER.email} <= asyncio.run(
        _holders_of(database.migrator_url, "technician")
    )
    assert asyncio.run(_run(database, keycloak)).purchasing == []  # and only once


async def _as_before_d1(migrator_url: str) -> None:
    """The stack as seeded before 12-30: finance without sites.view and contracts.view, the
    storekeeper without contracts.view."""
    conn = await _tenant_conn(migrator_url)
    try:
        for name, rights in (
            (procurement.FINANCE, ["sites.view", "contracts.view"]),
            (bank.STOREKEEPER.name, ["contracts.view"]),
        ):
            await conn.execute(
                "DELETE FROM role_permissions p USING roles r WHERE p.role_id = r.id"
                " AND r.tenant_id = $1 AND r.name = $2 AND p.permission = ANY($3::text[])",
                seed.BANK.tenant_id,
                name,
                rights,
            )
    finally:
        await conn.close()


def test_a_stack_seeded_before_d1_gains_the_finance_and_store_rights_once(
    bank_seeded: tuple[db_testing.ThrowawayDatabase, FakeKeycloak, seed.Report],
) -> None:
    """Haider 12-30 (D1): add-only on a seeded stack; never a price right for the storekeeper."""
    database, keycloak, _ = bank_seeded
    asyncio.run(_as_before_d1(database.migrator_url))
    again = asyncio.run(_run(database, keycloak))
    assert f"role {procurement.FINANCE} gained sites.view, contracts.view" in again.purchasing
    assert f"role {bank.STOREKEEPER.name} gained contracts.view" in again.purchasing
    finance = asyncio.run(_role_rights(database.migrator_url, procurement.FINANCE))
    assert {"sites.view", "contracts.view"} <= finance
    storekeeper = asyncio.run(_role_rights(database.migrator_url, bank.STOREKEEPER.name))
    assert "contracts.view" in storekeeper
    assert not storekeeper & PRICE_RIGHTS
    assert asyncio.run(_run(database, keycloak)).purchasing == []  # and only once


async def _visibility(migrator_url: str) -> tuple[str | None, bool]:
    conn = await _tenant_conn(migrator_url)
    try:
        row = await conn.fetchrow(
            "SELECT technician_scope, answered_at IS NOT NULL AS answered FROM access_settings"
            " WHERE tenant_id = $1",
            seed.BANK.tenant_id,
        )
        return (None, False) if row is None else (row["technician_scope"], row["answered"])
    finally:
        await conn.close()


def test_technician_visibility_is_answered_group_once(
    bank_seeded: tuple[db_testing.ThrowawayDatabase, FakeKeycloak, seed.Report],
) -> None:
    database, _, first = bank_seeded
    assert asyncio.run(_visibility(database.migrator_url)) == ("group", True)
    assert "technician visibility: group" in first.placed
