"""Signing a blocked person out of Keycloak, retried until done (D-209 condition 2).

"Disable in SupportX now" (people.block_sign_in) holds from its commit: SupportX refuses the
person at sign-in and in every subject, whatever Keycloak says. What it cannot do in the request
is reach Keycloak: their Keycloak sessions (one Keycloak user serves every tenant they belong
to, D-094) and their offline sessions are signed out here, by a sweep every few seconds over the
people whose block left `sign_in_block_sessions_pending` set.

- Success: pending cleared, audited `user.sign_in_block_sessions_ended`, the person's screens
  update live (the saved change emits `identity_access.user.updated`).
- Failure (Keycloak unreachable, or refusing): audited `user.sign_in_block_sessions_failed` the
  first time only (`sign_in_block_sessions_failed_at`), then retried on every sweep, never given
  up: the admin sees "sessions are still being ended" until it succeeds.
- No identity service account set up: nothing here can reach Keycloak, the same first-failure
  audit, and it stays pending (true: nothing ended them).
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import Database
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules.audit import WORKER, AuditActorType, AuditOutcome, record
from app.modules.identity_access.infra.keycloak_admin import (
    IdentityAdminNotConfigured,
    IdentityAdminRefused,
    IdentityAdminUnavailable,
    KeycloakAdmin,
)
from app.modules.identity_access.infra.models import User
from app.modules.identity_access.service.people import save_system
from app.shared.tenants import Keep, each_tenant

log = get_logger(__name__)

INTERVAL_SECONDS = 15
BATCH = 50  # people per tenant per sweep; the rest on the next one
WHEN_READ_ONLY = Keep("D-201: security keeps running (a blocked person's sessions end)")

# Swapped by tests; the identity service account, or None where it is not set up.
admin_factory: Callable[[Settings], KeycloakAdmin | None] = KeycloakAdmin.from_settings


async def sweep(database: Database, settings: Settings) -> None:
    """Every tenant: sign the blocked people still pending out of Keycloak."""
    async for tenant in each_tenant(
        database, purpose="identity_access__sign_in_block_sessions", when_read_only=WHEN_READ_ONLY
    ):
        if ended := await end_pending(database, tenant, settings):
            log.info("sign_in_block_sessions_ended", tenant_id=str(tenant), people=ended)


async def end_pending(database: Database, tenant: uuid.UUID, settings: Settings) -> int:
    """One tenant's pending people, each in its own short transaction; how many ended.

    The list is read without locks; each person is then locked (skipping one another sweep
    holds), signed out and saved on their own, so no lock waits on Keycloak for anyone else.
    """
    context = TenantContext(tenant)
    async with database.tenant_session(context) as session:
        pending = list(
            await session.scalars(
                select(User.id)
                .where(
                    User.sign_in_block_sessions_pending.is_(True),
                    User.sign_in_blocked_at.is_not(None),
                )
                .order_by(User.sign_in_blocked_at, User.id)
                .limit(BATCH)
            )
        )
    if not pending:
        return 0
    admin = admin_factory(settings)
    ended = 0
    try:
        for user_id in pending:
            async with database.tenant_session(context) as session:
                ended += await _end_one(session, admin, user_id)
    finally:
        if admin is not None:
            await admin.close()
    return ended


async def _end_one(session: AsyncSession, admin: KeycloakAdmin | None, user_id: uuid.UUID) -> int:
    """Sign one person out; 1 when done. Still pending, or no longer blocked: 0, nothing done."""
    person = await session.scalar(
        select(User)
        .where(
            User.id == user_id,
            User.sign_in_block_sessions_pending.is_(True),
            User.sign_in_blocked_at.is_not(None),
        )
        .with_for_update(skip_locked=True)
    )
    if person is None:  # done meanwhile, allowed again, or another sweep holds it
        return 0
    problem = await _sign_out(admin, person.external_subject)
    if problem is None:
        await save_system(
            session,
            person,
            {"sign_in_block_sessions_pending": False, "sign_in_block_sessions_failed_at": None},
        )
        await _audit(session, person, AuditOutcome.DONE, "user.sign_in_block_sessions_ended")
        return 1
    if person.sign_in_block_sessions_failed_at is None:
        await save_system(session, person, {"sign_in_block_sessions_failed_at": datetime.now(UTC)})
        await _audit(
            session, person, AuditOutcome.FAILED, "user.sign_in_block_sessions_failed", problem
        )
    else:
        log.info("sign_in_block_sessions_retry", user_id=str(person.id), problem=problem)
    return 0


async def _sign_out(admin: KeycloakAdmin | None, subject: str | None) -> str | None:
    """None when every Keycloak session and offline session is gone, else why not (a code)."""
    if subject is None:  # never signed in: nothing in Keycloak to end
        return None
    if admin is None:
        return "not_configured"
    try:
        await admin.logout_user(subject)
        await admin.revoke_offline_sessions(subject)
    except (IdentityAdminUnavailable, IdentityAdminNotConfigured):
        return "unavailable"
    except IdentityAdminRefused as refused:
        log.warning("sign_in_block_sessions_refused", status=refused.status)
        return "refused"
    return None


async def _audit(
    session: AsyncSession,
    person: User,
    outcome: AuditOutcome,
    action_code: str,
    problem: str | None = None,
) -> None:
    await record(
        session,
        action_code=action_code,
        facts=WORKER,
        outcome=outcome,
        object_type="user",
        object_id=person.id,
        details={} if problem is None else {"problem": problem},
        actor=(AuditActorType.SYSTEM, None),
    )
