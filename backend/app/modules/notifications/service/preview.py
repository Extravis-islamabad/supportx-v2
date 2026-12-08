"""A template's preview and test e-mail (WP-056 S2b; REQ-NTF-012).

The admin picks a real record by its ID or display ID ("INC-12"). The preview renders the
template as the admin would read it: their own access to the record picks the content (full or
public) and their own values apply, exactly as a real send builds one reader's message
(condition 1, lane B). A record they may not see answers like one that does not exist, so a
display ID never tells whether it exists.

A variable with no value is marked (`MISSING` around its name) so the editor highlights it
(AC3). The draft texts being edited may be previewed before they are saved; they pass the same
checks a save does (condition 2).

A test e-mail goes only to the admin's own address as their account has it, never one from the
request (lane B), marked "Test" in its subject and without the record's reply token (a reply to
a test never threads onto the real record, lane B), through the one mail sender's queue
(`app/shared/mail`), with no in-app entry and no delivery row (condition 3). The route limits it
to a few per admin and audits it.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.modules.identity_access import NotifiablePerson, Subject, notifiable_people
from app.modules.notifications.service import templates as tenant_templates
from app.modules.notifications.service.engine import Message, email_parts, message_for
from app.shared.labels import LANGUAGES, label
from app.shared.mail import MailNotConfigured, MailRefused, OutgoingMail, queue_mail
from app.shared.notifications.ports import (
    PreviewContext,
    RecordAccess,
    RecordContext,
    RecordSource,
    UnknownRecordTypeError,
    find_event,
)

MISSING = "⁤"  # INVISIBLE PLUS: around a missing variable's name, for the editor
RTL = frozenset({"ar", "ur"})
TEST_KIND = "notification_test"


@dataclass(frozen=True)
class Preview:
    """The template rendered against one record, as the admin would read it."""

    display_id: str
    language: str
    direction: str  # "rtl" for Arabic and Urdu (AC1)
    subject: str
    body: str
    in_app: str
    missing: tuple[str, ...]  # variable names with no value on this record (AC3)
    fallback_parts: tuple[str, ...]  # parts that failed and show the shipped text instead


@dataclass(frozen=True)
class _Rendered:
    source: RecordSource
    context: RecordContext
    person: NotifiablePerson
    message: Message


def _event(code: str) -> RecordSource:
    try:
        source, _ = find_event(code)
    except (KeyError, UnknownRecordTypeError):
        raise NotFound(code="notification_event_not_found") from None
    return source


async def _texts(
    session: AsyncSession, code: str, language: str, draft: Mapping[str, str] | None
) -> dict[str, str] | None:
    """The saved texts, with the draft's parts over them once they pass a save's checks."""
    saved = await tenant_templates.texts_for(session, code, language)
    view = await tenant_templates.template(session, code, language)
    if not draft or view.event.locked:
        return saved  # a security notice always shows its shipped text
    names = tenant_templates.offered(view.source, view.event)
    if errors := tenant_templates.check_texts(draft, names):
        raise ValidationFailed(errors=errors)
    return {**(saved or {}), **{part: text for part, text in draft.items() if text}}


async def _render(  # noqa: PLR0913 - the admin, the template and the record, explicit
    session: AsyncSession,
    settings: Settings,
    subject: Subject,
    *,
    code: str,
    language: str,
    record: str,
    draft: Mapping[str, str] | None,
    missing: str | None,
) -> _Rendered:
    if language not in LANGUAGES:
        raise NotFound(code="notification_language_not_found")
    source = _event(code)
    if not isinstance(source, PreviewContext):
        raise NotFound(code="notification_preview_unavailable")
    templates = await _texts(session, code, language, draft)
    context = await source.preview_context(session, record.strip())
    not_found = NotFound(code="notification_record_not_found")
    if context is None:
        raise not_found
    access = await source.access(session, subject.user_id, context.record_id)
    if access is RecordAccess.NONE:
        raise not_found  # the same answer as a record that does not exist (lane B)
    person = (await notifiable_people(session, [subject.user_id])).get(subject.user_id)
    if person is None:
        raise not_found
    message = await message_for(
        session,
        settings,
        source,
        code,
        context,
        user_id=subject.user_id,
        person=person,
        access=access,
        language=language,  # type: ignore[arg-type]  # checked against LANGUAGES above
        templates=templates,
        missing=missing,
    )
    return _Rendered(source, context, person, message)


def _missing_in(*texts: str) -> tuple[str, ...]:
    names: set[str] = set()
    for text in texts:
        names.update(text.split(MISSING)[1::2])
    return tuple(sorted(names))


async def preview(  # noqa: PLR0913 - the admin, the template, the record and the draft
    session: AsyncSession,
    settings: Settings,
    subject: Subject,
    *,
    code: str,
    language: str,
    record: str,
    draft: Mapping[str, str] | None = None,
) -> Preview:
    """The template against `record`, as the admin would read it (REQ-NTF-012 AC1, AC3)."""
    found = await _render(
        session,
        settings,
        subject,
        code=code,
        language=language,
        record=record,
        draft=draft,
        missing=MISSING,
    )
    message = found.message
    return Preview(
        display_id=found.context.display_id,
        language=language,
        direction="rtl" if language in RTL else "ltr",
        subject=message.email.subject,
        body=message.email.body,
        in_app=message.in_app,
        missing=_missing_in(message.email.subject, message.email.body, message.in_app),
        fallback_parts=message.fallback_parts,
    )


async def send_test(  # noqa: PLR0913 - the admin, the template, the record and the draft
    session: AsyncSession,
    settings: Settings,
    subject: Subject,
    *,
    code: str,
    language: str,
    record: str,
    draft: Mapping[str, str] | None = None,
) -> None:
    """One test e-mail of the template to the admin's own address only (REQ-NTF-012 AC2)."""
    found = await _render(
        session,
        settings,
        subject,
        code=code,
        language=language,
        record=record,
        draft=draft,
        missing=None,
    )
    address = found.person.email
    if not address:
        raise Conflict(code="notification_test_no_address")
    title, text, html, sender = await email_parts(
        session, settings, subject.tenant_id, found.message, found.context.display_id, token=False
    )
    marked = f"{label('notification.test_prefix', found.message.language)} {title}"
    try:
        await queue_mail(
            session,
            settings,
            OutgoingMail(
                kind=TEST_KIND,
                to=(address,),
                language=found.message.language,
                subject=marked,
                text=text,
                html=html,
                sender_name=sender,
            ),
        )
    except MailNotConfigured:
        raise Conflict(code="mail_not_configured") from None
    except MailRefused:
        raise Conflict(code="notification_test_refused") from None
