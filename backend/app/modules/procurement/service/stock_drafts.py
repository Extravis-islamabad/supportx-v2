"""A low stock makes a draft purchase order (BID-029; REQ-AST-035 AC2). Lane B's maker.

Assets owns the port (`DraftPurchaseRequests` in assets/service/consumables.py) and calls it
once per alert, inside the alert's transaction, with the stock row already FOR UPDATE and
`app.tenant_id` set. The session is the caller's: nothing here commits.

`make_stock_draft` answers with a `DraftOutcome`:

1. procurement not licensed (`has_feature`, on the server) → no order, `stock_draft_not_licensed`;
2. an order made for the same stock row still open (not received, closed or canceled; in the
   trash counts as gone) → that order, `created` False: never a second one. The partial unique
   index (one live draft per stock row) guards the race behind it;
3. the requester is the first candidate who is an active person (organization's public
   `active_user_ids`: never a disabled or erased one). None → no order,
   `stock_draft_no_requester`, with an audit entry: never silent;
4. the vendor: the one passed if live and active; else the vendor of the latest live order line
   for this consumable; else none (a vendor-less draft the buyer completes before submitting);
5. the currency is what a person's new order gets (`order_currency`); the passed unit cost (in
   the asset base currency, D-253) goes on the line only when that is the same currency;
6. one consumable line (the consumable's ID as product, as receiving reads it), the quantity
   rounded up to whole units, delivered to the stock's site; the title in the tenant's default
   language ("Restock: <item> at <site>");
7. audited (`purchase_order.created_from_stock`, IDs only) and announced through the outbox as
   every new order is, with `source: "stock_rule"`.

No person's permission is checked (the system acts), but every data rule of a draft is kept:
the same number sequence, line limits, totals, history and event (`insert_draft`).

Assets registers this maker with its `register_draft_purchase_requests` port, in
`app/modules/assets/__init__.py` beside its other procurement registrations: assets already imports
procurement, so procurement never imports assets (agreed with lane A, 29 Dec).
"""

import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.core.logging import get_logger
from app.modules import licensing
from app.modules.audit import WORKER, AuditActorType, AuditOutcome, record
from app.modules.identity_access import active_user_ids
from app.modules.organization import base_currency, offered_languages, site_names
from app.modules.procurement.domain import stock_drafts as rules
from app.modules.procurement.domain.purchase_orders import RESTOCK_OPEN, PoLineKind, PoStatus
from app.modules.procurement.events import PurchaseOrderSource
from app.modules.procurement.infra.models import PurchaseOrder, PurchaseOrderLine, Vendor
from app.modules.procurement.service import purchase_orders as orders
from app.modules.procurement.service.vendors import vendor_problem
from app.shared.labels import plain_label

log = get_logger(__name__)

FEATURE = "procurement"  # the module's feature (procurement/__init__.py); no import cycle
AUDIT_ACTION = "purchase_order.created_from_stock"
MADE_BY: PurchaseOrderSource = "stock_rule"
UNIQUE_DRAFT = "uq_purchase_orders_stock_draft"


@dataclass(frozen=True)
class DraftOutcome:
    """What the maker did: the order (new or the open one), whether it made it, and why not.

    Defined here, on the lower side: assets' `DraftPurchaseRequests` port returns it and assets
    re-exports it (assets imports procurement, never the reverse). `reason` is a bare code
    (`stock_draft_not_licensed`, `stock_draft_no_requester`, `stock_draft_quantity_out_of_range`);
    the UI shows `stock_draft_reason.<code>`.
    """

    order_id: uuid.UUID | None
    created: bool
    reason: str | None = None


def _tenant(session: AsyncSession) -> uuid.UUID:
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    return tenant


async def asset_cost_currency(session: AsyncSession) -> str:
    """The currency assets' unit costs are in: the asset base currency (D-253 §1)."""
    return await base_currency(session)


async def open_order_for(session: AsyncSession, stock_id: uuid.UUID) -> uuid.UUID | None:
    """A live order made for this stock row that is still open (the newest), or None."""
    found: uuid.UUID | None = await session.scalar(
        select(PurchaseOrder.id)
        .where(
            PurchaseOrder.source_stock_id == stock_id,
            PurchaseOrder.deleted_at.is_(None),
            PurchaseOrder.status.in_([s.value for s in RESTOCK_OPEN]),
        )
        .order_by(PurchaseOrder.created_at.desc(), PurchaseOrder.id.desc())
        .limit(1)
    )
    return found


async def first_active(
    session: AsyncSession, candidates: tuple[uuid.UUID, ...]
) -> uuid.UUID | None:
    """The first candidate, in the order given, who is an active person of the tenant."""
    active = await active_user_ids(session, list(dict.fromkeys(candidates)))
    return next((c for c in candidates if c in active), None)


async def chosen_vendor(
    session: AsyncSession, vendor_id: uuid.UUID | None, consumable_id: uuid.UUID
) -> uuid.UUID | None:
    """The passed vendor if it may be named; else the latest live order line's; else none.

    "The latest live order line for this consumable": a consumable line names the consumable
    itself as its product (receivers.ConsumableReceipt), on an order not in the trash and not
    canceled, whose vendor is still live and active.
    """
    if vendor_id is not None and await vendor_problem(session, vendor_id) is None:
        return vendor_id
    found: uuid.UUID | None = await session.scalar(
        select(PurchaseOrder.vendor_id)
        .join(PurchaseOrderLine, PurchaseOrderLine.purchase_order_id == PurchaseOrder.id)
        .join(Vendor, Vendor.id == PurchaseOrder.vendor_id)
        .where(
            PurchaseOrderLine.kind == PoLineKind.CONSUMABLE,
            PurchaseOrderLine.product_id == consumable_id,
            PurchaseOrder.deleted_at.is_(None),
            PurchaseOrder.status != PoStatus.CANCELED,
            Vendor.deleted_at.is_(None),
            Vendor.is_active.is_(True),
        )
        .order_by(PurchaseOrder.created_at.desc(), PurchaseOrder.id.desc())
        .limit(1)
    )
    return found


async def draft_title(session: AsyncSession, item_text: str, site_id: uuid.UUID | None) -> str:
    """The order's title in the tenant's default language: what, and where to (never an ID)."""
    _languages, language = await offered_languages(session)
    site = (await site_names(session, [site_id])).get(site_id) if site_id is not None else None
    if site:
        text = plain_label("purchase_order.stock_draft_title", language, item=item_text, site=site)
    else:
        text = plain_label("purchase_order.stock_draft_title_no_site", language, item=item_text)
    return rules.fit_title(text)


async def _audit(  # noqa: PLR0913 - the entry's parts, explicit
    session: AsyncSession,
    *,
    outcome: AuditOutcome,
    reason_code: str | None,
    rule_id: uuid.UUID,
    stock_id: uuid.UUID,
    order_id: uuid.UUID | None,
) -> None:
    """The system's entry: IDs only (the rule, the stock row, the order when there is one)."""
    details = {"rule_id": str(rule_id), "stock_id": str(stock_id)}
    await record(
        session,
        action_code=AUDIT_ACTION,
        facts=WORKER,
        outcome=outcome,
        reason_code=reason_code,
        object_type="purchase_order" if order_id is not None else "asset_stock_rule",
        object_id=order_id if order_id is not None else rule_id,
        details=details,
        actor=(AuditActorType.SYSTEM, None),
    )


async def _refused(
    session: AsyncSession, reason: str, *, rule_id: uuid.UUID, stock_id: uuid.UUID
) -> DraftOutcome:
    log.warning(
        "procurement_stock_draft_refused",
        reason=reason,
        rule_id=str(rule_id),
        stock_id=str(stock_id),
    )
    await _audit(
        session,
        outcome=AuditOutcome.REFUSED,
        reason_code=reason,
        rule_id=rule_id,
        stock_id=stock_id,
        order_id=None,
    )
    return DraftOutcome(None, created=False, reason=reason)


async def make_stock_draft(  # noqa: PLR0913 - the port's shape (assets' DraftPurchaseRequests)
    session: AsyncSession,
    *,
    consumable_id: uuid.UUID,
    item_text: str,
    vendor_id: uuid.UUID | None,
    site_id: uuid.UUID | None,
    quantity: Decimal,
    unit_cost: Decimal | None,
    requester_candidates: tuple[uuid.UUID, ...],
    rule_id: uuid.UUID,
    stock_id: uuid.UUID,
) -> DraftOutcome:
    """A draft order for a low stock, or the open one already made for it, or why none."""
    if not await licensing.has_feature(_tenant(session), FEATURE):
        log.info("procurement_stock_draft_not_licensed", rule_id=str(rule_id))
        return DraftOutcome(None, created=False, reason=rules.NOT_LICENSED)
    existing = await open_order_for(session, stock_id)
    if existing is not None:
        return DraftOutcome(existing, created=False, reason=None)
    units = rules.whole_units(quantity)
    if units is None:
        return await _refused(
            session, rules.QUANTITY_OUT_OF_RANGE, rule_id=rule_id, stock_id=stock_id
        )
    requester = await first_active(session, requester_candidates)
    if requester is None:
        return await _refused(session, rules.NO_REQUESTER, rule_id=rule_id, stock_id=stock_id)
    item = rules.fit_item_text(item_text) or plain_label(
        "purchase_order.stock_draft_item", (await offered_languages(session))[1]
    )
    currency = await orders.order_currency(session)
    cost = rules.carried_unit_cost(
        unit_cost, cost_currency=await asset_cost_currency(session), order_currency=currency
    )
    data = {
        "title": await draft_title(session, item, site_id),
        "vendor_id": await chosen_vendor(session, vendor_id, consumable_id),
        "requester_id": requester,
        "deliver_site_id": site_id,
    }
    line = {
        "kind": PoLineKind.CONSUMABLE.value,
        "product_id": consumable_id,
        "item_text": item,
        "quantity": units,
        "unit_cost": cost,
    }
    try:
        async with session.begin_nested():
            row = await orders.insert_draft(
                session,
                None,
                data,
                [line],
                currency=currency,
                source="system",
                made_by=MADE_BY,
                extra={"source_stock_rule_id": rule_id, "source_stock_id": stock_id},
            )
    except IntegrityError as exc:
        # Another transaction made this stock's draft first (the stock lock normally prevents
        # it): answer with that one, never a second.
        if UNIQUE_DRAFT not in str(exc.orig):
            raise
        existing = await open_order_for(session, stock_id)
        if existing is None:
            raise
        return DraftOutcome(existing, created=False, reason=None)
    await _audit(
        session,
        outcome=AuditOutcome.DONE,
        reason_code=None,
        rule_id=rule_id,
        stock_id=stock_id,
        order_id=row.id,
    )
    return DraftOutcome(row.id, created=True, reason=None)
