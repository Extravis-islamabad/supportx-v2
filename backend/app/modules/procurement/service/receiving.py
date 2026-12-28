"""Receiving goods against a purchase order (WP-065 B3-1): one delivery, one transaction.

`receive(session, subject, order_id, taken, note=..., source=...)`, in the caller's transaction:

1. `purchase_orders.receive` (apart from buying: a store-keeper may hold it alone).
2. The order and its lines locked (FOR UPDATE), so two receipts racing for the same line are
   serialised and the second sees the first's count.
3. The rules (domain/receiving.py): receivable status, each line once, never past what is open,
   serials, a software line's title. Refused before anything is written.
4. Separation of duties (the tenant's `receive_separation`, on by default; Haider: no
   self-approval on money): a person who approved the order, or had it approved for them by a
   delegate, may not receive it (`approvers_of`, work_items' port).
5. The receipt (RCV-n) and its lines; each line's received count; the order's status
   (`received_status`); its version, history and `purchase_order.changed` (`lines_changed`).
6. Software lines: the registered licence receiver (lane A's `receive_licences`, assets) makes
   one licence per line in THIS transaction, so receipt and licences commit or roll back
   together. With none registered a software line is refused, never silently skipped.
   Asset and consumable lines go to assets' registered receivers the same way (one asset per
   unit; stock up at the receipt's site, which a consumable line needs). Until assets registers
   them (lane A's 0277) those lines are counted only, and the result says so per line (`made`),
   so no screen implies a record was made (the coordinator, 12-17).
7. `procurement.receipt.recorded` through the outbox.

Idempotency is the API's (Idempotency-Key on the POST): a retried request replays the stored
response and never reaches this function twice.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.modules.identity_access import Subject, user_names
from app.modules.organization import existing_unit_ids, site_names
from app.modules.procurement.domain import invoices as invoice_rules
from app.modules.procurement.domain import purchase_orders as rules
from app.modules.procurement.domain import receiving
from app.modules.procurement.domain.purchase_orders import Line, PoLineKind, PoStatus
from app.modules.procurement.events import PoReceiptRecorded
from app.modules.procurement.infra.models import (
    PoReceipt,
    PoReceiptLine,
    ProcurementSettings,
    PurchaseOrder,
    PurchaseOrderLine,
)
from app.modules.procurement.service import approvals_port
from app.modules.procurement.service import invoices as invoice_service
from app.modules.procurement.service import purchase_orders as orders
from app.modules.procurement.service.receivers import (
    AssetReceipt,
    AssetRef,
    ConsumableReceipt,
    ConsumableRef,
    LicenceReceipt,
    LicenceRef,
    asset_receiver,
    consumable_receiver,
    licence_receiver,
)
from app.modules.procurement.service.vendors import vendor_names
from app.shared.db.display_ids import next_display_number
from app.shared.events import record_event
from app.shared.history import Change, Source
from app.shared.ids import new_id

RECEIVE = "purchase_orders.receive"
RECEIPT_COUNTER = "RCV"
APPROVAL_KIND = "purchase_order"  # the subject kind B2 registers with the approvals engine


# --- receiving ----------------------------------------------------------------------------------


async def _approvers(session: AsyncSession, order_id: uuid.UUID) -> frozenset[uuid.UUID]:
    """Who approved the order (the approvals engine, registered by work_items: approvals_port)."""
    registered = approvals_port.engine_or_none()
    if registered is None:  # fail closed: separation can't be checked, so don't receive
        raise Conflict(code="receiving_unavailable")
    return await registered.approvers_of(session, APPROVAL_KIND, order_id)


Made = Literal["licences", "assets", "stock", "counted"]


@dataclass(frozen=True, slots=True)
class ReceivedLine:
    """What one line of the receipt did: licences, assets or stock made (with refs), or counted.

    `counted`: an asset or consumable line while assets has no receiver registered; the units
    are received and nothing else is made (screens say so plainly).
    """

    line_id: uuid.UUID
    kind: PoLineKind
    quantity: int
    serials: tuple[str, ...]
    made: Made
    licences: tuple[LicenceRef, ...] = ()
    assets: tuple[AssetRef, ...] = ()
    stock: tuple[ConsumableRef, ...] = ()


@dataclass(frozen=True, slots=True)
class Received:
    """The receipt, the order as it now stands, and what each line did."""

    receipt: PoReceipt
    order: PurchaseOrder
    lines: tuple[ReceivedLine, ...]


async def _separation_on(session: AsyncSession) -> bool:
    found = await session.scalar(select(ProcurementSettings.receive_separation))
    return True if found is None else bool(found)  # on until an admin turns it off


async def _site(
    session: AsyncSession, order: PurchaseOrder, chosen: uuid.UUID | None
) -> uuid.UUID | None:
    """Where the goods were taken in: the one chosen, else the order's delivery site."""
    if chosen is None:
        return order.deliver_site_id
    if chosen not in await existing_unit_ids(session, "site", [chosen]):
        raise ValidationFailed(errors=[orders._error("site_id", "unknown_value")])  # noqa: SLF001 - this module's own helper
    return chosen


async def _locked_lines(
    session: AsyncSession, order_id: uuid.UUID
) -> dict[uuid.UUID, PurchaseOrderLine]:
    rows = await session.scalars(
        select(PurchaseOrderLine)
        .where(PurchaseOrderLine.purchase_order_id == order_id)
        .order_by(PurchaseOrderLine.position)
        .with_for_update()
    )
    return {row.id: row for row in rows}


def _refuse(found: list[receiving.Problem]) -> None:
    if found:
        raise ValidationFailed(
            errors=[orders._error(where, code, **params) for where, code, params in found]  # noqa: SLF001 - this module's own helper
        )


async def receive(  # noqa: PLR0913 - the order, the delivery and the context, explicit
    session: AsyncSession,
    subject: Subject,
    order_id: uuid.UUID,
    taken: Sequence[receiving.Taken],
    *,
    note: str | None = None,
    site_id: uuid.UUID | None = None,
    source: Source,
) -> Received:
    """Take one delivery in against an order (the steps in the module docstring)."""
    if not subject.holds(RECEIVE):
        raise PermissionDenied(params={"permission": RECEIVE})
    order = await orders._locked(session, order_id)  # noqa: SLF001 - this module's own helper
    if not receiving.receivable(PoStatus(order.status)):
        raise Conflict(code="purchase_order_not_receivable", params={"status": order.status})
    lines = await _locked_lines(session, order.id)
    wanted = [
        receiving.Taken(t.line_id, t.quantity, receiving.clean_serials(t.serials)) for t in taken
    ]
    text = (note or "").strip() or None
    problems = receiving.problems(
        {
            line_id: receiving.OrderLine(
                kind=PoLineKind(row.kind),
                quantity=row.quantity,
                received=row.received_quantity,
                has_title=row.product_id is not None,
            )
            for line_id, row in lines.items()
        },
        wanted,
    )
    if text is not None and len(text) > receiving.NOTE_MAX:
        problems.append(("note", "value_too_long", {"max": receiving.NOTE_MAX}))
    _refuse(problems)
    if await _separation_on(session) and subject.user_id in await _approvers(session, order.id):
        raise PermissionDenied(code="receive_by_approver")
    software = [t for t in wanted if PoLineKind(lines[t.line_id].kind) is PoLineKind.SOFTWARE]
    receive_licences = licence_receiver()
    if software and receive_licences is None:
        raise Conflict(code="receiving_unavailable")
    site = await _site(session, order, site_id)
    if site is None:  # stock is kept per site
        _refuse(
            [
                (f"lines.{i}.line_id", "receipt_site_required", {})
                for i, t in enumerate(wanted)
                if PoLineKind(lines[t.line_id].kind) is PoLineKind.CONSUMABLE
            ]
        )

    receipt = PoReceipt(
        id=new_id(),
        tenant_id=order.tenant_id,
        purchase_order_id=order.id,
        display_id=f"{RECEIPT_COUNTER}-{await next_display_number(session, RECEIPT_COUNTER)}",
        received_by=subject.user_id,
        note=text,
        site_id=site,
        created_by=subject.user_id,
        updated_by=subject.user_id,
    )
    session.add(receipt)
    await session.flush()
    changes: list[Change] = []
    for item in wanted:
        row = lines[item.line_id]
        session.add(
            PoReceiptLine(
                id=new_id(),
                tenant_id=order.tenant_id,
                receipt_id=receipt.id,
                purchase_order_line_id=row.id,
                quantity=item.quantity,
                serials=list(item.serials),
                created_by=subject.user_id,
                updated_by=subject.user_id,
            )
        )
        before = row.received_quantity
        row.received_quantity = before + item.quantity
        changes.append(Change("line.received_quantity", before, before + item.quantity))
    status = rules.received_status(
        [Line(r.quantity, r.unit_cost, r.received_quantity) for r in lines.values()]
    )
    # An order invoiced while partly received goes straight on to invoice_received when the
    # last goods arrive (PUR-011 AC1), never resting at received with a live invoice.
    status = invoice_rules.status_after(
        status, live_invoices=await invoice_service.live_invoice_count(session, order.id)
    )
    if status.value != order.status:
        changes.append(Change("status", order.status, status.value))
        order.status = status.value
    await orders._saved(  # noqa: SLF001 - this module's own helper
        session, subject, order, changes, action="lines_changed", source=source
    )

    made = _Made(session, subject, order, receipt.id, site, source)
    done = [await made.line(lines[item.line_id], item, i) for i, item in enumerate(wanted)]
    await record_event(
        session,
        PoReceiptRecorded(
            receipt_id=receipt.id,
            purchase_order_id=order.id,
            purchase_order_line_ids=[t.line_id for t in wanted],
            units=sum(t.quantity for t in wanted),
        ),
        aggregate_id=receipt.id,
    )
    return Received(receipt=receipt, order=order, lines=tuple(done))


@dataclass(frozen=True, slots=True)
class _Made:
    """Hands each received line to the module that makes its records (registered receivers)."""

    session: AsyncSession
    subject: Subject
    order: PurchaseOrder
    receipt_id: uuid.UUID
    site_id: uuid.UUID | None
    source: Source

    async def line(self, row: PurchaseOrderLine, item: receiving.Taken, index: int) -> ReceivedLine:
        """Make the line's records; a receiver's field problems answer `lines.{index}.<field>`."""
        try:
            return await self._line(row, item)
        except ValidationFailed as refused:  # lane A's #1008 review: point at the line sent
            raise ValidationFailed(
                errors=[
                    err.model_copy(
                        update={"field": f"lines.{index}.{err.field.removeprefix('body.')}"}
                    )
                    for err in refused.errors
                ],
                params=refused.params,
            ) from refused

    async def _line(self, row: PurchaseOrderLine, item: receiving.Taken) -> ReceivedLine:
        kind = PoLineKind(row.kind)
        counted = ReceivedLine(row.id, kind, item.quantity, item.serials, "counted")
        if kind is PoLineKind.SOFTWARE:
            return await self._licences(row, item, kind)
        if kind is PoLineKind.ASSET and (to_assets := asset_receiver()) is not None:
            refs = await to_assets(
                self.session,
                self.subject,
                AssetReceipt(
                    **self._common(row),
                    product_id=row.product_id,
                    quantity=item.quantity,
                    unit_cost=row.unit_cost,
                    currency=self.order.currency,
                    vendor_id=self.order.vendor_id,
                    cost_centre_id=self.order.cost_centre_id,
                    site_id=self.site_id,
                    serials=item.serials,
                    source=self.source,
                ),
            )
            # A line naming no catalogue product (free text) makes nothing: counted, as before
            # assets received them (lane A, the coordinator 12-17).
            return replace(counted, made="assets", assets=tuple(refs)) if refs else counted
        if kind is PoLineKind.CONSUMABLE and (to_stock := consumable_receiver()) is not None:
            assert self.site_id is not None  # noqa: S101 - refused above without a site
            refs_ = await to_stock(
                self.session,
                self.subject,
                ConsumableReceipt(
                    **self._common(row),
                    consumable_id=row.product_id,
                    quantity=Decimal(item.quantity),
                    unit_cost=row.unit_cost,
                    site_id=self.site_id,
                    source=self.source,
                ),
            )
            return replace(counted, made="stock", stock=tuple(refs_)) if refs_ else counted
        return counted  # services, or no receiver yet: received, nothing else made

    def _common(self, row: PurchaseOrderLine) -> dict[str, Any]:
        return {
            "receipt_id": self.receipt_id,
            "purchase_order_id": self.order.id,
            "purchase_order_display_id": self.order.display_id,
            "line_id": row.id,
        }

    async def _licences(
        self, row: PurchaseOrderLine, item: receiving.Taken, kind: PoLineKind
    ) -> ReceivedLine:
        receive_licences = licence_receiver()
        assert receive_licences is not None  # noqa: S101 - refused above when missing
        assert row.product_id is not None  # noqa: S101 - refused above when missing
        refs = await receive_licences(
            self.session,
            self.subject,
            LicenceReceipt(
                **self._common(row),
                title_id=row.product_id,
                vendor_id=self.order.vendor_id,
                quantity=item.quantity,
                unit_cost=row.unit_cost,
                currency=self.order.currency,
                cost_centre_id=self.order.cost_centre_id,
                source=self.source,
            ),
        )
        return ReceivedLine(row.id, kind, item.quantity, item.serials, "licences", tuple(refs))


async def receipts_of(session: AsyncSession, order_id: uuid.UUID) -> list[PoReceipt]:
    """An order's receipts, oldest first (the record's receiving history)."""
    return list(
        await session.scalars(
            select(PoReceipt)
            .where(PoReceipt.purchase_order_id == order_id, PoReceipt.deleted_at.is_(None))
            .order_by(PoReceipt.received_at, PoReceipt.id)
        )
    )


async def receiver_names(session: AsyncSession, receipts: list[PoReceipt]) -> dict[str, str]:
    """{user id: display name} of who took each receipt in (identity_access's public names).

    Names only, in the session's tenant, never contact data: the order's Received card shows
    "RCV-1 · 22 Dec · Aisha Store" to anyone who may read the order, without users.view (lane A).
    """
    return await user_names(session, sorted({str(r.received_by) for r in receipts}))


async def receipt_lines(
    session: AsyncSession, receipt_ids: Sequence[uuid.UUID]
) -> list[PoReceiptLine]:
    """The lines of these receipts."""
    if not receipt_ids:
        return []
    return list(
        await session.scalars(
            select(PoReceiptLine).where(PoReceiptLine.receipt_id.in_(list(receipt_ids)))
        )
    )


# --- receive-only reads (B3-3: mobile receiving, lane C) ---------------------------------------
#
# A store-keeper may hold purchase_orders.receive without .view. These reads give them exactly
# what receiving needs, and NO money (no price, cost, tax, total, currency amount or cost
# centre): the orders in a receivable state, and one such order's lines with what is still open.
# The receive right is granted with scope "all" only (its PermissionSpec), so there is no
# narrower scope to apply; if a site scope is ever added, these reads must filter by it.

RECEIVABLE_PAGE_MAX = 100


@dataclass(frozen=True, slots=True)
class ReceivableLine:
    """One line of an order being received: what it is and how many are still to come."""

    id: uuid.UUID
    kind: PoLineKind
    item_text: str
    quantity: int
    received_quantity: int
    makes_records: bool  # VMQA-62: a free-text line is counted only

    @property
    def open(self) -> int:
        """How many are still to come."""
        return max(self.quantity - self.received_quantity, 0)


@dataclass(frozen=True, slots=True)
class ReceivableOrder:
    """An order in a receivable state, as receiving shows it (no money)."""

    id: uuid.UUID
    display_id: str
    title: str
    status: str
    version: int
    vendor_name: str
    deliver_site_id: uuid.UUID | None
    deliver_site_name: str | None
    needed_by: date | None
    created_at: datetime
    lines: tuple[ReceivableLine, ...]

    @property
    def open_lines(self) -> int:
        """Lines with something still to come."""
        return sum(1 for line in self.lines if line.open > 0)

    @property
    def open_units(self) -> int:
        """Units still to come, all lines together."""
        return sum(line.open for line in self.lines)


def _like(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


async def _receivable_rows(
    session: AsyncSession, rows: list[PurchaseOrder]
) -> list[ReceivableOrder]:
    if not rows:
        return []
    by_order: dict[uuid.UUID, list[ReceivableLine]] = {r.id: [] for r in rows}
    for line in await session.scalars(
        select(PurchaseOrderLine)
        .where(PurchaseOrderLine.purchase_order_id.in_(list(by_order)))
        .order_by(PurchaseOrderLine.purchase_order_id, PurchaseOrderLine.position)
    ):
        by_order[line.purchase_order_id].append(
            ReceivableLine(
                id=line.id,
                kind=PoLineKind(line.kind),
                item_text=line.item_text,
                quantity=line.quantity,
                received_quantity=line.received_quantity,
                makes_records=receiving.makes_records(PoLineKind(line.kind), line.product_id),
            )
        )
    vendors = await vendor_names(session, [r.vendor_id for r in rows if r.vendor_id is not None])
    site_ids = [r.deliver_site_id for r in rows if r.deliver_site_id is not None]
    sites = await site_names(session, site_ids) if site_ids else {}
    return [
        ReceivableOrder(
            id=r.id,
            display_id=r.display_id,
            title=r.title,
            status=r.status,
            version=r.version,
            vendor_name=vendors.get(str(r.vendor_id), ""),
            deliver_site_id=r.deliver_site_id,
            deliver_site_name=None if r.deliver_site_id is None else sites.get(r.deliver_site_id),
            needed_by=r.needed_by,
            created_at=r.created_at,
            lines=tuple(by_order[r.id]),
        )
        for r in rows
    ]


def _require_receive(subject: Subject) -> None:
    if not subject.holds(RECEIVE):
        raise PermissionDenied(params={"permission": RECEIVE})


async def receivable_orders(
    session: AsyncSession,
    subject: Subject,
    *,
    text: str | None = None,
    after: tuple[datetime, uuid.UUID] | None = None,
    limit: int = 50,
) -> tuple[list[ReceivableOrder], tuple[datetime, uuid.UUID] | None]:
    """Orders waiting for goods, oldest first, searched by number or title; the next cursor."""
    _require_receive(subject)
    statement = select(PurchaseOrder).where(
        PurchaseOrder.deleted_at.is_(None),
        PurchaseOrder.status.in_([s.value for s in rules.RECEIVABLE]),
    )
    wanted = " ".join((text or "").split())
    if wanted:
        pattern = _like(wanted)
        statement = statement.where(
            or_(
                PurchaseOrder.display_id.ilike(pattern, escape="\\"),
                PurchaseOrder.title.ilike(pattern, escape="\\"),
            )
        )
    if after is not None:
        statement = statement.where(tuple_(PurchaseOrder.created_at, PurchaseOrder.id) > after)
    size = max(1, min(limit, RECEIVABLE_PAGE_MAX))
    rows = list(
        await session.scalars(
            statement.order_by(PurchaseOrder.created_at, PurchaseOrder.id).limit(size + 1)
        )
    )
    more = len(rows) > size
    rows = rows[:size]
    found = await _receivable_rows(session, rows)
    cursor = (rows[-1].created_at, rows[-1].id) if more and rows else None
    return found, cursor


async def receivable_order(
    session: AsyncSession, subject: Subject, order_id: uuid.UUID
) -> ReceivableOrder:
    """One order waiting for goods; not found and not receivable answer alike (404)."""
    _require_receive(subject)
    row = await session.scalar(
        select(PurchaseOrder).where(
            PurchaseOrder.id == order_id,
            PurchaseOrder.deleted_at.is_(None),
            PurchaseOrder.status.in_([s.value for s in rules.RECEIVABLE]),
        )
    )
    if row is None:
        raise NotFound(code="purchase_order_not_found")
    return (await _receivable_rows(session, [row]))[0]
