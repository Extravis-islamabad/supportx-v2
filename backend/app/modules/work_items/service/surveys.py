"""Survey definitions: what lane C's designer calls (survey engine SV1; ADM-069 to ADM-074).

Agreed with lane C on 2026-11-25 and 2026-11-30 (plans/survey-engine-plan-lane-a.md):

- **A draft edited in place, versions published immutably** (as ADR-049): publishing copies the
  draft into a new numbered version and closes the draft; "edit a published survey" opens a
  draft copied from the published version, refused (409, naming it) when one is already open.
- **The server's rules are the designer's:** `validate` returns the problems without saving, as
  field errors; publishing refuses while any remain.
- **One enabled definition per record type** (409 `survey_definition_conflict`), on publish of an
  enabled one and on enable; `problems` lists it too.
- **Rights:** `surveys.manage` for everything here; results (SV3) need `surveys.view_results`.
- **Live:** every change raises `work_items.survey_definition.changed` (IDs and codes only).
"""

import copy
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authorization import PermissionSpec
from app.core.database import SESSION_TENANT_KEY
from app.core.errors import Conflict, FieldError, NotFound, PermissionDenied, ValidationFailed
from app.modules.identity_access import REPORT_VIEWER, SERVICE_DESK_MANAGER, Subject
from app.modules.work_items.domain import surveys as rules
from app.modules.work_items.events import SurveyDefinitionChanged
from app.modules.work_items.infra.models import (
    SurveyDefinition,
    SurveyVersion,
    WorkItemSurveySettings,
)
from app.shared.db.repository import Repository
from app.shared.events import record_event

MANAGE = "surveys.manage"
VIEW_RESULTS = "surveys.view_results"
PERMISSIONS = (
    PermissionSpec(MANAGE, "incident", defaults=((SERVICE_DESK_MANAGER, "all"),)),
    # Report viewers read results too (REQ-DSH-004: satisfaction on the executive dashboard; the
    # coordinator, 2026-12-04): aggregates only, small groups withheld (D-199), no free text.
    PermissionSpec(
        VIEW_RESULTS,
        "incident",
        defaults=((SERVICE_DESK_MANAGER, "all"), (REPORT_VIEWER, "all")),
    ),
)
NOT_FOUND = "survey_definition_not_found"
CONFLICT = "survey_definition_conflict"
DRAFT_OPEN = "survey_draft_exists"
NOT_PUBLISHED = "survey_not_published"
RETIRED = "survey_retired"
ANONYMITY_LOCKED = "survey_anonymity_locked"

# The parts of a definition the draft holds (the rest are the row's own columns).
_DRAFT_KEYS = ("scale", "questions", "rules", "messages", "low_rating_level")
Change = Literal[
    "created", "updated", "published", "draft_opened", "enabled", "disabled", "retired"
]


class _Repository(Repository[SurveyDefinition]):
    model = SurveyDefinition


def _require(subject: Subject) -> None:
    if not subject.holds(MANAGE):
        raise PermissionDenied(params={"permission": MANAGE, "reason": "no_permission"})


def _errors(found: Sequence[rules.Problem]) -> ValidationFailed:
    return ValidationFailed(
        errors=[
            FieldError(field=f"body.{path}", code=code, message_key=f"errors.field.{code}")
            for path, code in found
        ]
    )


async def _row(session: AsyncSession, definition_id: uuid.UUID) -> SurveyDefinition:
    found: SurveyDefinition | None = await session.scalar(
        select(SurveyDefinition).where(
            SurveyDefinition.id == definition_id, SurveyDefinition.deleted_at.is_(None)
        )
    )
    if found is None:
        raise NotFound(code=NOT_FOUND)
    return found


async def _changed(session: AsyncSession, row: SurveyDefinition, change: Change) -> None:
    await record_event(
        session,
        SurveyDefinitionChanged(definition_id=row.id, change=change, version=row.version),
        aggregate_id=row.id,
        aggregate_version=row.version,
    )


def content(row: SurveyDefinition) -> dict[str, Any]:
    """The draft as the rules read it: its own parts with the row's names, types and anonymity.

    `anonymous` goes into every published version too, so a version always says what its
    respondents were promised (lane C's #654 review).
    """
    draft = dict(row.draft or {})
    return {
        "names": row.names,
        "record_types": list(row.record_types),
        "anonymous": row.anonymous,
        **draft,
    }


async def _lock_enabled_types(session: AsyncSession) -> None:
    """Serialise the one-enabled-per-type check per tenant until the transaction ends.

    Two concurrent enables (or publishes, or type changes) for the same type each passed the
    check before (lane C's #654 review): the second now waits, then sees the first's commit.
    """
    tenant = session.info[SESSION_TENANT_KEY].tenant_id
    key = f"survey_enabled_types:{tenant}"
    await session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(key, 0))))


def _split(given: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """A definition's input as the row's columns and the draft's parts."""
    columns = {k: given[k] for k in ("names", "record_types", "anonymous") if k in given}
    draft = {k: copy.deepcopy(given[k]) for k in _DRAFT_KEYS if k in given}
    return columns, draft


def _shape(given: Mapping[str, Any]) -> None:
    """What a draft must be to be stored at all (incomplete drafts may be saved)."""
    found = rules.texts_problems(given.get("names"), "names", required=True, limit=200)
    types = given.get("record_types")
    if not isinstance(types, list) or any(t not in rules.RECORD_TYPES for t in types):
        found.append(("record_types", "invalid_choice"))
    if "anonymous" in given and not isinstance(given["anonymous"], bool):
        found.append(("anonymous", "invalid_type"))
    if found:
        raise _errors(found)


async def _enabled_overlap(
    session: AsyncSession, row: SurveyDefinition, record_types: Sequence[str]
) -> SurveyDefinition | None:
    """Another enabled definition serving one of these record types, if any."""
    found: SurveyDefinition | None = await session.scalar(
        select(SurveyDefinition)
        .where(
            SurveyDefinition.id != row.id,
            SurveyDefinition.enabled.is_(True),
            SurveyDefinition.deleted_at.is_(None),
            SurveyDefinition.record_types.overlap(list(record_types)),
        )
        .limit(1)
    )
    return found


def _conflict(other: SurveyDefinition) -> Conflict:
    return Conflict(code=CONFLICT, params={"definition_id": str(other.id)})


# --- reading ------------------------------------------------------------------------------------


async def definitions(
    session: AsyncSession,
    subject: Subject,
    *,
    status: str | None = None,
    record_type: str | None = None,
) -> list[SurveyDefinition]:
    """The tenant's definitions, newest first, filtered by status and record type (lane C 3)."""
    _require(subject)
    query = select(SurveyDefinition).where(SurveyDefinition.deleted_at.is_(None))
    if status is not None:
        if status not in rules.STATUSES:
            raise _errors([("query.status", "invalid_choice")])
        query = query.where(SurveyDefinition.status == status)
    if record_type is not None:
        if record_type not in rules.RECORD_TYPES:
            raise _errors([("query.record_type", "invalid_choice")])
        query = query.where(SurveyDefinition.record_types.contains([record_type]))
    return list(await session.scalars(query.order_by(SurveyDefinition.id.desc())))


async def definition(
    session: AsyncSession, subject: Subject, definition_id: uuid.UUID
) -> SurveyDefinition:
    """One definition (surveys.manage)."""
    _require(subject)
    return await _row(session, definition_id)


async def version(
    session: AsyncSession, subject: Subject, definition_id: uuid.UUID, number: int
) -> SurveyVersion:
    """One published version, as its invites were sent."""
    _require(subject)
    await _row(session, definition_id)
    found: SurveyVersion | None = await session.scalar(
        select(SurveyVersion).where(
            SurveyVersion.definition_id == definition_id, SurveyVersion.number == number
        )
    )
    if found is None:
        raise NotFound(code="survey_version_not_found")
    return found


async def problems(
    session: AsyncSession,
    subject: Subject,
    given: Mapping[str, Any],
    *,
    definition_id: uuid.UUID | None = None,
) -> list[rules.Problem]:
    """Everything wrong with a draft, without saving (the designer's inline checks, lane C 1).

    With `definition_id`, the one-enabled-per-type rule is checked against the others too.
    """
    _require(subject)
    found = rules.problems(given)
    if definition_id is not None:
        row = await _row(session, definition_id)
        types = given.get("record_types") or []
        if row.enabled and isinstance(types, list):
            other = await _enabled_overlap(session, row, [t for t in types if isinstance(t, str)])
            if other is not None:
                found.append(("record_types", CONFLICT))
    return found


async def warnings(
    session: AsyncSession, subject: Subject, given: Mapping[str, Any], definition_id: uuid.UUID
) -> list[rules.Problem]:
    """What republishing this draft changes for past answers (lane C's #654 ask 5).

    Scale levels the published version had and the draft drops (their past answers keep their
    code), and questions whose kind changed. Warnings only: nothing here refuses a publish.
    """
    _require(subject)
    row = await _row(session, definition_id)
    if row.published_version is None:
        return []
    published = (await version(session, subject, definition_id, row.published_version)).content
    found: list[rules.Problem] = []
    # Only what was sent is compared: an omitted scale or question list changes nothing
    # (lane C's #654 note 1: a partial body is not a deletion).
    if "scale" in given:
        before = [str(lvl.get("code")) for lvl in published.get("scale") or []]
        after = [str(lvl.get("code")) for lvl in given["scale"] or [] if isinstance(lvl, Mapping)]
        found += [(f"scale.{c}", "level_dropped") for c in rules.dropped_levels(before, after)]
    kinds = {q.get("key"): q.get("kind") for q in published.get("questions") or []}
    for i, q in enumerate(given.get("questions") or []):
        if (
            isinstance(q, Mapping)
            and q.get("key") in kinds
            and kinds[q.get("key")] != q.get("kind")
        ):
            found.append((f"questions[{i}].kind", "kind_changed"))
    return found


async def preview(
    session: AsyncSession,
    subject: Subject,
    definition_id: uuid.UUID,
    *,
    language: str,
    version_number: int | None = None,
) -> dict[str, Any]:
    """The survey as the requester sees it: the draft, or a published version (ADM-074 AC1)."""
    _require(subject)
    if language not in rules.LANGUAGES:
        raise _errors([("query.language", "invalid_choice")])
    row = await _row(session, definition_id)
    if version_number is not None:
        found = await version(session, subject, definition_id, version_number)
        return rules.render(found.content, language)
    if row.draft is None:
        if row.published_version is None:  # pragma: no cover - a new definition has a draft
            raise NotFound(code=NOT_PUBLISHED)
        found = await version(session, subject, definition_id, row.published_version)
        return rules.render(found.content, language)
    return rules.render(content(row), language)


# --- writing ------------------------------------------------------------------------------------


async def create(
    session: AsyncSession, subject: Subject, given: Mapping[str, Any]
) -> SurveyDefinition:
    """A new definition, as a draft (never enabled until published)."""
    _require(subject)
    _shape(given)
    columns, draft = _split(given)
    row = SurveyDefinition(
        tenant_id=session.info[SESSION_TENANT_KEY].tenant_id,
        names=columns["names"],
        record_types=columns["record_types"],
        anonymous=bool(columns.get("anonymous", False)),
        status="draft",
        enabled=False,
        draft=draft,
    )
    made = await _Repository(session).add(row)
    await _changed(session, made, "created")
    return made


async def update(
    session: AsyncSession,
    subject: Subject,
    definition_id: uuid.UUID,
    given: Mapping[str, Any],
    *,
    expected_version: int,
) -> SurveyDefinition:
    """Save the open draft (If-Match: a stale save is a 409 with what changed)."""
    _require(subject)
    row = await _row(session, definition_id)
    if row.status == "retired":
        raise Conflict(code=RETIRED)
    if row.draft is None:
        raise Conflict(code="survey_no_draft", params={"definition_id": str(row.id)})
    _shape({"names": row.names, "record_types": row.record_types, **given})
    columns, draft = _split(given)
    if row.published_version is not None and row.anonymous and columns.get("anonymous") is False:
        # Respondents were promised anonymity: never named afterwards (lane C's #654 review).
        raise Conflict(code=ANONYMITY_LOCKED, params={"definition_id": str(row.id)})
    changes: dict[str, Any] = {**columns, "draft": {**(row.draft or {}), **draft}}
    if row.enabled and "record_types" in columns:
        await _lock_enabled_types(session)
        other = await _enabled_overlap(session, row, columns["record_types"])
        if other is not None:
            raise _conflict(other)
    updated = await _Repository(session).update(
        row.id, expected_version=expected_version, changes=changes
    )
    await _changed(session, updated, "updated")
    return updated


async def publish(
    session: AsyncSession, subject: Subject, definition_id: uuid.UUID, *, expected_version: int
) -> SurveyDefinition:
    """The draft becomes the next immutable version; the draft closes (ADM-070)."""
    _require(subject)
    row = await _row(session, definition_id)
    if row.draft is None:
        raise Conflict(code="survey_no_draft", params={"definition_id": str(row.id)})
    if row.status == "retired":
        raise Conflict(code=RETIRED)
    found = rules.problems(content(row))
    if found:
        raise _errors(found)
    if row.enabled:
        await _lock_enabled_types(session)
        other = await _enabled_overlap(session, row, row.record_types)
        if other is not None:
            raise _conflict(other)
    number = (row.published_version or 0) + 1
    session.add(
        SurveyVersion(
            tenant_id=row.tenant_id,
            definition_id=row.id,
            number=number,
            content=content(row),
        )
    )
    updated = await _Repository(session).update(
        row.id,
        expected_version=expected_version,
        changes={"draft": None, "published_version": number, "status": "published"},
    )
    await _changed(session, updated, "published")
    return updated


async def open_draft(
    session: AsyncSession, subject: Subject, definition_id: uuid.UUID, *, expected_version: int
) -> SurveyDefinition:
    """Edit a published survey: a draft copied from its published version (lane C 2).

    Refused while a draft is already open (409, naming the definition); the published version
    goes on serving new invites until the draft is published.
    """
    _require(subject)
    row = await _row(session, definition_id)
    if row.draft is not None:
        raise Conflict(code=DRAFT_OPEN, params={"definition_id": str(row.id)})
    if row.published_version is None:  # pragma: no cover - only a new definition has neither
        raise Conflict(code=NOT_PUBLISHED)
    published = await version(session, subject, definition_id, row.published_version)
    draft = {k: copy.deepcopy(published.content[k]) for k in _DRAFT_KEYS if k in published.content}
    updated = await _Repository(session).update(
        row.id, expected_version=expected_version, changes={"draft": draft}
    )
    await _changed(session, updated, "draft_opened")
    return updated


async def set_enabled(
    session: AsyncSession,
    subject: Subject,
    definition_id: uuid.UUID,
    *,
    enabled: bool,
    expected_version: int,
) -> SurveyDefinition:
    """Start or stop sending; only a published, not retired definition may be enabled."""
    _require(subject)
    row = await _row(session, definition_id)
    if enabled:
        if row.status == "retired":
            raise Conflict(code=RETIRED)
        if row.published_version is None:
            raise Conflict(code=NOT_PUBLISHED)
        await _lock_enabled_types(session)
        other = await _enabled_overlap(session, row, row.record_types)
        if other is not None:
            raise _conflict(other)
    updated = await _Repository(session).update(
        row.id, expected_version=expected_version, changes={"enabled": enabled}
    )
    await _changed(session, updated, "enabled" if enabled else "disabled")
    return updated


async def retire(
    session: AsyncSession, subject: Subject, definition_id: uuid.UUID, *, expected_version: int
) -> SurveyDefinition:
    """No new invites; open ones stay answerable until they expire (lane C's Q2)."""
    _require(subject)
    row = await _row(session, definition_id)
    updated = await _Repository(session).update(
        row.id,
        expected_version=expected_version,
        changes={"status": "retired", "enabled": False, "retired_at": datetime.now(UTC)},
    )
    await _changed(session, updated, "retired")
    return updated


async def anonymous_min_group(session: AsyncSession) -> int:
    """D-199: the fewest responses an anonymous survey's report group shows (5 until saved).

    Lane C's survey report sources call it; the settings live in `survey_settings`.
    """
    found: int | None = await session.scalar(select(WorkItemSurveySettings.anonymous_min_group))
    return rules.ANONYMOUS_MIN_GROUP_DEFAULT if found is None else int(found)


__all__ = [
    "CONFLICT",
    "DRAFT_OPEN",
    "MANAGE",
    "PERMISSIONS",
    "VIEW_RESULTS",
    "anonymous_min_group",
    "content",
    "create",
    "definition",
    "definitions",
    "open_draft",
    "preview",
    "problems",
    "publish",
    "retire",
    "set_enabled",
    "update",
    "version",
]
