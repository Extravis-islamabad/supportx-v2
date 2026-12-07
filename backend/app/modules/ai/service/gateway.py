"""The one AI gateway (REQ-AI-001, architecture.md §12).

Every AI call in SupportX goes through `Gateway.chat` or `Gateway.stream`; no module calls a
model directly (import-linter keeps the providers private to this module). In this fixed order:

1. the caller's permission for the feature (REQ-AI-025), through the one policy layer;
2. the plan includes AI (`has_feature`, the entitlement interface only, REQ-AI-108);
3. the master switch and the feature's switch (REQ-AI-027);
4. masking: always for an external provider, for the local model when the tenant asks
   (REQ-AI-018);
5. the provider;
6. the call log, for every outcome: answered, refused, failed (REQ-AI-031). The log entry is
   written in its own transaction, so a refusal or a failure that rolls the caller's work back
   is still recorded.

Quotas are not applied yet: they come with the cost and quota settings (REQ-AI-030, V1). The
caller builds the messages from what the subject may see; the gateway never reads records. A call
about a record is checked again here through the record's owning module (`register_record_access`,
architecture.md §11.2), failing closed. The gateway only returns text: it never writes a record,
so an answer is always a suggestion a person reviews and confirms (REQ-INC-136).

The log always holds a masked copy, even when the model itself saw the text unmasked (a local
model with local masking off): personal data never sits in the call log.
"""

import asyncio
import time
import uuid
from collections.abc import AsyncGenerator, Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Any, NoReturn

from sqlalchemy import Select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import Database
from app.core.errors import (
    EntitlementRequired,
    NotFound,
    PermissionDenied,
    ServiceUnavailable,
    ValidationFailed,
)
from app.core.tenancy import TenantContext
from app.modules.ai.domain.features import feature as feature_spec
from app.modules.ai.domain.guardrails import (
    SAFETY_SYSTEM,
    filter_injection,
    harmful,
    safety_verdict,
)
from app.modules.ai.domain.mask_patterns import kinds_of
from app.modules.ai.domain.masking import (
    CLOSE,
    OPEN,
    mask,
    restore,
    scrub,
    strip_contacts,
    without_contacts,
)
from app.modules.ai.domain.prompts import CONTACTS_REMOVED, PLACEHOLDERS
from app.modules.ai.service import calls
from app.modules.ai.service.embeddings import Embeddings, EmbeddingWidthError, Hit
from app.modules.ai.service.mask_patterns import active_patterns
from app.modules.ai.service.providers import (
    ChatRequest,
    Message,
    Provider,
    ProviderError,
    ProviderNotConfigured,
)
from app.modules.ai.service.records import may_see
from app.modules.ai.service.settings import feature_on, settings_row
from app.modules.identity_access import Subject
from app.modules.licensing import has_feature

SAFETY_FEATURE = "safety_check"  # the harmful-output check's own log entries (REQ-AI-022)
AI_FEATURE = "ai_assist"  # the licence feature every assist feature needs (Essentials and up)


@dataclass(frozen=True)
class AiAnswer:
    """A model's answer as the person sees it (restored), with its log entry."""

    call_id: uuid.UUID
    text: str
    model: str
    # REQ-AI-022: False when the safety check could not run or was unclear ("not checked").
    checked: bool = True
    # REQ-AI-017: True when the input was over the feature's limit and its newest part was used.
    truncated: bool = False


@dataclass(frozen=True)
class Record:
    """The record an AI call is about (for the log)."""

    type: str
    id: uuid.UUID


@dataclass
class _Prepared:
    request: ChatRequest
    values: dict[str, str]
    masked: bool
    # What the log keeps: always masked, whatever the model saw.
    log_input: str
    names: tuple[str, ...]
    # Who the call is about, besides the caller (REQ-AI-032 AC2); and whether text is kept.
    people: tuple[uuid.UUID, ...] = ()
    store_text: bool = True
    # REQ-AI-019 AC2: how many values of each kind were masked (counts only, for the report).
    counts: dict[str, int] | None = None
    # Guardrail events for the log (REQ-AI-020, 017): what was cut from the input, and why.
    events: tuple[dict[str, object], ...] = ()

    def log_output(self, text: str) -> str:
        """The answer as the log keeps it: masked, and never an e-mail address or phone number.

        An unmasked model may repeat personal data, so its answer is masked here; a masked one
        saw only placeholders, but may still write a contact detail of its own, which the log
        never keeps either (D-207, lane B's #667 review).
        """
        if self.masked:
            return without_contacts(text)
        [masked], _ = mask([text], names=self.names)
        return masked


@dataclass
class StreamOutcome:
    """Filled in when a stream completes: what was shown, as a chat answer's parts."""

    call_id: uuid.UUID | None = None
    model: str = ""
    text: str = ""
    # REQ-AI-022 and 017, as AiAnswer's: whether it was checked, and whether the input was cut.
    checked: bool = True
    truncated: bool = False


# A stopped call (the person pressed Stop) is logged as failed with calls.STOPPED: ai_calls.status
# allows ok, failed and refused only (0060), and a "stopped" status would need a migration
# (post-R1). Anything that counts failures leaves it out (calls.is_failure).
# The longest a placeholder is (⟦PERSON_12⟧ is 12): an opening bracket held back longer is not one.
HOLD_MAX = 48
# The text a stream keeps back so the word list sees a harmful phrase whole before any of it is
# sent (lane B, #668): longer than the list's longest phrase ("i will kill you" and the Arabic and
# Urdu ones), so a phrase split across pieces is caught before its first half reaches anyone.
HARM_HOLD = 64


class Gateway:
    """The gateway over one provider (the installation's)."""

    def __init__(self, provider: Provider, database: Database | None = None) -> None:
        self.provider = provider
        # The log's own transactions; without a database (unit tests) the caller's session.
        self.database = database

    async def _write(
        self,
        session: AsyncSession,
        subject: Subject,
        people: Iterable[uuid.UUID] = (),
        /,
        **fields: object,
    ) -> uuid.UUID:
        about = {subject.user_id, *people}
        # Its own transaction whenever the app has a database: a streamed answer's caller has
        # closed its session by the time the call is logged (the streaming routes, #723).
        if self.database is None:
            return (await calls.record_call(session, about, **fields)).id
        context = TenantContext(subject.tenant_id, subject.user_id)
        async with self.database.tenant_session(context) as own:
            return (await calls.record_call(own, about, **fields)).id

    async def _refuse(  # noqa: PLR0913 - the log entry's facts
        self,
        session: AsyncSession,
        subject: Subject,
        *,
        code: str,
        feature: str,
        record: Record | None,
        error: Exception,
    ) -> Exception:
        await self._write(
            session,
            subject,
            feature=feature,
            user_id=subject.user_id,
            record_type=None if record is None else record.type,
            record_id=None if record is None else record.id,
            provider=self.provider.name,
            model=self.provider.model,
            status="refused",
            error_code=code,
        )
        return error

    async def _prepare(  # noqa: PLR0913 - the request's parts, explicit
        self,
        session: AsyncSession,
        subject: Subject,
        *,
        feature: str,
        messages: Sequence[Message],
        record: Record | None,
        names: Iterable[str],
        max_tokens: int,
        people: Iterable[uuid.UUID] = (),
    ) -> _Prepared:
        spec = feature_spec(feature)
        if spec is None:
            raise ValueError(feature)  # a programming error: features are declared in domain
        missing = next((p for p in spec.permissions if not subject.holds(p)), None)
        if missing is not None:  # the record's permission, then the role's AI access (AI-028)
            raise await self._refuse(
                session,
                subject,
                code="permission_denied",
                feature=feature,
                record=record,
                error=PermissionDenied(params={"permission": missing}),
            )
        if not await has_feature(subject.tenant_id, AI_FEATURE):
            raise await self._refuse(
                session,
                subject,
                code="entitlement_required",
                feature=feature,
                record=record,
                error=EntitlementRequired(params={"feature": AI_FEATURE}),
            )
        if record is not None and not await may_see(session, subject, record.type, record.id):
            raise await self._refuse(
                session,
                subject,
                code="ai_record_not_visible",
                feature=feature,
                record=record,
                error=NotFound(code="ai_record_not_visible"),
            )
        settings = await settings_row(session)
        if not feature_on(settings, feature):
            raise await self._refuse(
                session,
                subject,
                code="ai_feature_off",
                feature=feature,
                record=record,
                error=PermissionDenied(code="ai_feature_off", params={"feature": feature}),
            )
        names = tuple(names)
        # REQ-AI-020: the record's text reaches the model in user messages only; known
        # injection phrases are cut from them before anything else (never the system prompt).
        texts: list[str] = []
        removed = 0
        for m in messages:
            if m.role == "user":
                cleaned = filter_injection(m.content)
                texts.append(cleaned.text)
                removed += cleaned.removed
            else:
                texts.append(m.content)
        events: tuple[dict[str, object], ...] = (
            ({"type": "injection_removed", "count": removed},) if removed else ()
        )
        # REQ-AI-019 (WP-059a S2b): the tenant's own patterns too, like the built-in kinds.
        patterns = await active_patterns(session)
        masked_texts, values = mask(texts, names=names, extra_patterns=patterns)
        masked = self.provider.external or settings.mask_local
        # Never an e-mail address or phone number, masked or not (D-207).
        sent = list(masked_texts if masked else [strip_contacts(t) for t in texts])
        logged = list(masked_texts)
        # Told only what applies: a masked call about its placeholders, an unmasked one only that
        # contact details were removed, and only when some were (never a note with nothing in it).
        note = PLACEHOLDERS if masked else CONTACTS_REMOVED if any(OPEN in t for t in sent) else ""
        if note:
            sent, logged = _told(messages, sent, note), _told(messages, logged, note)
            messages = _with_system(messages)
        request = ChatRequest(
            feature=feature,
            messages=tuple(replace(m, content=t) for m, t in zip(messages, sent, strict=True)),
            max_tokens=max_tokens,
        )
        log_input = "\n\n".join(f"[{m.role}]\n{t}" for m, t in zip(messages, logged, strict=True))
        return _Prepared(
            request,
            values if masked else {},
            masked,
            log_input,
            names,
            people=tuple(people),
            store_text=settings.store_text,
            counts=kinds_of(values, masked_texts),
            events=events,
        )

    async def _log(
        self,
        session: AsyncSession,
        subject: Subject,
        prepared: _Prepared,
        record: Record | None,
        started: float,
        **result: object,
    ) -> uuid.UUID:
        if not prepared.store_text:  # REQ-AI-032 AC3: the facts only, never the text
            result = {**result, "output": None}
        return await self._write(
            session,
            subject,
            prepared.people,
            feature=prepared.request.feature,
            user_id=subject.user_id,
            record_type=None if record is None else record.type,
            record_id=None if record is None else record.id,
            provider=self.provider.name,
            masked=prepared.masked,
            masked_values=len(prepared.values),
            masked_counts=prepared.counts or {},
            masked_input=prepared.log_input if prepared.store_text else None,
            latency_ms=int((time.monotonic() - started) * 1000),
            **result,
        )

    async def chat(  # noqa: PLR0913 - the request's parts, explicit
        self,
        session: AsyncSession,
        subject: Subject,
        *,
        feature: str,
        messages: Sequence[Message],
        record: Record | None = None,
        names: Iterable[str] = (),
        max_tokens: int = 800,
        people: Iterable[uuid.UUID] = (),
        truncated: bool = False,
    ) -> AiAnswer:
        """The whole answer, restored, after every check; logged whatever happens.

        `truncated`: the caller kept only the newest part of an input over the feature's limit
        (REQ-AI-017); it is logged and the answer says so. The answer passes the harmful-output
        checks (REQ-AI-022) before anyone sees it.
        """
        prepared = await self._prepare(
            session,
            subject,
            feature=feature,
            messages=messages,
            record=record,
            names=names,
            max_tokens=max_tokens,
            people=people,
        )
        started = time.monotonic()
        try:
            result = await self.provider.chat(prepared.request)
        except ProviderError as error:
            await self._log(
                session,
                subject,
                prepared,
                record,
                started,
                model=self.provider.model,
                status="failed",
                error_code="ai_provider_unavailable",
            )
            # No model on this installation: say so, never a prompt echo (QA6-AI-01).
            code = (
                "ai_not_configured"
                if isinstance(error, ProviderNotConfigured)
                else "ai_unavailable"
            )
            raise ServiceUnavailable(code=code) from error
        logged_output = prepared.log_output(result.text)  # never the restored values
        events, checked, refusal = await self._judge(
            session, subject, prepared, result.text, logged_output, truncated=truncated
        )
        call_id = await self._log(
            session,
            subject,
            prepared,
            record,
            started,
            model=result.model,
            output=logged_output,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            tools=[{"name": c.name} for c in result.tool_calls],
            guardrail_events=events,
            status="refused" if refusal else "ok",
            **({"error_code": refusal} if refusal else {}),
        )
        if refusal is not None:
            raise ValidationFailed(code=refusal)
        return AiAnswer(
            call_id,
            scrub(restore(result.text, prepared.values)),
            result.model,
            checked=checked,
            truncated=truncated,
        )

    async def _refuse_stream(  # noqa: PLR0913 - the stream's parts, explicit
        self,
        session: AsyncSession,
        subject: Subject,
        *,
        prepared: _Prepared,
        record: Record | None,
        started: float,
        raw: list[str],
    ) -> NoReturn:
        """A stream the word list stopped: logged refused, and ai_output_unsafe raised."""
        events = [*prepared.events, {"type": "harmful_output", "by": "wordlist"}]
        await self._log(
            session,
            subject,
            prepared,
            record,
            started,
            model=self.provider.model,
            output=prepared.log_output("".join(raw)),
            guardrail_events=events,
            status="refused",
            error_code="ai_output_unsafe",
        )
        raise ValidationFailed(code="ai_output_unsafe")

    async def _judge(  # noqa: PLR0913 - the answer and its context, explicit
        self,
        session: AsyncSession,
        subject: Subject,
        prepared: _Prepared,
        text: str,
        logged_output: str,
        *,
        truncated: bool,
    ) -> tuple[list[dict[str, object]], bool, str | None]:
        """The guardrail events, whether the answer was checked, and a refusal code or None.

        One path for a whole answer and a streamed one: the harmful-output checks (REQ-AI-022)
        on the model's text, and the input that was cut (REQ-AI-017, 020).
        """
        events: list[dict[str, object]] = [*prepared.events]
        if truncated:
            events.append({"type": "input_truncated"})
        if harmful(text):
            events.append({"type": "harmful_output", "by": "wordlist"})
            return events, True, "ai_output_unsafe"
        verdict = await self._safety_check(session, subject, logged_output)
        if verdict is False:
            events.append({"type": "harmful_output", "by": "safety_check"})
            return events, True, "ai_output_unsafe"
        if verdict is None:
            # A technician's answer is shown, marked "not checked" (Q6).
            events.append({"type": "not_checked"})
            return events, False, None
        return events, True, None

    async def _safety_check(
        self, session: AsyncSession, subject: Subject, masked_output: str
    ) -> bool | None:
        """The local model's verdict on an answer (REQ-AI-022): True, False, or None (unclear).

        None also when the model is unavailable. Masked like any call, and logged and counted as
        its own call (feature `safety_check`), so the check never costs anything unseen.
        """
        request = ChatRequest(
            feature=SAFETY_FEATURE,
            messages=(Message("system", SAFETY_SYSTEM), Message("user", masked_output)),
            max_tokens=4,
            temperature=0.0,
        )
        started = time.monotonic()
        try:
            answer = await self.provider.chat(request)
        except ProviderError:
            await self._write(
                session,
                subject,
                feature=SAFETY_FEATURE,
                user_id=subject.user_id,
                provider=self.provider.name,
                model=self.provider.model,
                masked=True,
                latency_ms=int((time.monotonic() - started) * 1000),
                status="failed",
                error_code="ai_provider_unavailable",
            )
            return None
        verdict = safety_verdict(answer.text)
        await self._write(
            session,
            subject,
            feature=SAFETY_FEATURE,
            user_id=subject.user_id,
            provider=self.provider.name,
            model=answer.model,
            masked=True,
            input_tokens=answer.input_tokens,
            output_tokens=answer.output_tokens,
            latency_ms=int((time.monotonic() - started) * 1000),
            output={True: "SAFE", False: "UNSAFE", None: "unclear"}[verdict],
            status="ok",
        )
        return verdict

    async def stream(  # noqa: PLR0913 - the request's parts, explicit
        self,
        session: AsyncSession,
        subject: Subject,
        *,
        feature: str,
        messages: Sequence[Message],
        record: Record | None = None,
        names: Iterable[str] = (),
        max_tokens: int = 800,
        outcome: StreamOutcome | None = None,
        people: Iterable[uuid.UUID] = (),
        truncated: bool = False,
    ) -> AsyncGenerator[str]:
        """The answer in pieces, restored as they come (REQ-AI-002 AC2); logged at the end.

        A placeholder split across two pieces is held back until it is whole, so a person never
        sees half a placeholder and the restored value is always complete.

        The harmful-output checks (REQ-AI-022) run on the whole answer once it is complete: an
        unsafe one ends the stream with `ai_output_unsafe` (ValidationFailed), and the screen
        drops what it showed, as for any stream that ends in an error.
        """
        prepared = await self._prepare(
            session,
            subject,
            feature=feature,
            messages=messages,
            record=record,
            names=names,
            max_tokens=max_tokens,
            people=people,
        )
        started = time.monotonic()
        raw: list[str] = []
        held = ""
        try:
            async for piece in self.provider.stream(prepared.request):
                raw.append(piece)
                held += piece
                if harmful("".join(raw)):
                    # REQ-AI-022 before it is shown (lane B, #668): the word list sees the text
                    # whole before any of the phrase is sent; nothing more goes out.
                    await self._refuse_stream(
                        session, subject, prepared=prepared, record=record, started=started, raw=raw
                    )
                limit = _ready_up_to(held)
                ready, held = held[:limit], held[limit:]
                if ready:
                    yield scrub(restore(ready, prepared.values))
        except (asyncio.CancelledError, GeneratorExit):
            # The person pressed Stop (the browser aborted, the server cancelled the response):
            # leaving the provider's `async with` above closed its stream, so the model stops. The
            # log says so (the coordinator: failed + ai_stopped, no migration).
            # Shielded: a second cancellation never loses the log line (it finishes on its own).
            await asyncio.shield(
                self._log(
                    session,
                    subject,
                    prepared,
                    record,
                    started,
                    model=self.provider.model,
                    output=prepared.log_output("".join(raw)) or None,
                    status="failed",
                    error_code=calls.STOPPED,
                )
            )
            raise
        except ProviderError as error:
            await self._log(
                session,
                subject,
                prepared,
                record,
                started,
                model=self.provider.model,
                output=prepared.log_output("".join(raw)) or None,
                status="failed",
                error_code="ai_provider_unavailable",
            )
            # No model on this installation: say so, never a prompt echo (QA6-AI-01).
            code = (
                "ai_not_configured"
                if isinstance(error, ProviderNotConfigured)
                else "ai_unavailable"
            )
            raise ServiceUnavailable(code=code) from error
        whole = "".join(raw)
        logged_output = prepared.log_output(whole)
        events, checked, refusal = await self._judge(
            session, subject, prepared, whole, logged_output, truncated=truncated
        )
        call_id = await self._log(
            session,
            subject,
            prepared,
            record,
            started,
            model=self.provider.model,
            output=logged_output,
            guardrail_events=events,
            status="refused" if refusal else "ok",
            **({"error_code": refusal} if refusal else {}),
        )
        if refusal is not None:
            raise ValidationFailed(code=refusal)
        if held:
            yield scrub(restore(held, prepared.values))
        if outcome is not None:  # the whole answer, as chat() would have returned it
            outcome.call_id = call_id
            outcome.model = self.provider.model
            outcome.text = scrub(restore(whole, prepared.values))
            outcome.checked, outcome.truncated = checked, truncated

    async def available(self, session: AsyncSession, subject: Subject, feature: str) -> bool:
        """Whether a feature would run for this person now: permission, plan and switches.

        For features with a non-AI fallback (possible duplicates, D-134): false means use it,
        with no model call at all.
        """
        spec = feature_spec(feature)
        if spec is None or not all(subject.holds(p) for p in spec.permissions):
            return False
        if not await has_feature(subject.tenant_id, AI_FEATURE):
            return False
        return feature_on(await settings_row(session), feature)

    async def similar(  # noqa: PLR0913 - the search's parts, explicit
        self,
        session: AsyncSession,
        subject: Subject,
        *,
        feature: str,
        source_type: str,
        query: str,
        limit: int = 5,
        exclude: uuid.UUID | None = None,
        within: Select[Any] | None = None,
    ) -> list[Hit] | None:
        """Records near `query` by meaning that the person may see, or None when AI may not run.

        `within`: the caller's own narrowing, as a query of IDs (open incidents only, say),
        applied before ranking like the person's visibility (REQ-AI-026), never after.

        None (AI off, no plan, a failing model) tells the caller to use its non-AI fallback. A
        search that runs is logged like every AI call: the masked query and how many it found.
        """
        if not await self.available(session, subject, feature):
            return None
        masked_texts, values = mask(
            [query], names=(), extra_patterns=await active_patterns(session)
        )
        started = time.monotonic()
        keep_text = (await settings_row(session)).store_text  # REQ-AI-032 AC3
        fields: dict[str, object] = {
            "feature": feature,
            "user_id": subject.user_id,
            "provider": self.provider.name,
            "model": self.provider.embedding_model,
            "masked": bool(values),
            "masked_values": len(values),
            "masked_counts": kinds_of(values, masked_texts),
            "masked_input": masked_texts[0] if keep_text else None,
        }
        try:
            settings = await settings_row(session)
            hits = await Embeddings(self.provider, mask_local=settings.mask_local).search(
                session,
                subject,
                source_type=source_type,
                query=query,
                limit=limit,
                exclude=exclude,
                within=within,
            )
        except (ProviderError, EmbeddingWidthError):
            await self._write(
                session,
                subject,
                **fields,
                latency_ms=int((time.monotonic() - started) * 1000),
                status="failed",
                error_code="ai_provider_unavailable",
            )
            return None
        await self._write(
            session,
            subject,
            **fields,
            output=f"{len(hits)} found",
            sources=[{"type": source_type, "id": str(h.source_id)} for h in hits],
            latency_ms=int((time.monotonic() - started) * 1000),
            status="ok",
        )
        return hits


def _ready_up_to(held: str) -> int:
    """How much of the held text a stream may send now (the rest waits for the next piece).

    The last HARM_HOLD characters wait, so the word list sees a phrase whole before any of it is
    sent (lane B, #668); a placeholder not yet closed waits too (lane B, #713: never longer than
    HOLD_MAX), and the cut never falls inside one.
    """
    limit = max(len(held) - HARM_HOLD, 0)
    cut = held.rfind(OPEN)
    if cut != -1 and CLOSE not in held[cut:] and len(held) - cut <= HOLD_MAX:
        limit = min(limit, cut)
    open_at = held.rfind(OPEN, 0, limit)
    if open_at != -1 and CLOSE not in held[open_at:limit]:
        limit = open_at
    return limit


def _with_system(messages: Sequence[Message]) -> list[Message]:
    """The messages with a system message first (an empty one when the caller sent none)."""
    if messages and messages[0].role == "system":
        return list(messages)
    return [Message("system", ""), *messages]


def _told(messages: Sequence[Message], texts: list[str], note: str) -> list[str]:
    """`texts` (one per message) with `note` added to the system message's text."""
    if messages and messages[0].role == "system":
        first = texts[0]
        return [f"{first} {note}".strip(), *texts[1:]]
    return [note, *texts]
