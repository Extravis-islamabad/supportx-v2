"""A tenant's own notification templates and layout (WP-056 S1; REQ-NTF-011, REQ-NTF-013).

Every event every module registered has its shipped template (labels, one per language) with
no set-up step (REQ-NTF-013 AC1). An admin's save is a row over it for that event and
language, and every save, restore or reset is a numbered version (AC2). A save stores the hash
of the shipped default it was made over, so an upgrade that changes the default marks the edit
"new default available" and never overwrites it (AC3).

A save is refused, naming the problem, when a part reaches beyond the event's offered
variables or uses a construct that could (`domain.template_checks`, REQ-NTF-011 AC2-AC3);
rendering keeps its own sandbox. Values reach a template only through `compose`, which holds
what each recipient may see (lane B, rule 8), so a template can show no field a reader's role
withholds.

A locked event (a security notice) keeps its shipped text: an admin, maybe the attacker, can
neither change nor reset it. Every change is audited by the route and recorded in the outbox.
"""

import hashlib
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, FieldError, NotFound, ValidationFailed
from app.modules.identity_access import Subject
from app.modules.notifications.domain import template_checks
from app.modules.notifications.events import TemplateChanged
from app.modules.notifications.infra.models import (
    NotificationLayout,
    NotificationTemplate,
    NotificationTemplateVersion,
)
from app.shared.events import record_event
from app.shared.labels import LANGUAGES, label
from app.shared.notifications.ports import (
    NotificationEvent,
    RecordSource,
    UnknownRecordTypeError,
    Variable,
    find_event,
    record_sources,
)

PARTS = ("subject", "body", "in_app")
LAYOUT = "layout"  # the TemplateChanged code of the shared header and footer
# The layout surrounds every event's body: only what every message has.
LAYOUT_OFFERED = frozenset({"recipient.name"})


@dataclass(frozen=True)
class TemplateView:
    """One event's template in one language, as it applies now."""

    source: RecordSource
    event: NotificationEvent
    language: str
    texts: Mapping[str, str]  # subject, body, in_app
    version: int  # 0: the shipped default applies
    new_default_available: bool
    updated_at: datetime | None
    updated_by: uuid.UUID | None

    @property
    def variables(self) -> tuple[Variable, ...]:
        """What the picker offers, grouped by object in the editor (REQ-NTF-011)."""
        return (*self.source.variables, *self.event.variables)


@dataclass(frozen=True)
class VersionView:
    """One saved version."""

    number: int
    texts: Mapping[str, str]
    restored_from: int | None
    created_at: datetime
    created_by: uuid.UUID | None


@dataclass(frozen=True)
class LayoutView:
    """The shared header and footer in one language."""

    language: str
    header: str
    footer: str
    version: int  # 0: none saved


def _event(code: str) -> tuple[RecordSource, NotificationEvent]:
    try:
        return find_event(code)
    except (KeyError, UnknownRecordTypeError):
        raise NotFound(code="notification_event_not_found") from None


def _language(language: str) -> str:
    if language not in LANGUAGES:
        raise NotFound(code="notification_language_not_found")
    return language


def shipped(code: str, language: str) -> dict[str, str]:
    """The shipped default texts (labels) of an event in one language."""
    return {part: label(f"notification_template.{code}.{part}", language) for part in PARTS}


def default_hash(code: str, language: str) -> str:
    """Identifies the shipped default: it changes when an upgrade improves it (AC3)."""
    joined = "\x00".join(shipped(code, language)[part] for part in PARTS)
    return hashlib.sha256(joined.encode()).hexdigest()


def offered(source: RecordSource, event: NotificationEvent) -> frozenset[str]:
    """The names a template of this event may read."""
    return frozenset(v.name for v in (*source.variables, *event.variables))


def _locked(event: NotificationEvent) -> None:
    if event.locked:
        raise Conflict(code="notification_template_locked", params={"event_code": event.code})


def _conflict(expected: int, current: int) -> None:
    if expected != current:
        raise Conflict(
            code="version_conflict",
            params={"expected_version": expected, "current_version": current},
        )


def check_texts(texts: Mapping[str, str], names: frozenset[str]) -> list[FieldError]:
    """A save's checks of `texts` (also a preview's draft, WP-056 S2b); none: they may be used."""
    return _problems(texts, names)


def _problems(texts: Mapping[str, str], names: frozenset[str]) -> list[FieldError]:
    """Each part's problems, as field errors on that part (labelled, never a code shown)."""
    return [
        FieldError(
            field=f"body.{part}",
            code=problem.code,
            message_key=f"errors.field.{problem.code}",
            params=dict(problem.params),
        )
        for part, source in texts.items()
        for problem in template_checks.problems(source, names)
    ]


async def _row(
    session: AsyncSession, code: str, language: str, *, lock: bool = False
) -> NotificationTemplate | None:
    query = select(NotificationTemplate).where(
        NotificationTemplate.event_code == code,
        NotificationTemplate.language == language,
        NotificationTemplate.deleted_at.is_(None),
    )
    return await session.scalar(query.with_for_update() if lock else query)


def _view(
    source: RecordSource, event: NotificationEvent, language: str, row: NotificationTemplate | None
) -> TemplateView:
    if row is None or event.locked:
        return TemplateView(
            source,
            event,
            language,
            shipped(event.code, language),
            version=0,
            new_default_available=False,
            updated_at=None,
            updated_by=None,
        )
    return TemplateView(
        source,
        event,
        language,
        {"subject": row.subject, "body": row.body, "in_app": row.in_app},
        row.version,
        row.default_hash != default_hash(event.code, language),
        row.updated_at,
        row.updated_by,
    )


async def templates(session: AsyncSession, language: str) -> list[TemplateView]:
    """Every registered event in one language, by record type, in each module's order."""
    language = _language(language)
    saved = {
        row.event_code: row
        for row in await session.scalars(
            select(NotificationTemplate).where(
                NotificationTemplate.language == language,
                NotificationTemplate.deleted_at.is_(None),
            )
        )
    }
    return [
        _view(source, event, language, saved.get(event.code))
        for source in record_sources()
        for event in source.events
    ]


async def template(session: AsyncSession, code: str, language: str) -> TemplateView:
    """One event's template in one language."""
    source, event = _event(code)
    language = _language(language)
    return _view(source, event, language, await _row(session, code, language))


async def _add_version(  # noqa: PLR0913 - the version's parts, explicit
    session: AsyncSession,
    subject: Subject,
    code: str,
    language: str,
    texts: Mapping[str, str],
    *,
    based_on: str,
    restored_from: int | None = None,
) -> int:
    last = await session.scalar(
        select(func.max(NotificationTemplateVersion.number)).where(
            NotificationTemplateVersion.event_code == code,
            NotificationTemplateVersion.language == language,
        )
    )
    number = (last or 0) + 1
    session.add(
        NotificationTemplateVersion(
            tenant_id=subject.tenant_id,
            event_code=code,
            language=language,
            number=number,
            subject=texts["subject"],
            body=texts["body"],
            in_app=texts["in_app"],
            default_hash=based_on,
            restored_from=restored_from,
            created_by=subject.user_id,
        )
    )
    return number


async def save(  # noqa: PLR0913 - the template, its texts and the version read, explicit
    session: AsyncSession,
    subject: Subject,
    code: str,
    language: str,
    texts: Mapping[str, str],
    *,
    expected_version: int,
    restored_from: int | None = None,
) -> TemplateView:
    """Save an event's template in one language (If-Match: 0 while the shipped one applies).

    It is made over the shipped default as it is now: saving acknowledges a newer default.
    """
    source, event = _event(code)
    language = _language(language)
    _locked(event)
    wanted = {part: texts[part] for part in PARTS}
    if errors := _problems(wanted, offered(source, event)):
        raise ValidationFailed(errors=errors)
    row = await _row(session, code, language, lock=True)
    _conflict(expected_version, 0 if row is None else row.version)
    based_on = default_hash(code, language)
    now = datetime.now(UTC)
    if row is None:
        row = NotificationTemplate(
            tenant_id=subject.tenant_id,
            event_code=code,
            language=language,
            created_by=subject.user_id,
            version=1,
        )
        session.add(row)
    else:
        row.version += 1
    row.subject, row.body, row.in_app = wanted["subject"], wanted["body"], wanted["in_app"]
    row.default_hash = based_on
    row.updated_by, row.updated_at = subject.user_id, now
    await _add_version(
        session, subject, code, language, wanted, based_on=based_on, restored_from=restored_from
    )
    await session.flush()
    change = "saved" if restored_from is None else "restored"
    await record_event(
        session,
        TemplateChanged(event_code=code, language=language, change=change),
        aggregate_id=row.id,
    )
    return _view(source, event, language, row)


async def versions(session: AsyncSession, code: str, language: str) -> list[VersionView]:
    """Every saved version, newest first."""
    _event(code)
    language = _language(language)
    rows = await session.scalars(
        select(NotificationTemplateVersion)
        .where(
            NotificationTemplateVersion.event_code == code,
            NotificationTemplateVersion.language == language,
        )
        .order_by(NotificationTemplateVersion.number.desc())
    )
    return [
        VersionView(
            r.number,
            {"subject": r.subject, "body": r.body, "in_app": r.in_app},
            r.restored_from,
            r.created_at,
            r.created_by,
        )
        for r in rows
    ]


async def restore(  # noqa: PLR0913 - the template, the version to restore and the one read
    session: AsyncSession,
    subject: Subject,
    code: str,
    language: str,
    number: int,
    *,
    expected_version: int,
) -> TemplateView:
    """Make version `number` active again: a new version naming it (AC2; the route audits who)."""
    found = await session.scalar(
        select(NotificationTemplateVersion).where(
            NotificationTemplateVersion.event_code == code,
            NotificationTemplateVersion.language == _language(language),
            NotificationTemplateVersion.number == number,
        )
    )
    if found is None:
        raise NotFound(code="notification_template_version_not_found")
    texts = {"subject": found.subject, "body": found.body, "in_app": found.in_app}
    return await save(
        session,
        subject,
        code,
        language,
        texts,
        expected_version=expected_version,
        restored_from=number,
    )


async def reset(
    session: AsyncSession, subject: Subject, code: str, language: str, *, expected_version: int
) -> TemplateView:
    """Back to the shipped default; the history stays (the edit is soft-deleted)."""
    source, event = _event(code)
    language = _language(language)
    _locked(event)
    row = await _row(session, code, language, lock=True)
    if row is None:
        return _view(source, event, language, None)
    _conflict(expected_version, row.version)
    now = datetime.now(UTC)
    row.deleted_at, row.updated_at, row.updated_by = now, now, subject.user_id
    await session.flush()
    await record_event(
        session,
        TemplateChanged(event_code=code, language=language, change="reset"),
        aggregate_id=row.id,
    )
    return _view(source, event, language, None)


# --- the shared header and footer (REQ-NTF-011 AC4) -------------------------------------------


async def _layout_row(
    session: AsyncSession, language: str, *, lock: bool = False
) -> NotificationLayout | None:
    query = select(NotificationLayout).where(
        NotificationLayout.language == language, NotificationLayout.deleted_at.is_(None)
    )
    return await session.scalar(query.with_for_update() if lock else query)


async def layout(session: AsyncSession, language: str) -> LayoutView:
    """The shared header and footer in one language (empty until saved)."""
    language = _language(language)
    row = await _layout_row(session, language)
    if row is None:
        return LayoutView(language, "", "", 0)
    return LayoutView(language, row.header, row.footer, row.version)


async def save_layout(  # noqa: PLR0913 - the layout's parts and the version read, explicit
    session: AsyncSession,
    subject: Subject,
    language: str,
    header: str,
    footer: str,
    *,
    expected_version: int,
) -> LayoutView:
    """Save the shared header and footer; every e-mail in that language uses them at once."""
    language = _language(language)
    if errors := _problems({"header": header, "footer": footer}, LAYOUT_OFFERED):
        raise ValidationFailed(errors=errors)
    row = await _layout_row(session, language, lock=True)
    _conflict(expected_version, 0 if row is None else row.version)
    if row is None:
        row = NotificationLayout(
            tenant_id=subject.tenant_id, language=language, created_by=subject.user_id, version=1
        )
        session.add(row)
    else:
        row.version += 1
    row.header, row.footer = header, footer
    row.updated_by, row.updated_at = subject.user_id, datetime.now(UTC)
    await session.flush()
    await record_event(
        session,
        TemplateChanged(event_code=LAYOUT, language=language, change="saved"),
        aggregate_id=row.id,
    )
    return LayoutView(language, row.header, row.footer, row.version)


# --- for the engine (lane B: looked up in notify(), once per event and language) -------------


async def texts_for(session: AsyncSession, code: str, language: str) -> dict[str, str] | None:
    """The tenant's texts for `compose` (its parts, header, footer); None: all shipped."""
    _, event = _event(code)
    row = None if event.locked else await _row(session, code, language)
    frame = await _layout_row(session, language)
    texts: dict[str, str] = {}
    if row is not None:
        texts.update({"subject": row.subject, "body": row.body, "in_app": row.in_app})
    if frame is not None:
        texts.update({"header": frame.header, "footer": frame.footer})
    return texts or None


__all__: Sequence[str] = (
    "LAYOUT",
    "PARTS",
    "LayoutView",
    "TemplateView",
    "VersionView",
    "check_texts",
    "default_hash",
    "layout",
    "offered",
    "reset",
    "restore",
    "save",
    "save_layout",
    "shipped",
    "template",
    "templates",
    "texts_for",
    "versions",
)
