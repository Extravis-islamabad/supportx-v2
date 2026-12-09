"""Test which SLA would apply (WP-048a; REQ-SLA-032).

An admin tests the set-up against an existing record or sample values, from a chosen start: the
policy that matches and why (the item's, a condition, or the default), every earlier policy that
was checked and did not match (AC2), each target's due moment and when each escalation level
would run, in the calendar's zone (AC1). Nothing is saved, sent or recorded (AC3).

One code path (coordinator): the choice is `clock._choose`, the very function a record's save
calls, with a trace of what it checked. A test differs from a save only in what it does after
the choice: it works the dates out on the same calendars and writes nothing.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import FieldError, NotFound, ValidationFailed
from app.modules.identity_access import Subject
from app.modules.sla.domain import policy as clocks
from app.modules.sla.domain.escalation import level_moment
from app.modules.sla.domain.policy import Trace, target_seconds, targets_for
from app.modules.sla.service.access import MANAGE, require
from app.modules.sla.service.clock import _choose, _Run
from app.modules.sla.service.policies import policies_of, settings_of
from app.modules.sla.service.registry import record_type
from app.shared.api.filters import FieldType

PRIORITY = "priority"


@dataclass(frozen=True)
class CheckedPolicy:
    """One policy the matcher looked at, in order, and the outcome (AC2)."""

    policy_id: uuid.UUID
    name: str
    labels: Mapping[str, str]
    outcome: str  # matched, conditions_not_met, fallback


@dataclass(frozen=True)
class LevelAt:
    """When one escalation level would run."""

    position: int
    at: datetime | None  # None: it would never run (a clock that is not running)


@dataclass(frozen=True)
class TargetDue:
    """One target's due moment from the start, on its calendar (AC1)."""

    kind: str
    due_at: datetime | None
    zone: str
    levels: tuple[LevelAt, ...]


@dataclass(frozen=True)
class PolicyTest:
    """What a save at `start` would do; nothing is saved."""

    start: datetime
    policy_id: uuid.UUID | None
    policy_name: str | None
    policy_labels: Mapping[str, str]
    policy_version: int | None
    chosen_by: str | None  # catalog_item, conditions or default
    checked: tuple[CheckedPolicy, ...]
    targets: tuple[TargetDue, ...]


def _field_error(field: str, code: str) -> FieldError:
    return FieldError(field=field, code=code, message_key=f"errors.field.{code}")


def _sample(code: str, values: Mapping[str, Any]) -> dict[str, Any]:
    """Sample values as a save's snapshot holds them: only the type's condition fields."""
    rtype = record_type(code)
    assert rtype is not None  # noqa: S101 - checked by the caller
    known = {**rtype.fields.fields}
    errors: list[FieldError] = []
    snapshot: dict[str, Any] = {}
    for name, value in values.items():
        field = known.get(name)
        if field is None and name != PRIORITY:
            errors.append(_field_error(f"body.values.{name}", "sla_test_field_unknown"))
            continue
        if value is not None and field is not None and field.type is FieldType.UUID:
            try:
                value = uuid.UUID(str(value))  # noqa: PLW2901 - typed as a save types it
            except ValueError:
                errors.append(_field_error(f"body.values.{name}", "sla_test_value_invalid"))
                continue
        snapshot[name] = value
    if errors:
        raise ValidationFailed(errors=errors)
    return snapshot


async def which_policy(  # noqa: PLR0913 - the admin, the type and what to test
    session: AsyncSession,
    subject: Subject,
    code: str,
    *,
    start: datetime,
    record: str | None = None,
    values: Mapping[str, Any] | None = None,
) -> PolicyTest:
    """The policy a save at `start` would choose, why, and its dates (REQ-SLA-032)."""
    require(subject, MANAGE)
    rtype = record_type(code)
    if rtype is None:
        raise NotFound(code="sla_record_type_not_found", params={"record_type": code})
    if record is not None:
        found = (
            await rtype.test_snapshot(session, subject, record.strip())
            if rtype.test_snapshot is not None
            else None
        )
        if found is None:
            raise NotFound(code="sla_test_record_not_found")
        snapshot = dict(found)
    else:
        snapshot = _sample(code, values or {})
    run = _Run(session, rtype, uuid.uuid4(), snapshot, start, subject.user_id)
    trace: Trace = []
    choice = await _choose(run, code, trace)
    by_id = {p.id: p for p in await policies_of(session, code)}  # the list the matcher read
    checked = tuple(
        CheckedPolicy(rule.id, by_id[rule.id].name, dict(by_id[rule.id].labels or {}), outcome)
        for rule, outcome in trace
        if rule.id in by_id
    )
    settings = await settings_of(session, code)
    targets: list[TargetDue] = []
    for kind, row in targets_for(choice.rows, snapshot.get(PRIORITY)).items():
        calendar = await run.calendar(await run.calendar_id(row))
        clock = clocks.start(kind, target_seconds(row, calendar), start, calendar)
        levels = tuple(
            LevelAt(level.position, level_moment(level, clock, calendar, settings.warning_percent))
            for level in choice.levels
            if level.kind is kind
        )
        targets.append(TargetDue(kind.value, clock.due_at, str(calendar.zone), levels))
    policy = choice.policy
    return PolicyTest(
        start=start,
        policy_id=policy.id if policy else None,
        policy_name=policy.name if policy else None,
        policy_labels=dict(policy.labels or {}) if policy else {},
        policy_version=policy.version if policy else None,
        chosen_by=choice.chosen_by,
        checked=checked,
        targets=tuple(targets),
    )
