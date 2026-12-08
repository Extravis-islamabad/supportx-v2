"""A rule that keeps failing tells its admins (WP-048a S3; REQ-RUL-027).

`automation.rule.failing` names one trigger and its record type, never a record's content (the
coordinator, 2026-12-06). It goes to whoever may manage that type's automation now: holders of
the area's right (`incidents.manage_automation`, ...) and of `automation.manage`, de-duplicated,
checked again at send time (lane B's review). Vendor-support accounts hold neither, so they are
never told. The message opens the run log filtered to that rule.
"""

import uuid
from typing import ClassVar

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.core.tenancy import ANY_SOURCE
from app.modules.automation.events import AutomationRuleFailing
from app.modules.automation.infra.models import AutomationTrigger
from app.modules.automation.service.access import MANAGE, area_right, may_manage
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
    register_record_source,
)

RECORD_TYPE = "automation_rule"
FAILING = "automation_rule.failing"
ADMINS = "automation_admins"  # the recipient kind: who may manage that type's automation
ADMINS_LIMIT = 200
_VARIABLES = (
    Variable("rule.name", "notification_variable.rule.name"),
    Variable("rule.area", "notification_variable.rule.area"),
    Variable("rule.failures", "notification_variable.rule.failures"),
    Variable("rule.window_minutes", "notification_variable.rule.window_minutes"),
    Variable("record.link", "notification_variable.record.link"),
    Variable("recipient.name", "notification_variable.recipient.name"),
)


def run_log_link(record_type: str, automation_id: uuid.UUID) -> str:
    """The run log of this record type, filtered to the rule's failures."""
    return (
        f"/admin/automation?type={record_type}&tab=runs&automation={automation_id}&outcome=failed"
    )


class RuleFailingNotifications:
    """The notification source of failing rules (record type `automation_rule`)."""

    record_type: ClassVar[str] = RECORD_TYPE
    channel_kind: ClassVar[str] = RECORD_TYPE
    events: ClassVar[tuple[NotificationEvent, ...]] = (
        NotificationEvent(
            FAILING,
            NotificationCategory.STATUS,
            EventDefault(enabled=True, recipients=(ADMINS,)),
        ),
    )
    recipient_kinds: ClassVar[tuple[str, ...]] = (ADMINS,)
    variables: ClassVar[tuple[Variable, ...]] = _VARIABLES
    conditions: ClassVar[tuple[str, ...]] = ()
    event_types: ClassVar[tuple[str, ...]] = (AutomationRuleFailing.event_type,)

    def events_for(self, envelope: EventEnvelope) -> tuple[str, ...]:
        """One notice per alert."""
        del envelope
        return (FAILING,)

    async def context(
        self, session: AsyncSession, event_code: str, envelope: EventEnvelope
    ) -> RecordContext | None:
        """The rule's name and area, the counts, and who may manage that area now."""
        payload = envelope.payload
        trigger_id = uuid.UUID(str(payload["automation_id"]))
        record_type = str(payload["record_type"])
        name = await session.scalar(
            select(AutomationTrigger.name).where(AutomationTrigger.id == trigger_id)
        )
        if name is None:
            return None
        tenant = session.info[SESSION_TENANT_KEY].tenant_id
        policy = worker_policy()
        people = {
            user
            for right in {MANAGE, area_right(record_type)}
            for user, _ in await policy.holders(session, tenant, right, limit=ADMINS_LIMIT)
        }
        if not people:
            return None
        link = run_log_link(record_type, trigger_id)
        values: dict[str, VariableValue] = {
            "rule.name": name,  # the admin's own name for it, never a record's content
            "rule.area": LabelRef(f"work_item_type.{record_type}"),
            "rule.failures": int(payload["failures"]),
            "rule.window_minutes": int(payload["window_minutes"]),
            "record.link": link,
        }
        return RecordContext(
            record_id=trigger_id,
            display_id="",
            link=link,
            variables=values,
            public_variables=values,
            relatives={ADMINS: frozenset(people)},
            conditions={},
            event_code=event_code,
        )

    async def access(
        self, session: AsyncSession, user_id: uuid.UUID, record_id: uuid.UUID
    ) -> RecordAccess:
        """FULL while the person may manage the rule's area (checked at send time), else NONE."""
        record_type = await session.scalar(
            select(AutomationTrigger.record_type).where(AutomationTrigger.id == record_id)
        )
        if record_type is None:
            return RecordAccess.NONE
        tenant = session.info[SESSION_TENANT_KEY].tenant_id
        subject = await subject_for(session, tenant, user_id, source=ANY_SOURCE)
        return RecordAccess.FULL if may_manage(subject, record_type) else RecordAccess.NONE


SOURCE = RuleFailingNotifications()


def register() -> None:
    """Make failing rules notify (idempotent; at import of the automation module)."""
    register_record_source(SOURCE)
