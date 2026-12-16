"""The catalogue's business and technical views (WP-047b S3; REQ-CAT-029).

The portal is the business view: the services as requesters understand them, never a
technician-only item, a business service or a CI (`CatalogItemOut.of` clears them). The console's
technical view is for staff: every published item, technician-only ones too, with the business
service each belongs to and, on asking, that service's CIs. CIs are cmdb's, so they are read only
through its public interface, as the reader may see them (§6.1, ADR-053).
"""

import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound
from app.modules import cmdb
from app.modules.identity_access import Subject
from app.modules.service_catalog.domain.catalog import ItemStatus
from app.modules.service_catalog.service.catalog import ItemView, list_items
from app.modules.service_catalog.service.common import is_staff

LINKED_MAX = 20  # the service's CIs listed on expand; more say "N more"


@dataclass(frozen=True)
class TechnicalItem:
    """One item of the technical view, with its business service as the reader may see it."""

    view: ItemView
    service: cmdb.CiRef | None


async def technical_view(session: AsyncSession, subject: Subject) -> list[TechnicalItem]:
    """Every published item (technician-only too) with its business service; staff only."""
    if not is_staff(subject):
        raise NotFound(code="not_found")  # the portal is the business view (AC1)
    views = await list_items(session, subject, statuses=(ItemStatus.PUBLISHED,))
    ids = [v.item.business_service_id for v in views if v.item.business_service_id is not None]
    refs = await cmdb.ci_refs(session, subject, ids)
    return [
        TechnicalItem(
            v,
            refs.get(v.item.business_service_id) if v.item.business_service_id else None,
        )
        for v in views
    ]


@dataclass(frozen=True)
class LinkedCis:
    """The CIs a business service relies on, one level, as the reader may see them."""

    cis: list[cmdb.CiRef]
    hidden: int  # reached but not visible to the reader: counted, never named
    more: int  # beyond LINKED_MAX


async def service_cis(session: AsyncSession, subject: Subject, service_id: uuid.UUID) -> LinkedCis:
    """A business service's CIs (REQ-CAT-029 AC2's expand), through cmdb's impact port."""
    if not is_staff(subject):
        raise NotFound(code="not_found")
    if service_id not in await cmdb.business_service_ids(session, subject, [service_id]):
        raise NotFound(code="not_found")
    impact = await cmdb.impact_of(session, subject, [service_id], direction="dependencies", depth=1)
    ids: list[uuid.UUID] = []
    hidden = 0
    for ci in impact.cis:
        try:
            ids.append(uuid.UUID(ci.key))
        except ValueError:  # a placeholder: a CI the reader may not see
            hidden += 1
    refs = await cmdb.ci_refs(session, subject, ids[:LINKED_MAX])
    shown = [r for r in refs.values() if not r.hidden and not r.gone]
    return LinkedCis(shown, hidden, max(0, len(ids) - LINKED_MAX))
