"""Breach reasons and the escalation-message switch (WP-048a S1; REQ-SLA-021, REQ-SLA-026).

- Breach reasons: an admin-defined list (labels per language), disabled never deleted, so old
  records keep theirs (AC2). With the tenant setting on (off by default), a breached record
  cannot be resolved until its assignee gives one (AC1); the reason is a report field (AC3).
- The switch: an admin pauses every escalation message for the tenant, with a reason and an
  end time (never open-ended). Breach flags still record; the switch ends on its own at its end
  time (AC2), and turning it on or off is audited with the reason (AC3, the routes).
"""

import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.core.errors import Conflict, FieldError, NotFound, ValidationFailed
from app.modules.identity_access import Subject
from app.modules.sla.events import (
    SlaBreachReasonGiven,
    SlaBreachReasonSaved,
    SlaTenantSettingsSaved,
)
from app.modules.sla.infra.models import (
    SlaBreachReason,
    SlaRecordBreachReason,
    SlaTenantSettings,
)
from app.modules.sla.service.access import MANAGE, require
from app.shared.events import record_event
from app.shared.reporting import register_names

LANGUAGES = frozenset({"en", "ar", "ur"})
LABEL_MAX = 200
REASON_MAX = 500
PAUSE_MAX = timedelta(days=30)
REQUIRED = "breach_reason_required"


def _field(name: str, code: str) -> FieldError:
    return FieldError(field=name, code=code, message_key=f"errors.field.{code}")


def _labels(value: Mapping[str, str] | None, errors: list[FieldError]) -> dict[str, str]:
    labels = {k: " ".join(v.split()) for k, v in (value or {}).items() if v and v.strip()}
    if "en" not in labels:
        errors.append(_field("labels", "english_required"))
    if set(labels) - LANGUAGES or any(len(v) > LABEL_MAX for v in labels.values()):
        errors.append(_field("labels", "invalid_language"))
    return labels


# --- reasons ----------------------------------------------------------------------------------


async def reasons(session: AsyncSession, subject: Subject) -> list[SlaBreachReason]:
    """Every reason in order, disabled ones too (they still name old records' reasons)."""
    del subject  # anyone signed in reads the list: the resolve dialog offers the enabled ones
    return list(
        await session.scalars(
            select(SlaBreachReason)
            .where(SlaBreachReason.deleted_at.is_(None))
            .order_by(SlaBreachReason.position, SlaBreachReason.created_at)
        )
    )


async def add_reason(
    session: AsyncSession, subject: Subject, values: Mapping[str, Any]
) -> SlaBreachReason:
    """A new reason, last in the list."""
    require(subject, MANAGE)
    errors: list[FieldError] = []
    labels = _labels(values.get("labels"), errors)
    if errors:
        raise ValidationFailed(errors=errors)
    count = len(await reasons(session, subject))
    row = SlaBreachReason(
        tenant_id=subject.tenant_id,
        labels=labels,
        enabled=bool(values.get("enabled", True)),
        position=count,
        created_by=subject.user_id,
        updated_by=subject.user_id,
    )
    session.add(row)
    await session.flush()
    await record_event(
        session,
        SlaBreachReasonSaved(reason_id=row.id, changed_fields=["labels", "enabled"]),
        aggregate_id=row.id,
        aggregate_version=row.version,
    )
    return row


async def change_reason(
    session: AsyncSession,
    subject: Subject,
    reason_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    expected_version: int,
) -> SlaBreachReason:
    """Change labels, enabled or position (If-Match); a reason is disabled, never deleted."""
    require(subject, MANAGE)
    row = await session.get(SlaBreachReason, reason_id)
    if row is None or row.deleted_at is not None:
        raise NotFound
    if row.version != expected_version:
        raise Conflict(code="version_conflict", params={"current_version": row.version})
    errors: list[FieldError] = []
    if "labels" in values:
        row.labels = _labels(values["labels"], errors)
    if errors:
        raise ValidationFailed(errors=errors)
    if "enabled" in values and values["enabled"] is not None:
        enabling = bool(values["enabled"])
        if (
            not enabling
            and row.enabled
            and (await settings(session)).ask_breach_reason
            and await _enabled_count(session) <= 1
        ):
            # Lane C: asking with nothing to choose would make every breached record unresolvable.
            raise ValidationFailed(errors=[_field("enabled", "last_breach_reason")])
        row.enabled = enabling
    if "position" in values and values["position"] is not None:
        row.position = int(values["position"])
    row.version += 1
    row.updated_by = subject.user_id
    await session.flush()
    await record_event(
        session,
        SlaBreachReasonSaved(reason_id=row.id, changed_fields=sorted(values)),
        aggregate_id=row.id,
        aggregate_version=row.version,
    )
    return row


async def _enabled_count(session: AsyncSession) -> int:
    rows = await session.scalars(
        select(SlaBreachReason.id).where(
            SlaBreachReason.enabled.is_(True), SlaBreachReason.deleted_at.is_(None)
        )
    )
    return len(list(rows))


# --- tenant settings --------------------------------------------------------------------------


async def settings(session: AsyncSession) -> SlaTenantSettings:
    """The tenant's row (the defaults, version 0, when never saved; never written by a read)."""
    found: SlaTenantSettings | None = await session.scalar(select(SlaTenantSettings))
    if found is not None:
        return found
    return SlaTenantSettings(ask_breach_reason=False, version=0)


def _pause_columns(
    values: Mapping[str, Any], subject: Subject, now: datetime, errors: list[FieldError]
) -> dict[str, Any]:
    """REQ-SLA-026: off (null), or on with a reason and an end within 30 days."""
    until = values["escalations_paused_until"]
    if until is None:
        return {
            "escalations_paused_until": None,
            "escalations_pause_reason": None,
            "escalations_paused_by": None,
        }
    reason = " ".join(str(values.get("escalations_pause_reason") or "").split())
    if until <= now or until > now + PAUSE_MAX:
        errors.append(_field("escalations_paused_until", "out_of_range"))
    if not reason or len(reason) > REASON_MAX:
        errors.append(_field("escalations_pause_reason", "required"))
    return {
        "escalations_paused_until": until,
        "escalations_pause_reason": reason,
        "escalations_paused_by": subject.user_id,
    }


async def change_settings(
    session: AsyncSession,
    subject: Subject,
    values: Mapping[str, Any],
    *,
    expected_version: int,
    now: datetime,
) -> SlaTenantSettings:
    """Ask for breach reasons; pause escalation messages until a time, with a reason (If-Match).

    `escalations_paused_until` null with no reason turns the switch off.
    """
    require(subject, MANAGE)
    current = await settings(session)
    if current.version != expected_version:
        raise Conflict(code="version_conflict", params={"current_version": current.version})
    errors: list[FieldError] = []
    columns: dict[str, Any] = {}
    if "ask_breach_reason" in values and values["ask_breach_reason"] is not None:
        columns["ask_breach_reason"] = bool(values["ask_breach_reason"])
        if columns["ask_breach_reason"] and await _enabled_count(session) == 0:
            # Lane C: asking with no reason to choose would block every breached resolve.
            errors.append(_field("ask_breach_reason", "no_breach_reasons"))
    if "escalations_paused_until" in values:
        columns |= _pause_columns(values, subject, now, errors)
    if errors:
        raise ValidationFailed(errors=errors)
    row = await session.scalar(select(SlaTenantSettings))
    if row is None:
        row = SlaTenantSettings(tenant_id=subject.tenant_id, version=0)
        session.add(row)
    for name, value in columns.items():
        setattr(row, name, value)
    row.version = (row.version or 0) + 1
    row.updated_by = subject.user_id
    await session.flush()
    await record_event(
        session,
        SlaTenantSettingsSaved(changed_fields=sorted(columns)),
        aggregate_id=uuid.UUID(int=0),
        aggregate_version=row.version,
    )
    return row


async def escalations_paused(session: AsyncSession, now: datetime) -> bool:
    """Whether escalation messages are paused now (the switch ends on its own at its time)."""
    until = await session.scalar(select(SlaTenantSettings.escalations_paused_until))
    return until is not None and until > now


# --- a record's reason ------------------------------------------------------------------------


async def reason_needed(
    session: AsyncSession, record_type: str, record_id: uuid.UUID, *, breached: bool
) -> bool:
    """AC1: the tenant asks, the record breached, and no reason was given yet."""
    if not breached or not (await settings(session)).ask_breach_reason:
        return False
    given = await session.get(SlaRecordBreachReason, (_tenant(session), record_type, record_id))
    return given is None


async def give_reason(  # noqa: PLR0913 - the record, the reason and who gives it
    session: AsyncSession,
    subject: Subject,
    record_type: str,
    record_id: uuid.UUID,
    reason_id: uuid.UUID,
    *,
    now: datetime,
) -> SlaRecordBreachReason:
    """Record (or replace) the record's breach reason; only an enabled one may be chosen.

    The caller (work_items) has checked the person may edit the record.
    """
    reason = await session.get(SlaBreachReason, reason_id)
    if reason is None or reason.deleted_at is not None or not reason.enabled:
        raise ValidationFailed(errors=[_field("reason_id", "invalid_choice")])
    row = await session.get(SlaRecordBreachReason, (subject.tenant_id, record_type, record_id))
    if row is None:
        row = SlaRecordBreachReason(
            tenant_id=subject.tenant_id,
            record_type=record_type,
            record_id=record_id,
            reason_id=reason_id,
            given_by=subject.user_id,
            given_at=now,
        )
        session.add(row)
    else:
        row.reason_id, row.given_by, row.given_at = reason_id, subject.user_id, now
    await session.flush()
    await record_event(
        session,
        SlaBreachReasonGiven(record_type=record_type, record_id=record_id, reason_id=reason_id),
        aggregate_id=record_id,
        aggregate_version=None,
    )
    return row


async def reasons_given(
    session: AsyncSession, record_type: str, record_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, uuid.UUID]:
    """Each record's reason, for its SLA panel and reports (AC3)."""
    if not record_ids:
        return {}
    rows = await session.execute(
        select(SlaRecordBreachReason.record_id, SlaRecordBreachReason.reason_id).where(
            SlaRecordBreachReason.record_type == record_type,
            SlaRecordBreachReason.record_id.in_(list(record_ids)),
        )
    )
    return {row.record_id: row.reason_id for row in rows}


def _tenant(session: AsyncSession) -> uuid.UUID:
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    return tenant


async def reason_names(
    session: AsyncSession, values: Sequence[str], language: str, field: str
) -> dict[str, str]:
    """Report files name a breach reason (REQ-SLA-021 AC3): the language's label, else English."""
    del field
    ids = []
    for value in values:
        try:
            ids.append(uuid.UUID(value))
        except ValueError:
            continue
    if not ids:
        return {}
    rows = await session.scalars(select(SlaBreachReason).where(SlaBreachReason.id.in_(ids)))
    return {str(r.id): r.labels.get(language) or r.labels.get("en", "") for r in rows}


def register_report_names() -> None:
    """The `sla_breach_reason` reference kind for report files (idempotent)."""
    register_names("sla_breach_reason", reason_names)
