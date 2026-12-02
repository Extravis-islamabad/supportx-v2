"""Licence warnings as notifications (REQ-ADM-110 AC1): the source for licensing's events.

Licensing raises `LicenceLimitWarning` and `LicenceExpiryWarning` (claimed once, counts and dates
only); this source tells the people who hold `licence.manage`, and nobody else (checked again at
send time). It lives here, like the mail summary, because identity_access imports licensing:
licensing never imports identity, so the module layers stay acyclic.
"""

import uuid
from datetime import datetime
from typing import ClassVar

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.core.tenancy import ANY_SOURCE
from app.modules.identity_access import subject_for, worker_policy
from app.modules.licensing.events import LicenceExpiryWarning, LicenceLimitWarning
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

RECORD_TYPE = "licence"
LIMIT_EVENT = "licence.limit_warning"
EXPIRY_EVENT = "licence.expiry_warning"
LICENCE_ADMINS = "licence_admins"  # the recipient kind: holders of licence.manage
MANAGES_LICENCE = "licence.manage"
ADMINS_LIMIT = 200
LINK = "/admin/licence"

_VARIABLES = (
    Variable("licence.limit", "notification_variable.licence.limit"),
    Variable("licence.used", "notification_variable.licence.used"),
    Variable("licence.total", "notification_variable.licence.total"),
    Variable("licence.days_left", "notification_variable.licence.days_left"),
    Variable("licence.expires_at", "notification_variable.licence.expires_at"),
    Variable("record.link", "notification_variable.record.link"),
    Variable("recipient.name", "notification_variable.recipient.name"),
)


class LicenceWarningNotifications:
    """The notification source of the licence warnings (record type `licence`)."""

    record_type: ClassVar[str] = RECORD_TYPE
    channel_kind: ClassVar[str] = RECORD_TYPE
    events: ClassVar[tuple[NotificationEvent, ...]] = (
        NotificationEvent(
            LIMIT_EVENT,
            NotificationCategory.STATUS,
            EventDefault(enabled=True, recipients=(LICENCE_ADMINS,)),
        ),
        NotificationEvent(
            EXPIRY_EVENT,
            NotificationCategory.STATUS,
            EventDefault(enabled=True, recipients=(LICENCE_ADMINS,)),
        ),
    )
    recipient_kinds: ClassVar[tuple[str, ...]] = (LICENCE_ADMINS,)
    variables: ClassVar[tuple[Variable, ...]] = _VARIABLES
    conditions: ClassVar[tuple[str, ...]] = ()
    event_types: ClassVar[tuple[str, ...]] = (
        LicenceLimitWarning.event_type,
        LicenceExpiryWarning.event_type,
    )

    def events_for(self, envelope: EventEnvelope) -> tuple[str, ...]:
        """The limit or the expiry warning."""
        if envelope.event_type == LicenceLimitWarning.event_type:
            return (LIMIT_EVENT,)
        return (EXPIRY_EVENT,)

    async def context(
        self, session: AsyncSession, event_code: str, envelope: EventEnvelope
    ) -> RecordContext | None:
        """Counts and dates only, for the people who manage the licence now."""
        tenant = session.info[SESSION_TENANT_KEY].tenant_id
        held = await worker_policy().holders(session, tenant, MANAGES_LICENCE, limit=ADMINS_LIMIT)
        if not held:
            return None
        payload = envelope.payload
        values: dict[str, VariableValue] = {"record.link": LINK}
        if event_code == LIMIT_EVENT:
            values |= {
                "licence.limit": LabelRef(f"limit.{payload['limit_key']}"),
                "licence.used": int(payload["used"]),
                "licence.total": int(payload["limit"]),
            }
        else:
            values |= {
                "licence.days_left": int(payload["days_left"]),
                "licence.expires_at": datetime.fromisoformat(str(payload["expires_at"])),
            }
        return RecordContext(
            record_id=uuid.UUID(str(payload["claim_id"])),
            display_id="",
            link=LINK,
            variables=values,
            public_variables=values,
            relatives={LICENCE_ADMINS: frozenset(user_id for user_id, _ in held)},
            conditions={},
            event_code=event_code,
        )

    async def access(
        self, session: AsyncSession, user_id: uuid.UUID, record_id: uuid.UUID
    ) -> RecordAccess:
        """FULL for people who manage the licence (checked at send time), NONE for anyone else."""
        del record_id
        tenant = session.info[SESSION_TENANT_KEY].tenant_id
        subject = await subject_for(session, tenant, user_id, source=ANY_SOURCE)
        return RecordAccess.FULL if subject.holds(MANAGES_LICENCE) else RecordAccess.NONE


SOURCE = LicenceWarningNotifications()


def register() -> None:
    """Make the warnings notify (idempotent; when the licensing module is imported)."""
    register_record_source(SOURCE)
