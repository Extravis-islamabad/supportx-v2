"""Writing help in the reply and note editors (WP-038, REQ-INC-136), through the gateway.

Two modes, each its own AI feature (and switch):
- `draft` (`reply_draft`): a reply or note written from the person's instruction.
- `improve` (`text_improve`): the person's own text made correct, shorter, longer, more formal
  or friendlier, or translated between English, Arabic and Urdu.

The prompt holds only what the person may see of the record (its owner's conversation reader,
REQ-AI-025) and their instruction. A reply goes to the requester, so private notes are never
read for it, whatever the admin chose for summaries; a note may read them when the admin chose
them. The answer only ever goes to a review panel: nothing is sent or saved here. The prompt
forbids promises, dates, names and numbers that are not in the conversation (`make ai-eval`
checks it).
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound, ValidationFailed
from app.modules.ai.domain.features import input_limit
from app.modules.ai.domain.prompts import REPLY_SHAPE, RULES
from app.modules.ai.service.conversations import ConversationText, conversation_source
from app.modules.ai.service.gateway import AiAnswer, Gateway, Record
from app.modules.ai.service.knowledge_source import SOURCE_TYPE as ARTICLE
from app.modules.ai.service.knowledge_source import article_texts, readable_by
from app.modules.ai.service.providers import Message
from app.modules.ai.service.settings import settings_row, summary_sources
from app.modules.ai.service.summaries import prompt_parts
from app.modules.identity_access import Subject, subject_for

Mode = Literal["draft", "improve"]
Kind = Literal["reply", "note"]
Style = Literal["correct", "shorter", "longer", "formal", "friendly", "translate"]
Language = Literal["en", "ar", "ur"]

FEATURES: dict[Mode, str] = {"draft": "reply_draft", "improve": "text_improve"}
LANGUAGE_NAMES: dict[Language, str] = {"en": "English", "ar": "Arabic", "ur": "Urdu"}
INSTRUCTION_MAX = 1000
TEXT_MAX = 8000
# Knowledge articles a reply draft may draw its next steps from (only ones the technician may
# read: the AI search applies the knowledge base's reader rule before ranking).
ARTICLES_MAX = 3
# Nearer than this by meaning, or the article is not about it. Tuned on the showcase with bge-m3
# (2026-12-03): the right articles scored 0.57-0.63 (VPN drops, a paper jam, a password prompt),
# the wrong ones up to 0.54 (a VPN article for a Wi-Fi fault, two-step sign-in for a new starter).
ARTICLE_MIN_SCORE = 0.56
ARTICLE_CHARS = 1500

STYLES: dict[Style, str] = {
    "correct": "Correct its spelling, grammar and punctuation. Change nothing else.",
    "shorter": "Make it shorter and clearer, keeping every fact.",
    "longer": "Make it fuller and clearer, adding no new facts.",
    "formal": "Make it more formal and polite, keeping every fact.",
    "friendly": "Make it warmer and friendlier, keeping every fact.",
    "translate": "Translate it, keeping every fact and the meaning exactly.",
}


def _language_line(language: Language | None) -> str:
    if language is None:
        return "Write in the language the person wrote their instruction or text in."
    return f"Write in {LANGUAGE_NAMES[language]}."


def messages_for(  # noqa: PLR0913 - the request's parts, explicit
    *,
    mode: Mode,
    kind: Kind,
    record_text: str,
    instruction: str | None,
    text: str | None,
    style: Style | None,
    language: Language | None,
    requester: str = "",
    articles: Sequence[str] = (),
) -> list[Message]:
    """The prompt: the rules, the record as the person sees it, and their request."""
    audience = (
        "a reply to the requester (they will read it)"
        if kind == "reply"
        else "an internal note for other technicians"
    )
    knowledge: list[Message] = []
    if mode == "draft" and kind == "reply":
        first = requester.split(maxsplit=1)[0] if requester.strip() else ""
        greeting = f"The requester's first name is {first}. " if first else ""
        system = (
            f"You help an IT service desk technician write {audience}. {greeting}{REPLY_SHAPE} "
            f"{_language_line(language)}"
        )
        request = f"The technician's instruction:\n{instruction}"
        if articles:
            listed = "\n\n".join(f"Article {n}:\n{a}" for n, a in enumerate(articles, 1))
            knowledge = [Message("user", f"Knowledge articles that may help:\n\n{listed}")]
    elif mode == "draft":
        system = (
            f"You help an IT service desk technician write {audience}. {RULES} "
            f"{_language_line(language)}"
        )
        request = f"Write it from this instruction:\n{instruction}"
    else:
        chosen = style or "correct"
        target = (
            _language_line(language)
            if chosen == "translate"
            else ("Keep the language it is written in.")
        )
        system = (
            f"You improve {audience} written by an IT service desk technician. {RULES} "
            f"{STYLES[chosen]} {target}"
        )
        request = f"The text:\n{text}"
    return [
        Message("system", system),
        Message("user", f"The record, as the technician sees it:\n\n{record_text}"),
        *knowledge,
        Message("user", request),
    ]


@dataclass(frozen=True)
class GatewayCall:
    """One writing-help call's parts, for the gateway's chat or stream."""

    feature: str
    messages: list[Message]
    record: Record
    names: tuple[str, ...]
    max_tokens: int
    # Who it is about (REQ-AI-032 AC2): erasing one of them clears the call's text.
    people: tuple[uuid.UUID, ...] = ()
    # REQ-AI-017: the record's conversation was over the feature's input limit; only its newest
    # part was sent, and the answer says so.
    truncated: bool = False


async def prepare(  # noqa: PLR0913 - the request's parts, explicit
    session: AsyncSession,
    subject: Subject,
    gateway: Gateway,
    *,
    record_type: str,
    record_id: uuid.UUID,
    mode: Mode,
    kind: Kind,
    instruction: str | None = None,
    text: str | None = None,
    style: Style | None = None,
    language: Language | None = None,
) -> GatewayCall:
    """The call a draft or an improvement makes (its checks first): for chat or for a stream."""
    if mode == "draft" and not (instruction or "").strip():
        raise ValidationFailed(code="ai_writing_instruction_required")
    if mode == "improve" and not (text or "").strip():
        raise ValidationFailed(code="ai_writing_text_required")
    if style == "translate" and language is None:
        raise ValidationFailed(code="ai_writing_language_required")
    source = conversation_source(record_type)
    if source is None:
        raise NotFound(code="ai_record_not_visible")
    chosen = summary_sources(await settings_row(session))
    # A reply reaches the requester: private notes never feed it (REQ-AI-025, D-077).
    sources = tuple(s for s in chosen if s != "private_notes") if kind == "reply" else chosen
    conversation = await source(session, subject, record_id, sources)
    reply = mode == "draft" and kind == "reply"
    if reply and language is None and conversation.requester_language in LANGUAGE_NAMES:
        language = conversation.requester_language
    articles = await _articles(session, subject, gateway, conversation) if reply else []
    record_text, truncated = prompt_parts(conversation, input_limit(FEATURES[mode]))
    return GatewayCall(
        feature=FEATURES[mode],
        messages=messages_for(
            mode=mode,
            kind=kind,
            record_text=record_text,
            instruction=(instruction or "").strip()[:INSTRUCTION_MAX] or None,
            text=(text or "").strip()[:TEXT_MAX] or None,
            style=style,
            language=language,
            requester=conversation.requester,
            articles=articles,
        ),
        record=Record(record_type, record_id),
        # The first name alone is said to the model too: mask it like the full names (else a
        # masked call would send "Ali" in the clear; caught by the context test).
        names=(*conversation.names, *_first_name(conversation.requester)),
        max_tokens=700,
        people=conversation.people,
        truncated=truncated,
    )


async def write(  # noqa: PLR0913 - the request's parts, explicit
    session: AsyncSession,
    subject: Subject,
    gateway: Gateway,
    *,
    record_type: str,
    record_id: uuid.UUID,
    mode: Mode,
    kind: Kind,
    instruction: str | None = None,
    text: str | None = None,
    style: Style | None = None,
    language: Language | None = None,
) -> AiAnswer:
    """A draft or an improved text for the review panel, whole (the gateway's checks first)."""
    call = await prepare(
        session, subject, gateway, record_type=record_type, record_id=record_id, mode=mode,
        kind=kind, instruction=instruction, text=text, style=style, language=language,
    )  # fmt: skip
    return await gateway.chat(
        session,
        subject,
        feature=call.feature,
        messages=call.messages,
        record=call.record,
        names=call.names,
        people=call.people,
        max_tokens=call.max_tokens,
        truncated=call.truncated,
    )


def _first_name(name: str) -> tuple[str, ...]:
    parts = name.split()
    return (parts[0],) if len(parts) > 1 else ()


async def _articles(
    session: AsyncSession, subject: Subject, gateway: Gateway, conversation: ConversationText
) -> list[str]:
    """The text of up to three knowledge articles near the record that the person may read.

    Through the gateway's search (logged, and refused like any AI call when AI may not run), which
    applies the knowledge base's reader rule before ranking; none when the search cannot run.
    """
    query = f"{conversation.title}\n{conversation.description}".strip()
    hits = await gateway.similar(
        session, subject, feature=FEATURES["draft"], source_type=ARTICLE, query=query,
        limit=ARTICLES_MAX,
    )  # fmt: skip
    near = [h.source_id for h in hits or () if h.score >= ARTICLE_MIN_SCORE]
    # A reply reaches the requester: only articles they may read too, as private notes never
    # feed a reply (REQ-AI-025, D-077; lane B's review). No requester to check: no articles.
    if not near or conversation.requester_id is None:
        return []
    requester = await subject_for(session, subject.tenant_id, conversation.requester_id)
    theirs = await readable_by(session, requester, near)
    near = [i for i in near if i in theirs]
    if not near:
        return []
    texts = await article_texts(session, near)
    return ["\n".join(texts[i])[:ARTICLE_CHARS] for i in near if texts.get(i)]
