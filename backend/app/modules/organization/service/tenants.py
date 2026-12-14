"""Tenant use cases."""

import uuid

import asyncpg
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.core.errors import NotFound
from app.core.tenancy import TenantContext
from app.modules.organization.domain.tenant import TenantStatus, TenantView
from app.modules.organization.events import TenantProvisioned
from app.modules.organization.infra.models import Tenant
from app.shared.events import record_event
from app.shared.ids import new_id


async def get_current_tenant(session: AsyncSession) -> TenantView:
    """The tenant of the session. RLS lets supportx_app see only this one row anyway."""
    context = session.info.get(SESSION_TENANT_KEY)
    if not isinstance(context, TenantContext):
        msg = "get_current_tenant needs a tenant session"
        raise TypeError(msg)
    tenant = await session.scalar(select(Tenant).where(Tenant.id == context.tenant_id))
    if tenant is None:
        raise NotFound(code="tenant_not_found")
    return TenantView(
        id=tenant.id, name=tenant.name, slug=tenant.slug, status=TenantStatus(tenant.status)
    )


async def record_tenant_provisioned(session: AsyncSession) -> None:
    """Announce that the session's tenant is ready (outbox, in the caller's transaction).

    Called by whatever creates the tenant, once, after everything it needs exists (D-138).
    """
    context = session.info.get(SESSION_TENANT_KEY)
    if not isinstance(context, TenantContext):
        msg = "record_tenant_provisioned needs a tenant session"
        raise TypeError(msg)
    await record_event(
        session,
        TenantProvisioned(tenant_id=context.tenant_id),
        aggregate_id=context.tenant_id,
        aggregate_version=1,
    )


async def find_tenant(migrator_url: str, slug: str) -> uuid.UUID | None:
    """The tenant with `slug`, if there is one (read only, as supportx_migrator)."""
    conn = await asyncpg.connect(migrator_url)
    try:
        found: uuid.UUID | None = await conn.fetchval(
            "SELECT id FROM tenants WHERE slug = $1", slug
        )
        return found
    finally:
        await conn.close()


async def ensure_tenant(
    migrator_url: str, name: str, slug: str, *, tenant_id: uuid.UUID | None = None
) -> tuple[uuid.UUID, bool]:
    """The tenant with `slug`, created now if absent: (its ID, whether it was created).

    For the installer's first tenant (`workers.first_tenant`; POC, the coordinator's rules): run
    as supportx_migrator, the only role allowed to create tenants (as tooling/seed_dev.py). A
    tenant that exists is never changed, its name included: a re-run with the same slug is a
    no-op. Starts with its IT desk (WP-021, D-061), as every tenant does.
    """
    conn = await asyncpg.connect(migrator_url)
    try:
        async with conn.transaction():
            found = await conn.fetchval("SELECT id FROM tenants WHERE slug = $1", slug)
            if found is not None:
                return found, False
            tenant_id = tenant_id or new_id()  # the ID the caller checked first, if given
            await conn.execute(
                "INSERT INTO tenants (id, name, slug, status) VALUES ($1, $2, $3, 'active')",
                tenant_id,
                name,
                slug,
            )
            # Business tables force RLS: the desk row needs app.tenant_id set (see 0023).
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant_id))
            await conn.execute(
                "INSERT INTO desks (id, tenant_id, code, labels, is_default)"
                " VALUES (gen_random_uuid(), $1, 'it', '{\"en\": \"IT\"}'::jsonb, true)"
                " ON CONFLICT DO NOTHING",
                tenant_id,
            )
            return tenant_id, True
    finally:
        await conn.close()
