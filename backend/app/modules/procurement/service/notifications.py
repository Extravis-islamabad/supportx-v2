"""Contract renewal reminders and renewals, told through the one notification engine.

WP-065 B4 (REQ-CON-006, REQ-CON-008; D-230). Never a second sender: the engine applies the
tenant's rules, personal preferences and the delivery log (`app.shared.notifications.ports`).

- `contract.renewal_due`: a reminder's lead time was reached (90, 60, 30, 7 days by default);
- `contract.renewed`: a contract was renewed (by a person, or automatically at its end).
- `contract.entitlement_low`: a line's entitlement reached its alert percent (WP-065 B6;
  REQ-CON-009 AC2), once per line and period.

Recipients: the contract's owner and the people it names. Each is checked at send time: only a
person who may read contracts now hears anything (contracts.view); the cost is never in it.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.modules.identity_access import subject_for
from app.modules.procurement.events import (
    ContractChanged,
    ContractEntitlementLow,
    ContractRenewalDue,
)
from app.modules.procurement.infra.models import Contract, ContractLine, Vendor
from app.modules.procurement.service import contracts as service
from app.modules.procurement.service.realtime import CONTRACT_KIND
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

RENEWAL_DUE = "contract.renewal_due"
RENEWED = "contract.renewed"
ENTITLEMENT_LOW = "contract.entitlement_low"
OWNER = "contract_owner"
NAMED = "notified"  # the people the contract names to be told

EVENTS: tuple[NotificationEvent, ...] = (
    NotificationEvent(
        RENEWAL_DUE,
        NotificationCategory.FOLLOWING,
        EventDefault(enabled=True, recipients=(OWNER, NAMED)),
        variables=(
            Variable("contract.days_left", "notification_variable.contract.days_left"),
            Variable("contract.days_left_text", "notification_variable.contract.days_left_text"),
        ),
    ),
    NotificationEvent(
        RENEWED,
        NotificationCategory.FOLLOWING,
        EventDefault(enabled=True, recipients=(OWNER, NAMED)),
    ),
    NotificationEvent(
        ENTITLEMENT_LOW,
        NotificationCategory.FOLLOWING,
        EventDefault(enabled=True, recipients=(OWNER, NAMED)),
        variables=(
            Variable(
                "contract_line.description", "notification_variable.contract_line.description"
            ),
            Variable("contract_line.percent", "notification_variable.contract_line.percent"),
        ),
    ),
)
VARIABLES = (
    Variable("record.display_id", "notification_variable.record.display_id"),
    Variable("record.title", "notification_variable.record.title"),
    Variable("record.link", "notification_variable.record.link"),
    Variable("contract.vendor", "notification_variable.contract.vendor"),
    Variable("contract.ends_on", "notification_variable.contract.ends_on"),
    Variable("recipient.name", "notification_variable.recipient.name"),
)


class ContractNotifications:
    """`RecordSource` for contracts: renewal reminders and renewals, to the owner and named."""

    record_type = "contract"
    channel_kind = CONTRACT_KIND
    events = EVENTS
    recipient_kinds = (OWNER, NAMED)
    variables = VARIABLES
    conditions = ("auto_renew",)
    event_types = (
        ContractRenewalDue.event_type,
        ContractChanged.event_type,
        ContractEntitlementLow.event_type,
    )

    def events_for(self, envelope: EventEnvelope) -> tuple[str, ...]:
        """A reminder reached, or a renewal."""
        if envelope.event_type == ContractRenewalDue.event_type:
            return (RENEWAL_DUE,)
        if envelope.event_type == ContractEntitlementLow.event_type:
            return (ENTITLEMENT_LOW,)
        payload = envelope.payload  # a renewal: the old period's move to `renewed`
        renewed = payload.get("action") == "status_changed" and payload.get("status") == "renewed"
        return (RENEWED,) if renewed else ()

    async def context(
        self, session: AsyncSession, event_code: str, envelope: EventEnvelope
    ) -> RecordContext | None:
        """The contract now; a renewal names the new period's record (the one to open)."""
        record = await session.get(Contract, uuid.UUID(str(envelope.payload["contract_id"])))
        if record is None or record.deleted_at is not None:
            return None
        if event_code == RENEWED:
            # The event is the old period's; people are sent to the new one.
            newer = await session.scalar(
                select(Contract).where(
                    Contract.renewed_from_id == record.id, Contract.deleted_at.is_(None)
                )
            )
            record = newer or record
        vendor = await session.get(Vendor, record.vendor_id)
        link = f"/assets/contracts/{record.id}"
        variables: dict[str, VariableValue] = {
            "record.display_id": record.display_id,
            "record.title": record.name,
            "record.link": link,
            "contract.vendor": vendor.name if vendor is not None else "",
            # A calendar day: in the reader's language and form, never shifted by a zone.
            "contract.ends_on": record.ends_on,
        }
        if event_code == RENEWAL_DUE:
            variables["contract.days_left"] = str(envelope.payload.get("days", ""))
            # The words with the number's plural form ("1 day", "3 أيام"), for the shipped texts;
            # `days_left` stays the bare number for templates a tenant wrote around it.
            variables["contract.days_left_text"] = days_value(envelope.payload.get("days"))
        if event_code == ENTITLEMENT_LOW:
            line = await session.get(ContractLine, uuid.UUID(str(envelope.payload["line_id"])))
            if line is None or line.deleted_at is not None:
                return None
            variables["contract_line.description"] = line.description
            variables["contract_line.percent"] = str(envelope.payload.get("percent", ""))
        # Never the cost, for anyone (D-164): public and full variables are the same safe set.
        return RecordContext(
            record_id=record.id,
            display_id=record.display_id,
            link=link,
            variables=variables,
            public_variables=variables,
            relatives={
                OWNER: frozenset({record.owner_id}),
                NAMED: frozenset(record.notify_ids or []),
            },
            conditions={"auto_renew": "true" if record.auto_renew else "false"},
            event_code=event_code,
        )

    async def access(
        self, session: AsyncSession, user_id: uuid.UUID, record_id: uuid.UUID
    ) -> RecordAccess:
        """Who may read contracts now hears it in full; anyone else, nothing."""
        del record_id
        subject = await subject_for(session, session.info[SESSION_TENANT_KEY].tenant_id, user_id)
        return RecordAccess.FULL if subject.holds(service.VIEW) else RecordAccess.NONE


SOURCE = ContractNotifications()


def register() -> None:
    """Make contracts tell their owner and named people (idempotent; at import)."""
    register_record_source(SOURCE)


__all__ = ["ENTITLEMENT_LOW", "RENEWAL_DUE", "RENEWED", "register"]
