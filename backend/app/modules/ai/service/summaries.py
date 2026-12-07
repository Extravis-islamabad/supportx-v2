"""Conversation summaries (WP-038, REQ-INC-137), through the gateway.

- The record's owner supplies what this person may see, from the sources the admin chose
  (`register_conversation_source`). With private notes among them the summary is kept at the
  `with_private` level; without, at `public`. The two never mix.
- Made on request (Refresh) through the gateway feature `conversation_summary`: permission, plan,
  switches, masking and the call log apply as for every AI call. Kept until a newer entry makes
  it stale (the consumer below); the page then offers Refresh. The person's own view is checked
  again on every read.
- The prompt asks for facts from the conversation only, never commitments, dates or names that
  are not in it (the eval set checks this, `make ai-eval`).
"""

import re
import uuid
from dataclasses import dataclass

import structlog
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound, PermissionDenied, ValidationFailed
from app.modules.ai.domain.features import USE_WRITING, input_limit
from app.modules.ai.domain.guardrails import keep_newest
from app.modules.ai.events import AiSummaryChanged
from app.modules.ai.infra.models import AiSummary
from app.modules.ai.service.conversations import ConversationText, conversation_source
from app.modules.ai.service.gateway import Gateway, Record
from app.modules.ai.service.providers import Message
from app.modules.ai.service.records import may_see
from app.modules.ai.service.settings import session_tenant, settings_row, summary_sources
from app.modules.identity_access import Subject
from app.shared.events import EventEnvelope, record_event

log = structlog.get_logger(__name__)

FEATURE = "conversation_summary"
WITH_PRIVATE = "with_private"
PUBLIC = "public"
# The conversation text sent, newest entries kept first when it is longer (about 6k tokens).
TEXT_BUDGET = 24_000
# A fixed shape, at most about five short lines (Haider, 2026-12-03: the first prompt repeated
# the status and restated the subject). The next step only when the record grounds it (D: the
# coordinator for Haider): a small model must never invent a fix. Never knowledge articles here: a
# stored summary is shown to everyone who may open the record, who may not read every article.
SYSTEM = (
    "You summarise an IT service desk record for a technician who has not read it. Write in "
    "the language most of the conversation is written in, with these four labels translated "
    "into it, each on its own line, in this order, each at most one short sentence:\n"
    "Problem: what is wrong, in your own words (do not copy the title).\n"
    'Tried: what has been done so far, or "Nothing yet".\n'
    "Status: where it stands now and who it is assigned to (the Assigned to line; when there "
    "is none, say it is not assigned yet). Never name the requester here.\n"
    "Next step: only when the conversation itself names one. When it does not, do not write "
    'this line at all: not "None", not a guess such as "investigate the issue".\n'
    "Say each fact once. Do not repeat the title, the status or anything already said. Use only "
    "facts written in the record. Never add promises, dates, names, numbers or fixes that are "
    "not in it. No other text before or after."
)


def level_of(sources: tuple[str, ...]) -> str:
    """The summary level a choice of sources gives."""
    return WITH_PRIVATE if "private_notes" in sources else PUBLIC


def prompt_parts(conversation: ConversationText, budget: int = TEXT_BUDGET) -> tuple[str, bool]:
    """The conversation as the prompt's text, and whether older entries were left out.

    REQ-AI-017: over the feature's input limit (`budget`, characters), the newest entries are
    kept and the text says where the earlier ones went; the caller marks the answer.
    """
    head = f"Record {conversation.display_id}: {conversation.title}"
    facts = context_lines(conversation)
    if facts:
        head += "\n" + facts
    if conversation.description:
        head += f"\n\nDescription:\n{conversation.description}"
    newest_first = []
    for entry in reversed(conversation.entries):
        kind = "Reply" if entry.kind == "reply" else "Note"
        if entry.visibility == "private":
            kind = f"Private {kind.lower()}"
        newest_first.append(
            f"[{entry.at:%Y-%m-%d %H:%M}] {kind} by {entry.author or 'someone'}:\n{entry.text}"
        )
    kept, cut = keep_newest(newest_first, max(budget - len(head), 0))
    if cut:
        kept.insert(0, "[earlier entries left out]")
    body = "\n\n".join(kept)
    text = f"{head}\n\nConversation, oldest first:\n\n{body}" if body else head
    return text, cut


def prompt_text(conversation: ConversationText) -> str:
    """The conversation as the prompt's text, within the default budget."""
    return prompt_parts(conversation)[0]


# A "Next step" line the model writes although nothing names one ("Next step: None."): small
# models do, whatever the prompt says. English labels and words only (the prompt's own).
_EMPTY_NEXT = re.compile(
    r"(?im)^[ \t]*[-*•]?[ \t]*next step[ \t]*:[ \t]*"
    r"(none|n/?a|not specified|none specified|not stated|unknown|-+)?[ \t]*\.?[ \t]*\n?$"
)


def without_empty_next_step(text: str) -> str:
    """The summary without a "Next step" line that names none."""
    return _EMPTY_NEXT.sub("", text).rstrip()


def context_lines(conversation: ConversationText) -> str:
    """The record's context as lines of `Label: value` (the ones its owner gave)."""
    pairs = (
        ("Requester", conversation.requester),
        ("Category", conversation.category),
        ("Priority", conversation.priority),
        ("Status", conversation.status),
        ("Assigned to", conversation.owner),
        ("Group", conversation.group),
    )
    return "\n".join(f"{name}: {value}" for name, value in pairs if value)


async def _visible(
    session: AsyncSession, subject: Subject, record_type: str, record_id: uuid.UUID
) -> None:
    if not await may_see(session, subject, record_type, record_id):
        raise NotFound(code="ai_record_not_visible")


async def current(
    session: AsyncSession, subject: Subject, record_type: str, record_id: uuid.UUID
) -> AiSummary | None:
    """The record's summary at the level the admin's sources give, if one was made.

    Reading one is using AI output (REQ-AI-028): a role without "use writing help and summaries"
    never gets one another person made, as it could not make one itself.
    """
    if not subject.holds(USE_WRITING):
        raise PermissionDenied(params={"permission": USE_WRITING})
    await _visible(session, subject, record_type, record_id)
    level = level_of(summary_sources(await settings_row(session)))
    found: AiSummary | None = await session.scalar(
        select(AiSummary).where(
            AiSummary.record_type == record_type,
            AiSummary.record_id == record_id,
            AiSummary.level == level,
        )
    )
    return found


@dataclass(frozen=True)
class SummaryCall:
    """One summary's prompt, and what storing its answer needs."""

    conversation: ConversationText
    level: str
    messages: list[Message]
    record: Record
    # REQ-AI-017: the conversation was over the feature's input limit and only its newest part
    # was sent; the answer says so.
    truncated: bool = False


async def prepare(
    session: AsyncSession, subject: Subject, record_type: str, record_id: uuid.UUID
) -> SummaryCall:
    """The summary's prompt from what the person may see (404 when nothing is visible)."""
    source = conversation_source(record_type)
    if source is None:
        raise NotFound(code="ai_record_not_visible")
    sources = summary_sources(await settings_row(session))
    conversation = await source(session, subject, record_id, sources)
    if not conversation.description and not conversation.entries:
        raise ValidationFailed(code="ai_summary_nothing")
    text, truncated = prompt_parts(conversation, input_limit(FEATURE))
    return SummaryCall(
        conversation=conversation,
        level=level_of(sources),
        messages=[Message("system", SYSTEM), Message("user", text)],
        record=Record(record_type, conversation.record_id),
        truncated=truncated,
    )


async def store(  # noqa: PLR0913 - the summary and where it came from, explicit
    session: AsyncSession,
    subject: Subject,
    call: SummaryCall,
    *,
    text: str,
    model: str,
    call_id: uuid.UUID,
) -> AiSummary:
    """Keep a complete answer as the record's summary, and say so on the record's channel.

    Never a partial one: a stopped stream stores nothing.
    """
    record_type, record_id = call.record.type, call.record.id
    row: AiSummary | None = await session.scalar(
        select(AiSummary).where(
            AiSummary.record_type == record_type,
            AiSummary.record_id == record_id,
            AiSummary.level == call.level,
        )
    )
    kept = without_empty_next_step(text)
    if row is None:
        row = AiSummary(
            id=uuid.uuid4(),
            tenant_id=session_tenant(session),
            record_type=record_type,
            record_id=record_id,
            level=call.level,
            text=kept,
            model=model,
            last_entry_id=call.conversation.last_entry_id,
            stale=False,
            call_id=call_id,
            version=1,
            created_by=subject.user_id,
            updated_by=subject.user_id,
        )
        session.add(row)
    else:
        row.text = kept
        row.model = model
        row.last_entry_id = call.conversation.last_entry_id
        row.stale = False
        row.call_id = call_id
        row.version += 1
        row.updated_by = subject.user_id
    await session.flush()
    await record_event(
        session,
        AiSummaryChanged(record_type=record_type, record_id=record_id, stale=False),
        aggregate_id=record_id,
        aggregate_version=row.version,
    )
    return row


async def refresh(
    session: AsyncSession,
    subject: Subject,
    gateway: Gateway,
    record_type: str,
    record_id: uuid.UUID,
) -> AiSummary:
    """Summarise the conversation now (the gateway's checks first) and keep the result."""
    call = await prepare(session, subject, record_type, record_id)
    answer = await gateway.chat(
        session,
        subject,
        feature=FEATURE,
        messages=call.messages,
        record=call.record,
        names=call.conversation.names,
        people=call.conversation.people,
        max_tokens=400,
        truncated=call.truncated,
    )
    return await store(
        session, subject, call, text=answer.text, model=answer.model, call_id=answer.call_id
    )


async def mark_stale(session: AsyncSession, record_id: uuid.UUID) -> int:
    """A newer entry: the record's summaries are no longer current. Returns how many.

    By record ID alone (IDs are unique across record types); one event per record type.
    """
    changed = await session.execute(
        update(AiSummary)
        .where(AiSummary.record_id == record_id, AiSummary.stale.is_(False))
        .values(stale=True, version=AiSummary.version + 1)
        .returning(AiSummary.record_type)
    )
    types = sorted(set(changed.scalars().all()))
    for record_type in types:
        await record_event(
            session,
            AiSummaryChanged(record_type=record_type, record_id=record_id, stale=True),
            aggregate_id=record_id,
        )
    return len(types)


async def erase_all(session: AsyncSession) -> int:
    """A person was erased: summaries may name them, and are remade on request, so all go."""
    removed = await session.execute(delete(AiSummary))
    return int(getattr(removed, "rowcount", 0) or 0)


async def on_conversation_changed(envelope: EventEnvelope, session: AsyncSession | None) -> None:
    """Consumer: a reply or note was added, or a note changed visibility."""
    assert session is not None  # noqa: S101 - transactional consumer
    record_id = uuid.UUID(str(envelope.payload["work_item_id"]))
    if await mark_stale(session, record_id):
        log.info("ai_summary_stale", record_id=str(record_id))
