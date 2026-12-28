"""Licence expiry reminders, told through the one notification engine (WP-065 L6; REQ-SAM-019).

Never a second sender: the engine applies the tenant's rules, personal preferences and the
delivery log (`app.shared.notifications.ports`), as lane B's contract renewals do.

- `software_licence.expiry_due`: a lead time was reached (60, 30 or 7 days before expiry).

Recipients: the licence's owner. A licence with no owner is never skipped: the people who may
manage software hear it instead (the coordinator, 12-21; a contract always has an owner, so lane
B's side never meets this). Each is checked at send time: only someone who may read software now
hears anything (software.view). Never the cost (D-164) or a key (SAM-011).
"""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.modules.assets.domain.licence_expiry import LEAD_TIMES
from app.modules.assets.events import SoftwareLicenceExpiryDue
from app.modules.assets.infra.models import SoftwareLicence, SoftwareTitle
from app.modules.assets.service.software import MANAGE, VIEW
from app.modules.identity_access import subject_for, worker_policy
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
    days_value,
    register_record_source,
)

EXPIRY_DUE = "software_licence.expiry_due"
OWNER = "licence_owner"
CHANNEL_KIND = "software_licence"  # the licence's record channel (realtime LICENCE_KIND)
_VARIABLE = "notification_variable.software_licence"
MANAGERS_LIMIT = 50  # the fallback's reach: a tenant's software managers, never everyone

EVENTS: tuple[NotificationEvent, ...] = (
    NotificationEvent(
        EXPIRY_DUE,
        NotificationCategory.FOLLOWING,
        EventDefault(enabled=True, recipients=(OWNER,)),
        variables=(
            Variable("software_licence.days_left", f"{_VARIABLE}.days_left"),
            Variable("software_licence.days_left_text", f"{_VARIABLE}.days_left_text"),
            Variable("software_licence.expires_on", f"{_VARIABLE}.expires_on"),
        ),
    ),
)
VARIABLES = (
    Variable("record.display_id", "notification_variable.record.display_id"),
    Variable("record.title", "notification_variable.record.title"),
    Variable("record.link", "notification_variable.record.link"),
    Variable("recipient.name", "notification_variable.recipient.name"),
)


def link_of(licence_id: uuid.UUID) -> str:
    """The licence opened in its tab (#1019's deep link)."""
    return f"/software?tab=licences&licence={licence_id}"


async def _owners(session: AsyncSession, row: SoftwareLicence) -> frozenset[uuid.UUID]:
    """The owner; with none, the people who may manage software (never nobody)."""
    if row.owner_id is not None:
        return frozenset({row.owner_id})
    tenant = session.info[SESSION_TENANT_KEY].tenant_id
    found = await worker_policy().holders(session, tenant, MANAGE, limit=MANAGERS_LIMIT)
    return frozenset(user_id for user_id, _ in found)


def _days_left(days: object) -> VariableValue:
    """The days as words in each reader's language ("7 أيام", "30 يومًا"): a label per lead time.

    A bare number would need the template to add its own word for "days", which cannot agree
    with the number in Arabic (the coordinator's #1056 review).
    """
    if isinstance(days, int) and days in LEAD_TIMES:
        return LabelRef(f"notice.software_licence.days_{days}")
    return None if days is None else str(days)


class LicenceNotifications:
    """`RecordSource` for software licences: expiry reminders to the owner."""

    record_type = "software_licence"
    channel_kind = CHANNEL_KIND
    events = EVENTS
    recipient_kinds = (OWNER,)
    variables = VARIABLES
    conditions = ()
    event_types = (SoftwareLicenceExpiryDue.event_type,)

    def events_for(self, envelope: EventEnvelope) -> tuple[str, ...]:
        """A lead time reached."""
        return (EXPIRY_DUE,) if envelope.event_type == SoftwareLicenceExpiryDue.event_type else ()

    async def context(
        self, session: AsyncSession, event_code: str, envelope: EventEnvelope
    ) -> RecordContext | None:
        """The licence now: its ID, its title's name, the date and the days left. Nothing else."""
        row = await session.get(SoftwareLicence, uuid.UUID(str(envelope.payload["licence_id"])))
        if row is None or row.deleted_at is not None or row.expires_on is None:
            return None
        title = await session.get(SoftwareTitle, row.title_id)
        link = link_of(row.id)
        variables: dict[str, VariableValue] = {
            "record.display_id": row.display_id,
            "record.title": title.name if title is not None else row.display_id,
            "record.link": link,
            "software_licence.expires_on": row.expires_on,  # a calendar day, never zone-shifted
            "software_licence.days_left": _days_left(envelope.payload.get("days")),
            # Any number of days with its plural form ("1 day"), for the shipped texts.
            "software_licence.days_left_text": days_value(envelope.payload.get("days")),
        }
        return RecordContext(
            record_id=row.id,
            display_id=row.display_id,
            link=link,
            variables=variables,
            public_variables=variables,  # the same safe set: never cost or keys
            relatives={OWNER: await _owners(session, row)},
            conditions={},
            event_code=event_code,
        )

    async def access(
        self, session: AsyncSession, user_id: uuid.UUID, record_id: uuid.UUID
    ) -> RecordAccess:
        """Who may read software now hears it in full; anyone else, nothing."""
        del record_id
        subject = await subject_for(session, session.info[SESSION_TENANT_KEY].tenant_id, user_id)
        return RecordAccess.FULL if subject.holds(VIEW) else RecordAccess.NONE


SOURCE = LicenceNotifications()


def register() -> None:
    """Make licences tell their owner (idempotent; at import, for the workers too)."""
    register_record_source(SOURCE)


__all__ = ["EXPIRY_DUE", "OWNER", "SOURCE", "LicenceNotifications", "link_of", "register"]
