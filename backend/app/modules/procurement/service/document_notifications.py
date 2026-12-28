"""Vendor document expiry reminders, told through the one notification engine (item 34 S2).

Never a second sender: the engine applies the tenant's rules, personal preferences and the
delivery log (`app.shared.notifications.ports`), and sends mail through the one mail sender.

- `vendor_document.expiring`: a document's lead time was reached (30 and 7 days before).

Recipients: the vendor's manager; with none, the people who may manage vendors (capped, never
nobody). Each is checked at send time: only a person who may read vendors now hears anything.
The template's dates are the document's own day (never zone-shifted); `days_left` is the plain
number until lane B's "in N days / today" wording lands (#1138), then `days_left_text` joins it.
"""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.modules.identity_access import subject_for, worker_policy
from app.modules.procurement.events import VendorDocumentExpiring
from app.modules.procurement.infra.models import Vendor, VendorDocument
from app.modules.procurement.service.vendor_documents import MANAGE, VIEW
from app.shared.events import EventEnvelope
from app.shared.notifications.ports import (
    EventDefault,
    LabelRef,
    NotificationCategory,
    NotificationEvent,
    RecordAccess,
    RecordContext,
    Variable,
    VariableValue,
    register_record_source,
)

EXPIRING = "vendor_document.expiring"
MANAGER = "vendor_manager"
MANAGERS_LIMIT = 50  # the fallback's reach: the tenant's vendor managers, never everyone

EVENTS: tuple[NotificationEvent, ...] = (
    NotificationEvent(
        EXPIRING,
        NotificationCategory.FOLLOWING,
        EventDefault(enabled=True, recipients=(MANAGER,)),
        variables=(
            Variable("vendor_document.type", "notification_variable.vendor_document.type"),
            Variable(
                "vendor_document.reference", "notification_variable.vendor_document.reference"
            ),
            Variable(
                "vendor_document.expires_on", "notification_variable.vendor_document.expires_on"
            ),
            Variable(
                "vendor_document.days_left", "notification_variable.vendor_document.days_left"
            ),
        ),
    ),
)
VARIABLES = (
    Variable("record.title", "notification_variable.record.title"),
    Variable("record.link", "notification_variable.record.link"),
    Variable("recipient.name", "notification_variable.recipient.name"),
)


async def _managers(session: AsyncSession, vendor: Vendor) -> frozenset[uuid.UUID]:
    """The vendor manager; with none, the people who may manage vendors (never nobody)."""
    if vendor.owner_id is not None:
        return frozenset({vendor.owner_id})
    tenant = session.info[SESSION_TENANT_KEY].tenant_id
    found = await worker_policy().holders(session, tenant, MANAGE, limit=MANAGERS_LIMIT)
    return frozenset(user_id for user_id, _ in found)


class VendorDocumentNotifications:
    """`RecordSource` for vendor documents: expiry reminders to the vendor's manager."""

    record_type = "vendor_document"
    channel_kind = "vendor"  # realtime VENDOR_KIND
    events = EVENTS
    recipient_kinds = (MANAGER,)
    variables = VARIABLES
    conditions = ()
    event_types = (VendorDocumentExpiring.event_type,)

    def events_for(self, envelope: EventEnvelope) -> tuple[str, ...]:
        """A lead time reached."""
        if envelope.event_type == VendorDocumentExpiring.event_type:
            return (EXPIRING,)
        return ()

    async def context(
        self, session: AsyncSession, event_code: str, envelope: EventEnvelope
    ) -> RecordContext | None:
        """The document now: its vendor's name, its type, reference, date and days left."""
        row = await session.get(VendorDocument, uuid.UUID(str(envelope.payload["document_id"])))
        if row is None or row.deleted_at is not None or row.expires_on is None:
            return None
        vendor = await session.get(Vendor, row.vendor_id)
        if vendor is None or vendor.deleted_at is not None:
            return None
        link = f"/assets/vendors/{vendor.id}"
        days = envelope.payload.get("days")
        variables: dict[str, VariableValue] = {
            "record.title": vendor.name,
            "record.link": link,
            "vendor_document.type": LabelRef(f"vendor_document_type.{row.document_type}"),
            "vendor_document.reference": row.reference or "",
            "vendor_document.expires_on": row.expires_on.isoformat(),
            "vendor_document.days_left": None if days is None else str(days),
        }
        return RecordContext(
            record_id=row.id,
            display_id=vendor.name,
            link=link,
            variables=variables,
            public_variables=variables,  # the same safe set: no contact details, no money
            relatives={MANAGER: await _managers(session, vendor)},
            conditions={},
            event_code=event_code,
        )

    async def access(
        self, session: AsyncSession, user_id: uuid.UUID, record_id: uuid.UUID
    ) -> RecordAccess:
        """Who may read vendors now hears it in full; anyone else, nothing."""
        del record_id
        subject = await subject_for(session, session.info[SESSION_TENANT_KEY].tenant_id, user_id)
        return RecordAccess.FULL if subject.holds(VIEW) else RecordAccess.NONE


SOURCE = VendorDocumentNotifications()


def register() -> None:
    """Make vendor documents tell their manager (idempotent; at import, for workers too)."""
    register_record_source(SOURCE)


__all__ = ["EXPIRING", "register"]
