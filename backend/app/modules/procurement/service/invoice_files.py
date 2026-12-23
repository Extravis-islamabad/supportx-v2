"""Who may see and attach an invoice's files (WP-065 B5; PUR-011: "comments and attachments").

The vendor's PDF or scan, uploaded to the invoice through the shared files service (files port,
ADR-028 item 5), which never reads procurement's tables: it asks here. An invoice is money, so
its files follow the invoice's own rights (service/invoices.py, interim until Haider's 24 Dec
answer): reading needs purchase_orders.view and .view_costs (404 without, never "you may not");
attaching and removing need .edit as well. A removed invoice, or one on an order in the trash,
has no files to anyone. Read in the caller's tenant session: RLS keeps another tenant's out.
Scanning and refusing infected files is the files service's, as for every owner (REQ-INC-079).
"""

import uuid

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound, PermissionDenied
from app.modules.identity_access import Subject
from app.modules.procurement.infra.models import PoInvoice, PurchaseOrder
from app.modules.procurement.service import invoices as invoice_rights
from app.modules.procurement.service import purchase_orders as orders
from app.modules.procurement.service.realtime import ORDER_KIND
from app.shared.files.ports import Action, Actor, Owner, OwnerType


def _not_found() -> NotFound:
    return NotFound(code="file_owner_not_found")


def _holds(actor: Actor, rights: tuple[str, ...]) -> bool:
    return isinstance(actor, Subject) and all(actor.holds(r) for r in rights)


def _live_invoices() -> Select[uuid.UUID, uuid.UUID]:
    return (
        select(PoInvoice.id, PoInvoice.purchase_order_id)
        .join(PurchaseOrder, PurchaseOrder.id == PoInvoice.purchase_order_id)
        .where(PoInvoice.deleted_at.is_(None), PurchaseOrder.deleted_at.is_(None))
    )


class InvoiceFileAccess:
    """`FileOwnerAccess` for purchase order invoices."""

    owner_types = frozenset({OwnerType.PURCHASE_INVOICE})
    record_types = frozenset({orders.RECORD_TYPE})
    channel_kind: str | None = ORDER_KIND

    async def check(
        self,
        session: AsyncSession,
        actor: Actor,
        owner_type: OwnerType,
        owner_id: uuid.UUID,
        action: Action,
    ) -> Owner:
        """The invoice, if `actor` may read its files (view) or manage them (attach/remove)."""
        if owner_type not in self.owner_types or not _holds(actor, invoice_rights.READ):
            raise _not_found()  # never says whether an invoice exists to someone who can't read
        row = (await session.execute(_live_invoices().where(PoInvoice.id == owner_id))).first()
        if row is None:
            raise _not_found()
        if action != Action.VIEW and not _holds(actor, invoice_rights.WRITE):
            raise PermissionDenied(params={"permission": orders.EDIT})  # it sees the files
        return Owner(
            OwnerType.PURCHASE_INVOICE, owner_id, orders.RECORD_TYPE, row.purchase_order_id
        )

    async def visible_owners(
        self, session: AsyncSession, actor: Actor, record_type: str, record_id: uuid.UUID
    ) -> set[tuple[OwnerType, uuid.UUID]]:
        """The order's live invoices, for those who may read them."""
        if record_type != orders.RECORD_TYPE or not _holds(actor, invoice_rights.READ):
            raise _not_found()
        found = await session.scalar(
            select(PurchaseOrder.id).where(
                PurchaseOrder.id == record_id, PurchaseOrder.deleted_at.is_(None)
            )
        )
        if found is None:
            raise _not_found()
        rows = await session.execute(
            _live_invoices().where(PoInvoice.purchase_order_id == record_id)
        )
        return {(OwnerType.PURCHASE_INVOICE, invoice_id) for invoice_id, _ in rows.all()}


INVOICE_FILES = InvoiceFileAccess()

__all__ = ["INVOICE_FILES", "InvoiceFileAccess"]
