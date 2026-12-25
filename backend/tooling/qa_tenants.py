"""DEV ONLY: mark the demo tenants as QA tenants and turn their quick sign-in on (D-245).

`make qa-tenants` (run by `make dev-quick-sign-in` after the seeds): for each slug given
(default: showcase and bank), prints the tenant's ID for `SUPPORTX_QA_TENANT_IDS` (the Makefile
writes the JSON list into backend/.env) and turns that tenant's own switch on through the same
service the console uses, with the same audit entry (`identity.quick_sign_in_changed`, by the
worker). Only a tenant whose switch was never set: one switched off stays off however often this
runs. The list is by ID, never by name: this tool only looks the IDs up once, here.

Refuses any profile but dev, as the quick sign-in itself does. To hide a tenant's personas (the
live 8 Jan demo: the bank), switch it off on its Sign-in and security page (audited).
"""

import asyncio
import json
import sys
import uuid

import asyncpg

from app.core.config import Settings
from app.core.database import Database, create_engine
from app.core.modules import discover_modules
from app.core.tenancy import TenantContext
from app.modules.audit import WORKER, record
from app.modules.identity_access.service import quick_sign_in_settings as quick_settings

discover_modules()

DEFAULT_SLUGS = ("showcase", "bank")


async def tenant_ids(url: str, slugs: list[str]) -> dict[str, uuid.UUID]:
    """The IDs of the slugs that exist (a slug not seeded yet is left out)."""
    conn = await asyncpg.connect(url)
    try:
        rows = await conn.fetch("SELECT slug, id FROM tenants WHERE slug = ANY($1)", slugs)
    finally:
        await conn.close()
    return {str(r["slug"]): r["id"] for r in rows}


async def switch_on(url: str, settings: Settings, ids: list[uuid.UUID]) -> list[uuid.UUID]:
    """Turn on (audited) each tenant whose switch was never set; the ones it turned on."""
    listed = settings.model_copy(update={"qa_tenant_ids": ids})
    database = Database(create_engine(url, application_name="qa-tenants", use_null_pool=True))
    changed: list[uuid.UUID] = []
    try:
        for tenant_id in ids:
            async with database.tenant_session(TenantContext(tenant_id)) as session:
                state = await quick_settings.get_state(session, listed, tenant_id)
                if state.version != 0:
                    # Already set once, on or off: left alone, so re-running the dev set-up
                    # never turns a tenant back on after someone switched it off (lane C,
                    # #1085: the bank, off for the live demo).
                    continue
                _, details = await quick_settings.set_enabled(
                    session, listed, enabled=True, expected_version=state.version
                )
                if details:
                    await record(
                        session,
                        action_code="identity.quick_sign_in_changed",
                        facts=WORKER,
                        object_type="tenant",
                        object_id=str(tenant_id),
                        details=details,
                    )
                    changed.append(tenant_id)
    finally:
        await database.dispose()
    return changed


def main(argv: list[str]) -> int:  # pragma: no cover - thin CLI over the tested service
    """CLI entry point: prints the JSON list of IDs on stdout, and nothing else there."""
    settings = Settings()
    if settings.profile != "dev":
        sys.stderr.write("qa-tenants is for the local dev stack only (D-245)\n")
        return 2
    url = settings.migration_database_url
    if url is None:
        sys.stderr.write("SUPPORTX_MIGRATION_DATABASE_URL is not set (make backend-env)\n")
        return 2
    slugs = argv or list(DEFAULT_SLUGS)
    found = asyncio.run(tenant_ids(url.get_secret_value(), slugs))
    for slug in slugs:
        if slug not in found:
            sys.stderr.write(f"qa-tenants: no tenant {slug!r} yet (seed it first); left out\n")
    ids = [found[s] for s in slugs if s in found]
    changed = asyncio.run(switch_on(url.get_secret_value(), settings, ids))
    sys.stderr.write(f"qa-tenants: {len(ids)} QA tenant(s), {len(changed)} switched on now\n")
    sys.stdout.write(json.dumps([str(i) for i in ids]) + "\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
