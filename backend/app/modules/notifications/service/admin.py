"""Notification rules per event, and the delivery log (REQ-NTF-008, -020; REQ-INC-134).

Rules: every event every module registered, with the shipped default until an admin saves a
rule (no set-up step, REQ-NTF-008 AC1). Saving uses the rule's version (0 for an event that
still has its default) so two admins never overwrite each other; "reset" goes back to the
default. Every change is audited by the route and recorded as `notifications.rule.changed`.
A locked event (a security notice) refuses both: its shipped default always applies.

Delivery log: the rows of one record, for people who may see the record in full (staff); the
e-mail state is read live from the mail sender (sent, failed with the reason).
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, FieldError, NotFound, ValidationFailed
from app.modules.identity_access import Subject, active_user_ids, user_names
from app.modules.notifications.domain.rules import (
    ConditionOperator,
    DeliveryState,
    Rule,
)
from app.modules.notifications.events import RuleChanged
from app.modules.notifications.infra.models import NotificationDelivery, NotificationRule
from app.modules.notifications.service.engine import rule_of
from app.modules.organization import active_unit_ids
from app.shared.events import record_event
from app.shared.history import FieldChange, Source
from app.shared.history.config import (
    ConfigHistory,
    Snapshot,
    config_history,
    find,
    record_config,
    restorable,
    restoring,
)
from app.shared.mail import mail_states
from app.shared.notifications.ports import (
    NotificationChannel,
    NotificationEvent,
    RecordAccess,
    RecordSource,
    UnknownRecordTypeError,
    find_event,
    record_source,
    record_sources,
)

MANAGE = "notifications.manage"
# Configuration history (REQ-RUL-026), kept per event code across resets (lane B): a reset
# soft-deletes the saved rule and the next save makes a new row, so the history is keyed by a
# stable ID from the code, and a new row's version carries on from the history's last.
RECORD_TYPE = "notification_rule"
_HISTORY_NAMESPACE = uuid.UUID("5b0c0f3e-26a1-4f7e-9d0a-6f1a3c2e8b47")
NAMED_MAX = 50
CONDITIONS_MAX = 10
LOG_MAX = 200


@dataclass(frozen=True)
class RuleView:
    """One event with its rule as it applies now."""

    source: RecordSource
    event: NotificationEvent
    rule: Rule
    version: int  # 0: the shipped default applies
    updated_at: datetime | None
    updated_by: uuid.UUID | None


def _event(code: str) -> tuple[RecordSource, NotificationEvent]:
    try:
        return find_event(code)
    except (KeyError, UnknownRecordTypeError):
        raise NotFound(code="notification_event_not_found") from None


async def _row(session: AsyncSession, code: str, *, lock: bool = False) -> NotificationRule | None:
    query = select(NotificationRule).where(
        NotificationRule.event_code == code, NotificationRule.deleted_at.is_(None)
    )
    return await session.scalar(query.with_for_update() if lock else query)


def _unlocked(event: NotificationEvent) -> None:
    if event.locked:
        raise Conflict(code="notification_rule_locked", params={"event_code": event.code})


def _view(source: RecordSource, event: NotificationEvent, row: NotificationRule | None) -> RuleView:
    if row is None or event.locked:
        return RuleView(source, event, Rule.from_default(event.default), 0, None, None)
    return RuleView(source, event, rule_of(row), row.version, row.updated_at, row.updated_by)


async def rules(session: AsyncSession) -> list[RuleView]:
    """Every registered event, by record type, in each module's order."""
    saved = {
        row.event_code: row
        for row in await session.scalars(
            select(NotificationRule).where(NotificationRule.deleted_at.is_(None))
        )
    }
    return [
        _view(source, event, saved.get(event.code))
        for source in record_sources()
        for event in source.events
    ]


async def rule(session: AsyncSession, code: str) -> RuleView:
    """One event's rule."""
    source, event = _event(code)
    return _view(source, event, await _row(session, code))


def _check(source: RecordSource, wanted: Rule) -> list[FieldError]:
    """Field problems of a rule, every code written out (tests/test_error_labels.py)."""
    errors: list[FieldError] = []
    for i, kind in enumerate(wanted.recipients):
        if kind not in source.recipient_kinds:
            errors.append(
                FieldError(
                    field=f"body.recipients[{i}]",
                    code="invalid_choice",
                    message_key="errors.field.invalid_choice",
                )
            )
    if len(wanted.user_ids) > NAMED_MAX or len(wanted.group_ids) > NAMED_MAX:
        errors.append(
            FieldError(
                field="body.user_ids",
                code="too_many",
                message_key="errors.field.too_many",
                params={"max": NAMED_MAX},
            )
        )
    if len(wanted.conditions) > CONDITIONS_MAX:
        errors.append(
            FieldError(
                field="body.conditions",
                code="too_many_conditions",
                message_key="errors.field.too_many_conditions",
                params={"max": CONDITIONS_MAX},
            )
        )
    for i, condition in enumerate(wanted.conditions):
        if condition.field not in source.conditions or not condition.values:
            errors.append(
                FieldError(
                    field=f"body.conditions[{i}]",
                    code="invalid_choice",
                    message_key="errors.field.invalid_choice",
                )
            )
    if wanted.enabled and not wanted.channels:
        errors.append(
            FieldError(field="body.channels", code="required", message_key="errors.field.required")
        )
    if wanted.enabled and not (wanted.recipients or wanted.user_ids or wanted.group_ids):
        errors.append(
            FieldError(
                field="body.recipients", code="required", message_key="errors.field.required"
            )
        )
    return errors


def _changed(before: Rule, after: Rule) -> list[str]:
    names = (
        "enabled",
        "recipients",
        "channels",
        "user_ids",
        "group_ids",
        "conditions",
        "notify_actor",
    )
    return [name for name in names if getattr(before, name) != getattr(after, name)]


def history_id(code: str) -> uuid.UUID:
    """The event's history ID: the same for every row its rule has had."""
    return uuid.uuid5(_HISTORY_NAMESPACE, code)


def snapshot(rule: Rule) -> Snapshot:
    """The rule as one version of its history (JSON)."""
    return {
        "enabled": rule.enabled,
        "recipients": list(rule.recipients),
        "channels": [c.value for c in rule.channels],
        "user_ids": [str(i) for i in rule.user_ids],
        "group_ids": [str(i) for i in rule.group_ids],
        "conditions": [
            {"field": c.field, "operator": c.operator.value, "values": list(c.values)}
            for c in rule.conditions
        ],
        "notify_actor": rule.notify_actor,
    }


async def _last_version(session: AsyncSession, code: str) -> int:
    found = await session.scalar(
        select(func.max(FieldChange.record_version)).where(
            FieldChange.record_type == RECORD_TYPE, FieldChange.record_id == history_id(code)
        )
    )
    return int(found or 0)


async def save_rule(  # noqa: PLR0913 - the rule, its If-Match and the save's source
    session: AsyncSession,
    subject: Subject,
    code: str,
    wanted: Rule,
    *,
    expected_version: int,
    saved_from: Source = "api",
) -> RuleView:
    """Replace an event's rule (If-Match: 0 while the default applies)."""
    source, event = _event(code)
    _unlocked(event)
    if errors := _check(source, wanted):
        raise ValidationFailed(errors=errors)
    row = await _row(session, code, lock=True)
    current = 0 if row is None else row.version
    if current != expected_version:
        raise Conflict(
            code="version_conflict",
            params={"expected_version": expected_version, "current_version": current},
        )
    before = Rule.from_default(event.default) if row is None else rule_of(row)
    changed = _changed(before, wanted)
    if not changed and row is not None:
        return _view(source, event, row)
    if row is None:
        row = NotificationRule(
            tenant_id=subject.tenant_id,
            event_code=code,
            created_by=subject.user_id,
            version=await _last_version(session, code) + 1,  # carries on after a reset
        )
        session.add(row)
    else:
        row.version += 1
    row.enabled = wanted.enabled
    row.recipients = list(wanted.recipients)
    row.channels = [c.value for c in wanted.channels]
    row.user_ids = list(wanted.user_ids)
    row.group_ids = list(wanted.group_ids)
    row.conditions = [
        {"field": c.field, "operator": c.operator.value, "values": list(c.values)}
        for c in wanted.conditions
    ]
    row.notify_actor = wanted.notify_actor
    row.updated_by = subject.user_id
    row.updated_at = datetime.now(UTC)
    await session.flush()
    await record_config(
        session,
        record_type=RECORD_TYPE,
        record_id=history_id(code),
        version=row.version,
        before=snapshot(before),
        after=snapshot(rule_of(row)),
        source=saved_from,
    )
    await record_event(
        session, RuleChanged(event_code=code, changed_fields=changed), aggregate_id=row.id
    )
    return _view(source, event, row)


async def reset_rule(
    session: AsyncSession,
    subject: Subject,
    code: str,
    *,
    expected_version: int,
    saved_from: Source = "api",
) -> RuleView:
    """Back to the shipped default (the saved rule is soft-deleted, kept for history)."""
    source, event = _event(code)
    _unlocked(event)
    row = await _row(session, code, lock=True)
    if row is None:
        return _view(source, event, None)
    if row.version != expected_version:
        raise Conflict(
            code="version_conflict",
            params={"expected_version": expected_version, "current_version": row.version},
        )
    changed = _changed(rule_of(row), Rule.from_default(event.default))
    # Back to the default is a version of its own; the next save's row carries on after it.
    await record_config(
        session,
        record_type=RECORD_TYPE,
        record_id=history_id(code),
        version=row.version + 1,
        before=snapshot(rule_of(row)),
        after=snapshot(Rule.from_default(event.default)),
        source=saved_from,
    )
    now = datetime.now(UTC)
    row.deleted_at, row.updated_at, row.updated_by = now, now, subject.user_id
    # The unique key is per event: a reset rule gives its key back for the next save.
    row.event_code = f"{code}#{row.id}"[:80]
    await session.flush()
    await record_event(
        session,
        RuleChanged(event_code=code, changed_fields=changed or ["enabled"]),
        aggregate_id=row.id,
    )
    return _view(source, event, None)


async def rule_versions(session: AsyncSession, code: str) -> tuple[RuleView, ConfigHistory]:
    """An event's rule and its versions (newest first), across resets (REQ-RUL-026)."""
    source, event = _event(code)
    row = await _row(session, code)
    view = _view(source, event, row)
    current = view.rule
    current_version = row.version if row is not None else await _last_version(session, code)
    history = await config_history(
        session,
        RECORD_TYPE,
        history_id(code),
        current=snapshot(current),
        current_version=current_version,
    )
    return view, history


async def _dead_ids(session: AsyncSession, wanted: Rule) -> list[FieldError]:
    """Named people or groups removed or deactivated since the version was saved (lane B)."""
    errors: list[FieldError] = []
    if set(wanted.user_ids) - await active_user_ids(session, list(wanted.user_ids)):
        errors.append(
            FieldError(
                field="body.user_ids", code="not_found", message_key="errors.field.not_found"
            )
        )
    if set(wanted.group_ids) - await active_unit_ids(session, "group", list(wanted.group_ids)):
        errors.append(
            FieldError(
                field="body.group_ids", code="not_found", message_key="errors.field.not_found"
            )
        )
    return errors


async def restore_rule(  # noqa: PLR0913 - the rule, the version and the save's parts
    session: AsyncSession,
    subject: Subject,
    code: str,
    version: int,
    *,
    expected_version: int,
    source: Source = "api",
) -> RuleView:
    """Bring back an earlier version (REQ-RUL-026 AC2) through the normal save or reset.

    A version naming a person or group since removed is refused (422 naming the field), never
    saved with dead IDs; the shipped default comes back as a reset does (lane B).
    """
    _, history = await rule_versions(session, code)
    found = find(history, version)
    if found is None:
        raise NotFound(code="config_version_not_found", params={"version": version})
    content = restorable(found)
    wanted = parse_rule(
        enabled=bool(content["enabled"]),
        recipients=list(content["recipients"]),
        channels=list(content["channels"]),
        user_ids=[uuid.UUID(str(i)) for i in content["user_ids"]],
        group_ids=[uuid.UUID(str(i)) for i in content["group_ids"]],
        conditions=list(content["conditions"]),
        notify_actor=bool(content["notify_actor"]),
    )
    if errors := await _dead_ids(session, wanted):
        raise ValidationFailed(errors=errors)
    _, event = _event(code)
    with restoring(session, version):
        if wanted == Rule.from_default(event.default):
            return await reset_rule(
                session, subject, code, expected_version=expected_version, saved_from=source
            )
        return await save_rule(
            session, subject, code, wanted, expected_version=expected_version, saved_from=source
        )


def parse_rule(  # noqa: PLR0913 - the rule's fields, explicit
    *,
    enabled: bool,
    recipients: Sequence[str],
    channels: Sequence[str],
    user_ids: Sequence[uuid.UUID],
    group_ids: Sequence[uuid.UUID],
    conditions: Sequence[Mapping[str, object]],
    notify_actor: bool,
) -> Rule:
    """A rule from request fields (codes already checked by the request schema)."""
    from app.modules.notifications.domain.rules import Condition  # noqa: PLC0415 - one use

    return Rule(
        enabled=enabled,
        recipients=tuple(dict.fromkeys(recipients)),
        channels=tuple(dict.fromkeys(NotificationChannel(c) for c in channels)),
        user_ids=tuple(dict.fromkeys(user_ids)),
        group_ids=tuple(dict.fromkeys(group_ids)),
        conditions=tuple(
            Condition(
                str(c["field"]),
                ConditionOperator(str(c["operator"])),
                tuple(str(v) for v in c["values"]),  # type: ignore[attr-defined]  # a list
            )
            for c in conditions
        ),
        notify_actor=notify_actor,
    )


# --- delivery log ----------------------------------------------------------------------------


@dataclass(frozen=True)
class LogEntry:
    """One delivery as the record's log shows it."""

    row: NotificationDelivery
    state: str  # the mail sender's state for e-mails, else the delivery's
    reason: str | None
    recipient_name: str | None


async def delivery_log(
    session: AsyncSession, subject: Subject, record_type: str, record_id: uuid.UUID
) -> list[LogEntry]:
    """The record's notifications, newest first, for people who may see the record in full."""
    try:
        source = record_source(record_type)
    except UnknownRecordTypeError:
        raise NotFound(code="notification_record_not_found") from None
    if await source.access(session, subject.user_id, record_id) is not RecordAccess.FULL:
        raise NotFound(code="notification_record_not_found")
    rows = list(
        await session.scalars(
            select(NotificationDelivery)
            .where(
                NotificationDelivery.record_type == record_type,
                NotificationDelivery.record_id == record_id,
            )
            .order_by(NotificationDelivery.created_at.desc(), NotificationDelivery.id.desc())
            .limit(LOG_MAX)
        )
    )
    mails = await mail_states(session, [r.mail_id for r in rows if r.mail_id is not None])
    names = await user_names(session, [str(r.user_id) for r in rows if r.user_id])
    entries: list[LogEntry] = []
    for row in rows:
        state, reason = row.state, row.reason
        mail = mails.get(row.mail_id) if row.mail_id else None
        if mail is not None and row.state == DeliveryState.QUEUED.value:
            state, reason = mail.state, mail.failure
        entries.append(
            LogEntry(row, state, reason, names.get(str(row.user_id)) if row.user_id else None)
        )
    return entries
