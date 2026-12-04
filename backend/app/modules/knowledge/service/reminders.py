"""Advance review and expiry reminders, and the owner's digest (REQ-KB-036; WP-060 S4).

Run by the hourly `knowledge__review_due` sweep, once per tenant, in one transaction:

1. **Find** the articles whose review or expiry date lies inside today's window (14 days ahead,
   `domain.reminders.window`) and that have no reminder row for that kind and date yet. Live
   articles only: withdrawn and trashed ones are skipped. Written as SQL, at most `SWEEP_CAP`
   articles per tenant and run (logged when reached; the rest go next hour).
2. **Record** a `kb_reminders` row per article with INSERT ... ON CONFLICT DO NOTHING: only the
   rows this run actually inserted are told, so a re-run, or a second sweep racing this one,
   sends nothing new.
3. **Tell** the owners in the same transaction as the rows (rule b): up to five a day singly
   (`KbArticleWorkflow`, steps `review_soon` / `expiry_soon`), above that one
   `KbReminderDigest` with counts per kind, claimed once per owner and day in
   `processed_events` (the `notifications.engine._claim_summary` pattern). A digest already sent
   that day stays the day's only message: later rows are recorded, and the list it links to
   shows them.

Bookkeeping never touches the article, so its `version` stays as it was (no edit meets a
conflict because of a reminder). Dates outside the window are never reminded of, so reminders
missed while the sweep did not run are not sent late (ADR-055, "no burst on restore").
"""

import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import and_, exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.core.database import SESSION_TENANT_KEY
from app.core.logging import get_logger
from app.modules.knowledge.domain.knowledge import WorkflowStep
from app.modules.knowledge.domain.reminders import (
    SWEEP_CAP,
    Due,
    ReminderKind,
    plan,
    window,
)
from app.modules.knowledge.events import KbArticleWorkflow, KbReminderDigest
from app.modules.knowledge.infra.models import KbArticle, KbReminder
from app.shared.events import ProcessedEvent, record_event
from app.shared.ids import new_id

log = get_logger(__name__)

DIGEST_CLAIM = "knowledge__reminder_digest"  # the processed_events consumer name

_STEPS: Mapping[ReminderKind, WorkflowStep] = {
    ReminderKind.REVIEW_SOON: WorkflowStep.REVIEW_SOON,
    ReminderKind.EXPIRY_SOON: WorkflowStep.EXPIRY_SOON,
}


@dataclass(frozen=True)
class _Found:
    due: Due
    topic_id: uuid.UUID
    version: int


@dataclass(frozen=True)
class Sent:
    """What one run did in a tenant: reminders recorded, single messages and digests sent."""

    recorded: int
    singles: int
    digests: int
    capped: bool


def _date_column(kind: ReminderKind) -> InstrumentedAttribute[date | None]:
    return KbArticle.review_on if kind is ReminderKind.REVIEW_SOON else KbArticle.expires_on


async def _find(session: AsyncSession, kind: ReminderKind, today: date, limit: int) -> list[_Found]:
    """Live articles with a `kind` date inside today's window and no reminder for it yet."""
    column = _date_column(kind)
    start, end = window(kind, today)
    reminded = exists().where(
        KbReminder.tenant_id == KbArticle.tenant_id,
        KbReminder.article_id == KbArticle.id,
        KbReminder.kind == kind.value,
        KbReminder.for_date == column,
    )
    rows = await session.execute(
        select(KbArticle.id, KbArticle.owner_id, KbArticle.topic_id, KbArticle.version, column)
        .where(
            KbArticle.deleted_at.is_(None),
            KbArticle.withdrawn_at.is_(None),
            column.is_not(None),
            column > start,
            column <= end,
            ~reminded,
        )
        .order_by(column, KbArticle.id)
        .limit(limit)
    )
    return [
        _Found(Due(article_id, owner_id, kind, for_date), topic_id, version)
        for article_id, owner_id, topic_id, version, for_date in rows.all()
        if for_date is not None  # always: the query asks for a date in the window
    ]


async def _sent_today(
    session: AsyncSession, owners: Iterable[uuid.UUID], today: date
) -> dict[uuid.UUID, dict[ReminderKind, int]]:
    """How many reminders earlier runs today already sent each owner, per kind."""
    wanted = set(owners)
    if not wanted:
        return {}
    rows = await session.execute(
        select(KbArticle.owner_id, KbReminder.kind, func.count())
        .join(
            KbArticle,
            and_(
                KbArticle.tenant_id == KbReminder.tenant_id, KbArticle.id == KbReminder.article_id
            ),
        )
        .where(KbReminder.sent_on == today, KbArticle.owner_id.in_(wanted))
        .group_by(KbArticle.owner_id, KbReminder.kind)
    )
    counts: dict[uuid.UUID, dict[ReminderKind, int]] = defaultdict(dict)
    for owner, kind, count in rows.all():
        counts[owner][ReminderKind(kind)] = int(count)
    return counts


async def _record(
    session: AsyncSession, found: list[_Found], today: date
) -> set[tuple[uuid.UUID, str]]:
    """Insert the reminder rows; the (article, kind) pairs this run inserted (others raced)."""
    if not found:
        return set()
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    inserted = await session.execute(
        insert(KbReminder)
        .values(
            [
                {
                    "id": new_id(),
                    "tenant_id": tenant,
                    "article_id": f.due.article_id,
                    "kind": f.due.kind.value,
                    "for_date": f.due.for_date,
                    "sent_on": today,
                }
                for f in found
            ]
        )
        .on_conflict_do_nothing(index_elements=["tenant_id", "article_id", "kind", "for_date"])
        .returning(KbReminder.article_id, KbReminder.kind)
    )
    return {(article_id, kind) for article_id, kind in inserted.all()}


def digest_key(tenant: uuid.UUID, owner: uuid.UUID, today: date) -> uuid.UUID:
    """One key per tenant, owner and day: every run and retry of that day shares it."""
    return uuid.uuid5(
        uuid.NAMESPACE_URL, f"supportx:{DIGEST_CLAIM}:{tenant}:{owner}:{today:%Y%m%d}"
    )


# How far back a digest's owner is recognised: covers every later access check (e-mail waiting up
# to 7 days, the delivery log) for the month the digest is about; older digests read as unknown.
DIGEST_OWNER_DAYS = 31


def digest_owned_by(
    record_id: uuid.UUID, tenant: uuid.UUID, user_id: uuid.UUID, today: date
) -> bool:
    """Whether `record_id` is `user_id`'s own digest (the key names the owner; see `digest_key`).

    The digest is a personal reminder: only its owner may see it. The key is derived from the
    tenant, the owner and the day, so recomputing it for the person and the recent days proves
    ownership without storing the owner anywhere else.
    """
    return any(
        digest_key(tenant, user_id, today - timedelta(days=back)) == record_id
        for back in range(DIGEST_OWNER_DAYS + 1)
    )


async def _claim_digest(session: AsyncSession, key: uuid.UUID) -> bool:
    """Claim the owner's digest of the day once (processed_events); False: sent already."""
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    result = await session.execute(
        insert(ProcessedEvent)
        .values(tenant_id=tenant, consumer=DIGEST_CLAIM, event_id=key)
        .on_conflict_do_nothing()
    )
    return bool(getattr(result, "rowcount", 0))


async def remind_soon(session: AsyncSession, today: date) -> Sent:
    """Record and send the day's advance reminders in this tenant (the module docstring)."""
    found: list[_Found] = []
    for kind in ReminderKind:
        budget = SWEEP_CAP - len(found)
        if budget <= 0:
            break
        found.extend(await _find(session, kind, today, budget))
    capped = len(found) >= SWEEP_CAP
    if not found:
        return Sent(recorded=0, singles=0, digests=0, capped=False)
    earlier = await _sent_today(session, {f.due.owner_id for f in found}, today)
    inserted = await _record(session, found, today)
    new = [f for f in found if (f.due.article_id, f.due.kind.value) in inserted]
    decided = plan((f.due for f in new), earlier)
    details = {(f.due.article_id, f.due.kind): f for f in new}
    for due in decided.singles:
        item = details[(due.article_id, due.kind)]
        await record_event(
            session,
            KbArticleWorkflow(
                article_id=due.article_id,
                topic_id=item.topic_id,
                owner_id=due.owner_id,
                step=_STEPS[due.kind].value,
                language=None,
                version_number=None,
                author_id=None,
                readers_affected=False,
            ),
            aggregate_id=due.article_id,
            aggregate_version=item.version,  # unchanged: bookkeeping never bumps it
        )
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    digests = 0
    for owner, counts in decided.digests.items():
        key = digest_key(tenant, owner, today)
        if not await _claim_digest(session, key):
            continue  # the day's digest went already; the rows are recorded all the same
        await record_event(
            session,
            KbReminderDigest(
                digest_id=key,
                owner_id=owner,
                day=today,
                review_soon=counts.get(ReminderKind.REVIEW_SOON, 0),
                expiry_soon=counts.get(ReminderKind.EXPIRY_SOON, 0),
            ),
            aggregate_id=key,
        )
        digests += 1
    return Sent(recorded=len(new), singles=len(decided.singles), digests=digests, capped=capped)
