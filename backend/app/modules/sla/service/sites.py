"""SLA policies by site (REQ-SLA-007, WP-048a S1; the SLA side, per-site business rules post-R1).

A site uses the tenant-wide policies (no row, or `tenant`), its own (`own`), or its own copy of
the tenant-wide ones (`copy`, independent rows: later tenant-wide changes never reach them, AC2).
A site with its own policies has them checked first (domain `match_for_site`).
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, FieldError, ValidationFailed
from app.modules import organization
from app.modules.identity_access import Subject
from app.modules.sla.events import SlaSiteModeSaved
from app.modules.sla.infra.models import SlaPolicy, SlaSiteMode
from app.modules.sla.service import policies
from app.modules.sla.service.access import MANAGE, VIEW, require
from app.shared.events import record_event
from app.shared.history import Source

TENANT = "tenant"
OWN = "own"
COPY = "copy"


async def mode_of(session: AsyncSession, site_id: uuid.UUID | None) -> str:
    """The site's mode (`tenant` when none is set, or for no site)."""
    if site_id is None:
        return TENANT
    found = await session.scalar(select(SlaSiteMode.mode).where(SlaSiteMode.site_id == site_id))
    return found or TENANT


async def has_own(session: AsyncSession, site_id: uuid.UUID | None) -> bool:
    """Whether the site's own policies are checked first."""
    return await mode_of(session, site_id) in (OWN, COPY)


@dataclass(frozen=True)
class SiteModeView:
    """A site's SLA mode and the policies limited to it (by record type)."""

    site_id: uuid.UUID
    mode: str
    version: int
    own_policies: int


async def get_mode(session: AsyncSession, subject: Subject, site_id: uuid.UUID) -> SiteModeView:
    """The site's mode (`tenant` and version 0 when never set)."""
    require(subject, VIEW)
    row = await session.get(SlaSiteMode, (subject.tenant_id, site_id))
    count = await session.scalar(
        select(func.count())
        .select_from(SlaPolicy)
        .where(SlaPolicy.site_ids.contains([site_id]), SlaPolicy.deleted_at.is_(None))
    )
    return SiteModeView(
        site_id=site_id,
        mode=row.mode if row else TENANT,
        version=row.version if row else 0,
        own_policies=int(count or 0),
    )


async def _copy_tenant_wide(
    session: AsyncSession, subject: Subject, site_id: uuid.UUID, site_name: str, source: Source
) -> int:
    """AC2: independent copies of the tenant-wide policies, limited to the site."""
    tenant_wide = list(
        await session.scalars(
            select(SlaPolicy)
            .where(
                SlaPolicy.fallback.is_(False),
                SlaPolicy.deleted_at.is_(None),
                func.cardinality(SlaPolicy.site_ids) == 0,
            )
            .order_by(SlaPolicy.record_type, SlaPolicy.position)
        )
    )
    copied = 0
    for policy in tenant_wide:
        view = await policies.get_policy(session, subject, policy.id)
        await policies.create_policy(
            session,
            subject,
            policy.record_type,
            {
                "name": f"{policy.name} ({site_name})"[: policies.NAME_MAX],
                "labels": dict(policy.labels),
                "description": policy.description,
                "conditions": policy.conditions,
                "enabled": policy.enabled,
                "pausing": list(policy.pausing),
                "site_ids": [site_id],
                "approval_pauses": policy.approval_pauses,
                "targets": [
                    {
                        "kind": t.kind,
                        "priority": t.priority,
                        "amount": t.amount,
                        "unit": t.unit,
                        "source": t.source,
                        "fixed_calendar_id": t.fixed_calendar_id,
                    }
                    for t in view.targets
                ],
                "levels": [level.as_json() for level in view.levels],
            },
            source=source,
        )
        copied += 1
    return copied


async def set_mode(  # noqa: PLR0913 - the change and its context, keyword-only
    session: AsyncSession,
    subject: Subject,
    site_id: uuid.UUID,
    mode: str,
    *,
    expected_version: int,
    source: Source,
) -> SiteModeView:
    """Set a site's mode (If-Match); switching to `copy` copies the tenant-wide policies once.

    A site that is not live is refused (`unknown_site`). Switching back to `tenant` keeps the
    site's own policies (disabled from matching, never deleted): switching on again finds them.
    """
    require(subject, MANAGE)
    if mode not in (TENANT, OWN, COPY):
        raise ValidationFailed(
            errors=[
                FieldError(
                    field="mode", code="invalid_choice", message_key="errors.field.invalid_choice"
                )
            ]
        )
    if site_id not in await organization.active_unit_ids(session, "site", [site_id]):
        raise ValidationFailed(
            errors=[
                FieldError(
                    field="site_id", code="unknown_site", message_key="errors.field.unknown_site"
                )
            ]
        )
    row = await session.get(SlaSiteMode, (subject.tenant_id, site_id))
    current = row.version if row else 0
    if current != expected_version:
        raise Conflict(code="version_conflict", params={"current_version": current})
    before = row.mode if row else TENANT
    if row is None:
        row = SlaSiteMode(
            tenant_id=subject.tenant_id,
            site_id=site_id,
            mode=mode,
            created_by=subject.user_id,
            updated_by=subject.user_id,
        )
        session.add(row)
    elif row.mode != mode:
        row.mode = mode
        row.version += 1
        row.updated_by = subject.user_id
    await session.flush()
    if before != mode:
        await record_event(
            session,
            SlaSiteModeSaved(site_id=site_id, mode=mode),
            aggregate_id=site_id,
            aggregate_version=row.version,
        )
    if mode == COPY and before != COPY:
        names = await organization.site_names(session, [site_id])
        await _copy_tenant_wide(session, subject, site_id, names.get(site_id, ""), source)
    return await get_mode(session, subject, site_id)
