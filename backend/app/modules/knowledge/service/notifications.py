"""Knowledge notifications: what the notification engine may know of an article (REQ-KB-086).

Registered through `app.shared.notifications.ports` (D-108 (5)); the engine in the notifications
module does rules, recipients, preferences, templates and channels. Everything here follows the
knowledge module's own rules:

- which steps notify (file 08, REQ-KB-086): submitted → the approvers; approved, rejected and
  withdrawn → the author and the owner; review due → the owner;
- a reader's "not helpful" with a new or changed comment → the owner (REQ-KB-070, WP-060 S5;
  Appendix A "negative feedback with a comment"), from `KbVoteSaved` when it says `feedback`;
- who may see what, at send time: `get_article`, the same reader rule as the article's page,
  list and search (REQ-KB-048). Review notifications are for staff: a requester never sees a
  draft, so they get nothing (`RecordAccess.NONE`), not even word that it happened.

The review-due reminder comes from an hourly sweep (`review_due_sweep`): each review date
reminds its owner once. The same sweep sends the advance reminders, 14 days before a review or
expiry date, and an owner with more than five in a day gets one digest instead
(`service.reminders`, REQ-KB-036; the digest is its own small source,
`ReminderDigestNotifications`).
"""

import uuid
from collections.abc import Mapping
from typing import ClassVar

from sqlalchemy import and_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import SESSION_TENANT_KEY, Database
from app.core.errors import NotFound, PermissionDenied
from app.core.logging import get_logger
from app.core.tenancy import ANY_SOURCE, TenantContext
from app.modules.identity_access import subject_for, user_names, worker_policy
from app.modules.knowledge.domain.knowledge import VersionStatus, WorkflowStep
from app.modules.knowledge.domain.reminders import SWEEP_CAP
from app.modules.knowledge.events import KbArticleWorkflow, KbReminderDigest, KbVoteSaved
from app.modules.knowledge.infra.models import KbArticle, KbArticleVersion, KbTopic, KbVote
from app.modules.knowledge.service.access import APPROVE, is_staff, may_approve
from app.modules.knowledge.service.articles import RECORD_TYPE, get_article
from app.modules.knowledge.service.realtime import RECORD_KIND
from app.modules.knowledge.service.reminders import digest_owned_by, remind_soon
from app.shared.clock import system_clock
from app.shared.events import EventEnvelope, record_event
from app.shared.notifications.ports import (
    EventDefault,
    NotificationCategory,
    NotificationEvent,
    RecordAccess,
    RecordContext,
    Variable,
    VariableValue,
    register_record_source,
)
from app.shared.tenants import PausedCategory, Skip, each_tenant

log = get_logger(__name__)

# Approvers are found among holders of `knowledge.approve`; a tenant has a handful at most.
APPROVER_LIMIT = 500

_REASON = Variable("article.reason", "notification_variable.article.reason")
_REVIEW_ON = Variable("article.review_on", "notification_variable.article.review_on")
_EXPIRES_ON = Variable("article.expires_on", "notification_variable.article.expires_on")
_COMMENT = Variable("article.comment", "notification_variable.article.comment")
FEEDBACK = "kb_article.feedback"

EVENTS: tuple[NotificationEvent, ...] = (
    NotificationEvent(
        "kb_article.submitted",
        NotificationCategory.ASSIGNMENT,
        EventDefault(enabled=True, recipients=("approvers",)),
        required=True,  # approvals are never switched off (Appendix A)
    ),
    NotificationEvent(
        "kb_article.approved",
        NotificationCategory.STATUS,
        EventDefault(enabled=True, recipients=("author", "owner")),
    ),
    NotificationEvent(
        "kb_article.rejected",
        NotificationCategory.STATUS,
        EventDefault(enabled=True, recipients=("author", "owner")),
        variables=(_REASON,),
    ),
    NotificationEvent(
        "kb_article.withdrawn",
        NotificationCategory.STATUS,
        EventDefault(enabled=True, recipients=("author", "owner")),
        variables=(_REASON,),
    ),
    NotificationEvent(
        "kb_article.review_due",
        NotificationCategory.ASSIGNMENT,
        EventDefault(enabled=True, recipients=("owner",)),
        variables=(_REVIEW_ON,),
    ),
    # REQ-KB-036: 14 days ahead (fixed by the approved trim, `domain.reminders`).
    NotificationEvent(
        "kb_article.review_soon",
        NotificationCategory.ASSIGNMENT,
        EventDefault(enabled=True, recipients=("owner",)),
        variables=(_REVIEW_ON,),
    ),
    NotificationEvent(
        "kb_article.expiry_soon",
        NotificationCategory.ASSIGNMENT,
        EventDefault(enabled=True, recipients=("owner",)),
        variables=(_EXPIRES_ON,),
    ),
    NotificationEvent(
        FEEDBACK,
        NotificationCategory.ASSIGNMENT,
        EventDefault(enabled=True, recipients=("owner",)),
        variables=(_COMMENT,),
    ),
)
_CODES: Mapping[str, str] = {
    WorkflowStep.SUBMITTED: "kb_article.submitted",
    WorkflowStep.APPROVED: "kb_article.approved",
    WorkflowStep.REJECTED: "kb_article.rejected",
    WorkflowStep.WITHDRAWN: "kb_article.withdrawn",
    WorkflowStep.REVIEW_DUE: "kb_article.review_due",
    WorkflowStep.REVIEW_SOON: "kb_article.review_soon",
    WorkflowStep.EXPIRY_SOON: "kb_article.expiry_soon",
}

RECIPIENT_KINDS = ("approvers", "author", "owner", "topic_owner")

VARIABLES = (
    Variable("record.display_id", "notification_variable.record.display_id"),
    Variable("record.title", "notification_variable.record.title"),
    Variable("record.link", "notification_variable.record.link"),
    Variable("actor.name", "notification_variable.actor.name"),
    Variable("recipient.name", "notification_variable.recipient.name"),
)


def _uuid(value: object) -> uuid.UUID | None:
    return uuid.UUID(str(value)) if value else None


def _actor(envelope: EventEnvelope) -> uuid.UUID | None:
    if envelope.actor.type != "user":
        return None
    try:
        return uuid.UUID(envelope.actor.id)
    except ValueError:
        return None


async def _version(
    session: AsyncSession, article: KbArticle, payload: Mapping[str, object]
) -> KbArticleVersion | None:
    """The version the step or vote is about, else the published one in the article's language."""
    query = select(KbArticleVersion).where(
        KbArticleVersion.article_id == article.id, KbArticleVersion.deleted_at.is_(None)
    )
    if payload.get("version_id"):
        found = await session.scalar(
            query.where(KbArticleVersion.id == uuid.UUID(str(payload["version_id"])))
        )
        if found is not None:
            return found
    if payload.get("language") and payload.get("version_number"):
        found = await session.scalar(
            query.where(
                KbArticleVersion.language == str(payload["language"]),
                KbArticleVersion.number == int(str(payload["version_number"])),
            )
        )
        if found is not None:
            return found
    published = list(
        await session.scalars(query.where(KbArticleVersion.status == VersionStatus.PUBLISHED))
    )
    preferred = [v for v in published if v.language == article.default_language]
    candidates = preferred or published
    return candidates[0] if candidates else None


async def _comment(
    session: AsyncSession, payload: Mapping[str, object], voter: uuid.UUID | None
) -> str | None:
    """The voter's comment as it is now (a later change is the newer word), else None."""
    if voter is None or not payload.get("version_id"):
        return None
    return await session.scalar(
        select(KbVote.comment).where(
            KbVote.version_id == uuid.UUID(str(payload["version_id"])),
            KbVote.person_id == voter,
            KbVote.helpful.is_(False),
        )
    )


async def _approvers(session: AsyncSession, article: KbArticle, topic: KbTopic) -> set[uuid.UUID]:
    """The topic's owner and everyone whose `knowledge.approve` scope covers the article."""
    tenant = session.info[SESSION_TENANT_KEY].tenant_id
    people = {topic.owner_id} if topic.owner_id is not None else set()
    holders = await worker_policy().holders(session, tenant, APPROVE, limit=APPROVER_LIMIT)
    for user_id, _ in holders:
        if may_approve(
            await subject_for(session, tenant, user_id, source=ANY_SOURCE), article, topic
        ):
            people.add(user_id)
    return people


class ArticleNotifications:
    """`RecordSource` for knowledge articles."""

    record_type = RECORD_TYPE
    channel_kind = RECORD_KIND
    events = EVENTS
    recipient_kinds = RECIPIENT_KINDS
    variables = VARIABLES
    conditions: tuple[str, ...] = ()  # no rule conditions yet (the rules screen tests priority)
    event_types = (KbArticleWorkflow.event_type, KbVoteSaved.event_type)

    def events_for(self, envelope: EventEnvelope) -> tuple[str, ...]:
        """The notification event of one workflow step, or of a vote that is news for the owner.

        Trash and "still correct" notify nobody; nor does any other vote.
        """
        if envelope.event_type == KbVoteSaved.event_type:
            return (FEEDBACK,) if envelope.payload.get("feedback") is True else ()
        code = _CODES.get(str(envelope.payload.get("step")))
        return (code,) if code else ()

    async def context(
        self, session: AsyncSession, event_code: str, envelope: EventEnvelope
    ) -> RecordContext | None:
        """The article as it is now, with the people relative to it for this step."""
        payload = envelope.payload
        row = (
            await session.execute(
                select(KbArticle, KbTopic)
                .join(
                    KbTopic,
                    and_(
                        KbTopic.id == KbArticle.topic_id, KbTopic.tenant_id == KbArticle.tenant_id
                    ),
                )
                .where(
                    KbArticle.id == uuid.UUID(str(payload["article_id"])),
                    KbArticle.deleted_at.is_(None),
                )
            )
        ).first()
        if row is None:
            return None
        article, topic = row
        version = await _version(session, article, payload)
        author = _uuid(payload.get("author_id")) or (version.created_by if version else None)
        relatives: dict[str, frozenset[uuid.UUID]] = {
            "author": frozenset({author} if author else ()),
            "owner": frozenset({article.owner_id}),
            "topic_owner": frozenset({topic.owner_id} if topic.owner_id else ()),
        }
        if event_code == "kb_article.submitted":
            relatives["approvers"] = frozenset(await _approvers(session, article, topic))
        actor = _actor(envelope)
        comment = await _comment(session, payload, actor) if event_code == FEEDBACK else None
        if event_code == FEEDBACK and not comment:
            return None  # taken back before the engine ran: nothing left to tell
        names = await user_names(session, [str(actor)] if actor else [])
        link = f"/knowledge/articles/{article.id}"
        variables: dict[str, VariableValue] = {
            "record.display_id": article.display_id,
            "record.title": version.title if version else article.display_id,
            "record.link": link,
            "actor.name": names.get(str(actor)) if actor else None,
        }
        if event_code == "kb_article.rejected":
            variables["article.reason"] = version.reject_reason if version else None
        if event_code == "kb_article.withdrawn":
            variables["article.reason"] = article.withdrawn_reason
        if event_code in ("kb_article.review_due", "kb_article.review_soon"):
            variables["article.review_on"] = (
                article.review_on.isoformat() if article.review_on else None
            )
        if event_code == "kb_article.expiry_soon":
            variables["article.expires_on"] = (
                article.expires_on.isoformat() if article.expires_on else None
            )
        if event_code == FEEDBACK:
            variables["article.comment"] = comment
        return RecordContext(
            record_id=article.id,
            display_id=article.display_id,
            link=link,
            variables=variables,
            # Nobody reads knowledge notifications with public access (see `access`); kept empty
            # of reasons and readers' comments all the same.
            public_variables={
                k: v for k, v in variables.items() if k not in {"article.reason", "article.comment"}
            },
            relatives=relatives,
            conditions={},
        )

    async def access(
        self, session: AsyncSession, user_id: uuid.UUID, record_id: uuid.UUID
    ) -> RecordAccess:
        """FULL for staff who may read the article now (drafts where they may); NONE otherwise."""
        tenant = session.info[SESSION_TENANT_KEY].tenant_id
        subject = await subject_for(session, tenant, user_id, source=ANY_SOURCE)
        if not is_staff(subject):
            return RecordAccess.NONE
        try:
            await get_article(session, subject, record_id)
        except (NotFound, PermissionDenied):
            return RecordAccess.NONE
        return RecordAccess.FULL


SOURCE = ArticleNotifications()


# --- the owner's reminder digest (REQ-KB-036 AC2) ----------------------------------------------

DIGEST_RECORD_TYPE = "kb_reminder_digest"
DIGEST_EVENT = "kb_reminder_digest.daily"
# The console's "review in the next 15 days" list: the closest existing view (no new screen in
# the trim). Its rows are read with the owner's own rights; the digest itself names no article.
DIGEST_LINK = "/knowledge?view=review_due"

_DIGEST_VARIABLES = (
    Variable("reminders.review_soon", "notification_variable.reminders.review_soon"),
    Variable("reminders.expiry_soon", "notification_variable.reminders.expiry_soon"),
    Variable("record.link", "notification_variable.record.link"),
    Variable("recipient.name", "notification_variable.recipient.name"),
)


class ReminderDigestNotifications:
    """`RecordSource` of an owner's daily reminder digest (counts only, no titles)."""

    record_type: ClassVar[str] = DIGEST_RECORD_TYPE
    channel_kind: ClassVar[str] = DIGEST_RECORD_TYPE
    events: ClassVar[tuple[NotificationEvent, ...]] = (
        NotificationEvent(
            DIGEST_EVENT,
            NotificationCategory.ASSIGNMENT,
            EventDefault(enabled=True, recipients=("owner",)),
        ),
    )
    recipient_kinds: ClassVar[tuple[str, ...]] = ("owner",)
    variables: ClassVar[tuple[Variable, ...]] = _DIGEST_VARIABLES
    conditions: ClassVar[tuple[str, ...]] = ()
    event_types: ClassVar[tuple[str, ...]] = (KbReminderDigest.event_type,)

    def events_for(self, envelope: EventEnvelope) -> tuple[str, ...]:
        """The one digest event."""
        del envelope
        return (DIGEST_EVENT,)

    async def context(
        self, session: AsyncSession, event_code: str, envelope: EventEnvelope
    ) -> RecordContext | None:
        """The day's counts, for the owner the digest was made for."""
        del session
        payload = envelope.payload
        values: dict[str, VariableValue] = {
            "reminders.review_soon": int(payload["review_soon"]),
            "reminders.expiry_soon": int(payload["expiry_soon"]),
            "record.link": DIGEST_LINK,
        }
        return RecordContext(
            record_id=uuid.UUID(str(payload["digest_id"])),
            display_id="",
            link=DIGEST_LINK,
            variables=values,
            public_variables=values,
            relatives={"owner": frozenset({uuid.UUID(str(payload["owner_id"]))})},
            conditions={},
            event_code=event_code,
        )

    async def access(
        self, session: AsyncSession, user_id: uuid.UUID, record_id: uuid.UUID
    ) -> RecordAccess:
        """FULL for the digest's own owner while they are staff; NONE for everyone else.

        A personal reminder: another person, staff or not, gets the same not-found as an unknown
        ID (lane B's review of #684).
        """
        tenant = session.info[SESSION_TENANT_KEY].tenant_id
        if not digest_owned_by(record_id, tenant, user_id, system_clock.now().date()):
            return RecordAccess.NONE
        subject = await subject_for(session, tenant, user_id, source=ANY_SOURCE)
        return RecordAccess.FULL if is_staff(subject) else RecordAccess.NONE


DIGEST_SOURCE = ReminderDigestNotifications()


def register() -> None:
    """Make knowledge articles and the reminder digest notify (idempotent; at import)."""
    register_record_source(SOURCE)
    register_record_source(DIGEST_SOURCE)


# --- review due -----------------------------------------------------------------------------------


async def remind_due_reviews(session: AsyncSession) -> int:
    """Remind each owner once per review date that came (REQ-KB-034, 086); how many reminded.

    `review_reminded_on` is bookkeeping, not the article's content: it does not bump `version`,
    so nobody's open edit meets a conflict because of a reminder.
    """
    today = system_clock.now().date()
    due = list(
        await session.scalars(
            select(KbArticle).where(
                KbArticle.deleted_at.is_(None),
                KbArticle.withdrawn_at.is_(None),
                KbArticle.review_on.is_not(None),
                KbArticle.review_on <= today,
                KbArticle.review_reminded_on.is_distinct_from(KbArticle.review_on),
            )
        )
    )
    for article in due:
        await session.execute(
            update(KbArticle)
            .where(KbArticle.id == article.id)
            .values(review_reminded_on=article.review_on)
            .execution_options(synchronize_session=False)
        )
        await record_event(
            session,
            KbArticleWorkflow(
                article_id=article.id,
                topic_id=article.topic_id,
                owner_id=article.owner_id,
                step=WorkflowStep.REVIEW_DUE.value,
                language=None,
                version_number=None,
                author_id=None,
                readers_affected=False,
            ),
            aggregate_id=article.id,
            aggregate_version=article.version,
        )
    return len(due)


REVIEW_DUE_WHEN_READ_ONLY = Skip(PausedCategory.REMINDERS)


async def review_due_sweep(database: Database, settings: Settings) -> None:
    """Hourly, in every tenant: owners hear of reviews that came due, and of dates coming up.

    One reminder per review date on the day, and the advance reminders 14 days before a review
    or expiry date (REQ-KB-036, `service.reminders`).
    """
    del settings
    # Read-only licence (ADR-055, D-201): reminders pause, so a read-only tenant never comes up.
    async for tenant in each_tenant(
        database, purpose="knowledge__review_due", when_read_only=REVIEW_DUE_WHEN_READ_ONLY
    ):
        async with database.tenant_session(TenantContext(tenant)) as session:
            count = await remind_due_reviews(session)
            # Rows and outbox events in this one transaction (rule b).
            sent = await remind_soon(session, system_clock.now().date())
        if count:
            log.info("knowledge_review_due_reminded", tenant_id=str(tenant), articles=count)
        if sent.recorded:
            log.info(
                "knowledge_reminders_sent",
                tenant_id=str(tenant),
                recorded=sent.recorded,
                singles=sent.singles,
                digests=sent.digests,
            )
        if sent.capped:
            log.warning("knowledge_reminders_capped", tenant_id=str(tenant), cap=SWEEP_CAP)
