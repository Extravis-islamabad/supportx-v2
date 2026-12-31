"""Procurement on realtime (WP-011 pattern; docs/architecture/realtime.md; architecture.md §8.1).

Channels this module decides about:
    t:{tenant}:broadcast         a vendor changed (shared reference data every purchasing and
                                 asset screen reads): its ID and changed field names
    t:{tenant}:queue:contracts…  the contract list (LiveList; contracts are tenant-wide in V1, so
                                 one audience: everyone holding contracts.view)
    t:{tenant}:contract:{id}     one contract, for whoever may read contracts (with presence)
    t:{tenant}:queue:purchase_orders…  the order list (tenant-wide in V1: purchase_orders.view)
    t:{tenant}:purchase_order:{id}     one order, for whoever may read orders (with presence)
    t:{tenant}:queue:vendor_scorecards…  the scorecards list (B8; tenant-wide: vendors.view)
    t:{tenant}:vendor_scorecard:{id}   one vendor's scorecard tab (B8; vendors.view, live vendor)

Payloads carry IDs, the status code, changed field names and the version only (rule c); open
screens refetch through the API, which checks permissions.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.procurement.infra.models import Contract, PurchaseOrder, Vendor
from app.modules.procurement.service.contracts import DELETE as CONTRACTS_DELETE
from app.modules.procurement.service.contracts import VIEW as CONTRACTS_VIEW
from app.modules.procurement.service.purchase_orders import DELETE as ORDERS_DELETE
from app.modules.procurement.service.purchase_orders import VIEW as ORDERS_VIEW
from app.modules.procurement.service.vendors import VIEW as VENDORS_VIEW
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
CONTRACT_TYPES_CHANGED = "procurement.contract_types_changed"
SETTINGS_CHANGED = "procurement.settings_changed"  # D-234
LIMITS_CHANGED = "procurement.approval_limits_changed"  # B2: the approval limits admin
CONTRACT_KIND = "contract"
CONTRACT_CHANGED = "procurement.contract.changed"
CONTRACTS = LiveList("contracts", CONTRACTS_VIEW)
# B8 (9014): a ticket was linked to the contract or unlinked (work_items' public event), so the
# contract's Service targets panel refetches. The contract's ID only: never the ticket.
CONTRACT_WORK_CHANGED = "procurement.contract.work_changed"
ORDER_KIND = "purchase_order"
ORDER_CHANGED = "procurement.purchase_order.changed"
# B2-UI: an approval row of the order was opened, decided or closed (work_items' engine). The order
# itself may not change (stage 1 approved, stage 2 opened), so its page refetches its approval.
APPROVAL_CHANGED = "procurement.purchase_order.approval_changed"
ORDERS = LiveList("purchase_orders", ORDERS_VIEW)
# B3-3 (mobile receiving, lane C): a store-keeper may hold purchase_orders.receive WITHOUT .view,
# so receiving has its own list and record channel, admitted with the receive right. They carry
# the order's ID and version only (never a field name or value), and only for the statuses on
# the receiving path (ordered, partly received) and the ones an order leaves it by.
RECEIVE = "purchase_orders.receive"
RECEIVABLE_KIND = "receivable_order"
RECEIVABLE_CHANGED = "procurement.receivable_order.changed"
RECEIVABLE = LiveList("receivable_orders", RECEIVE)
_RECEIVING_PATH = frozenset({"ordered", "partly_received", "received", "closed", "canceled"})
# WP-065 B8: scorecards were recomputed. The vendor's ID only (never a measure: spend is money).
SCORECARD_KIND = "vendor_scorecard"
SCORECARD_COMPUTED = "procurement.vendor_scorecard.computed"
SCORECARDS = LiveList("vendor_scorecards", VENDORS_VIEW)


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


async def _contract_type_changed(envelope: EventEnvelope, session: AsyncSession) -> RealtimeEffects:
    """Every screen showing types (pickers, lists, the admin) refetches them (REQ-CON-002)."""
    del session
    kind = str(envelope.payload["type_id"])
    return RealtimeEffects(
        publications=[
            Publication(
                broadcast(envelope.tenant_id),
                CONTRACT_TYPES_CHANGED,
                ids=(kind,),
                fields=tuple(envelope.payload.get("changed_fields", ())),
                version=envelope.aggregate_version,
            )
        ]
    )


async def _settings_changed(envelope: EventEnvelope, session: AsyncSession) -> RealtimeEffects:
    """The numbering card refetches (D-234): changed field names only, never a value."""
    del session
    return RealtimeEffects(
        publications=[
            Publication(
                broadcast(envelope.tenant_id),
                SETTINGS_CHANGED,
                ids=(),
                fields=tuple(envelope.payload.get("changed_fields", ())),
                version=envelope.aggregate_version,
            )
        ]
    )


async def _limits_changed(envelope: EventEnvelope, session: AsyncSession) -> RealtimeEffects:
    """The approval limits screen refetches (B2): the band's ID and changed field names only."""
    del session
    return RealtimeEffects(
        publications=[
            Publication(
                broadcast(envelope.tenant_id),
                LIMITS_CHANGED,
                ids=(str(envelope.payload.get("limit_id", "")),),
                fields=tuple(envelope.payload.get("changed_fields", ())),
                version=envelope.aggregate_version,
            )
        ]
    )


async def _contract_channel(request: ChannelRequest) -> ChannelAccess | None:
    try:
        contract_id = uuid.UUID(request.channel.key or "")
    except ValueError:
        return None
    # Tenant-wide in V1: whoever reads contracts may follow any of the tenant's (RLS keeps the
    # channel's tenant to the reader's own). A contract in the trash is followed only by those who
    # may see the trash (contracts.delete), as its list (lane C's #934 review).
    if not request.subject.holds(CONTRACTS_VIEW):
        return None
    deleted_at = await request.session.scalar(
        select(Contract.deleted_at).where(Contract.id == contract_id)
    )
    if deleted_at is not None and not request.subject.holds(CONTRACTS_DELETE):
        return None
    return ChannelAccess(presence=True)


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


async def _contract_link_changed(envelope: EventEnvelope, session: AsyncSession) -> RealtimeEffects:
    """work_items' contract link event, on the contract's own channel (lane B's plan §4, Live).

    #1141 publishes only on the ticket's channel; its outbox event carries contract_id (IDs only),
    so the contract's page follows its own module here (rule c), with no change to work_items.
    """
    del session
    contract = uuid.UUID(str(envelope.payload["contract_id"]))
    return RealtimeEffects(
        publications=[
            Publication(
                record(envelope.tenant_id, CONTRACT_KIND, contract),
                CONTRACT_WORK_CHANGED,
                ids=(str(contract),),
            )
        ]
    )


async def _order_channel(request: ChannelRequest) -> ChannelAccess | None:
    try:
        order_id = uuid.UUID(request.channel.key or "")
    except ValueError:
        return None
    # Tenant-wide in V1, as contracts; an order in the trash only for those who see the trash.
    if not request.subject.holds(ORDERS_VIEW):
        return None
    deleted_at = await request.session.scalar(
        select(PurchaseOrder.deleted_at).where(PurchaseOrder.id == order_id)
    )
    if deleted_at is not None and not request.subject.holds(ORDERS_DELETE):
        return None
    return ChannelAccess(presence=True)


async def _receivable_channel(request: ChannelRequest) -> ChannelAccess | None:
    """One order's receiving screen (B3-3): the receive right, a live (not trashed) order."""
    try:
        order_id = uuid.UUID(request.channel.key or "")
    except ValueError:
        return None
    if not request.subject.holds(RECEIVE):
        return None
    found = await request.session.scalar(  # RLS: only the subject's tenant's orders
        select(PurchaseOrder.id).where(
            PurchaseOrder.id == order_id, PurchaseOrder.deleted_at.is_(None)
        )
    )
    return None if found is None else ChannelAccess()


def _receiving(envelope: EventEnvelope, order: uuid.UUID, actor: str | None) -> list[Publication]:
    """IDs and version only, for receive-only screens, while the order is on the receiving path."""
    if str(envelope.payload.get("status")) not in _RECEIVING_PATH:
        return []
    return [
        Publication(
            record(envelope.tenant_id, RECEIVABLE_KIND, order),
            RECEIVABLE_CHANGED,
            ids=(str(order),),
            fields=(),
            version=envelope.aggregate_version,
            actor_id=actor,
        ),
        *RECEIVABLE.publications(envelope.tenant_id, RECEIVABLE_CHANGED, order, actor_id=actor),
    ]


async def _order_changed(envelope: EventEnvelope, session: AsyncSession) -> RealtimeEffects:
    del session
    order = uuid.UUID(str(envelope.payload["purchase_order_id"]))
    fields = tuple(envelope.payload.get("changed_fields", ()))
    actor = envelope.actor.id if envelope.actor.type == "user" else None
    return RealtimeEffects(
        publications=[
            *_receiving(envelope, order, actor),
            Publication(
                record(envelope.tenant_id, ORDER_KIND, order),
                ORDER_CHANGED,
                ids=(str(order),),
                fields=fields,
                version=envelope.aggregate_version,
                actor_id=actor,
            ),
            *ORDERS.publications(envelope.tenant_id, ORDER_CHANGED, order, actor_id=actor),
        ]
    )


async def _scorecard_channel(request: ChannelRequest) -> ChannelAccess | None:
    """One vendor's scorecard (B8): vendors.view and a live vendor of the subject's tenant."""
    try:
        vendor_id = uuid.UUID(request.channel.key or "")
    except ValueError:
        return None
    if not request.subject.holds(VENDORS_VIEW):
        return None
    found = await request.session.scalar(  # RLS: only the subject's tenant's vendors
        select(Vendor.id).where(Vendor.id == vendor_id, Vendor.deleted_at.is_(None))
    )
    return None if found is None else ChannelAccess()


async def _scorecard_computed(envelope: EventEnvelope, session: AsyncSession) -> RealtimeEffects:
    """The vendor's scorecard tab and the scorecards list refetch (IDs only, rule c)."""
    del session
    vendor = uuid.UUID(str(envelope.payload["vendor_id"]))
    actor = envelope.actor.id if envelope.actor.type == "user" else None
    return RealtimeEffects(
        publications=[
            Publication(
                record(envelope.tenant_id, SCORECARD_KIND, vendor),
                SCORECARD_COMPUTED,
                ids=(str(vendor),),
                actor_id=actor,
            ),
            *SCORECARDS.publications(
                envelope.tenant_id, SCORECARD_COMPUTED, vendor, actor_id=actor
            ),
        ]
    )


CHANNELS = [
    SCORECARDS.spec(),
    ChannelSpec(kind=SCORECARD_KIND, authorize=_scorecard_channel),
    CONTRACTS.spec(),
    ChannelSpec(kind=CONTRACT_KIND, authorize=_contract_channel),
    ORDERS.spec(),
    ChannelSpec(kind=ORDER_KIND, authorize=_order_channel),
    RECEIVABLE.spec(),
    ChannelSpec(kind=RECEIVABLE_KIND, authorize=_receivable_channel),
]


async def _approval_changed(envelope: EventEnvelope, session: AsyncSession) -> RealtimeEffects:
    """work_items' subject approval event, for a purchase order's own page (B2-UI; lane C, 12-22).

    The engine's own route serves the approver's inbox; the subject's page follows its module
    (rule c). Only purchase orders' rows; the order's ID only: no approver, state or comment.
    """
    del session
    payload = envelope.payload
    if payload.get("subject_kind") != ORDER_KIND:
        return RealtimeEffects(publications=[])
    order = str(payload["subject_id"])
    return RealtimeEffects(
        publications=[
            Publication(
                record(envelope.tenant_id, ORDER_KIND, uuid.UUID(order)),
                APPROVAL_CHANGED,
                ids=(order,),
            )
        ]
    )


ROUTES = [
    RealtimeRoute(("procurement.vendor.changed",), _vendor_changed),
    RealtimeRoute(("procurement.contract.changed",), _contract_changed),
    RealtimeRoute(("work_items.contract_link.changed",), _contract_link_changed),
    RealtimeRoute(("procurement.contract_type.changed",), _contract_type_changed),
    RealtimeRoute(("procurement.purchase_order.changed",), _order_changed),
    RealtimeRoute(("work_items.approval.subject_changed",), _approval_changed),
    RealtimeRoute(("procurement.settings.changed",), _settings_changed),
    RealtimeRoute(("procurement.approval_limit.changed",), _limits_changed),
    RealtimeRoute((SCORECARD_COMPUTED,), _scorecard_computed),
]
