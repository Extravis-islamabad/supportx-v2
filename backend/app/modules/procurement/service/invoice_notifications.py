"""Invoice payment reminders, told through the one notification engine (WP-065 B5; PUR-011 AC2).

Never a second sender: the engine applies the tenant's rules, personal preferences and the
delivery log, and mails through `app/shared/mail` (the coordinator's B5 condition 2).

- `purchase_order.invoice_due`: an invoice with its reminder on is due within 3 days.

Recipient: the order's requester, checked at send time (purchase_orders.view now, else nothing).
Never an amount (D-164) and never a vendor's contact (condition 4): the order, the vendor's
invoice number and the due date only.
"""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.modules.identity_access import subject_for
from app.modules.procurement.events import PoInvoicePaymentDue
from app.modules.procurement.infra.models import PoInvoice, PurchaseOrder
from app.modules.procurement.service import purchase_orders as orders
from app.modules.procurement.service.realtime import ORDER_KIND
from app.shared.events import EventEnvelope
from app.shared.notifications.ports import (
    EventDefault,
    NotificationCategory,
    NotificationEvent,
    RecordAccess,
    RecordContext,
    Variable,
    VariableValue,
    days_value,
    register_record_source,
)

INVOICE_DUE = "purchase_order.invoice_due"
REQUESTER = "purchase_order_requester"

EVENTS: tuple[NotificationEvent, ...] = (
    NotificationEvent(
        INVOICE_DUE,
        NotificationCategory.FOLLOWING,
        EventDefault(enabled=True, recipients=(REQUESTER,)),
        variables=(
            Variable("invoice.number", "notification_variable.invoice.number"),
            Variable("invoice.due_on", "notification_variable.invoice.due_on"),
            Variable("invoice.days_left", "notification_variable.invoice.days_left"),
            Variable("invoice.days_left_text", "notification_variable.invoice.days_left_text"),
        ),
    ),
)
VARIABLES = (
    Variable("record.display_id", "notification_variable.record.display_id"),
    Variable("record.title", "notification_variable.record.title"),
    Variable("record.link", "notification_variable.record.link"),
    Variable("recipient.name", "notification_variable.recipient.name"),
)


class InvoiceNotifications:
    """`RecordSource` for purchase orders: an invoice's payment reminder, to the requester."""

    record_type = orders.RECORD_TYPE
    channel_kind = ORDER_KIND
    events = EVENTS
    recipient_kinds = (REQUESTER,)
    variables = VARIABLES
    conditions: tuple[str, ...] = ()
    event_types = (PoInvoicePaymentDue.event_type,)

    def events_for(self, envelope: EventEnvelope) -> tuple[str, ...]:
        """A reminder reached."""
        if envelope.event_type == PoInvoicePaymentDue.event_type:
            return (INVOICE_DUE,)
        return ()

    async def context(
        self, session: AsyncSession, event_code: str, envelope: EventEnvelope
    ) -> RecordContext | None:
        """The order and the invoice now; nothing when either has gone."""
        invoice = await session.get(PoInvoice, uuid.UUID(str(envelope.payload["invoice_id"])))
        if invoice is None or invoice.deleted_at is not None or invoice.due_on is None:
            return None
        order = await session.get(PurchaseOrder, invoice.purchase_order_id)
        if order is None or order.deleted_at is not None:
            return None
        link = f"/purchasing/orders/{order.id}"
        variables: dict[str, VariableValue] = {
            "record.display_id": order.display_id,
            "record.title": order.title,
            "record.link": link,
            "invoice.number": invoice.number,
            "invoice.due_on": invoice.due_on,  # a calendar day, never shifted by a zone
            "invoice.days_left": str(envelope.payload.get("days", "")),
            # The words with the number's plural form, for the shipped texts; `days_left` stays
            # the bare number for templates a tenant wrote around it.
            "invoice.days_left_text": days_value(envelope.payload.get("days")),
        }
        return RecordContext(
            record_id=order.id,
            display_id=order.display_id,
            link=link,
            variables=variables,
            public_variables=variables,  # no amount for anyone (D-164)
            relatives={REQUESTER: frozenset({order.requester_id})},
            conditions={},
            event_code=event_code,
        )

    async def access(
        self, session: AsyncSession, user_id: uuid.UUID, record_id: uuid.UUID
    ) -> RecordAccess:
        """Who may read purchase orders now hears it; anyone else, nothing."""
        del record_id
        subject = await subject_for(session, session.info[SESSION_TENANT_KEY].tenant_id, user_id)
        return RecordAccess.FULL if subject.holds(orders.VIEW) else RecordAccess.NONE


SOURCE = InvoiceNotifications()


def register() -> None:
    """Make invoices tell the order's requester (idempotent; at import)."""
    register_record_source(SOURCE)


__all__ = ["INVOICE_DUE", "register"]
