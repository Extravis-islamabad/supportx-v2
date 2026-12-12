r"""`python -m workers.first_tenant`: the installer's first tenant and its admin (POC).

Run by `supportx-install first-tenant` with `kubectl exec` into the index worker's pod, the one
pod with the migrator role (only it may create a tenant, as tooling/seed_dev.py): attached, so
the answer reaches the operator's terminal and never a pod log (an exec's output is not the
container's). The admin's address comes on stdin, never on the command line.

    python -m workers.first_tenant --name NAME --slug SLUG --org-domain DOMAIN \\
        --admin-first-name FIRST --admin-last-name LAST --admin-email-stdin [--reset-admin] \\
        < address

One JSON line on stdout: `{"tenant", "tenant_id", "organization", "admin"}` plus
`"one_time_password"` only when one was set now; a refusal is `{"error": code}`, exit 1. Logs go
to stderr and carry IDs only. After the licence (no read-only exception: the coordinator).
"""

import argparse
import asyncio
import json
import re
import sys
import uuid
from datetime import UTC, datetime

from app.build_info import is_dev_build
from app.core.config import Settings
from app.core.database import Database, create_engine
from app.core.errors import AppError
from app.core.logging import configure_logging, get_logger
from app.core.modules import discover_modules
from app.core.tenancy import TenantContext
from app.modules.identity_access import (
    KeycloakAdmin,
    bootstrap_first_admin,
    set_first_admin_password,
)
from app.modules.licensing import (
    Edition,
    LimitKey,
    SubscriptionPlan,
    apply_subscription,
    forget_entitlement,
    remaining,
    start_worker_service,
    writable_state,
)
from app.modules.organization import ensure_tenant, find_tenant, record_tenant_provisioned
from app.shared.ids import new_id

log = get_logger("workers.first_tenant")
SLUG = re.compile(r"^[a-z][a-z0-9-]{1,30}[a-z0-9]$")
EMAIL = re.compile(r"^[^@\s]{1,64}@([a-z0-9-]+(\.[a-z0-9-]+)+)$")
MAX_EMAIL = 320
# The CI rehearsal's plan (dev builds reading plans only): Enterprise, its default limits.
REHEARSAL_PLAN = SubscriptionPlan(
    edition=Edition.ENTERPRISE, starts_at=datetime(2026, 1, 1, tzinfo=UTC)
)


def _person_name(value: str) -> bool:
    """1 to 100 characters, no control characters (Keycloak's profile and the person's limit)."""
    clean = value.strip()
    return 0 < len(clean) <= 100 and all(ch.isprintable() for ch in clean)  # noqa: PLR2004


# The answer line's marker: the installer (deploy/installer/install_licence.py, the same constant)
# reads only the line carrying it. Logs are JSON lines too in production, on the same exec
# stream: lane A's trial 14 parsed a log line and lost the one-time password.
ANSWER_KIND = "supportx.first_tenant.v1"


def _answer(body: dict[str, object]) -> None:
    sys.stdout.write(json.dumps({"answer": ANSWER_KIND, **body}, sort_keys=True) + "\n")
    sys.stdout.flush()


async def licence_refusal(database: Database, tenant_id: uuid.UUID, *, new: bool) -> str | None:
    """Why the licence can't take this admin now, before anything is written; None when it can.

    Through the entitlement interface only (rule f): writes must be allowed (a licence imported
    and in force: `licence_not_active`), and a new tenant's admin needs a technician seat
    (`licence_no_technician_seats`). Lane A's trial 10 met `technician_limit_reached` half-way
    instead (the coordinator: check first, say what to do).
    """
    # Read uncached: never an entitlement cached before a licence import or a plan (the shared
    # cache; the coordinator, after lane A's trials 11-12).
    await forget_entitlement(tenant_id)
    if not (await writable_state(tenant_id)).allows_writes:
        return "licence_not_active"
    if new:
        async with database.tenant_session(TenantContext(tenant_id)) as session:
            left = await remaining(session, LimitKey.TECHNICIANS)  # reads only; nothing to commit
        if left is not None and left < 1:
            return "licence_no_technician_seats"
    return None


def rehearsal_plan_allowed(settings: Settings) -> bool:
    """A dev build reading plans (provider `subscription`); never a release image."""
    return is_dev_build() and settings.entitlement_provider == "subscription"


async def rehearsal_plan(migrator_url: str, tenant_id: uuid.UUID, settings: Settings) -> str | None:
    """The CI rehearsal's plan, through the existing subscription mechanism (as seed_dev).

    Only a dev build reading plans (provider `subscription`) takes it; anything else is refused,
    so a release image never gets a plan this way (its provider is always the licence file).
    The installer passes the flag only after its rehearsal gate (the signed bundle's version).
    """
    if not rehearsal_plan_allowed(settings):
        return "rehearsal_plan_refused"
    owner = Database(create_engine(migrator_url, application_name="first-tenant-plan",
                                   use_null_pool=True))  # fmt: skip
    try:
        async with owner.tenant_session(TenantContext(tenant_id)) as session:
            await apply_subscription(session, REHEARSAL_PLAN, only_if_absent=True)
    finally:
        await owner.dispose()
    # Read at once by the licence check: never an entitlement cached before the plan (the shared
    # cache; lane A's trials 11-12 answered licence_not_active with the plan in place).
    await forget_entitlement(tenant_id)
    return None


async def main(  # noqa: C901, PLR0911, PLR0912, PLR0913, PLR0915 - one exit per refusal
    name: str,
    slug: str,
    domain: str,
    email: str,
    *,
    first: str,
    last: str,
    reset: bool,
    rehearsal: bool = False,
) -> int:
    """Create (or find) the tenant and its first admin; the exit status."""
    lowered = email.strip().lower()
    found = EMAIL.fullmatch(lowered)
    if not SLUG.fullmatch(slug) or found is None or len(lowered) > MAX_EMAIL:
        _answer({"error": "invalid_arguments"})
        return 1
    if found[1] != domain:
        _answer({"error": "domain_not_the_admins"})
        return 1
    if not name.strip() or len(name) > 200:  # noqa: PLR2004 - a tenant name's limit
        _answer({"error": "invalid_arguments"})
        return 1
    if not (_person_name(first) and _person_name(last)):
        _answer({"error": "invalid_admin_name"})
        return 1
    settings = Settings.load(service_name="supportx-first-tenant")
    configure_logging(settings)
    if settings.migration_database_url is None:
        _answer({"error": "not_the_migrator_pod"})
        return 1
    admin = KeycloakAdmin.from_settings(settings)
    database = Database.from_settings(settings)
    if admin is None or database is None:
        _answer({"error": "not_configured"})
        return 1
    # A technician takes a seat: the licence's limits apply here as in the API (no exception).
    stop_entitlements = await start_worker_service(settings, database, discover_modules())
    migrator = settings.migration_database_url.get_secret_value()
    if rehearsal and not rehearsal_plan_allowed(settings):
        _answer({"error": "rehearsal_plan_refused"})  # before anything is written
        return 1
    try:
        existing = await find_tenant(migrator, slug)
        candidate = existing or new_id()
        if rehearsal:
            # CI only: the plan needs its tenant row first (the real path writes nothing yet).
            candidate, created = await ensure_tenant(migrator, name.strip(), slug,
                                                     tenant_id=candidate)  # fmt: skip
            refused = await rehearsal_plan(migrator, candidate, settings)
            if refused is not None:
                _answer({"error": refused})
                return 1
        refused = await licence_refusal(database, candidate, new=existing is None)
        if refused is not None:
            _answer({"error": refused})
            return 1
        tenant_id, created = await ensure_tenant(migrator, name.strip(), slug, tenant_id=candidate)
        created = created or (rehearsal and existing is None)
        if created:
            # Its own commit, right after the tenant row: an admin step that fails later never
            # leaves a tenant without its starter catalog (D-138; lane A's pre-review).
            async with database.tenant_session(TenantContext(tenant_id)) as session:
                await record_tenant_provisioned(session)
        async with database.tenant_session(TenantContext(tenant_id)) as session:
            result = await bootstrap_first_admin(
                session,
                admin,
                email=lowered,
                first_name=first.strip(),
                last_name=last.strip(),
                domain=domain,
                tenant_created=created,
                reset=reset,
            )
        # The password only after the admin's record committed (lane A's re-read of #908).
        async with database.tenant_session(TenantContext(tenant_id)) as session:
            result = await set_first_admin_password(session, admin, result)
    except AppError as refused:  # a stable code (read-only, a seat limit, a conflict)
        _answer({"error": refused.instance_code})
        return 1
    except Exception as error:  # noqa: BLE001 - one code out, the type in the log, no trace
        log.error("first_tenant_failed", error=type(error).__name__)  # noqa: TRY400
        _answer({"error": "failed"})
        return 1
    finally:
        await stop_entitlements()
        await admin.close()
        await database.dispose()
    body: dict[str, object] = {
        "tenant": "created" if created else "unchanged",
        "tenant_id": str(tenant_id),
        "organization": result.organization,
        "admin": result.admin,
    }
    if result.password is not None:
        body["one_time_password"] = result.password
    _answer(body)
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="python -m workers.first_tenant")
    parser.add_argument("--name", required=True)
    parser.add_argument("--slug", required=True)
    parser.add_argument("--org-domain", required=True)
    parser.add_argument("--admin-email-stdin", action="store_true", required=True)
    parser.add_argument("--admin-first-name", required=True)
    parser.add_argument("--admin-last-name", required=True)
    parser.add_argument("--reset-admin", action="store_true")
    parser.add_argument("--rehearsal-plan", action="store_true", help=argparse.SUPPRESS)
    options = parser.parse_args()
    address = sys.stdin.read(MAX_EMAIL + 1)
    sys.exit(
        asyncio.run(
            main(
                options.name,
                options.slug,
                options.org_domain,
                address,
                first=options.admin_first_name,
                last=options.admin_last_name,
                reset=options.reset_admin,
                rehearsal=options.rehearsal_plan,
            )
        )
    )
