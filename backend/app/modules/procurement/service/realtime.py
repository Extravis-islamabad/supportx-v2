"""Procurement on realtime (WP-011 pattern; docs/architecture/realtime.md; architecture.md §8.1).

Channels this module decides about:
    t:{tenant}:broadcast         a vendor changed (shared reference data every purchasing and
                                 asset screen reads): its ID and changed field names
    t:{tenant}:queue:contracts…  the contract list (LiveList; contracts are tenant-wide in V1, so
                                 one audience: everyone holding contracts.view)
    t:{tenant}:contract:{id}     one contract, for whoever may read contracts (with presence)

Payloads carry IDs, the status code, changed field names and the version only (rule c); open
screens refetch through the API, which checks permissions.
"""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.procurement.service.contracts import VIEW as CONTRACTS_VIEW
from app.shared.events import EventEnvelope
from app.shared.realtime import (
    ChannelAccess,
    ChannelRequest,
    ChannelSpec,
    LiveList,
    Publication,
    RealtimeEffects,
    RealtimeRoute,
    broadcast,
    record,
)

VENDORS_CHANGED = "procurement.vendors_changed"
CONTRACT_KIND = "contract"
CONTRACT_CHANGED = "procurement.contract.changed"
CONTRACTS = LiveList("contracts", CONTRACTS_VIEW)


async def _vendor_changed(envelope: EventEnvelope, session: AsyncSession) -> RealtimeEffects:
    del session
    vendor = str(envelope.payload["vendor_id"])
    return RealtimeEffects(
        publications=[
            Publication(
                broadcast(envelope.tenant_id),
                VENDORS_CHANGED,
                ids=(vendor,),
                fields=tuple(envelope.payload.get("changed_fields", ())),
                version=envelope.aggregate_version,
            )
        ]
    )


async def _contract_channel(request: ChannelRequest) -> ChannelAccess | None:
    try:
        uuid.UUID(request.channel.key or "")
    except ValueError:
        return None
    # Tenant-wide in V1: whoever reads contracts may follow any of the tenant's (RLS keeps the
    # channel's tenant to the reader's own).
    return ChannelAccess(presence=True) if request.subject.holds(CONTRACTS_VIEW) else None


async def _contract_changed(envelope: EventEnvelope, session: AsyncSession) -> RealtimeEffects:
    del session
    contract = uuid.UUID(str(envelope.payload["contract_id"]))
    fields = tuple(envelope.payload.get("changed_fields", ()))
    actor = envelope.actor.id if envelope.actor.type == "user" else None
    return RealtimeEffects(
        publications=[
            Publication(
                record(envelope.tenant_id, CONTRACT_KIND, contract),
                CONTRACT_CHANGED,
                ids=(str(contract),),
                fields=fields,
                version=envelope.aggregate_version,
                actor_id=actor,
            ),
            *CONTRACTS.publications(envelope.tenant_id, CONTRACT_CHANGED, contract, actor_id=actor),
        ]
    )


CHANNELS = [CONTRACTS.spec(), ChannelSpec(kind=CONTRACT_KIND, authorize=_contract_channel)]

ROUTES = [
    RealtimeRoute(("procurement.vendor.changed",), _vendor_changed),
    RealtimeRoute(("procurement.contract.changed",), _contract_changed),
]
