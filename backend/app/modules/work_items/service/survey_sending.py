"""Sending surveys when a record closes (survey engine SV2; ADM-073, ADM-076, PRT-012).

A durable consumer of `work_items.work_item.status_changed`: a record that moves to resolved or
closed may get one invite from the definition serving its type. Outside the closing request,
so a survey problem never blocks closing; idempotent by the round (the record's reopen count):
the unique (tenant, record, round) index makes a resolve and a later close of the same round,
or two deliveries of one event, one invite. The Nth counters are locked FOR UPDATE.

The invite goes out as a mail too (SV2b, D-191) when outgoing mail is set up and the requester
has an address: in their language, with each level of the survey's rating question as a
one-click link to the portal's survey page. The link's token rides in the URL fragment (browsers
never send it, so no server log holds it); only its hash is stored. Without mail the portal's
pending list is the channel (ADM-076).

Never sent to a service account, an inactive person, or anyone not a person, and never while
the tenant's licence is read-only (D-201): sending is a write, so a read-only closure sends
nothing and counts toward no Nth rule.
"""

import uuid
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import SESSION_TENANT_KEY
from app.core.errors import Conflict, RateLimited
from app.core.logging import get_logger
from app.modules import licensing
from app.modules.identity_access import (
    Subject,
    active_user_ids,
    mail_recipients,
    service_account_ids,
)
from app.modules.organization import email_branding
from app.modules.work_items.domain import survey_sending as sending
from app.modules.work_items.domain.lifecycle import StatusCategory
from app.modules.work_items.domain.surveys import RECORD_TYPES, text_in
from app.modules.work_items.events import SurveySent
from app.modules.work_items.infra.models import (
    SurveyCounter,
    SurveyDefinition,
    SurveyInvite,
    SurveyVersion,
    WorkItem,
)
from app.modules.work_items.service import surveys
from app.shared.events import ConsumerSpec, EventEnvelope, record_event
from app.shared.labels import plain_label
from app.shared.mail import MailRefused, OutgoingMail, mail_configured, queue_mail
from app.shared.tenants import PausedCategory, Skip

log = get_logger(__name__)
MAIL_KIND = "survey_invite"  # the mail sender's kind for these mails
SURVEY_PATH = "survey"  # the portal page that shows the survey and asks before answering

CLOSING = frozenset({StatusCategory.RESOLVED.value, StatusCategory.CLOSED.value})


async def _serving(
    session: AsyncSession, record_type: str
) -> tuple[SurveyDefinition, SurveyVersion] | None:
    """The definition serving this type and its newest published version (the invite's).

    SV1 keeps at most one enabled definition per record type.
    """
    definition = await session.scalar(
        select(SurveyDefinition).where(
            SurveyDefinition.deleted_at.is_(None),
            SurveyDefinition.enabled.is_(True),
            SurveyDefinition.status == "published",
            SurveyDefinition.record_types.contains([record_type]),
        )
    )
    if definition is None or definition.published_version is None:
        return None
    version = await session.scalar(
        select(SurveyVersion).where(
            SurveyVersion.definition_id == definition.id,
            SurveyVersion.number == definition.published_version,
        )
    )
    return None if version is None else (definition, version)


async def _count(
    session: AsyncSession, definition_id: uuid.UUID, requester_id: uuid.UUID | None
) -> int:
    """Add this closure to a counter, locked, and return it (one row per definition/requester)."""
    await session.execute(
        insert(SurveyCounter)
        .values(
            tenant_id=_tenant(session),
            definition_id=definition_id,
            requester_id=requester_id,
            count=0,
        )
        .on_conflict_do_nothing()
    )
    owner = (
        SurveyCounter.requester_id.is_(None)
        if requester_id is None
        else SurveyCounter.requester_id == requester_id
    )
    row = await session.scalar(
        select(SurveyCounter)
        .where(SurveyCounter.definition_id == definition_id, owner)
        .with_for_update()
    )
    assert row is not None  # noqa: S101 - inserted above if missing
    row.count += 1
    return int(row.count)


def _tenant(session: AsyncSession) -> uuid.UUID:
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    return tenant


async def _is_person(session: AsyncSession, user_id: uuid.UUID) -> bool:
    if user_id in await service_account_ids(session, [user_id]):
        return False
    return user_id in await active_user_ids(session, [user_id])


def _levels(content: Mapping[str, Any], language: str) -> list[tuple[str, str]]:
    """The rating question's levels as (code, label): one link each in the mail."""
    out: list[tuple[str, str]] = []
    for level in content.get("scale") or []:
        label = text_in(level.get("label"), language)
        if label:
            out.append((str(level["code"]), label))
    return out


async def _mail(  # noqa: PLR0913 - the invite's parts, explicit
    session: AsyncSession,
    settings: Settings,
    record: WorkItem | None,
    content: Mapping[str, Any],
    *,
    requester: uuid.UUID,
    token: str,
    expires: datetime,
) -> bool:
    """The invite's mail, in the requester's language; False when none can go.

    Without a record it is a test send (ADM-074): the test labels, which name no record.
    """
    if not mail_configured(settings):
        return False  # the portal's pending list stays the channel (ADM-076)
    found = (await mail_recipients(session, [requester])).get(requester)
    if found is None:
        return False  # no address, or not a person who gets mail
    language = found.language
    brand = await email_branding(session, settings, _tenant(session), language)
    base = f"{brand.portal_url.rstrip('/')}/{SURVEY_PATH}?t={quote(brand.tenant_slug)}"
    links = "\n".join(
        f"{label}: {base}&level={quote(code)}#{token}" for code, label in _levels(content, language)
    )
    name = text_in(content.get("names"), language)
    about = {} if record is None else {"id": record.display_id, "subject": record.subject}
    kind = "test_" if record is None else ""
    try:
        await queue_mail(
            session,
            settings,
            OutgoingMail(
                kind=MAIL_KIND,
                to=(found.email,),
                language=language,
                subject=plain_label(f"survey.mail.{kind}subject", language, survey=name),
                text=plain_label(
                    f"survey.mail.{kind}body",
                    language,
                    name=found.name,
                    survey=name,
                    **about,
                    levels=links,
                    open=f"{base}#{token}",
                    expires=expires.date().isoformat(),
                ),
            ),
        )
    except MailRefused as refused:
        log.warning(
            "survey_mail_refused",
            code=refused.code,
            record_id=None if record is None else str(record.id),
        )
        return False
    return True


async def on_closed(
    envelope: EventEnvelope, session: AsyncSession, settings: Settings | None = None
) -> uuid.UUID | None:
    """The invite this closure makes, or None (not a closure, no survey, a rule said no)."""
    payload = envelope.payload
    if payload.get("status_category") not in CLOSING or payload.get("type") not in RECORD_TYPES:
        return None
    # D-201 (ADR-055): no sending under a read-only licence, as scheduled reports pause.
    if not (await licensing.current_state(envelope.tenant_id)).allows_writes:
        return None
    record = await session.get(WorkItem, uuid.UUID(str(payload["work_item_id"])))
    if record is None or record.deleted_at is not None:
        return None
    serving = await _serving(session, record.type)
    if serving is None:
        return None
    definition, version = serving
    rules = dict(version.content.get("rules") or {})
    requester = record.on_behalf_of_id or record.requester_id
    now = datetime.now(UTC)
    last = await session.scalar(
        select(func.max(SurveyInvite.sent_at)).where(
            SurveyInvite.requester_id == requester, SurveyInvite.is_test.is_(False)
        )
    )
    facts = sending.SendFacts(
        record={
            "type": record.type,
            "template_id": str(record.template_id) if record.template_id else None,
            "category_id": str(record.category_id) if record.category_id else None,
            "group_id": str(record.group_id) if record.group_id else None,
            "site_id": str(record.site_id) if record.site_id else None,
            "priority": record.priority,
            "channel": record.channel,
        },
        requester_is_person=await _is_person(session, requester),
        counter_after=await _count(session, definition.id, None),
        requester_count_after=await _count(session, definition.id, requester),
        last_invite_at=last,
    )
    if not sending.decide(rules, facts, now).send:
        return None
    token, hashed = sending.new_token()  # the clear token goes only into the mail
    made: uuid.UUID | None = await session.scalar(
        insert(SurveyInvite)
        .values(
            tenant_id=_tenant(session),
            definition_id=definition.id,
            version_number=version.number,
            work_item_id=record.id,
            requester_id=requester,
            token_hash=hashed,
            sent_at=now,
            expires_at=sending.expires_at(now, int(rules.get("expiry_days") or 7)),
            round=record.reopen_count,
            record_type=record.type,
        )
        .on_conflict_do_nothing(
            index_elements=["tenant_id", "work_item_id", "round"],
            # The index's own predicate, word for word: PostgreSQL proves the match from it,
            # and `is_test IS false` (what `.is_(False)` renders) is not proved to imply it.
            index_where=text("NOT is_test"),
        )
        .returning(SurveyInvite.id)
    )
    if made is not None:
        anonymous = bool(definition.anonymous or version.content.get("anonymous"))
        await record_event(
            session,
            SurveySent(
                invite_id=made,
                definition_id=definition.id,
                version_number=version.number,
                work_item_id=record.id,
                requester_id=None if anonymous else requester,
            ),
            aggregate_id=made,
        )
        content = dict(version.content or {})
        content.setdefault("names", definition.names)
        await _mail(
            session,
            settings or get_settings(),
            record,
            content,
            requester=requester,
            token=token,
            expires=sending.expires_at(now, int(rules.get("expiry_days") or 7)),
        )
    return made


# --- a test send (REQ-ADM-074) --------------------------------------------------------------------

TEST_SENDS_PER_HOUR = 5  # per sender: a test mail goes only to the sender, but still costs mail
TEST_WINDOW = timedelta(hours=1)
TEST_NOT_PUBLISHED = "survey_test_not_published"
TEST_MAIL_OFF = "survey_test_mail_off"
TEST_NO_ADDRESS = "survey_test_no_address"


async def send_test(
    session: AsyncSession, settings: Settings, subject: Subject, definition_id: uuid.UUID
) -> uuid.UUID:
    """A test of the published survey, mailed to the signed-in sender only; the invite's ID.

    Lane B's conditions: the address is the sender's own, from `mail_recipients` (the request
    names no address or person), and the sender has a budget per hour, counted from the invites
    themselves under a per-sender lock, so it holds with or without Valkey. The invite is a test
    with no record (0216's `record_unless_test`): its answer is marked a test and counts nowhere
    (ADM-074 AC2), and it never shows in anyone's pending list. No domain event: nothing anyone
    is shown changes; the route's audit row records the send.
    """
    definition = await surveys.definition(session, subject, definition_id)  # surveys.manage
    if definition.published_version is None:
        raise Conflict(code=TEST_NOT_PUBLISHED)
    version = await session.scalar(
        select(SurveyVersion).where(
            SurveyVersion.definition_id == definition.id,
            SurveyVersion.number == definition.published_version,
        )
    )
    if version is None:  # pragma: no cover - a published number always has its version
        raise Conflict(code=TEST_NOT_PUBLISHED)
    if not mail_configured(settings):
        raise Conflict(code=TEST_MAIL_OFF)
    sender = subject.user_id
    if (await mail_recipients(session, [sender])).get(sender) is None:
        raise Conflict(code=TEST_NO_ADDRESS)
    now = datetime.now(UTC)
    await _within_test_budget(session, sender, now)
    rules = dict(version.content.get("rules") or {})
    expires = sending.expires_at(now, int(rules.get("expiry_days") or 7))
    token, hashed = sending.new_token()
    made: uuid.UUID = (
        await session.execute(
            insert(SurveyInvite)
            .values(
                tenant_id=_tenant(session),
                definition_id=definition.id,
                version_number=version.number,
                work_item_id=None,
                requester_id=sender,
                token_hash=hashed,
                sent_at=now,
                expires_at=expires,
                is_test=True,
            )
            .returning(SurveyInvite.id)
        )
    ).scalar_one()
    content = dict(version.content or {})
    content.setdefault("names", definition.names)
    await _mail(session, settings, None, content, requester=sender, token=token, expires=expires)
    return made


async def _within_test_budget(session: AsyncSession, sender: uuid.UUID, now: datetime) -> None:
    """Refuse past the sender's hourly budget; the lock makes two clicks count one by one."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext('survey_test:' || :sender))"),
        {"sender": str(sender)},
    )
    sent = list(
        await session.scalars(
            select(SurveyInvite.sent_at)
            .where(
                SurveyInvite.requester_id == sender,
                SurveyInvite.is_test.is_(True),
                SurveyInvite.work_item_id.is_(None),
                SurveyInvite.sent_at > now - TEST_WINDOW,
            )
            .order_by(SurveyInvite.sent_at)
        )
    )
    if len(sent) >= TEST_SENDS_PER_HOUR:
        wait = int((sent[0] + TEST_WINDOW - now).total_seconds()) + 1
        raise RateLimited(params={"retry_after_seconds": max(wait, 1)})


async def _handle(envelope: EventEnvelope, session: AsyncSession | None) -> None:
    assert session is not None  # noqa: S101 - transactional consumer
    await on_closed(envelope, session)


SURVEY_SENDING = ConsumerSpec(
    name="work_items__survey_sending",
    event_types=("work_items.work_item.status_changed",),
    handler=_handle,
    when_read_only=Skip(PausedCategory.SURVEYS),  # D-201: survey sending pauses
)
