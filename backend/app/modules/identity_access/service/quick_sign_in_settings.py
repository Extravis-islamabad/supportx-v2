"""A QA tenant's dev-only quick sign-in switch (D-245, Haider 12-25).

The quick sign-in (D-151) is the local dev stack's: the app refuses it under any other profile
and the chart refuses to render it. On top of that, D-245 makes it a per-tenant choice:
- only a tenant on the configured list of non-production tenant IDs (`qa_tenant_ids`, never
  matched by name) may turn it on; any other tenant is refused on the server;
- it is off by default (no row: off), and every switch is audited by the route
  (`quick_sign_in.enabled` / `.disabled`, before and after);
- the sign-in page offers a tenant's personas only while it is on (bff/quick.py), so a tenant
  switched off shows no button at all: that is how the live demo hides it.
Saving follows If-Match (version 0 = never saved) and emits `identity_settings.changed` with the
field `quick_sign_in`, so other admins' security pages follow live.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import SESSION_TENANT_KEY, Database
from app.core.errors import Conflict, FieldError, ValidationFailed
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules.audit import WORKER, record
from app.modules.identity_access.domain import quick_sign_in as quick
from app.modules.identity_access.events import IdentitySettingsChanged
from app.modules.identity_access.infra.models import QuickSignInSettings, User
from app.shared.events import record_event

log = get_logger(__name__)

NOT_QA_TENANT = "quick_sign_in_not_qa_tenant"
CHANGED_FIELD = "quick_sign_in"


@dataclass(frozen=True, slots=True)
class QuickSignInState:
    """Whether the tenant's quick sign-in is on, may be turned on, and the version to send."""

    enabled: bool
    qa_tenant: bool
    version: int


def is_qa_tenant(settings: Settings, tenant_id: uuid.UUID) -> bool:
    """On the configured non-production list (D-245): by ID only, never by name."""
    return tenant_id in settings.qa_tenant_ids


async def enabled_for(session: AsyncSession, settings: Settings, tenant_id: uuid.UUID) -> bool:
    """Whether this tenant offers its personas now: on its own switch AND still on the list.

    A tenant taken off the list stops at once, whatever its stored switch says.
    """
    if not is_qa_tenant(settings, tenant_id):
        return False
    return bool(await session.scalar(select(QuickSignInSettings.enabled)))


async def get_state(
    session: AsyncSession, settings: Settings, tenant_id: uuid.UUID
) -> QuickSignInState:
    """The tenant's switch as stored (no row: off, version 0)."""
    row = await session.scalar(select(QuickSignInSettings))
    return QuickSignInState(
        enabled=row is not None and row.enabled,
        qa_tenant=is_qa_tenant(settings, tenant_id),
        version=0 if row is None else row.version,
    )


async def set_enabled(
    session: AsyncSession, settings: Settings, *, enabled: bool, expected_version: int
) -> tuple[QuickSignInState, dict[str, object]]:
    """Turn it on or off; refused on for a tenant not on the QA list. Audit details back."""
    context = session.info[SESSION_TENANT_KEY]
    tenant_id: uuid.UUID = context.tenant_id
    current = await get_state(session, settings, tenant_id)
    if current.version != expected_version:
        raise Conflict(
            code="version_conflict",
            params={"expected_version": expected_version, "current_version": current.version},
        )
    if enabled and not current.qa_tenant:
        raise ValidationFailed(
            errors=[
                FieldError(
                    field="body.enabled",
                    code=NOT_QA_TENANT,
                    message_key=f"errors.field.{NOT_QA_TENANT}",
                )
            ]
        )
    if enabled == current.enabled:
        return current, {}
    statement = (
        insert(QuickSignInSettings)
        .values(
            tenant_id=tenant_id,
            enabled=enabled,
            created_by=context.user_id,
            updated_by=context.user_id,
            version=1,
        )
        .on_conflict_do_update(
            index_elements=[QuickSignInSettings.tenant_id],
            set_={
                "enabled": enabled,
                "updated_at": datetime.now(UTC),
                "updated_by": context.user_id,
                "version": QuickSignInSettings.version + 1,
            },
            where=QuickSignInSettings.version == expected_version,
        )
        .returning(QuickSignInSettings.version)
    )
    version = await session.scalar(statement)
    if version is None:  # changed by someone else between the read and the write
        raise Conflict(code="version_conflict", params={"expected_version": expected_version})
    await record_event(
        session,
        IdentitySettingsChanged(changed_fields=[CHANGED_FIELD]),
        aggregate_id=tenant_id,
        aggregate_version=version,
    )
    details: dict[str, object] = {
        "enabled.before": current.enabled,
        "enabled.after": enabled,
        "version": version,
    }
    return QuickSignInState(enabled=enabled, qa_tenant=True, version=version), details


AVAILABLE = "identity.quick_sign_in_available"


async def record_availability(database: Database, settings: Settings) -> None:
    """At a process start with the quick sign-in on: one audit entry per QA tenant (D-245).

    Says the dev-only quick sign-in is available to that tenant on this process, and whether
    its own switch is on. Best effort: a database that is down or not migrated yet must not stop
    the dev stack starting (the next start records it).
    """
    if not settings.dev_quick_sign_in:
        return
    for tenant_id in settings.qa_tenant_ids:
        try:
            async with database.tenant_session(TenantContext(tenant_id)) as session:
                on = await enabled_for(session, settings, tenant_id)
                await record(
                    session,
                    action_code=AVAILABLE,
                    facts=WORKER,
                    object_type="tenant",
                    object_id=str(tenant_id),
                    details={"enabled": on},
                )
        except (DBAPIError, OSError):
            log.warning("quick_sign_in_availability_not_recorded", tenant_id=str(tenant_id))


async def persona_user_ids(session: AsyncSession) -> list[uuid.UUID]:
    """The tenant's people whose address is a quick sign-in persona's (any demo tenant's)."""
    emails = [p.email for p in quick.PERSONAS]
    return list(await session.scalars(select(User.id).where(func.lower(User.email).in_(emails))))
