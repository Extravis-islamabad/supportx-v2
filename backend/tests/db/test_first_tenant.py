"""The installer's first tenant and admin (`workers.first_tenant`; POC, the coordinator's rules).

Against a throwaway database of its own (it creates a tenant) and Keycloak in memory:
- a first run makes the tenant (once), its organization (alias, tenant_id, the confirmed domain),
  a technician holding tenant_admin, an account in the organization with a TEMPORARY password and
  UPDATE_PASSWORD, and the audit entries; the password comes back once;
- a re-run changes nothing and returns no password; `reset` makes a new one, audited;
- the audit details hold no address and nothing logs the address or the password.
"""

import asyncio
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import asyncpg
import pytest
import structlog
from sqlalchemy import text

from app.core.database import Database, create_engine
from app.core.modules import discover_modules
from app.core.tenancy import TenantContext
from app.modules.identity_access import (
    FirstAdmin,
    bootstrap_first_admin,
    set_first_admin_password,
)
from app.modules.identity_access.infra.keycloak_admin import Organization
from app.modules.licensing import (
    Edition,
    SubscriptionPlan,
    apply_subscription,
    start_worker_service,
)
from app.modules.organization import ensure_tenant, record_tenant_provisioned
from conftest import make_settings
from tests.db.test_identity_api import FakeAdmin
from tooling import db_testing

pytestmark = pytest.mark.db

EMAIL = "it.admin@bank.example"
PLAN = SubscriptionPlan(edition=Edition.ENTERPRISE, starts_at=datetime(2026, 1, 1, tzinfo=UTC))


@dataclass
class Keycloak(FakeAdmin):
    """FakeAdmin plus the installer's calls (organization, external links)."""

    external: dict[str, list[str]] = field(default_factory=dict)  # account -> providers

    async def external_links(self, user_id: str) -> list[str]:
        return list(self.external.get(user_id, []))

    async def create_organization(
        self, *, name: str, slug: str, tenant_id: str, domain: str
    ) -> Organization:
        found = await self.organization(slug, tenant_id)
        if found is not None:
            return found
        made = Organization(
            f"org-{slug}", slug, name, (domain,), {"attributes": {"tenant_id": [tenant_id]}}
        )
        self.orgs[tenant_id] = made
        return made


async def _run(
    url: str, migrator: str, admin: Keycloak, *, reset: bool = False
) -> tuple[uuid.UUID, bool, FirstAdmin]:
    tenant_id, created = await ensure_tenant(migrator, "Bank", "bank")
    if created:  # the plan the licence gives on-prem; only the migrator writes plans (seed_dev)
        owner = Database(create_engine(migrator, application_name="ft-plan", use_null_pool=True))
        try:
            async with owner.tenant_session(TenantContext(tenant_id)) as session:
                await apply_subscription(session, PLAN, only_if_absent=True)
        finally:
            await owner.dispose()
    database = Database(create_engine(url, application_name="ft-test", use_null_pool=True))
    # As the worker does: the licence's (here the plan's) limits apply to the admin's seat.
    stop = await start_worker_service(make_settings(database_url=url), database, discover_modules())
    try:
        async with database.tenant_session(TenantContext(tenant_id)) as session:
            if created:
                await record_tenant_provisioned(session)
            done = await bootstrap_first_admin(
                session, admin, email=EMAIL, first_name="Aisha", last_name="Khan",
                domain="bank.example", tenant_created=created,
                reset=reset,
            )  # fmt: skip
        async with database.tenant_session(TenantContext(tenant_id)) as session:
            done = await set_first_admin_password(session, admin, done)
    finally:
        await stop()
        await database.dispose()
    return tenant_id, created, done


async def _audit(migrator: str, tenant_id: uuid.UUID) -> list[tuple[str, str]]:
    conn = await asyncpg.connect(migrator)
    try:
        await conn.execute("SELECT set_config('app.tenant_id', $1, false)", str(tenant_id))
        rows = await conn.fetch(
            "SELECT action, details::text FROM audit_entries WHERE tenant_id = $1"
            " AND action IN ('user.created', 'user.role_assigned', 'user.password_reset_forced')"
            " ORDER BY occurred_at",
            tenant_id,
        )
    finally:
        await conn.close()
    return [(r["action"], r["details"]) for r in rows]


def test_first_run_rerun_and_reset(db_config: db_testing.DbTestConfig) -> None:
    database = db_testing.create(db_config)
    admin = Keycloak()
    try:
        with structlog.testing.capture_logs() as logs:
            tenant_id, created, first = asyncio.run(
                _run(database.app_url, database.migrator_url, admin)
            )
            _, created_again, second = asyncio.run(
                _run(database.app_url, database.migrator_url, admin)
            )
            _, _, reset = asyncio.run(
                _run(database.app_url, database.migrator_url, admin, reset=True)
            )
        audit = asyncio.run(_audit(database.migrator_url, tenant_id))
    finally:
        db_testing.destroy(db_config, database)
    assert (created, created_again) == (True, False)
    assert (first.organization, first.admin) == ("created", "created")
    assert first.password is not None
    assert len(first.password) == 20
    (account,) = admin.accounts.values()
    assert account.email == EMAIL
    assert account.id in admin.temporary_passwords
    assert admin.required[account.id] == ["UPDATE_PASSWORD"]
    assert admin.members["org-bank"] == {account.id}
    assert admin.verified[EMAIL] is False  # nothing reached that mailbox
    assert admin.names[account.id] == ("Aisha", "Khan")  # Keycloak's profile is complete
    # A re-run: nothing new, no password.
    assert (second.organization, second.admin, second.password) == ("unchanged", "unchanged", None)
    # --reset-admin: a new temporary password, audited.
    assert account.id in admin.logged_out  # a reset ends the old sessions too
    assert reset.admin == "reset"
    assert reset.password not in (None, first.password)
    codes = [code for code, _ in audit]
    assert codes == ["user.created", "user.role_assigned", "user.password_reset_forced"]
    flat = " ".join(details for _, details in audit) + " ".join(map(str, logs))
    assert EMAIL not in flat
    assert first.password not in flat
    assert reset.password not in flat


def test_find_and_ensure_tenant_with_a_chosen_id(db_config: db_testing.DbTestConfig) -> None:
    """first-tenant checks the licence against the ID it then creates with (trial 10)."""
    from app.modules.organization import find_tenant  # noqa: PLC0415 - this test only
    from app.shared.ids import new_id  # noqa: PLC0415 - this test only

    database = db_testing.create(db_config)
    chosen = new_id()
    try:

        async def scenario() -> tuple[object, ...]:
            before = await find_tenant(database.migrator_url, "chosen")
            made, created = await ensure_tenant(
                database.migrator_url, "Chosen", "chosen", tenant_id=chosen
            )
            again, created_again = await ensure_tenant(
                database.migrator_url, "Renamed", "chosen", tenant_id=new_id()
            )
            after = await find_tenant(database.migrator_url, "chosen")
            # RLS: the app role (no app.tenant_id set) finds no tenant this way.
            as_app = await find_tenant(database.app_url, "chosen")
            conn = await asyncpg.connect(database.migrator_url)
            try:
                name = await conn.fetchval("SELECT name FROM tenants WHERE id = $1", chosen)
            finally:
                await conn.close()
            return before, made, created, again, created_again, after, as_app, name

        before, made, created, again, created_again, after, as_app, name = asyncio.run(scenario())
    finally:
        db_testing.destroy(db_config, database)
    assert before is None
    assert (made, created) == (chosen, True)  # created with the checked ID
    assert (again, created_again) == (chosen, False)  # an existing slug keeps its ID
    assert after == chosen
    assert name == "Chosen"  # never renamed by a re-run
    assert as_app is None  # the app role can't discover tenants (RLS)


def test_the_rehearsal_plan_lets_the_licence_check_pass(db_config: db_testing.DbTestConfig) -> None:
    """Lane A's trial 11: with --rehearsal-plan the worker still answered licence_not_active.

    The worker's own steps against a real database: the tenant, the dev plan (subscription
    provider, a dev build), then the licence check, which must find the plan's seats.
    """
    from app.shared.ids import new_id  # noqa: PLC0415 - this test only
    from workers import first_tenant as worker  # noqa: PLC0415 - this test only

    database = db_testing.create(db_config)
    try:

        async def scenario() -> tuple[str | None, str | None, object]:
            settings = make_settings(
                database_url=database.app_url,
                migration_database_url=database.migrator_url,
                entitlement_provider="subscription",
            )
            app_db = Database(create_engine(database.app_url, application_name="ft-rehearsal",
                                            use_null_pool=True))  # fmt: skip
            stop = await start_worker_service(settings, app_db, discover_modules())
            try:
                tenant = new_id()
                await ensure_tenant(database.migrator_url, "R", "rehearsal", tenant_id=tenant)
                plan = await worker.rehearsal_plan(database.migrator_url, tenant, settings)
                from app.modules.licensing import writable_state  # noqa: PLC0415

                state = await writable_state(tenant)
                refused = await worker.licence_refusal(app_db, tenant, new=True)
            finally:
                await stop()
                await app_db.dispose()
            return plan, refused, state

        plan, refused, state = asyncio.run(scenario())
    finally:
        db_testing.destroy(db_config, database)
    assert plan is None, plan
    assert refused is None, (refused, state)


@pytest.mark.parametrize("forget", [True, False], ids=["with the forget", "control: without"])
def test_a_stale_cached_entitlement_never_refuses_the_first_admin(
    db_config: db_testing.DbTestConfig, monkeypatch: pytest.MonkeyPatch, forget: bool
) -> None:
    """The shared Valkey cache primed as `none` before the plan: the pre-check still passes.

    The control (no forget) proves the mechanism: the same steps then refuse.
    """
    import os  # noqa: PLC0415 - this test only

    from app.modules.licensing import writable_state  # noqa: PLC0415 - this test only
    from app.shared.ids import new_id  # noqa: PLC0415 - this test only
    from workers import first_tenant as worker  # noqa: PLC0415 - this test only

    valkey = os.environ.get("SUPPORTX_TEST_VALKEY_URL")
    if not valkey:
        pytest.skip("needs the throwaway Valkey (SUPPORTX_TEST_VALKEY_URL)")
    if not forget:

        async def no_forget(_tenant: uuid.UUID) -> None:
            return None

        monkeypatch.setattr(worker, "forget_entitlement", no_forget)
    database = db_testing.create(db_config)
    try:

        async def scenario() -> tuple[bool, str | None]:
            settings = make_settings(
                database_url=database.app_url,
                migration_database_url=database.migrator_url,
                entitlement_provider="subscription",
                valkey_url=valkey,
                valkey_key_prefix=f"ft-test-{uuid.uuid4().hex[:8]}:",
                entitlement_cache_ttl_seconds=300,
            )
            app_db = Database(create_engine(database.app_url, application_name="ft-cache",
                                            use_null_pool=True))  # fmt: skip
            stop = await start_worker_service(settings, app_db, discover_modules())
            try:
                tenant = new_id()
                await ensure_tenant(database.migrator_url, "R", "cached", tenant_id=tenant)
                primed = (await writable_state(tenant)).allows_writes  # caches "no plan"
                assert await worker.rehearsal_plan(database.migrator_url, tenant, settings) is None
                refused = await worker.licence_refusal(app_db, tenant, new=True)
            finally:
                await stop()
                await app_db.dispose()
            return primed, refused

        primed, refused = asyncio.run(scenario())
    finally:
        db_testing.destroy(db_config, database)
    assert primed is False  # the cache really held "no entitlement" first
    if forget:
        assert refused is None
    else:
        assert refused == "licence_not_active"  # the stale entry, without the forget


# --- never another's account or person (lane A's pre-review; a suspected takeover) ---------------


def _refused(db_config: db_testing.DbTestConfig, admin: Keycloak, prepare: Any = None) -> str:  # noqa: ANN401 - an optional async step
    """Run first-tenant's admin step; the refusal code, after checking nothing was written."""
    from app.core.errors import AppError  # noqa: PLC0415 - this block only

    database = db_testing.create(db_config)
    try:

        async def scenario() -> str:
            tenant_id, _ = await ensure_tenant(database.migrator_url, "Bank", "bank")
            owner = Database(create_engine(database.migrator_url, application_name="ft-plan",
                                           use_null_pool=True))  # fmt: skip
            try:
                async with owner.tenant_session(TenantContext(tenant_id)) as session:
                    await apply_subscription(session, PLAN, only_if_absent=True)
            finally:
                await owner.dispose()
            app_db = Database(create_engine(database.app_url, application_name="ft-refuse",
                                            use_null_pool=True))  # fmt: skip
            settings = make_settings(database_url=database.app_url)
            stop = await start_worker_service(settings, app_db, discover_modules())
            try:
                if prepare is not None:
                    async with app_db.tenant_session(TenantContext(tenant_id)) as session:
                        await prepare(session)
                try:
                    async with app_db.tenant_session(TenantContext(tenant_id)) as session:
                        await bootstrap_first_admin(
                            session, admin, email=EMAIL, first_name="Aisha", last_name="Khan",
                            domain="bank.example", tenant_created=True, reset=False,
                        )  # fmt: skip
                except AppError as refused:
                    async with app_db.tenant_session(TenantContext(tenant_id)) as session:
                        admins = await session.scalar(text(
                            "SELECT count(*) FROM user_roles ur JOIN roles r ON r.id = ur.role_id"
                            " WHERE r.key = 'tenant_admin'"))  # fmt: skip
                    assert admins == 0  # nothing granted
                    return refused.instance_code
            finally:
                await stop()
                await app_db.dispose()
            return "not refused"

        return asyncio.run(scenario())
    finally:
        db_testing.destroy(db_config, database)


def test_another_tenants_keycloak_account_is_refused_untouched(
    db_config: db_testing.DbTestConfig,
) -> None:
    admin = Keycloak()
    other = asyncio.run(admin.create_user(email=EMAIL, first_name="X", last_name="Y", locale="en"))
    asyncio.run(admin.set_password(other, "their-own-password-123"))  # someone signed in
    admin.orgs["another-tenant"] = Organization("org-other", "other", "Other", ("o.example",), {})
    admin.members["org-other"] = {other}
    assert _refused(db_config, admin) == "admin_email_in_use"
    assert other not in admin.members.get("org-bank", set())  # never joined to this tenant
    assert admin.passwords_set == [other]  # only the owner's own password; none set by us
    assert other not in admin.temporary_passwords


def test_an_existing_requester_never_becomes_tenant_admin(
    db_config: db_testing.DbTestConfig,
) -> None:
    from app.modules.identity_access.domain.identity import UserType  # noqa: PLC0415
    from app.modules.identity_access.service.people import create_person  # noqa: PLC0415

    async def requester(session: Any) -> None:  # noqa: ANN401 - a tenant session
        await create_person(session, {"email": EMAIL, "first_name": "R", "last_name": "Q"},
                            user_type=UserType.REQUESTER)  # fmt: skip

    assert _refused(db_config, Keycloak(), requester) == "admin_not_a_technician"


def test_only_an_orphan_of_this_org_alone_with_nothing_else_is_reused() -> None:
    """An interrupted run's account: this org only, no credential, no SSO or directory link.

    An org-less account is never taken (an SSO, federated or admin-made user looks like that;
    the coordinator), nor one with any credential, nor one linked to a provider or a directory.
    """
    from app.modules.identity_access.infra.keycloak_admin import Credential  # noqa: PLC0415
    from app.modules.identity_access.service.first_admin import _ours  # noqa: PLC0415

    async def verdict(setup: str) -> bool:
        admin = Keycloak()
        account = await admin.create_user(email=EMAIL, first_name="A", last_name="K", locale="en")
        admin.orgs["t-1"] = Organization("org-t1", "t1", "T1", ("bank.example",), {})
        if setup != "no organization":
            admin.members["org-t1"] = {account}
        if setup == "a federated link":
            admin.external[account] = ["bank-sso"]
        if setup == "a directory owns it":
            admin.external[account] = ["user-federation"]
        if setup == "an OTP credential":
            admin.credentials_of[account] = [Credential(id="c1", type="otp")]
        if setup == "a password":
            await admin.set_password(account, "someone-signed-in-123")
        found = await admin.find_user(EMAIL)
        assert found is not None
        return await _ours(admin, found, None, "t-1")

    results = {s: asyncio.run(verdict(s)) for s in (
        "orphan", "no organization", "a federated link", "a directory owns it",
        "an OTP credential", "a password")}  # fmt: skip
    assert results == {"orphan": True, "no organization": False, "a federated link": False,
                       "a directory owns it": False, "an OTP credential": False,
                       "a password": False}  # fmt: skip


def test_a_commit_that_fails_before_the_password_never_strands_the_account(
    db_config: db_testing.DbTestConfig,
) -> None:
    """Lane A's re-read: the password comes after the record commits; a re-run then finds the
    account by ID and sets one, instead of `admin_email_in_use` with a password nobody saw."""
    database = db_testing.create(db_config)
    admin = Keycloak()
    try:

        async def scenario() -> tuple[object, object]:
            tenant_id, _ = await ensure_tenant(database.migrator_url, "Bank", "bank")
            owner = Database(create_engine(database.migrator_url, application_name="ft-p",
                                           use_null_pool=True))  # fmt: skip
            try:
                async with owner.tenant_session(TenantContext(tenant_id)) as session:
                    await apply_subscription(session, PLAN, only_if_absent=True)
            finally:
                await owner.dispose()
            app_db = Database(create_engine(database.app_url, application_name="ft-c",
                                            use_null_pool=True))  # fmt: skip
            stop = await start_worker_service(make_settings(database_url=database.app_url),
                                              app_db, discover_modules())  # fmt: skip
            try:
                async with app_db.tenant_session(TenantContext(tenant_id)) as session:
                    first = await bootstrap_first_admin(
                        session, admin, email=EMAIL, first_name="Aisha", last_name="Khan",
                        domain="bank.example", tenant_created=True, reset=False,
                    )  # fmt: skip
                # ... and the run stops here, before the password step.
                async with app_db.tenant_session(TenantContext(tenant_id)) as session:
                    again = await bootstrap_first_admin(
                        session, admin, email=EMAIL, first_name="Aisha", last_name="Khan",
                        domain="bank.example", tenant_created=False, reset=False,
                    )  # fmt: skip
                async with app_db.tenant_session(TenantContext(tenant_id)) as session:
                    again = await set_first_admin_password(session, admin, again)
            finally:
                await stop()
                await app_db.dispose()
            return first, again

        first, again = asyncio.run(scenario())
    finally:
        db_testing.destroy(db_config, database)
    assert first.password is None  # type: ignore[attr-defined]
    assert first.password_due  # type: ignore[attr-defined]
    assert again.password is not None  # type: ignore[attr-defined]  # recovered, not stuck


def test_a_second_admin_is_never_added_quietly(db_config: db_testing.DbTestConfig) -> None:
    """Lane A's re-read: a re-run with another address must not add a second tenant_admin."""
    admin = Keycloak()
    database = db_testing.create(db_config)
    try:

        async def scenario() -> str:
            from app.core.errors import AppError  # noqa: PLC0415

            tenant_id, _ = await ensure_tenant(database.migrator_url, "Bank", "bank")
            owner = Database(create_engine(database.migrator_url, application_name="ft-p",
                                           use_null_pool=True))  # fmt: skip
            try:
                async with owner.tenant_session(TenantContext(tenant_id)) as session:
                    await apply_subscription(session, PLAN, only_if_absent=True)
            finally:
                await owner.dispose()
            app_db = Database(create_engine(database.app_url, application_name="ft-2",
                                            use_null_pool=True))  # fmt: skip
            stop = await start_worker_service(make_settings(database_url=database.app_url),
                                              app_db, discover_modules())  # fmt: skip
            try:
                async with app_db.tenant_session(TenantContext(tenant_id)) as session:
                    await bootstrap_first_admin(
                        session, admin, email=EMAIL, first_name="Aisha", last_name="Khan",
                        domain="bank.example", tenant_created=True, reset=False,
                    )  # fmt: skip
                try:
                    async with app_db.tenant_session(TenantContext(tenant_id)) as session:
                        await bootstrap_first_admin(
                            session, admin, email="other@bank.example", first_name="O",
                            last_name="T", domain="bank.example", tenant_created=False,
                            reset=False,
                        )  # fmt: skip
                except AppError as refused:
                    return refused.instance_code
            finally:
                await stop()
                await app_db.dispose()
            return "not refused"

        assert asyncio.run(scenario()) == "tenant_has_an_admin"
    finally:
        db_testing.destroy(db_config, database)
