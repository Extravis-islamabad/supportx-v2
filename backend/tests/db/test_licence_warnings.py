"""Licence warnings tell the tenant's admins once (REQ-ADM-110 AC1).

- At 9 of 10 technicians: one limit warning, never repeated by later runs; the engine tells the
  holders of `licence.manage` (the tenant admin), never a technician.
- A raised limit (9 of 20) is no longer due; 18 of 20 is a new warning.
- The licence ending in 6 days: one expiry warning at the 7-day step, again at the 1-day step.
- Counts and dates only in the payload.

A tenant of its own; the real entitlement service on the subscription provider.
"""

import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncpg
import pytest
import pytest_asyncio

from app.core.database import Database
from app.core.tenancy import TenantContext
from app.modules.identity_access.service.users import count_technicians
from app.modules.licensing import EntitlementService, LimitKey
from app.modules.licensing.infra.providers import SubscriptionProvider
from app.modules.licensing.service.entitlements import install, installed, uninstall
from app.modules.licensing.service.warnings import notify_due
from app.modules.notifications.service.engine import dispatch
from app.shared.events import EventEnvelope
from conftest import assign_system_role, create_tenant
from tests.db.test_entitlements import set_seats, set_term
from tests.db.test_notifications_api import NO_MAIL
from tests.db.test_users_api import seed_users
from tooling.db_testing import ThrowawayDatabase

pytestmark = pytest.mark.db

LIMIT = "licensing.limit_warning.raised"
EXPIRY = "licensing.expiry_warning.raised"


@pytest_asyncio.fixture
async def service(app_db: Database) -> AsyncIterator[EntitlementService]:
    """The real service, installed as the consumers worker installs it (dispatch needs it)."""
    previous = installed()
    built = EntitlementService(
        SubscriptionProvider(app_db), counters={LimitKey.TECHNICIANS: count_technicians}
    )
    install(built)
    yield built
    uninstall(built)
    if previous is not None:
        install(previous)


async def _run(
    app_db: Database, service: EntitlementService, tenant: uuid.UUID, now: datetime
) -> int:
    async with app_db.tenant_session(TenantContext(tenant)) as session:
        return await notify_due(session, service, now)


async def _events(db: ThrowawayDatabase, tenant: uuid.UUID, kind: str) -> list[dict[str, Any]]:
    conn = await asyncpg.connect(db.admin_url)
    try:
        rows = await conn.fetch(
            "SELECT envelope FROM outbox_events WHERE tenant_id = $1 AND event_type = $2"
            " ORDER BY id",
            tenant,
            kind,
        )
    finally:
        await conn.close()
    return [json.loads(r["envelope"]) for r in rows]


async def test_req_adm_110_ac1_nine_of_ten_technicians_tells_the_admins_once(
    app_db: Database, migrated_db: ThrowawayDatabase, service: EntitlementService
) -> None:
    tenant = await create_tenant(migrated_db.migrator_url, "Seats", limits={"technicians": 10})
    now = datetime.now(UTC)
    await set_term(migrated_db, tenant, expires_at=now + timedelta(days=200), grace_days=14)
    admin, *techs = await seed_users(
        migrated_db,
        tenant,
        [{"user_type": "requester"}] + [{"user_type": "technician"} for _ in range(9)],
    )
    await assign_system_role(migrated_db.admin_url, tenant, admin, "tenant_admin")

    assert await _run(app_db, service, tenant, now) == 1
    assert await _run(app_db, service, tenant, now + timedelta(hours=1)) == 0  # never twice
    (event,) = await _events(migrated_db, tenant, LIMIT)
    assert event["payload"] | {"claim_id": None} == {
        "claim_id": None,
        "limit_key": "technicians",
        "used": 9,
        "limit": 10,
    }

    async with app_db.tenant_session(TenantContext(tenant)) as session:
        await dispatch(session, NO_MAIL, EventEnvelope.model_validate(event))
    conn = await asyncpg.connect(migrated_db.admin_url)
    try:
        told = {
            r["user_id"]
            for r in await conn.fetch(
                "SELECT user_id FROM notification_deliveries WHERE tenant_id = $1"
                " AND event_code = 'licence.limit_warning'",
                tenant,
            )
        }
    finally:
        await conn.close()
    assert admin in told
    assert told.isdisjoint(techs)  # technicians never get licence details

    # A raised limit: 9 of 20 is not due; 18 of 20 is a new warning.
    await set_seats(migrated_db, tenant, 20)
    assert await _run(app_db, service, tenant, now + timedelta(hours=2)) == 0
    await seed_users(migrated_db, tenant, [{"user_type": "technician"} for _ in range(9)])
    assert await _run(app_db, service, tenant, now + timedelta(hours=3)) == 1


async def test_req_adm_110_expiry_warns_at_each_step_once(
    app_db: Database, migrated_db: ThrowawayDatabase, service: EntitlementService
) -> None:
    tenant = await create_tenant(migrated_db.migrator_url, "Ending", limits={"technicians": 10})
    now = datetime.now(UTC)
    ends = now + timedelta(days=6)
    await set_term(migrated_db, tenant, expires_at=ends, grace_days=14)

    assert await _run(app_db, service, tenant, now) == 1  # the 7-day step
    assert await _run(app_db, service, tenant, now + timedelta(days=1)) == 0
    assert await _run(app_db, service, tenant, ends - timedelta(hours=10)) == 1  # the 1-day step
    first, last = await _events(migrated_db, tenant, EXPIRY)
    assert (first["payload"]["days_left"], last["payload"]["days_left"]) == (6, 1)
    assert set(first["payload"]) == {"claim_id", "days_left", "expires_at"}
