"""Licence warnings for tenant admins (REQ-ADM-110 AC1): one notice, not one an hour.

Every hour, in every tenant (RLS set), through the entitlement interface only (rule f, the
licence file is never read here): each counted limit at 90 % use, and the licence ending 30, 7
or 1 days ahead, is claimed once (`domain.warnings` has the keys and the honest guarantee) and,
when the claim is new, written as an event in the same transaction (outbox, rule b). The
notifications module's licence source (notifications/service/licence_warnings.py) turns it into a
message for the holders of `licence.manage` only, with counts and dates only. Licensing itself
never imports identity_access (identity imports licensing; import-linter's layers stay acyclic).

D-201 (ADR-055): KEEP, licence and account notices run in read-only mode too; that is when the
admins most need them. (#692's schedule policy declares this when it lands.)
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import SESSION_TENANT_KEY, Database
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules.licensing.domain.entitlement import EntitlementState
from app.modules.licensing.domain.warnings import (
    EXPIRY_CLAIM,
    LIMIT_CLAIM,
    expiry_claim_key,
    expiry_step,
    limit_claim_key,
    limit_due,
)
from app.modules.licensing.events import LicenceExpiryWarning, LicenceLimitWarning
from app.modules.licensing.service.entitlements import EntitlementService, installed
from app.shared.events import ProcessedEvent, record_event
from app.shared.tenants import Keep, each_tenant

log = get_logger(__name__)


async def _claim(session: AsyncSession, consumer: str, key: uuid.UUID) -> bool:
    """Claim a notice once (processed_events, ON CONFLICT DO NOTHING); False: told already."""
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    result = await session.execute(
        insert(ProcessedEvent)
        .values(tenant_id=tenant, consumer=consumer, event_id=key)
        .on_conflict_do_nothing()
    )
    return bool(getattr(result, "rowcount", 0))


async def notify_due(
    session: AsyncSession, service: EntitlementService, now: datetime | None = None
) -> int:
    """Claim and raise this tenant's due warnings; how many were raised."""
    moment = (now or service.clock()).astimezone(UTC)
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    summary = await service.summary(session, show_usage=True, is_admin=True)
    raised = 0
    for usage in summary.limits:
        if usage.limit is None or usage.used is None or not limit_due(usage.used, usage.limit):
            continue
        key = limit_claim_key(tenant, usage.key.value, usage.limit, summary.term, moment)
        if await _claim(session, LIMIT_CLAIM, key):
            await record_event(
                session,
                LicenceLimitWarning(
                    claim_id=key, limit_key=usage.key.value, used=usage.used, limit=usage.limit
                ),
                aggregate_id=key,
            )
            raised += 1
    ending = expiry_step(summary.term, moment)
    if (
        ending is not None
        and summary.term is not None
        and summary.term.expires_at is not None
        and summary.status.state is EntitlementState.ACTIVE
    ):
        days, step = ending
        key = expiry_claim_key(tenant, summary.term, step)
        if await _claim(session, EXPIRY_CLAIM, key):
            await record_event(
                session,
                LicenceExpiryWarning(
                    claim_id=key, days_left=days, expires_at=summary.term.expires_at
                ),
                aggregate_id=key,
            )
            raised += 1
    return raised


SCHEDULE = "licensing__warnings"
# D-201: licence warnings keep running under a read-only licence; an admin needs them most then.
WHEN_READ_ONLY = Keep("D-201: licence warnings keep running")


async def warning_sweep(database: Database, settings: Settings) -> None:
    """Every hour, in every tenant with app.tenant_id set (RLS): the warnings above."""
    del settings
    service = installed()
    if service is None:
        return  # no entitlement service in this process: nothing to say
    async for tenant in each_tenant(
        database, purpose="licensing__warnings", when_read_only=WHEN_READ_ONLY
    ):
        async with database.tenant_session(TenantContext(tenant)) as session:
            count = await notify_due(session, service)
        if count:
            log.info("licence_warnings_raised", tenant_id=str(tenant), warnings=count)
