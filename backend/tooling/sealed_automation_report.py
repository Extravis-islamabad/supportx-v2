"""`python -m tooling.sealed_automation_report`: automation definitions naming sealed fields.

The one-off report for the product owner (lane B's confirmed finding, 2026-12-06; option A).
Before option A, a business rule, trigger, routing rule or transition setting could name a
sealed (ADR-050) or sensitive custom field, keeping its value in clear in the definition. This
lists each such definition by tenant, kind, ID and the field names it uses, and the totals.
It never prints a value and never edits anything: an administrator removes the field from the
definition (saving it again is refused while it still names the field).

Environment: SUPPORTX_MIGRATION_DATABASE_URL (migrator; it reads every tenant, one at a time,
with `app.tenant_id` set, so row-level security still applies per tenant).
"""

import asyncio
import sys
from collections import Counter
from ssl import SSLContext

from sqlalchemy import text

from app.core.config import Settings
from app.core.database import Database, create_engine, database_ssl
from app.core.modules import discover_modules
from app.core.tenancy import TenantContext
from app.modules import metadata
from app.modules.automation import SealedReference, sealed_report


async def run(migrator_url: str, ssl: SSLContext | None = None) -> list[SealedReference]:
    """Every tenant's definitions naming a sealed or sensitive field."""
    discover_modules()
    database = Database(
        create_engine(migrator_url, application_name="sealed-report", use_null_pool=True, ssl=ssl)
    )
    found: list[SealedReference] = []
    try:
        async with database.platform_session() as session:
            tenants = list(await session.scalars(text("SELECT id FROM tenants ORDER BY id")))
        for tenant in tenants:
            async with database.tenant_session(TenantContext(tenant)) as session:
                sealed = {
                    entity.value: frozenset(
                        f"custom.{m.key}"
                        for m in await metadata.field_marks(session, entity.value, retired=True)
                        if m.sensitive or m.seal_state != "plain"
                    )
                    for entity in metadata.CustomFieldEntity
                }
                found += await sealed_report(session, tenant, sealed)
    finally:
        await database.dispose()
    return found


def main() -> int:  # pragma: no cover - thin CLI over the tested functions
    """CLI entry point: one line per definition, then the totals (IDs and counts only)."""
    settings = Settings()
    if settings.migration_database_url is None:
        sys.stderr.write("the sealed report needs SUPPORTX_MIGRATION_DATABASE_URL\n")
        return 2
    url = settings.migration_database_url.get_secret_value()
    found = asyncio.run(run(url, database_ssl(settings.database_ssl_root_cert)))
    for ref in found:
        fields = ",".join(ref.fields)
        sys.stdout.write(
            f"{ref.tenant_id} {ref.kind} {ref.definition} {ref.record_type} {fields}\n"
        )
    by_kind = Counter(ref.kind for ref in found)
    tenants = len({ref.tenant_id for ref in found})
    sys.stdout.write(
        f"sealed report: {len(found)} definition(s) in {tenants} tenant(s); "
        + ", ".join(f"{kind} {count}" for kind, count in sorted(by_kind.items()))
        + "\n"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
