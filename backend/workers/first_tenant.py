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

from app.core.config import Settings
from app.core.database import Database
from app.core.errors import AppError
from app.core.logging import configure_logging, get_logger
from app.core.modules import discover_modules
from app.core.tenancy import TenantContext
from app.modules.identity_access import KeycloakAdmin, bootstrap_first_admin
from app.modules.licensing import start_worker_service
from app.modules.organization import ensure_tenant, record_tenant_provisioned

log = get_logger("workers.first_tenant")
SLUG = re.compile(r"^[a-z][a-z0-9-]{1,30}[a-z0-9]$")
EMAIL = re.compile(r"^[^@\s]{1,64}@([a-z0-9-]+(\.[a-z0-9-]+)+)$")
MAX_EMAIL = 320


def _person_name(value: str) -> bool:
    """1 to 100 characters, no control characters (Keycloak's profile and the person's limit)."""
    clean = value.strip()
    return 0 < len(clean) <= 100 and all(ch.isprintable() for ch in clean)  # noqa: PLR2004


def _answer(body: dict[str, object]) -> None:
    sys.stdout.write(json.dumps(body, sort_keys=True) + "\n")


async def main(  # noqa: C901, PLR0911, PLR0913 - one exit per refusal; the command's arguments
    name: str, slug: str, domain: str, email: str, *, first: str, last: str, reset: bool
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
    try:
        tenant_id, created = await ensure_tenant(
            settings.migration_database_url.get_secret_value(), name.strip(), slug
        )
        async with database.tenant_session(TenantContext(tenant_id)) as session:
            if created:
                await record_tenant_provisioned(session)  # the starter catalog (D-138)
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
            )
        )
    )
