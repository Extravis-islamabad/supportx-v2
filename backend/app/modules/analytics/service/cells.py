"""The records behind one cell of a report, by its keys (reports S4b; S4 option B).

An hour of the day or a weekday is no range of time, so the entity list's filter cannot name the
records of such a row or cell. The records view (POST /reports/records) takes the cell instead: one
key per grouping, as the run returned it. Every key is checked against its own grouping before
any query (lane B's conditions, 2026-12-07), never trusted as SQL or as a field name:

- the cell has exactly the definition's groupings, in order (422 cell_does_not_match);
- no value (null) is its own key, matched IS NULL, never "= NULL";
- an hour is 0 to 23, a weekday 1 (Monday) to 7, an age bucket one of its codes;
- a calendar bucket's key is the naive wall-clock start of its period in the run's own zone and
  week start: it must be that period's start (a mid-week instant would match another week);
- a plain field's key has the field's type (a UUID, a string, a whole number, a number, true or
  false). An enum code the field no longer offers is not refused: it matches nothing, so a drill
  link saved before the code was removed opens an empty page, never an error;
- anything else is 422 invalid_cell_key at `cell[i]`.

The match uses the run's own key expression (compiler.key_expression), so a cell's records are
exactly the ones it counted. D-199: the records view never lists an anonymous survey's answers,
so a withheld cell and an empty one read the same (no records, a total of 0).
"""

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, and_, true

from app.modules.analytics.domain.definition import AGE_BUCKETS, DateBucket, ReportDefinition
from app.modules.analytics.service.compiler import CompiledGroup, _groups, _invalid, key_expression
from app.modules.analytics.service.fill import CALENDAR, period_start
from app.shared.api.filters import FieldType
from app.shared.reporting import ReportingSource

CellKey = int | float | str | bool | None
MAX_TEXT_KEY = 512  # a grouping's text value (a code, a name) is never longer
_AGE_CODES = {code: index for index, (code, _low, _high) in enumerate(AGE_BUCKETS)}


def _whole(key: CellKey) -> int | None:
    """An integer that is not a boolean (JSON true is not 1 here)."""
    return key if isinstance(key, int) and not isinstance(key, bool) else None


def _calendar(key: CellKey, bucket: DateBucket, week_start: str) -> datetime | None:
    if not isinstance(key, str) or len(key) > MAX_TEXT_KEY:
        return None
    try:
        start = datetime.fromisoformat(key)
    except ValueError:
        return None
    if start.tzinfo is not None:  # the run's keys are wall-clock times in its zone
        return None
    return start if period_start(start, bucket, week_start) == start else None


def _plain(key: CellKey, field_type: FieldType) -> object | None:  # noqa: PLR0911 - one per type
    match field_type:
        case FieldType.UUID:
            if not isinstance(key, str):
                return None
            try:
                return uuid.UUID(key)
            except ValueError:
                return None
        case FieldType.ENUM | FieldType.STRING:
            return key if isinstance(key, str) and len(key) <= MAX_TEXT_KEY else None
        case FieldType.INTEGER:
            return _whole(key)
        case FieldType.DECIMAL:
            number = _whole(key)
            if number is not None:
                return number
            return key if isinstance(key, float) else None
        case FieldType.BOOLEAN:
            return key if isinstance(key, bool) else None
        case _:  # a date or a time is grouped only with a bucket
            return None


def _value(
    source: ReportingSource, group: CompiledGroup, key: CellKey, week_start: str
) -> object | None:
    """The key as the run's key expression holds it, or None when it is not one."""
    bucket = group.bucket
    if bucket == DateBucket.HOUR_OF_DAY:
        hour = _whole(key)
        return hour if hour is not None and 0 <= hour <= 23 else None  # noqa: PLR2004
    if bucket == DateBucket.DAY_OF_WEEK:
        day = _whole(key)
        return day if day is not None and 1 <= day <= 7 else None  # noqa: PLR2004
    if bucket == DateBucket.AGE:
        return _AGE_CODES.get(key) if isinstance(key, str) else None
    if bucket in CALENDAR:
        assert bucket is not None  # noqa: S101 - CALENDAR holds no None
        return _calendar(key, bucket, week_start)
    return _plain(key, source.fields.fields[group.field].type)


def cell_condition(  # noqa: PLR0913 - the definition, its source, the cell and the run's clock
    definition: ReportDefinition,
    source: ReportingSource,
    cell: Sequence[CellKey],
    *,
    now: datetime,
    zone: str,
    week_start: str,
) -> ColumnElement[bool]:
    """The records of one cell: each grouping's key, checked, matched as the run groups (422)."""
    groups = _groups(definition, source)
    if len(cell) != len(groups):
        _invalid("cell", "cell_does_not_match")
    parts: list[ColumnElement[bool]] = []
    for index, (group, key) in enumerate(zip(groups, cell, strict=True)):
        expression: Any = key_expression(source, group, now=now, zone=zone, week_start=week_start)
        if key is None:
            parts.append(expression.is_(None))
            continue
        value = _value(source, group, key, week_start)
        if value is None:
            _invalid(f"cell[{index}]", "invalid_cell_key")
        parts.append(expression == value)
    return and_(true(), *parts)
