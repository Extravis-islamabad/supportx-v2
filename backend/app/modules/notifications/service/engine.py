"""The notification engine (WP-023; REQ-NTF-001, -003, -008, -009, -010, -014, -016, -020).

One consumer, `notifications__dispatch`, sees every committed domain event (a rolled-back change
never reaches it). For each notification event a record source raises:

1. the tenant's rule (or the shipped default) and its conditions;
2. recipients, resolved now and de-duplicated, without the person who made the change;
3. per person: may they still see the record (and how much of it), are they active, do their
   preferences hold the channel back;
4. per channel: an in-app entry (live on their personal channel), or an e-mail through the one
   mail sender, rendered in their language and zone with the tenant's brand.

Every message gets a delivery row with its state and reason, including those not sent: nothing
is dropped silently. With no outgoing mail set up, e-mails wait (rendered) and in-app entries go
out; the `notifications__mail_waiting` schedule hands the waiting ones over once mail works.
"""

import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from functools import partial
from typing import cast
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from markupsafe import Markup
from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import SESSION_TENANT_KEY, Database
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules.audit import (
    SystemLogCode,
    SystemLogEntryIn,
    SystemLogSeverity,
    record_system_coalesced,
)
from app.modules.identity_access import NotifiablePerson, notifiable_people
from app.modules.notifications.domain.rules import (
    Condition,
    ConditionOperator,
    DeliveryState,
    Preferences,
    Recipient,
    Rule,
    SuppressedReason,
    held_back,
    recipients,
)
from app.modules.notifications.domain.templates import (
    MARK,
    TABLE_COLUMNS_MAX,
    TABLE_ROWS_MAX,
    TABLE_TOTAL_CELLS,
    TABLE_TOTAL_CHARS,
    LocalTable,
    Rendered,
    cut,
    html_body,
    marker,
    render,
    table_html,
    table_text,
)
from app.modules.notifications.events import (
    DeliveryRecorded,
    MailNotSentSummary,
    NotificationCreated,
)
from app.modules.notifications.infra.models import (
    Notification,
    NotificationDelivery,
    NotificationPreference,
    NotificationRule,
)
from app.modules.notifications.service import group_subscriptions, mail_summary
from app.modules.notifications.service import templates as tenant_templates
from app.modules.organization import email_branding, site_defaults, users_in_groups
from app.shared import action_links
from app.shared.action_links import LinkRequest
from app.shared.events import (
    Actor,
    ConsumerSpec,
    EventEnvelope,
    Handler,
    ProcessedEvent,
    record_event,
)
from app.shared.labels import RTL_LANGUAGES, label
from app.shared.labels.dates import day_text
from app.shared.mail import (
    Language,
    MailLink,
    MailNotConfigured,
    MailRefused,
    OutgoingMail,
    links_from_json,
    links_to_json,
    mail_configured,
    queue_mail,
    with_token,
    wrap_html,
)
from app.shared.mail.events import MailStateChanged
from app.shared.notifications.ports import (
    SECRET_PLACEHOLDER,
    SECRET_VARIABLES,
    DeliveryChange,
    LabelRef,
    Localised,
    NotificationChannel,
    NotificationEvent,
    RecipientLinks,
    RecipientVariables,
    RecordAccess,
    RecordContext,
    RecordSource,
    TableValue,
    VariableValue,
    find_event,
    record_source,
    record_sources,
)
from app.shared.tenants import Keep

log = get_logger(__name__)
LANGUAGES: tuple[Language, ...] = ("en", "ar", "ur")
WAITING_BATCH = 200
# An e-mail that waited this long for outgoing mail is never sent late (REQ-INC-060; D-116).
WAITING_DAYS = 7
NOT_SENT_IN_TIME = "not_sent_in_time"
MAIL_NOT_CONFIGURED = MailNotConfigured.code  # a queued e-mail's failure while there is no server
REQUESTER = "requester"  # the recipient kind whose e-mail a reply's delivery state follows


# --- rules and preferences -------------------------------------------------------------------


def rule_of(row: NotificationRule) -> Rule:
    """A saved rule as the domain sees it."""
    return Rule(
        enabled=row.enabled,
        recipients=tuple(row.recipients),
        channels=tuple(NotificationChannel(c) for c in row.channels),
        user_ids=tuple(row.user_ids),
        group_ids=tuple(row.group_ids),
        conditions=tuple(
            Condition(
                str(c["field"]),
                ConditionOperator(str(c["operator"])),
                tuple(str(v) for v in c["values"]),  # type: ignore[attr-defined]  # JSON list
            )
            for c in row.conditions
        ),
        notify_actor=row.notify_actor,
    )


async def rule_for(session: AsyncSession, event: NotificationEvent) -> Rule:
    """The tenant's rule for the event, else its shipped default (no set-up step).

    A locked event always uses its default, even over a rule saved before it was locked.
    """
    if event.locked:
        return Rule.from_default(event.default)
    row = await session.scalar(
        select(NotificationRule).where(
            NotificationRule.event_code == event.code, NotificationRule.deleted_at.is_(None)
        )
    )
    return Rule.from_default(event.default) if row is None else rule_of(row)


async def preferences_of(
    session: AsyncSession, user_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, Preferences]:
    """Each person's preferences; people with no row have the defaults."""
    rows = await session.scalars(
        select(NotificationPreference).where(NotificationPreference.user_id.in_(list(user_ids)))
    )
    return {
        row.user_id: Preferences(
            off=frozenset((str(c), NotificationChannel(str(ch))) for c, ch in row.off),
            do_not_disturb=row.do_not_disturb,
        )
        for row in rows
    }


async def _group_members(
    session: AsyncSession, group_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, frozenset[uuid.UUID]]:
    members: dict[uuid.UUID, frozenset[uuid.UUID]] = {}
    for group in group_ids:
        members[group] = frozenset(await session.scalars(users_in_groups(frozenset({group}))))
    return members


# --- rendering -------------------------------------------------------------------------------


def _zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name) if name else ZoneInfo("UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _label_of(value: LabelRef, language: Language) -> str:
    """A label value; its count picks the plural form ("1 day", "3 أيام")."""
    if value.count is None:
        return label(value.key, language)
    return label(value.key, language, count=value.count)


def localise(  # noqa: PLR0911 - one return per kind of value
    value: VariableValue, language: Language, zone: ZoneInfo, date_format: str | None = None
) -> str | None:
    """A variable's value as the recipient reads it (a table: one line, "3 rows").

    `date_format`: how a calendar day is written, the reader's own numeric form; None writes it
    out ("28 Dec 2026", D-155). A day is never moved by `zone`; an instant always is.
    """
    if value is None:
        return None
    if isinstance(value, TableValue):
        return label("notification.table_rows", language, count=len(value.rows))
    if isinstance(value, LabelRef):
        return _label_of(value, language)
    if isinstance(value, Localised):
        own = value.texts.get(language)
        if own:
            return own
        if value.fallback is not None:
            return label(value.fallback, language)
        return value.texts.get("en")
    if isinstance(value, datetime):  # before `date`: a datetime is a date too
        return value.astimezone(zone).strftime("%Y-%m-%d %H:%M")
    if isinstance(value, date):
        return day_text(value, language, date_format)
    return str(value)


def _no_marks(text: str | None) -> str | None:
    """A value without the table marker's separator, so no value can pose as a table's place."""
    return None if text is None else text.replace(MARK, "")


def _cell(value: object, language: Language) -> str:
    """One cell's text in the recipient's language, cut to the cell limit; never a raw code."""
    if value is None:
        return ""
    if isinstance(value, LabelRef):
        return cut(_label_of(value, language))
    if isinstance(value, Localised):
        own = value.texts.get(language) or value.texts.get("en")
        return cut(own or (label(value.fallback, language) if value.fallback else ""))
    return cut(str(value))


@dataclass
class _Budget:
    """What one table variable may still add, across its inner tables too (lane B's #S2 review)."""

    cells: int = TABLE_TOTAL_CELLS
    chars: int = TABLE_TOTAL_CHARS


def local_table(value: TableValue, language: Language, budget: _Budget | None = None) -> LocalTable:
    """A table variable in one language, capped.

    Per table: 50 rows, 20 columns, 500 characters a cell. Across the whole variable, inner
    tables included: 1,000 cells and 100,000 characters. Rows past either cap are left out and
    said in words ("and N more rows"); a short row is padded, so a bad source never fails a send.
    """
    budget = budget if budget is not None else _Budget()
    columns = value.columns[:TABLE_COLUMNS_MAX]
    headers = tuple(_cell(c, language) for c in columns)
    budget.cells -= len(headers)
    budget.chars -= sum(len(h) for h in headers)
    rows: list[tuple[str | LocalTable, ...]] = []
    for row in value.rows[:TABLE_ROWS_MAX]:
        padded = (tuple(row) + ("",) * len(columns))[: len(columns)]
        texts = [None if isinstance(c, TableValue) else _cell(c, language) for c in padded]
        cost = sum(len(x) for x in texts if x is not None)
        if budget.cells < len(columns) or budget.chars < cost:
            break
        budget.cells -= len(columns)
        budget.chars -= cost
        rows.append(
            tuple(
                local_table(c, language, budget) if isinstance(c, TableValue) else (x or "")
                for c, x in zip(padded, texts, strict=True)
            )
        )
    more = len(value.rows) - len(rows)
    return LocalTable(
        headers=headers,
        rows=tuple(rows),
        more_rows=more,
        more_text=label("notification.table_more_rows", language, count=more) if more else "",
    )


def _template(code: str, part: str, language: Language) -> str:
    # The shipped defaults are labels (en, ar, ur); their {{ variables }} are Jinja2's.
    return label(f"notification_template.{code}.{part}", language)


@dataclass(frozen=True)
class Message:
    """One rendered notification for one person."""

    language: Language
    in_app: str
    email: Rendered
    link: str  # absolute, for e-mail
    path: str  # the app's own path, for the centre (console for FULL, portal otherwise)
    # WP-047b S2b: the tables in the e-mail body, by marker (laid out only for e-mail).
    tables: Mapping[str, LocalTable] = field(default_factory=dict)
    # WP-056 S1 (lane B's #835 review): the tenant's parts that failed to render and were sent
    # as shipped instead ("in_app", "email"); the caller logs them to the system log.
    fallback_parts: tuple[str, ...] = ()


def _render_or_shipped(
    own_texts: tuple[str, str],
    shipped: tuple[str, str],
    values: Mapping[str, object],
    *,
    own: bool,
) -> tuple[Rendered, bool]:
    """The tenant's texts rendered, or the shipped ones if they fail (lane B's #835 review).

    A tenant template that fails at render (a sandbox refusal, a bad type) never loses the
    message: the shipped template goes instead, and True says so. The shipped one failing is a
    product bug and raises as before.
    """
    try:
        return render(*own_texts, values), False
    except Exception:
        if not own:
            raise
        return render(*shipped, values), True


COALESCE_WINDOW = timedelta(minutes=10)
_TOLD = (DeliveryState.QUEUED.value, DeliveryState.WAITING.value, DeliveryState.SENT.value)


async def _told_recently(
    session: AsyncSession,
    code: str,
    record_id: uuid.UUID,
    user_id: uuid.UUID,
    channel: NotificationChannel,
) -> bool:
    """A group update this person was told of a moment ago (WP-056 S2c, lane B's notes).

    Only "updated in group" events: ten quick edits send one message, not ten, to the audience.
    """
    if not code.endswith(".updated_in_group"):
        return False
    found = await session.scalar(
        select(NotificationDelivery.id)
        .where(
            NotificationDelivery.event_code == code,
            NotificationDelivery.record_id == record_id,
            NotificationDelivery.user_id == user_id,
            NotificationDelivery.channel == channel.value,
            NotificationDelivery.state.in_(_TOLD),
            NotificationDelivery.created_at > datetime.now(UTC) - COALESCE_WINDOW,
        )
        .limit(1)
    )
    return found is not None


def _with_subscribers(
    people: list[Recipient], subscribed: list[Recipient], left_out: uuid.UUID | None
) -> list[Recipient]:
    """The rule's people plus a group's subscribers, once each, never the actor (REQ-NTF-009)."""
    reached = {p.user_id: p for p in people}
    for extra in subscribed:
        if extra.user_id == left_out:
            continue
        known = reached.get(extra.user_id)
        reasons = (*known.reasons, *extra.reasons) if known is not None else extra.reasons
        reached[extra.user_id] = Recipient(extra.user_id, reasons)
    return list(reached.values())


def _mark_missing(values: dict[str, str | None], offered: frozenset[str], mark: str | None) -> None:
    """A preview's empty values, as `mark + name + mark` (REQ-NTF-012 AC3); None: a real send."""
    if mark is None:
        return
    for name, value in values.items():  # a value holding the mark would shift the split (lane C)
        if value is not None and mark in value:
            values[name] = value.replace(mark, "")
    for name in offered:
        if values.get(name) in (None, ""):
            values[name] = f"{mark}{name}{mark}"


def _own_day_form(
    values: dict[str, str | None],
    chosen: Mapping[str, VariableValue],
    language: Language,
    zone: ZoneInfo,
    date_format: str | None,
) -> dict[str, str | None]:
    """`values` with each calendar day in the reader's own numeric form, for their in-app text.

    D-155: a numeric form the person picked shows on their own screens only; the e-mail is
    shared and keeps the written-out day. None: they picked none, `values` as they are.
    """
    if date_format is None:
        return values
    return values | {
        name: _no_marks(localise(value, language, zone, date_format))
        for name, value in chosen.items()
        if isinstance(value, date) and not isinstance(value, datetime)
    }


def compose(  # noqa: PLR0913 - the event, the record, the person and their reading of it
    code: str,
    *,
    context: RecordContext,
    access: RecordAccess,
    person: NotifiablePerson,
    language: Language,
    zone: ZoneInfo,
    origin: Callable[[RecordAccess], str],
    offered: frozenset[str] = frozenset(),
    email_links: Mapping[str, str] | None = None,
    own: Mapping[str, VariableValue] | None = None,
    templates: Mapping[str, str] | None = None,
    missing: str | None = None,
) -> Message:
    """The message in the person's language, from the content they may see (REQ-NTF-010).

    `missing` (template previews only, WP-056 S2b, REQ-NTF-012 AC3): an offered variable with
    no value for this reader renders as `missing + name + missing`, so the editor can highlight
    it; a real send leaves it None and the value renders empty, as before.

    `templates`: the tenant's own texts for this event and language ("subject", "body",
    "in_app"; WP-056 S1, REQ-NTF-011), each over the shipped label, and its shared "header" and
    "footer" around the e-mail body (AC4). None: the shipped labels, exactly as before. They
    render through the same sandbox and reach only `values`, which hold what this reader may
    see (the save refused any name the event does not offer).

    Calendar days (`date` values) are written out in the e-mail, as everything shared is
    (D-155); the in-app text, on the reader's own screen, uses the numeric form they picked.

    `email_links`: where the recipient's own one-time links go in the e-mail (markers: the mail
    sender makes the links at send, D-132), never in the in-app text; elsewhere a placeholder.
    `own`: this recipient's own values over the context's (the source's RecipientVariables).
    """
    chosen = context.variables if access is RecordAccess.FULL else context.public_variables
    chosen = {**chosen, **(own or {})}
    # Every offered variable exists, empty when this reader may not see it or it has no value.
    values: dict[str, str | None] = dict.fromkeys(offered)
    values.update(
        {name: _no_marks(localise(value, language, zone)) for name, value in chosen.items()}
    )
    base = origin(access)
    if access is RecordAccess.FULL:
        link = base + context.link.lstrip("/")
    elif context.public_link is not None:  # the record in the portal (REQ-PRT-024 AC2)
        link = base + context.public_link.lstrip("/")
    else:
        link = base
    values["record.link"] = link
    values["recipient.name"] = person.name
    for name in SECRET_VARIABLES & offered:
        values[name] = SECRET_PLACEHOLDER
    _mark_missing(values, offered, missing)
    in_app_values = _own_day_form(values, chosen, language, zone, person.date_format)
    own_texts = templates or {}

    def text(part: str) -> str:
        return own_texts.get(part) or _template(code, part, language)

    fallback: list[str] = []
    in_app_text, failed = _render_or_shipped(
        (text("in_app"), ""),
        (_template(code, "in_app", language), ""),
        in_app_values,
        own=bool(own_texts.get("in_app")),
    )
    in_app = in_app_text.subject
    fallback += ["in_app"] if failed else []
    secrets = dict(email_links or {})
    # A table variable goes into the e-mail body as a marker the mail lays out (`_email`);
    # the subject and the in-app text keep its one line ("3 rows").
    tables: dict[str, LocalTable] = {}
    marked: dict[str, str | None] = {}
    for name, value in chosen.items():
        if isinstance(value, TableValue):
            spot = marker(len(tables))
            tables[spot] = local_table(value, language)
            marked[name] = spot
    body = text("body")
    header, footer = own_texts.get("header", ""), own_texts.get("footer", "")
    if header or footer:
        body = "\n\n".join(part for part in (header, body, footer) if part)
    email, failed = _render_or_shipped(
        (text("subject"), body),
        (_template(code, "subject", language), _template(code, "body", language)),
        {**values, **secrets, **marked},
        own=any(own_texts.get(part) for part in ("subject", "body", "header", "footer")),
    )
    fallback += ["email"] if failed else []
    if tables:
        subject = email.subject
        for spot, table in tables.items():
            subject = subject.replace(
                spot, label("notification.table_rows", language, count=len(table.rows))
            )
        email = Rendered(subject, email.body)
    # The in-app centre opens the same place: the console path for FULL readers, else the
    # portal's (lane B review, #178).
    path = context.link if access is RecordAccess.FULL else context.public_link or "/"
    return Message(language, in_app, email, link, path, tables, tuple(fallback))


# --- delivery --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Target:
    """One notification event for one person: what every delivery row of it shares."""

    envelope: EventEnvelope
    code: str
    source: RecordSource
    context: RecordContext
    recipient: Recipient


async def _record(  # noqa: PLR0913 - one delivery row, explicit
    session: AsyncSession,
    target: Target,
    channel: NotificationChannel,
    state: DeliveryState,
    *,
    reason: str | None = None,
    language: str | None = None,
    notification_id: uuid.UUID | None = None,
    mail_id: uuid.UUID | None = None,
    waiting: Rendered | None = None,
    html: str | None = None,
    links: tuple[MailLink, ...] = (),
) -> NotificationDelivery:
    envelope, code, source, context, recipient = (
        target.envelope,
        target.code,
        target.source,
        target.context,
        target.recipient,
    )
    delivery = NotificationDelivery(
        tenant_id=envelope.tenant_id,
        event_id=envelope.event_id,
        event_code=code,
        record_type=source.record_type,
        record_id=context.record_id,
        display_id=context.display_id,
        user_id=recipient.user_id,
        reasons=list(recipient.reasons),
        channel=channel.value,
        state=state.value,
        reason=reason,
        language=language,
        notification_id=notification_id,
        mail_id=mail_id,
        entry_id=context.entry_id if channel is NotificationChannel.EMAIL else None,
        subject=waiting.subject if waiting else None,
        text_body=waiting.body if waiting else None,
        html_body=html if waiting else None,
        links=links_to_json(links) if waiting else None,
    )
    session.add(delivery)
    await session.flush()
    if delivery.entry_id is not None and REQUESTER in recipient.reasons:
        moved = _entry_state(state, reason)
        if moved is not None:
            await entry_changed(
                session, source, delivery, state=moved[0], reason=moved[1], at=datetime.now(UTC)
            )
    await record_event(
        session,
        DeliveryRecorded(
            delivery_id=delivery.id,
            record_type=source.record_type,
            record_id=context.record_id,
            channel=channel.value,
            state=state.value,
        ),
        aggregate_id=delivery.id,
        actor=Actor.system("notifications"),
        causation_id=envelope.event_id,
    )
    return delivery


def _text_with_link(message: Message, open_text: str) -> str:
    body = message.email.body
    for spot, table in message.tables.items():  # WP-047b S2b: "Column: value" lines
        body = body.replace(spot, table_text(table))
    return f"{body}\n\n{open_text}: {message.link}"


def _inline_tables(message: Message) -> str:
    """The body for HTML: a table marker inside other text becomes its one line ("3 rows")."""
    body = message.email.body
    for spot, table in message.tables.items():
        lines = body.split("\n\n")
        words = label("notification.table_rows", message.language, count=len(table.rows))
        body = "\n\n".join(p if p.strip() == spot else p.replace(spot, words) for p in lines)
    return body


def _html_tables(message: Message) -> dict[str, Markup]:
    direction = "rtl" if message.language in RTL_LANGUAGES else "ltr"
    return {spot: table_html(t, direction=direction) for spot, t in message.tables.items()}


async def email_parts(  # noqa: PLR0913 - the message, its record and whether it threads
    session: AsyncSession,
    settings: Settings,
    tenant: uuid.UUID,
    message: Message,
    display_id: str,
    *,
    token: bool = True,
) -> tuple[str, str, str, str]:
    """(subject with the record's token, plain text with the link, branded HTML, sender name).

    What `_email` sends; also the body of a template's test e-mail (WP-056 S2b), which goes
    with `token=False`: a reply to a test must never thread onto the real record (lane B).
    """
    subject = with_token(message.email.subject, display_id) if token else message.email.subject
    brand = await email_branding(session, settings, tenant, message.language)
    open_text = label("notification.open_record", message.language, id=display_id)
    content = html_body(
        _inline_tables(message),
        link=message.link,
        link_text=open_text,
        colour=brand.primary_colour,
        tables=_html_tables(message),
    )
    html = wrap_html(content, brand=brand, language=message.language, title=subject)
    return subject, _text_with_link(message, open_text), html, brand.product_name


async def _email(  # noqa: PLR0913, PLR0917 - the delivery, its message and its links, explicit
    session: AsyncSession,
    settings: Settings,
    target: Target,
    person: NotifiablePerson,
    message: Message,
    links: tuple[MailLink, ...] = (),
) -> None:
    tenant, context, code = target.envelope.tenant_id, target.context, target.code
    # The record's token in the subject: a reply finds its record (REQ-NTF-002, WP-024).
    subject, plain, html, sender_name = await email_parts(
        session, settings, tenant, message, context.display_id
    )
    common = (session, target, NotificationChannel.EMAIL)
    if not mail_configured(settings):
        waiting = Rendered(subject, plain)
        await _record(
            *common,
            DeliveryState.WAITING,
            language=message.language,
            waiting=waiting,
            html=html,
            links=links,
        )
        return
    if person.email is None:  # checked by the caller; kept for the type checker
        return
    try:
        mail_id = await queue_mail(
            session,
            settings,
            OutgoingMail(
                kind="notification",
                to=(person.email,),
                language=message.language,
                subject=subject,
                text=plain,
                html=html,
                sender_name=sender_name,
                links=links,
            ),
        )
    except MailRefused as refused:
        log.warning("notification_mail_refused", code=refused.code, event_code=code)
        await _log_refused(session, refused)
        await _record(*common, DeliveryState.SUPPRESSED, reason=SuppressedReason.MAIL_REFUSED)
        return
    await _record(*common, DeliveryState.QUEUED, language=message.language, mail_id=mail_id)


async def _log_refused(session: AsyncSession, refused: MailRefused) -> None:
    """The system log hears of a refused e-mail once per reason per hour (lane A (1), REQ-AUD-016).

    The refusal's code only: never the address, subject or text (lane A (2)). A savepoint that
    never raises, so the delivery goes on exactly as before (lane A (3)).
    """
    await record_system_coalesced(
        session,
        SystemLogEntryIn(
            module="notifications",
            code=SystemLogCode.NOTIFICATION_MAIL_REFUSED,
            severity=SystemLogSeverity.WARNING,
            params={"reason": refused.code},
        ),
    )


async def _template_failed(session: AsyncSession, code: str, parts: Sequence[str]) -> None:
    """A tenant's template failed at render and the shipped one went instead (lane B, #835).

    Codes only, never the text or a value; coalesced, and it never raises.
    """
    for part in parts:
        await record_system_coalesced(
            session,
            SystemLogEntryIn(
                module="notifications",
                code=SystemLogCode.NOTIFICATION_TEMPLATE_FAILED,
                severity=SystemLogSeverity.WARNING,
                params={"event_code": code, "part": part},
            ),
        )


def _entry_state(state: DeliveryState, reason: str | None) -> tuple[str, str | None] | None:
    """The reply's delivery state for a requester e-mail's first state (None: no change)."""
    if state is DeliveryState.WAITING:
        return "waiting", "mail_not_configured"
    if state is DeliveryState.QUEUED:
        return "queued", None
    if state is DeliveryState.SUPPRESSED:
        known = {SuppressedReason.NO_ADDRESS.value, SuppressedReason.MAIL_REFUSED.value}
        return "failed", reason if reason in known else "not_notified"
    return None


async def entry_changed(  # noqa: PLR0913 - the change, explicit
    session: AsyncSession,
    source: RecordSource,
    delivery: NotificationDelivery,
    *,
    state: str,
    reason: str | None,
    at: datetime,
) -> None:
    """Tell the record's module how the e-mail carrying one of its entries went (REQ-INC-059)."""
    if delivery.entry_id is None:
        return
    await _move_entry(
        session, source, delivery.record_id, delivery.entry_id, state=state, reason=reason, at=at
    )


async def _move_entry(  # noqa: PLR0913 - the change, explicit
    session: AsyncSession,
    source: RecordSource,
    record_id: uuid.UUID,
    entry_id: uuid.UUID,
    *,
    state: str,
    reason: str | None,
    at: datetime,
) -> None:
    hook = getattr(source, "delivery_changed", None)
    if hook is None:
        return
    await cast("DeliveryChange", source).delivery_changed(
        session, record_id=record_id, entry_id=entry_id, state=state, reason=reason, at=at
    )


async def _settle_untold(
    session: AsyncSession,
    source: RecordSource,
    envelope: EventEnvelope,
    carried: set[tuple[uuid.UUID, uuid.UUID]],
) -> None:
    """An entry no requester e-mail was made for fails as `not_notified` (QA 2026-11-04 #2).

    The record's module saved the reply as queued (or waiting) for the e-mail this event makes.
    When the rule makes none for the requester (switched off, no e-mail channel, the requester
    not among its recipients), nothing would ever move it on: it showed "Sending" for ever. The
    source ignores entries that are not outbound replies (notes, received ones, sent ones).
    """
    for record_id, entry_id in carried:
        rows = await session.scalars(
            select(NotificationDelivery.reasons).where(
                NotificationDelivery.event_id == envelope.event_id,
                NotificationDelivery.entry_id == entry_id,
                NotificationDelivery.channel == NotificationChannel.EMAIL.value,
            )
        )
        if any(REQUESTER in reasons for reasons in rows):
            continue
        await _move_entry(
            session,
            source,
            record_id,
            entry_id,
            state="failed",
            reason="not_notified",
            at=envelope.occurred_at,  # when the reply was made (lane A's #359 review)
        )


async def mail_changed(session: AsyncSession, envelope: EventEnvelope) -> int:
    """A send attempt ended: the delivery log and the carried entry follow; how many rows."""
    payload = envelope.payload
    mail_id = uuid.UUID(str(payload["mail_id"]))
    state, failure = str(payload["state"]), payload.get("failure")
    at = datetime.fromisoformat(str(payload["at"]))
    rows = list(
        await session.scalars(
            select(NotificationDelivery).where(NotificationDelivery.mail_id == mail_id)
        )
    )
    for row in rows:
        if state == "sent":
            row.state, row.reason = DeliveryState.SENT.value, None
        elif state == "failed":
            row.state, row.reason = DeliveryState.FAILED.value, str(failure or "gave_up")
        row.updated_at = datetime.now(UTC)
        if row.entry_id is not None and REQUESTER in row.reasons:
            # Tried again once mail is set up (the sender has no server): the reply waits for
            # it, as one saved while mail was not set up does (QA 2026-11-04 #2).
            entry_state = "waiting" if failure == MAIL_NOT_CONFIGURED else state
            await entry_changed(
                session,
                record_source(row.record_type),
                row,
                state=entry_state,
                reason=None if state == "sent" else str(failure or "gave_up"),
                at=at,
            )
    return len(rows)


async def _in_app(session: AsyncSession, target: Target, message: Message) -> None:
    envelope, code, context, recipient = (
        target.envelope,
        target.code,
        target.context,
        target.recipient,
    )
    entry = Notification(
        tenant_id=envelope.tenant_id,
        user_id=recipient.user_id,
        event_code=code,
        record_type=target.source.record_type,
        record_id=context.record_id,
        display_id=context.display_id,
        title=message.in_app[:300],
        link=message.path,
        urgent=context.urgent,
    )
    session.add(entry)
    await session.flush()
    await record_event(
        session,
        NotificationCreated(
            notification_id=entry.id, user_id=recipient.user_id, urgent=context.urgent
        ),
        aggregate_id=entry.id,
        actor=Actor.system("notifications"),
        causation_id=envelope.event_id,
    )
    await _record(
        session,
        target,
        NotificationChannel.IN_APP,
        DeliveryState.SENT,
        language=message.language,
        notification_id=entry.id,
    )


async def _email_once(  # noqa: PLR0913, PLR0917 - the delivery and how to write it, explicit
    session: AsyncSession,
    settings: Settings,
    target: Target,
    person: NotifiablePerson,
    message: Message,
    writer: Callable[..., Message],
    portal: str,
    tenant_slug: str,
) -> None:
    """The e-mail, once per event and person, with that person's own links (D-132).

    The source names the links (who, what, on which object); the body gets a marker where each
    goes and the mail sender makes the token at send, so no stored body holds one. Every link
    opens the portal's public page (`portal`), which asks for sign-in when the tenant wants it.
    """
    if await _emailed_before(session, target):
        return  # a redelivered event: no second e-mail, no second live link
    requests = await _recipient_links(
        session, target.source, target.envelope, target.recipient.user_id
    )
    if not requests:
        await _email(session, settings, target, person, message)
        return
    spots = {name: action_links.marker(name) for name in requests}
    links = tuple(
        MailLink(name=name, prefix=portal + action_links.public_page(tenant_slug), request=request)
        for name, request in requests.items()
    )
    await _email(session, settings, target, person, writer(email_links=spots), links)


async def _emailed_before(session: AsyncSession, target: Target) -> bool:
    """Whether this event's e-mail to this person already has a delivery row (lane B)."""
    found = await session.scalar(
        select(NotificationDelivery.id)
        .where(
            NotificationDelivery.event_id == target.envelope.event_id,
            NotificationDelivery.event_code == target.code,
            NotificationDelivery.user_id == target.recipient.user_id,
            NotificationDelivery.channel == NotificationChannel.EMAIL.value,
        )
        .limit(1)
    )
    return found is not None


async def _recipient_variables(
    session: AsyncSession,
    source: RecordSource,
    context: RecordContext,
    user_id: uuid.UUID,
    access: RecordAccess,
) -> Mapping[str, VariableValue]:
    """The values this person reads differently, if the source has any."""
    if not isinstance(source, RecipientVariables):
        return {}
    return await source.recipient_variables(session, context, user_id, access)


async def _recipient_links(
    session: AsyncSession, source: RecordSource, envelope: EventEnvelope, user_id: uuid.UUID
) -> Mapping[str, LinkRequest]:
    """The one-time links the source wants in this person's e-mail, if any."""
    if not isinstance(source, RecipientLinks):
        return {}
    links = await source.recipient_links(session, envelope, user_id, NotificationChannel.EMAIL)
    unknown = set(links) - SECRET_VARIABLES
    if unknown:  # a programming error: a link that is not marked secret would leak
        msg = f"recipient links must be secret variables: {sorted(unknown)}"
        raise ValueError(msg)
    return links


def _actor_id(envelope: EventEnvelope) -> uuid.UUID | None:
    if envelope.actor.type != "user":
        return None
    try:
        return uuid.UUID(envelope.actor.id)
    except ValueError:
        return None


def _language(person: NotifiablePerson, site: str | None) -> Language:
    if person.language is not None:
        return person.language
    return site if site in LANGUAGES else "en"


async def notify(  # noqa: C901, PLR0912, PLR0913, PLR0915 - the pipeline of one event, in order
    session: AsyncSession,
    settings: Settings,
    source: RecordSource,
    code: str,
    envelope: EventEnvelope,
    *,
    carried: set[tuple[uuid.UUID, uuid.UUID]] | None = None,
) -> int:
    """Send one notification event to everyone its rule reaches; how many deliveries.

    `carried` collects (record, entry) of the entries this event's e-mails carry, for
    `_settle_untold`.
    """
    context = await source.context(session, code, envelope)
    if context is None:
        return 0
    if carried is not None and context.entry_id is not None:
        carried.add((context.record_id, context.entry_id))
    code = context.event_code or code
    _, event = find_event(code)
    rule = await rule_for(session, event)
    actor = _actor_id(envelope)
    people = (
        recipients(rule, context.relatives, await _group_members(session, rule.group_ids), actor)
        if rule.applies(context.conditions)
        else []
    )
    # WP-056 S2c (REQ-NTF-026): the record's group's own subscribers, with no other setting
    # (AC1); only a tenant rule saved as off stops them (AC2).
    subscribed = await group_subscriptions.subscribers(session, context, code)
    if subscribed and not await group_subscriptions.turned_off(session, code):
        people = _with_subscribers(people, subscribed, None if rule.notify_actor else actor)
    if not people:
        return 0
    ids = [p.user_id for p in people]
    details = await notifiable_people(session, ids)
    preferences = await preferences_of(session, ids)
    defaults = await site_defaults(session)
    brand_urls: dict[str, tuple[str, str]] = {}
    slug = ""

    async def origin_for(language: Language) -> Callable[[RecordAccess], str]:
        nonlocal slug
        if language not in brand_urls:
            brand = await email_branding(session, settings, envelope.tenant_id, language)
            brand_urls[language] = (brand.console_url, brand.portal_url)
            slug = brand.tenant_slug
        console, portal = brand_urls[language]
        return lambda access: console if access is RecordAccess.FULL else portal

    # WP-056 S1 (lane B): the tenant's own texts, looked up once per language for this event.
    own_texts: dict[str, dict[str, str] | None] = {}

    async def texts_of(language: Language) -> dict[str, str] | None:
        if language not in own_texts:
            own_texts[language] = await tenant_templates.texts_for(session, code, language)
        return own_texts[language]

    count = 0
    for recipient in people:
        person = details.get(recipient.user_id)
        access = (
            RecordAccess.NONE
            if person is None
            else await source.access(session, recipient.user_id, context.record_id)
        )
        message: Message | None = None
        target = Target(envelope, code, source, context, recipient)
        for channel in rule.channels:
            count += 1
            common = (session, target, channel)
            if person is None:
                await _record(*common, DeliveryState.SUPPRESSED, reason=SuppressedReason.NO_ADDRESS)
                continue
            if access is RecordAccess.NONE or (access is RecordAccess.PUBLIC and not event.public):
                await _record(*common, DeliveryState.SUPPRESSED, reason=SuppressedReason.NO_ACCESS)
                continue
            held = held_back(
                preferences.get(recipient.user_id, Preferences()),
                category=event.category.value,
                channel=channel,
                required=event.required,
                urgent=context.urgent,
            )
            if held is not None:
                await _record(*common, DeliveryState.SUPPRESSED, reason=held)
                continue
            if await _told_recently(session, code, context.record_id, recipient.user_id, channel):
                await _record(*common, DeliveryState.SUPPRESSED, reason=SuppressedReason.COALESCED)
                continue
            if channel is NotificationChannel.EMAIL and not person.email:
                await _record(*common, DeliveryState.SUPPRESSED, reason=SuppressedReason.NO_ADDRESS)
                continue
            language = _language(person, defaults.language)
            writer = partial(
                compose,
                code,
                context=context,
                access=access,
                person=person,
                language=language,
                zone=_zone(person.time_zone or defaults.time_zone),
                origin=await origin_for(language),
                offered=frozenset(v.name for v in (*source.variables, *event.variables)),
                own=await _recipient_variables(session, source, context, recipient.user_id, access),
                templates=await texts_of(language),
            )
            message = message or writer()
            await _template_failed(session, code, message.fallback_parts)
            if channel is NotificationChannel.IN_APP:
                await _in_app(session, target, message)
            else:
                portal = (await origin_for(language))(RecordAccess.PUBLIC)
                await _email_once(session, settings, target, person, message, writer, portal, slug)
    return count


async def dispatch(session: AsyncSession, settings: Settings, envelope: EventEnvelope) -> int:
    """Every notification a committed domain event raises; how many deliveries."""
    if envelope.event_type == MailStateChanged.event_type:
        await mail_changed(session, envelope)
        return 0
    total = 0
    for source in record_sources():
        if envelope.event_type in source.event_types:
            carried: set[tuple[uuid.UUID, uuid.UUID]] = set()
            for code in source.events_for(envelope):
                total += await notify(session, settings, source, code, envelope, carried=carried)
            await _settle_untold(session, source, envelope, carried)
    return total


def accepts(envelope: EventEnvelope) -> bool:
    """Whether any record source reads this event type, or it is a send attempt's end."""
    if envelope.event_type == MailStateChanged.event_type:
        return True
    return any(envelope.event_type in source.event_types for source in record_sources())


def handler(settings: Callable[[], Settings] = get_settings) -> Handler:
    """The consumer's handler, reading settings when it runs (tests pass their own)."""

    async def handle(envelope: EventEnvelope, session: AsyncSession | None) -> None:
        assert session is not None  # noqa: S101 - transactional consumer
        await dispatch(session, settings(), envelope)

    return handle


DISPATCH = ConsumerSpec(
    name="notifications__dispatch",
    when_read_only=Keep("D-201: notices of work that still runs are sent"),
    # Every module's events: record sources say at run time which they read (REQ-NTF-001 AC1).
    event_types=(">",),
    handler=handler(),
    deliver_from="new",
    accepts=accepts,
)


# --- e-mails waiting for outgoing mail ------------------------------------------------------


async def send_waiting(session: AsyncSession, settings: Settings) -> int:
    """Hand waiting e-mails to the mail sender, checking access and address again; how many."""
    if not mail_configured(settings):
        return 0
    rows = list(
        await session.scalars(
            select(NotificationDelivery)
            .where(NotificationDelivery.state == DeliveryState.WAITING.value)
            .order_by(NotificationDelivery.created_at)
            .limit(WAITING_BATCH)
            .with_for_update(skip_locked=True)
        )
    )
    if not rows:
        return 0
    details = await notifiable_people(session, [r.user_id for r in rows if r.user_id])
    sent = 0
    for row in rows:
        person = details.get(row.user_id) if row.user_id else None
        access = RecordAccess.NONE
        if person is not None and row.user_id is not None:
            access = await record_source(row.record_type).access(
                session, row.user_id, row.record_id
            )
        if person is None or not person.email:
            row.state, row.reason = DeliveryState.SUPPRESSED.value, SuppressedReason.NO_ADDRESS
        elif access is RecordAccess.NONE:
            row.state, row.reason = DeliveryState.SUPPRESSED.value, SuppressedReason.NO_ACCESS
        else:
            language: Language = row.language if row.language in LANGUAGES else "en"
            try:
                row.mail_id = await queue_mail(
                    session,
                    settings,
                    OutgoingMail(
                        kind="notification",
                        to=(person.email,),
                        language=language,
                        subject=row.subject or row.display_id,
                        text=row.text_body or "",
                        html=row.html_body,
                        links=links_from_json(row.links),
                    ),
                )
                row.state = DeliveryState.QUEUED.value
                sent += 1
            except MailRefused as refused:
                await _log_refused(session, refused)
                row.state = DeliveryState.SUPPRESSED.value
                row.reason = SuppressedReason.MAIL_REFUSED
        row.subject = row.text_body = row.html_body = None
        row.updated_at = datetime.now(UTC)
    return sent


async def expire_waiting(
    session: AsyncSession, now: datetime | None = None, *, retention_days: int = 30
) -> int:
    """E-mails that waited `WAITING_DAYS` for outgoing mail fail, visibly; never sent late.

    Their rendered text stays for a resend (REQ-INC-059 AC3) until the mail retention period
    (`mail_content_retention_days`) has passed, like any other sent or failed e-mail.
    """
    moment = now or datetime.now(UTC)
    await session.execute(
        update(NotificationDelivery)
        .where(
            NotificationDelivery.state == DeliveryState.FAILED.value,
            NotificationDelivery.reason == NOT_SENT_IN_TIME,
            NotificationDelivery.text_body.is_not(None),
            NotificationDelivery.updated_at < moment - timedelta(days=retention_days),
        )
        .values(subject=None, text_body=None, html_body=None)
    )
    rows = list(
        await session.scalars(
            select(NotificationDelivery)
            .where(
                NotificationDelivery.state == DeliveryState.WAITING.value,
                NotificationDelivery.created_at < moment - timedelta(days=WAITING_DAYS),
            )
            .limit(WAITING_BATCH)
            .with_for_update(skip_locked=True)
        )
    )
    for row in rows:
        row.state, row.reason = DeliveryState.FAILED.value, NOT_SENT_IN_TIME
        row.updated_at = moment
        if row.entry_id is not None and REQUESTER in row.reasons:
            await entry_changed(
                session,
                record_source(row.record_type),
                row,
                state="failed",
                reason=NOT_SENT_IN_TIME,
                at=moment,
            )
    # D-157: one summary for the people who set mail up, at most once a day per tenant (never one
    # per e-mail or per run), in this transaction. The summary's own e-mails never count.
    counted = [r for r in rows if r.event_code != mail_summary.SUMMARY_EVENT]
    if counted and await _claim_summary(session, moment):
        summary_id = _summary_key(session, moment)
        given_up_today = await _given_up_since(session, _day_start(moment))
        await record_event(
            session,
            MailNotSentSummary(
                summary_id=summary_id,
                count=max(given_up_today, len(counted)),  # "N so far today"
                oldest_at=min(r.created_at for r in counted),
            ),
            aggregate_id=summary_id,
        )
    return len(rows)


SUMMARY_CLAIM = "notifications__mail_not_sent_summary"  # the processed_events consumer name


def _day_start(moment: datetime) -> datetime:
    """The start of the moment's day (UTC): the summary's period."""
    return moment.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


def _summary_key(session: AsyncSession, moment: datetime) -> uuid.UUID:
    """One key per tenant and day (UTC): every run of that day, and every retry, shares it."""
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    day = _day_start(moment)
    return uuid.uuid5(uuid.NAMESPACE_URL, f"supportx:{SUMMARY_CLAIM}:{tenant}:{day:%Y%m%d}")


async def _given_up_since(session: AsyncSession, since: datetime) -> int:
    """How many e-mails were given up for want of mail since `since` (the summary's own aside)."""
    found = await session.scalar(
        select(func.count()).where(
            NotificationDelivery.state == DeliveryState.FAILED.value,
            NotificationDelivery.reason == NOT_SENT_IN_TIME,
            NotificationDelivery.updated_at >= since,
            NotificationDelivery.event_code != mail_summary.SUMMARY_EVENT,
        )
    )
    return int(found or 0)


async def _claim_summary(session: AsyncSession, moment: datetime) -> bool:
    """Claim the day's summary once (processed_events, as consumers do); False: told already.

    Lane A's review of #390: the schedule runs every minute, so a steady trickle of e-mails
    reaching 7 days would tell the admins every minute if keyed per run. The claim is keyed by
    tenant and day and inserted with ON CONFLICT DO NOTHING in the run's transaction: the first
    run of the day that gives any up sends one notice ("N so far"); later runs and retries that
    day send none. processed_events keeps claims 7 days, longer than the day they cover.
    """
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    result = await session.execute(
        insert(ProcessedEvent)
        .values(tenant_id=tenant, consumer=SUMMARY_CLAIM, event_id=_summary_key(session, moment))
        .on_conflict_do_nothing()
    )
    return bool(getattr(result, "rowcount", 0))


async def waiting_schedule(database: Database, settings: Settings) -> None:
    """Every minute: give up on what waited too long, then (mail set up) send what waited."""
    async with database.platform_session() as platform:
        tenants = list((await platform.scalars(text("SELECT audit_tenant_ids()"))).all())
    configured = mail_configured(settings)
    for tenant in tenants:
        async with database.tenant_session(TenantContext(tenant)) as session:
            expired = await expire_waiting(
                session, retention_days=settings.mail_content_retention_days
            )
            sent = await send_waiting(session, settings) if configured else 0
        if sent or expired:
            log.info("notifications_waiting", tenant_id=str(tenant), sent=sent, expired=expired)


async def waiting_count(session: AsyncSession) -> int:
    """E-mails waiting for outgoing mail (the admins' banner, REQ-NTF-020 AC3)."""
    return int(
        await session.scalar(
            select(func.count())
            .select_from(NotificationDelivery)
            .where(NotificationDelivery.state == DeliveryState.WAITING.value)
        )
        or 0
    )


__all__ = [
    "DISPATCH",
    "Message",
    "accepts",
    "compose",
    "dispatch",
    "expire_waiting",
    "localise",
    "mail_changed",
    "notify",
    "rule_for",
    "send_waiting",
    "waiting_count",
    "waiting_schedule",
]


async def message_for(  # noqa: PLR0913 - one reader's message, explicit
    session: AsyncSession,
    settings: Settings,
    source: RecordSource,
    code: str,
    context: RecordContext,
    *,
    user_id: uuid.UUID,
    person: NotifiablePerson,
    access: RecordAccess,
    language: Language,
    templates: Mapping[str, str] | None,
    missing: str | None = None,
) -> Message:
    """One reader's message, built as `notify` builds it (WP-056 S2b).

    A template's preview and test e-mail: their own access picks the content and their
    RecipientVariables apply, so it shows what this reader would read, never more (condition 1).
    """
    _, event = find_event(code)
    defaults = await site_defaults(session)
    tenant = session.info[SESSION_TENANT_KEY].tenant_id
    brand = await email_branding(session, settings, tenant, language)
    return compose(
        code,
        context=context,
        access=access,
        person=person,
        language=language,
        zone=_zone(person.time_zone or defaults.time_zone),
        origin=lambda reach: brand.console_url if reach is RecordAccess.FULL else brand.portal_url,
        offered=frozenset(v.name for v in (*source.variables, *event.variables)),
        own=await _recipient_variables(session, source, context, user_id, access),
        templates=templates,
        missing=missing,
    )
