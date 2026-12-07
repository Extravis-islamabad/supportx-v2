"""A tenant's masking patterns and the masking report (REQ-AI-019; WP-059a S2b).

- `ai.manage` adds, changes, switches off and removes patterns; each change takes If-Match (a
  removal too), is audited by the route and raises `ai.settings.changed` (`mask_patterns`), so
  open settings screens follow it live.
- Only a safe subset of regular expressions is saved (`domain/mask_patterns.problems`); a stored
  pattern is checked again before every use, never trusted blindly.
- `try_pattern` shows what a pattern would mask in sample text before it is saved (AC1); the
  sample is never stored or logged.
- The report sums each call's `masked_counts` by day, feature and kind: counts, never values (AC2).
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Date, Integer, cast, func, literal_column, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, FieldError, PermissionDenied, ValidationFailed
from app.modules.ai.domain.mask_patterns import (
    NAME_MAX,
    PATTERNS_MAX,
    SAMPLE_MAX,
    compiled,
    kinds_of,
    problems,
)
from app.modules.ai.domain.masking import mask
from app.modules.ai.events import AiSettingsChanged
from app.modules.ai.infra.models import AiCall, AiMaskPattern
from app.modules.ai.service.settings import MANAGE, session_tenant
from app.modules.identity_access import Subject
from app.shared.clock import system_clock
from app.shared.db.repository import Repository
from app.shared.events import record_event

REPORT_DAYS_MAX = 90


class PatternRepository(Repository[AiMaskPattern]):
    """Masking patterns of the session's tenant."""

    model = AiMaskPattern


def _require(subject: Subject) -> None:
    if not subject.holds(MANAGE):
        raise PermissionDenied(params={"permission": MANAGE})


def _problem(field: str, code: str) -> FieldError:
    return FieldError(field=f"body.{field}", code=code, message_key=f"errors.field.{code}")


def _checked(values: Mapping[str, Any], *, creating: bool) -> dict[str, Any]:
    out: dict[str, Any] = {}
    errors: list[FieldError] = []
    if creating or "name" in values:
        name = str(values.get("name") or "").strip()[:NAME_MAX]
        if name:
            out["name"] = name
        else:
            errors.append(_problem("name", "required"))
    if creating or "pattern" in values:
        pattern = str(values.get("pattern") or "")
        found = problems(pattern)
        errors += [_problem("pattern", p.code) for p in found]
        if not found:
            out["pattern"] = pattern
    if "enabled" in values:
        out["enabled"] = bool(values["enabled"])
    if errors:
        raise ValidationFailed(errors=errors)
    return out


async def _changed(session: AsyncSession) -> None:
    await record_event(
        session,
        AiSettingsChanged(changed_fields=["mask_patterns"]),
        aggregate_id=session_tenant(session),
        aggregate_version=None,
    )


async def list_patterns(session: AsyncSession) -> list[AiMaskPattern]:
    """The tenant's patterns, by name."""
    rows = await session.scalars(
        select(AiMaskPattern)
        .where(AiMaskPattern.deleted_at.is_(None))
        .order_by(func.lower(AiMaskPattern.name))
    )
    return list(rows.all())


async def active_patterns(session: AsyncSession) -> list[Any]:
    """The tenant's switched-on patterns, compiled (each re-checked: never trusted blindly)."""
    rows = await session.scalars(
        select(AiMaskPattern.pattern).where(
            AiMaskPattern.deleted_at.is_(None), AiMaskPattern.enabled.is_(True)
        )
    )
    return compiled(list(rows.all()))


async def create_pattern(
    session: AsyncSession, subject: Subject, values: Mapping[str, Any]
) -> AiMaskPattern:
    """A new pattern, safe and with a name no other pattern of the tenant has."""
    _require(subject)
    fields = _checked(values, creating=True)
    count = await session.scalar(
        select(func.count()).select_from(AiMaskPattern).where(AiMaskPattern.deleted_at.is_(None))
    )
    if (count or 0) >= PATTERNS_MAX:
        raise Conflict(code="ai_mask_patterns_too_many", params={"max": PATTERNS_MAX})
    if await _name_taken(session, fields["name"], None):
        raise Conflict(code="ai_mask_pattern_name_taken")
    row = await PatternRepository(session).add(AiMaskPattern(**fields))
    await _changed(session)
    return row


async def update_pattern(
    session: AsyncSession,
    subject: Subject,
    pattern_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    expected_version: int,
) -> AiMaskPattern:
    """Change a pattern (If-Match)."""
    _require(subject)
    fields = _checked(values, creating=False)
    if "name" in fields and await _name_taken(session, fields["name"], pattern_id):
        raise Conflict(code="ai_mask_pattern_name_taken")
    row = await PatternRepository(session).update(
        pattern_id, expected_version=expected_version, changes=fields
    )
    await _changed(session)
    return row


async def remove_pattern(
    session: AsyncSession, subject: Subject, pattern_id: uuid.UUID, *, expected_version: int
) -> None:
    """Remove a pattern (soft, If-Match): calls from now on no longer mask with it."""
    _require(subject)
    await PatternRepository(session).soft_delete(pattern_id, expected_version=expected_version)
    await _changed(session)


async def _name_taken(session: AsyncSession, name: str, other: uuid.UUID | None) -> bool:
    found = await session.scalar(
        select(AiMaskPattern.id).where(
            func.lower(AiMaskPattern.name) == name.lower(),
            AiMaskPattern.deleted_at.is_(None),
            *([AiMaskPattern.id != other] if other else []),
        )
    )
    return found is not None


@dataclass(frozen=True)
class Tried:
    """What a pattern would do to sample text: the text masked, and how many it caught."""

    masked: str
    caught: int


def try_pattern(subject: Subject, pattern: str, sample: str) -> Tried:
    """Mask the sample with this pattern alone (AC1), before saving; nothing stored or logged."""
    _require(subject)
    found = problems(pattern)
    if found:
        raise ValidationFailed(errors=[_problem("pattern", p.code) for p in found])
    texts, values = mask([sample[:SAMPLE_MAX]], names=(), extra_patterns=compiled([pattern]))
    return Tried(texts[0], kinds_of(values).get("SENSITIVE", 0))


@dataclass(frozen=True)
class ReportRow:
    """Values of one kind masked by one feature on one day (counts only, AC2)."""

    day: date
    feature: str
    kind: str
    count: int


async def report(session: AsyncSession, subject: Subject, days: int) -> list[ReportRow]:
    """The last `days` days (1 to 90), newest first: what was masked, by feature and kind."""
    _require(subject)
    days = max(1, min(days, REPORT_DAYS_MAX))
    since = system_clock.now() - timedelta(days=days)
    entry = func.jsonb_each_text(AiCall.masked_counts).table_valued("key", "value")
    # The UTC day, whatever the session's time zone; the screen shows it as a calendar day.
    day = cast(func.timezone("UTC", AiCall.created_at), Date).label("day")
    total = func.sum(cast(entry.c.value, Integer)).label("total")
    rows = await session.execute(
        select(day, AiCall.feature, entry.c.key, total)
        .select_from(AiCall)
        .join(entry, literal_column("true"))
        # An answer's safety check (S2a) masks the same text again: counted once, with its feature.
        .where(AiCall.created_at >= since, AiCall.feature != "safety_check")
        .group_by(day, AiCall.feature, entry.c.key)
        .order_by(day.desc(), AiCall.feature, entry.c.key)
    )
    return [ReportRow(d, f, k, int(n)) for d, f, k, n in rows.all()]
