"""Housekeeping (WP-029): the automation run log is kept 30 days (Appendix A)."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete

from app.core.config import Settings
from app.core.database import Database
from app.core.tenancy import TenantContext
from app.modules.automation.infra.models import AutomationRun
from app.shared.tenants import Keep, each_tenant

KEEP = timedelta(days=30)


# ADR-055 (D-201): housekeeping keeps running.
WHEN_READ_ONLY = Keep("D-201: housekeeping, the run log retention")


async def purge_runs(database: Database, settings: Settings) -> None:
    """Schedule: every tenant's run log older than 30 days."""
    del settings
    cutoff = datetime.now(UTC) - KEEP
    async for tenant in each_tenant(
        database, purpose="automation__purge_runs", when_read_only=WHEN_READ_ONLY
    ):
        async with database.tenant_session(TenantContext(tenant)) as session:
            await session.execute(delete(AutomationRun).where(AutomationRun.occurred_at < cutoff))
