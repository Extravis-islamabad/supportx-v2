"""The AI gateway against a real database (WP-037; REQ-AI-001, 018, 025, 027, 031).

- In order: permission, plan, switches, masking, provider, log; refusals and failures are logged
  in their own transaction, so they survive the caller's rollback.
- An external provider never sees personal data; the person sees it restored.
- A streamed answer never shows half a placeholder.
- Settings change with If-Match, history and an outbox event.
- The call log is isolated per tenant (RLS), and its text is cleared after the retention period.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Sequence
from contextlib import AbstractAsyncContextManager
from datetime import timedelta
from types import MappingProxyType
from typing import TYPE_CHECKING, cast

import asyncpg
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import (
    Conflict,
    NotFound,
    PermissionDenied,
    ServiceUnavailable,
    ValidationFailed,
)
from app.core.modules import ModuleRegistry, discover_modules
from app.core.tenancy import TenantContext
from app.main import create_app
from app.modules.ai import (
    GATEWAY_STATE,
    Gateway,
    Message,
    Record,
    register_record_access,
    unregister_record_access,
)
from app.modules.ai.domain.features import USE_WRITING
from app.modules.ai.infra.models import AiCall
from app.modules.ai.service.calls import purge_text, set_outcome
from app.modules.ai.service.erasure import erase_person
from app.modules.ai.service.providers import ChatRequest, ChatResult, FakeProvider, ProviderError
from app.modules.ai.service.settings import saved_row, settings_row, update_settings
from app.modules.identity_access.domain.policy import Grant, Subject
from app.shared.clock import system_clock
from app.shared.history import Source
from conftest import create_tenant, make_settings
from tooling.db_testing import ThrowawayDatabase

if TYPE_CHECKING:
    from app.core.database import Database

pytestmark = pytest.mark.db

# REQ-AI-028: the AI access a role gives (writing help and summaries), beside the record's.

ALL = (Grant(scope="all"),)
SOURCE: Source = "ui"


def subject(tenant: uuid.UUID, *permissions: str) -> Subject:
    return Subject(
        tenant_id=tenant,
        user_id=uuid.uuid4(),
        role_keys=frozenset({"technician"}),
        is_tenant_admin=False,
        grants=MappingProxyType(dict.fromkeys(permissions, ALL)),
    )


class ExternalFake(FakeProvider):
    """A provider outside the installation that records what it was sent."""

    name = "cloud_fake"
    external = True

    def __init__(self) -> None:
        super().__init__("cloud-model")
        self.seen: list[ChatRequest] = []

    async def chat(self, request: ChatRequest) -> ChatResult:
        self.seen.append(request)
        # Answers with the masked placeholder, as a model would when it refers to the person.
        assert "⟦PERSON_1⟧" in request.messages[-1].content
        return ChatResult("Write to ⟦PERSON_1⟧ today.", self.model)


class Broken(FakeProvider):
    async def chat(self, request: ChatRequest) -> ChatResult:
        del request
        kind = "ConnectError"
        raise ProviderError(kind)


class Chunked(FakeProvider):
    """Streams a placeholder split across two pieces."""

    external = True

    async def stream(self, request: ChatRequest) -> AsyncIterator[str]:
        del request
        for piece in ("Mail ", "⟦PER", "SON_1⟧", " now."):
            yield piece


class World:
    def __init__(
        self, app: FastAPI, db: ThrowawayDatabase, tenant: uuid.UUID, other: uuid.UUID
    ) -> None:
        self.app, self.db, self.tenant, self.other = app, db, tenant, other
        self.visible: set[uuid.UUID] = set()

    def session(self, tenant: uuid.UUID | None = None) -> AbstractAsyncContextManager[AsyncSession]:
        database: Database = self.app.state.db
        return database.tenant_session(TenantContext(tenant or self.tenant))

    def gateway(self, provider: FakeProvider) -> Gateway:
        return Gateway(provider, self.app.state.db)

    async def calls(self, tenant: uuid.UUID | None = None) -> Sequence[AiCall]:
        async with self.session(tenant) as session:
            # The features' calls; each answer's own safety check (WP-059a S2a) is apart.
            found = await session.scalars(
                select(AiCall).where(AiCall.feature != "safety_check").order_by(AiCall.created_at)
            )
            return list(found.all())


@pytest_asyncio.fixture
async def world(migrated_db: ThrowawayDatabase) -> AsyncIterator[World]:
    app = create_app(
        make_settings(database_url=migrated_db.app_url),
        ModuleRegistry.from_specs(discover_modules()),
    )
    tenant = await create_tenant(migrated_db.migrator_url, "AI A")
    other = await create_tenant(migrated_db.migrator_url, "AI B")
    visible: set[uuid.UUID] = set()

    async def incident_access(session: AsyncSession, who: Subject, record_id: uuid.UUID) -> bool:
        del session, who
        return record_id in visible

    async with app.router.lifespan_context(app):
        register_record_access("incident", incident_access)
        world = World(app, migrated_db, tenant, other)
        world.visible = visible
        try:
            yield world
        finally:
            unregister_record_access("incident")


SUMMARY = [Message("system", "Summarise."), Message("user", "Printer jams on floor 3.")]


async def _audited(world: World, action: str) -> list[object]:
    """The details of the tenant's audit entries for `action`, oldest first."""
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        rows = await conn.fetch(
            "SELECT details FROM audit_entries WHERE tenant_id = $1 AND action = $2"
            " ORDER BY occurred_at",
            world.tenant,
            action,
        )
    finally:
        await conn.close()
    return [json.loads(r["details"]) for r in rows]


async def test_the_gateway_is_started_with_the_fake_and_answers(world: World) -> None:
    gateway: Gateway = getattr(world.app.state, GATEWAY_STATE)
    assert gateway.provider.name == "fake"
    tech = subject(world.tenant, "incidents.view", USE_WRITING)
    incident = uuid.uuid4()
    world.visible.add(incident)
    async with world.session() as session:
        answer = await gateway.chat(
            session,
            tech,
            feature="conversation_summary",
            messages=SUMMARY,
            record=Record("incident", incident),
        )
    assert answer.text == "[conversation_summary] Printer jams on floor 3."
    [call] = await world.calls()
    assert (call.id, call.status, call.feature, call.user_id) == (
        answer.call_id,
        "ok",
        "conversation_summary",
        tech.user_id,
    )
    assert call.record_type == "incident"
    assert "Printer jams" in (call.masked_input or "")
    assert call.masked is False  # a local model, local masking off


async def test_refusals_come_in_order_and_are_logged_even_when_the_caller_rolls_back(
    world: World,
) -> None:
    gateway = world.gateway(FakeProvider())
    nobody = subject(world.tenant)
    with pytest.raises(PermissionDenied):
        async with world.session() as session:
            await gateway.chat(session, nobody, feature="conversation_summary", messages=SUMMARY)
    admin = subject(world.tenant, "ai.manage", "incidents.view", USE_WRITING)
    async with world.session() as session:
        row = await settings_row(session)
        await update_settings(
            session,
            admin,
            {"disabled_features": ["conversation_summary"]},
            expected_version=row.version,
            source=SOURCE,
        )
    with pytest.raises(PermissionDenied) as off:
        async with world.session() as session:
            await gateway.chat(session, admin, feature="conversation_summary", messages=SUMMARY)
    assert off.value.instance_code == "ai_feature_off"
    calls = await world.calls()
    assert [(c.status, c.error_code) for c in calls] == [
        ("refused", "permission_denied"),
        ("refused", "ai_feature_off"),
    ]
    assert all(c.masked_input is None for c in calls)  # a refused call sends nothing anywhere


async def test_an_external_model_sees_only_placeholders_and_the_person_sees_the_values(
    world: World,
) -> None:
    provider = ExternalFake()
    gateway = world.gateway(provider)
    tech = subject(world.tenant, "incidents.reply", USE_WRITING)
    async with world.session() as session:
        answer = await gateway.chat(
            session,
            tech,
            feature="reply_draft",
            messages=[Message("user", "Ali Raza (ali@example.com) cannot print.")],
            names=["Ali Raza"],
        )
    sent = provider.seen[0].messages[0].content
    assert "Ali Raza" not in sent
    assert "ali@example.com" not in sent
    assert "⟦EMAIL⟧" in sent  # removed, never restored (D-207)
    assert answer.text == "Write to Ali Raza today."
    [call] = await world.calls()
    assert call.masked is True
    assert call.masked_values == 1
    assert "ali@example.com" not in (call.masked_input or "") + (call.output or "")


async def test_a_failing_model_is_logged_and_reported_without_detail(world: World) -> None:
    gateway = world.gateway(Broken())
    tech = subject(world.tenant, "incidents.view", USE_WRITING)
    with pytest.raises(ServiceUnavailable) as raised:
        async with world.session() as session:
            await gateway.chat(session, tech, feature="conversation_summary", messages=SUMMARY)
    assert raised.value.instance_code == "ai_unavailable"
    [call] = await world.calls()
    assert (call.status, call.error_code) == ("failed", "ai_provider_unavailable")


async def test_a_stream_never_shows_half_a_placeholder(world: World) -> None:
    gateway = world.gateway(Chunked())
    tech = subject(world.tenant, "incidents.reply", USE_WRITING)
    async with world.session() as session:
        pieces = [
            piece
            async for piece in gateway.stream(
                session,
                tech,
                feature="reply_draft",
                messages=[Message("user", "Mail Sara Khan now.")],
                names=["Sara Khan"],
            )
        ]
    assert "".join(pieces) == "Mail Sara Khan now."
    assert all("⟦" not in piece and "⟧" not in piece for piece in pieces)
    [call] = await world.calls()
    assert call.status == "ok"
    assert call.output == "Mail ⟦PERSON_1⟧ now."


async def test_reading_settings_writes_nothing_and_matches_the_saved_defaults(world: World) -> None:
    """A read never writes (a portal preview's read-only transaction, D-143; a read-only tenant,
    D-201): before any change, readers get the defaults unsaved, the same as the row a change
    first saves, version included, so an If-Match read from them still matches."""
    fields = (
        "enabled",
        "disabled_features",
        "mask_local",
        "log_retention_days",
        "summary_sources",
        "store_text",
        "version",
    )
    async with world.session(world.other) as session:
        await session.execute(text("SET TRANSACTION READ ONLY"))
        read = await settings_row(session)
        assert await session.scalar(text("SELECT count(*) FROM ai_settings")) == 0
    async with world.session(world.other) as session:
        stored = await saved_row(session)
        assert [getattr(stored, f) for f in fields] == [getattr(read, f) for f in fields]


async def test_settings_need_the_right_the_version_and_valid_values(world: World) -> None:
    tech = subject(world.tenant, "incidents.view", USE_WRITING)
    admin = subject(world.tenant, "ai.manage")
    async with world.session() as session:
        row = await settings_row(session)
        assert (row.enabled, row.disabled_features, row.log_retention_days) == (True, [], 30)
        with pytest.raises(PermissionDenied):
            await update_settings(
                session, tech, {"enabled": False}, expected_version=row.version, source=SOURCE
            )
        with pytest.raises(Conflict):
            await update_settings(
                session, admin, {"enabled": False}, expected_version=99, source=SOURCE
            )
        with pytest.raises(ValidationFailed):
            await update_settings(
                session,
                admin,
                {"disabled_features": ["no_such_feature"], "log_retention_days": 999},
                expected_version=row.version,
                source=SOURCE,
            )
        saved = await update_settings(
            session,
            admin,
            {"enabled": False, "log_retention_days": 60},
            expected_version=row.version,
            source=SOURCE,
        )
        assert (saved.enabled, saved.log_retention_days, saved.version) == (False, 60, 2)
    # The app role cannot read the outbox; the admin connection checks the event.
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        events = await conn.fetch(
            "SELECT envelope->'payload'->>'changed_fields' AS fields FROM outbox_events"
            " WHERE event_type = 'ai.settings.changed' AND tenant_id = $1",
            world.tenant,
        )
    finally:
        await conn.close()
    assert [json.loads(e["fields"]) for e in events] == [["enabled", "log_retention_days"]]


async def test_the_call_log_is_isolated_by_tenant(world: World) -> None:
    gateway = world.gateway(FakeProvider())
    async with world.session() as session:
        await gateway.chat(
            session,
            subject(world.tenant, "incidents.view", USE_WRITING),
            feature="conversation_summary",
            messages=SUMMARY,
        )
    assert len(await world.calls()) == 1
    assert await world.calls(world.other) == []
    async with world.session(world.other) as session:
        changed = await session.execute(update(AiCall).values(output="tampered"))
        assert getattr(changed, "rowcount", 0) == 0
        assert await session.scalar(text("SELECT count(*) FROM ai_settings")) == 0


async def test_call_text_is_cleared_after_the_retention_period_and_the_row_stays(
    world: World,
) -> None:
    gateway = world.gateway(FakeProvider())
    tech = subject(world.tenant, "incidents.view", USE_WRITING)
    async with world.session() as session:
        old = await gateway.chat(session, tech, feature="conversation_summary", messages=SUMMARY)
        new = await gateway.chat(session, tech, feature="conversation_summary", messages=SUMMARY)
    async with world.session() as session:
        await session.execute(
            update(AiCall)
            .where(AiCall.id == old.call_id)
            .values(created_at=system_clock.now() - timedelta(days=31))
        )
    async with world.session() as session:
        assert await purge_text(session) == 1
    rows = {c.id: c for c in await world.calls()}
    assert rows[old.call_id].masked_input is None
    assert rows[old.call_id].output is None
    assert rows[old.call_id].text_purged_at is not None
    assert rows[old.call_id].status == "ok"  # counts and outcome stay
    assert rows[new.call_id].output is not None
    # D-131: the purge is audited, with how many and the retention period applied.
    assert await _audited(world, "ai.calls_purged") == [{"calls": 1, "retention_days": 30}]
    # A longer retention keeps it.
    admin = subject(world.tenant, "ai.manage")
    async with world.session() as session:
        row = await settings_row(session)
        await update_settings(
            session, admin, {"log_retention_days": 60}, expected_version=row.version, source=SOURCE
        )
        await session.execute(
            update(AiCall)
            .where(AiCall.id == new.call_id)
            .values(created_at=system_clock.now() - timedelta(days=45))
        )
    async with world.session() as session:
        assert await purge_text(session) == 0


async def test_only_the_caller_records_what_they_did_with_the_answer(world: World) -> None:
    gateway = world.gateway(FakeProvider())
    tech = subject(world.tenant, "incidents.view", USE_WRITING)
    async with world.session() as session:
        answer = await gateway.chat(session, tech, feature="conversation_summary", messages=SUMMARY)
    async with world.session() as session:
        with pytest.raises(NotFound):
            await set_outcome(session, subject(world.tenant), answer.call_id, "accepted")
    async with world.session() as session:
        await set_outcome(session, tech, answer.call_id, "edited")
    [call] = await world.calls()
    assert call.outcome == "edited"


async def test_a_record_the_subject_cannot_see_or_no_module_vouches_for_is_refused(
    world: World,
) -> None:
    gateway = world.gateway(FakeProvider())
    tech = subject(world.tenant, "incidents.view", USE_WRITING)
    for record in (Record("incident", uuid.uuid4()), Record("unvouched", uuid.uuid4())):
        with pytest.raises(NotFound):
            async with world.session() as session:
                await gateway.chat(
                    session, tech, feature="conversation_summary", messages=SUMMARY, record=record
                )
    assert [c.error_code for c in await world.calls()] == ["ai_record_not_visible"] * 2


async def test_the_log_is_masked_even_when_the_local_model_saw_plain_text(world: World) -> None:
    gateway = world.gateway(FakeProvider())  # local, local masking off
    tech = subject(world.tenant, "incidents.reply", USE_WRITING)
    async with world.session() as session:
        answer = await gateway.chat(
            session,
            tech,
            feature="reply_draft",
            messages=[Message("user", "Reply to Ali Raza at ali@example.com")],
            names=["Ali Raza"],
        )
    assert "Ali Raza" in answer.text  # the model saw the name, the person sees it
    assert "ali@example.com" not in answer.text  # never the address (D-207)
    [call] = await world.calls()
    assert call.masked is False
    for secret in ("ali@example.com", "Ali Raza"):
        assert secret not in (call.masked_input or "")
        assert secret not in (call.output or "")


async def test_an_erased_person_s_call_text_goes_at_once(world: World) -> None:
    gateway = world.gateway(FakeProvider())
    tech = subject(world.tenant, "incidents.view", USE_WRITING)
    other = subject(world.tenant, "incidents.view", USE_WRITING)
    async with world.session() as session:
        await gateway.chat(session, tech, feature="conversation_summary", messages=SUMMARY)
        await gateway.chat(session, other, feature="conversation_summary", messages=SUMMARY)
    async with world.session() as session:
        # Their call and its answer's safety check (WP-059a S2a), both theirs.
        assert await erase_person(session, tech.user_id) == 2
    assert await _audited(world, "ai.calls_erased") == [{"calls": 2}]  # D-131
    by_user = {c.user_id: c for c in await world.calls()}
    assert by_user[tech.user_id].masked_input is None
    assert by_user[tech.user_id].output is None
    assert by_user[other.user_id].masked_input is not None


async def test_another_configured_model_is_the_one_answering_and_logged(world: World) -> None:
    """D-131: a non-Qwen model by configuration only; the gateway and the log carry its name."""
    gateway = world.gateway(FakeProvider("mistral-small-3.1-24b-instruct"))
    tech = subject(world.tenant, "incidents.view", USE_WRITING)
    async with world.session() as session:
        answer = await gateway.chat(session, tech, feature="conversation_summary", messages=SUMMARY)
    assert answer.model == "mistral-small-3.1-24b-instruct"
    [call] = await world.calls()
    assert call.model == "mistral-small-3.1-24b-instruct"


# --- Haider's ⟦PERSON_1⟧ (2026-12-03): the setting holds both ways; no placeholder ever shows ---


class Recorder(FakeProvider):
    """A model that records what it was sent and answers as told (local unless set external)."""

    def __init__(self, answer: str, *, external: bool = False) -> None:
        super().__init__("recorder")
        self.answer, self.external = answer, external
        self.seen: list[ChatRequest] = []

    async def chat(self, request: ChatRequest) -> ChatResult:
        self.seen.append(request)
        return ChatResult(self.answer, self.model)


class Pieces(FakeProvider):
    """Streams the pieces given, as a model would."""

    external = True

    def __init__(self, pieces: Sequence[str]) -> None:
        super().__init__("pieces")
        self.pieces = pieces

    async def stream(self, request: ChatRequest) -> AsyncIterator[str]:
        del request
        for piece in self.pieces:
            yield piece


async def _mask_local(world: World, on: bool) -> None:
    async with world.session() as session:
        row = await saved_row(session)
        row.mask_local = on
        await session.flush()


PROMPTS = {
    "conversation_summary": [
        Message("system", "You summarise an IT service desk conversation."),
        Message("user", "Reply by Ali Raza: printer jams. Mail ali@example.com."),
    ],
    "reply_draft": [
        Message("system", "You help an IT service desk technician write a reply."),
        Message("user", "Ali Raza (ali@example.com) cannot print."),
    ],
}


@pytest.mark.parametrize("feature", sorted(PROMPTS))
async def test_local_masking_off_sends_real_names_never_contacts_and_scrubs_placeholders(
    world: World, feature: str
) -> None:
    """Haider's stack: mask_local off, and a small model copied the prompt's ⟦PERSON_1⟧.

    Names go as they are; contact details never do, whatever the setting (D-207).
    """
    await _mask_local(world, on=False)
    provider = Recorder("⟦PERSON_1⟧ says the printer jams; Ali Raza was told.")
    tech = subject(world.tenant, "incidents.view", "incidents.reply", USE_WRITING)
    async with world.session() as session:
        answer = await world.gateway(provider).chat(
            session, tech, feature=feature, messages=PROMPTS[feature], names=["Ali Raza"]
        )
    sent = " ".join(m.content for m in provider.seen[0].messages)
    assert "Ali Raza" in sent
    assert "ali@example.com" not in sent
    assert "⟦EMAIL⟧" in sent
    assert "⟦PERSON" not in sent  # nothing masked, and never told about ⟦PERSON_1⟧ (#713)
    assert "never write any contact detail" in sent  # told only about the removed contacts
    assert "⟦" not in answer.text
    assert "⟧" not in answer.text
    assert answer.text == "says the printer jams; Ali Raza was told."
    [call] = await world.calls()
    assert call.masked is False


@pytest.mark.parametrize("feature", sorted(PROMPTS))
async def test_local_masking_on_masks_tells_the_model_and_restores(
    world: World, feature: str
) -> None:
    await _mask_local(world, on=True)
    provider = Recorder("Write to ⟦EMAIL⟧ for ⟦PERSON_1⟧.")
    tech = subject(world.tenant, "incidents.view", "incidents.reply", USE_WRITING)
    async with world.session() as session:
        answer = await world.gateway(provider).chat(
            session, tech, feature=feature, messages=PROMPTS[feature], names=["Ali Raza"]
        )
    system, user = provider.seen[0].messages
    assert "Placeholders such as ⟦PERSON_1⟧" in system.content
    assert "Ali Raza" not in user.content
    assert "ali@example.com" not in user.content
    assert "⟦EMAIL⟧" in user.content
    assert answer.text == "Write to for Ali Raza."  # the address is never put back (D-207)
    [call] = await world.calls()
    assert call.masked is True


async def test_an_external_model_always_masks_whatever_the_setting(world: World) -> None:
    """REQ-AI-018: local masking off never reaches a provider outside the installation."""
    await _mask_local(world, on=False)
    provider = Recorder("Ask ⟦PERSON_1⟧.", external=True)
    tech = subject(world.tenant, "incidents.reply", USE_WRITING)
    async with world.session() as session:
        answer = await world.gateway(provider).chat(
            session,
            tech,
            feature="reply_draft",
            messages=PROMPTS["reply_draft"],
            names=["Ali Raza"],
        )
    sent = " ".join(m.content for m in provider.seen[0].messages)
    assert "Ali Raza" not in sent
    assert "ali@example.com" not in sent
    assert answer.text == "Ask Ali Raza."


WHOLE = "Mail ⟦PERSON_1⟧ now."
SPLITS = [[WHOLE[:i], WHOLE[i:]] for i in range(1, len(WHOLE))] + [
    [WHOLE[:i], WHOLE[i:j], WHOLE[j:]] for i in range(5, 14) for j in range(i + 1, 15)
]


@pytest.mark.parametrize("pieces", SPLITS)
async def test_a_placeholder_split_anywhere_is_never_shown_and_comes_back_whole(
    world: World, pieces: list[str]
) -> None:
    tech = subject(world.tenant, "incidents.reply", USE_WRITING)
    async with world.session() as session:
        shown = [
            piece
            async for piece in world.gateway(Pieces(pieces)).stream(
                session,
                tech,
                feature="reply_draft",
                messages=[Message("user", "Mail Sara Khan now.")],
                names=["Sara Khan"],
            )
        ]
    assert "".join(shown) == "Mail Sara Khan now."
    assert all("⟦" not in piece and "⟧" not in piece for piece in shown)


@pytest.mark.parametrize(
    "pieces",
    [["Mail ", "⟦EMA"], ["Mail ⟦"], ["Ask ⟦PERSON_9⟧ again."], ["Done ⟧ here."]],
    ids=["ends mid-placeholder", "ends on the bracket", "invented", "stray close"],
)
async def test_a_stream_never_shows_a_placeholder_it_cannot_fill(
    world: World, pieces: list[str]
) -> None:
    tech = subject(world.tenant, "incidents.reply", USE_WRITING)
    async with world.session() as session:
        shown = "".join(
            [
                piece
                async for piece in world.gateway(Pieces(pieces)).stream(
                    session,
                    tech,
                    feature="reply_draft",
                    messages=[Message("user", "Mail sara@example.com now.")],
                )
            ]
        )
    assert "⟦" not in shown
    assert "⟧" not in shown


# --- AI-quality PR 2: Stop, and the hold-back cap ------------------------------------------------


class Endless(FakeProvider):
    """Streams until told to stop, and records whether its stream was closed."""

    def __init__(self) -> None:
        super().__init__("endless")
        self.closed = False

    async def stream(self, request: ChatRequest) -> AsyncIterator[str]:
        del request
        try:
            while True:
                yield "word "
        finally:
            self.closed = True  # the provider's `async with` exits: the model stops


async def test_stop_closes_the_model_stream_and_logs_a_stopped_call_not_a_failure(
    world: World,
) -> None:
    from app.modules.ai.service.calls import STOPPED, is_failure  # noqa: PLC0415 - this test

    provider = Endless()
    tech = subject(world.tenant, "incidents.reply", USE_WRITING)
    async with world.session() as session:
        pieces = world.gateway(provider).stream(
            session, tech, feature="reply_draft", messages=[Message("user", "Help")]
        )
        shown = [await anext(pieces) for _ in range(3)]
        await pieces.aclose()  # what the server does when the browser aborts (Stop)
    # The answer streams, its last HARM_HOLD characters held back for the word list (#668).
    assert "".join(shown) == ("word " * 100)[: len("".join(shown))]
    assert len("".join(shown)) > 0
    assert provider.closed
    [call] = await world.calls()
    assert (call.status, call.error_code) == ("failed", STOPPED)
    assert not is_failure(call.status, call.error_code)


async def test_an_opening_bracket_never_closed_holds_back_no_more_than_a_placeholder(
    world: World,
) -> None:
    """Lane B's #713 note: a stray ⟦ must not hold the rest of the answer until the end."""
    tail = "x" * 60
    tech = subject(world.tenant, "incidents.reply", USE_WRITING)
    async with world.session() as session:
        stream = world.gateway(Pieces(["Start ⟦ never closed ", tail, " end."])).stream(
            session,
            tech,
            feature="reply_draft",
            messages=[Message("user", "Help")],
        )
        first = await anext(stream)
        second = await anext(stream)
        rest = [piece async for piece in stream]
    assert first == "Start "
    assert tail in second  # released once past HOLD_MAX, not at the end
    assert "⟦" not in "".join([first, second, *rest])


# --- lane B's #723 review: no pooled connection held while the model writes ---------------------


class Waiting(FakeProvider):
    """Streams one piece, then waits until released (a long local answer)."""

    def __init__(self) -> None:
        super().__init__("waiting")
        self.release = asyncio.Event()

    async def stream(self, request: ChatRequest) -> AsyncIterator[str]:
        del request
        # Longer than the stream's held-back tail (HARM_HOLD), so its start goes out at once.
        yield "First words of a long local answer, written slowly by a small model on a laptop. "
        await self.release.wait()
        yield "and the rest."


async def test_a_streamed_answer_holds_no_pooled_connection_while_the_model_writes(
    world: World,
) -> None:
    """With a pool of one connection, a plain request still gets it while a stream is open."""
    from app.core.database import Database, create_engine  # noqa: PLC0415 - this test only
    from app.modules.ai import (  # noqa: PLC0415
        ConversationText,
        register_conversation_source,
        unregister_conversation_source,
    )
    from app.modules.ai.api.routes import WritingIn, stream_writing  # noqa: PLC0415

    record = uuid.uuid4()
    world.visible.add(record)

    async def conversation(*_args: object) -> ConversationText:
        return ConversationText(
            record_id=record, display_id="INC-1", title="Printer jams", description="It jams.",
            entries=(), last_entry_id=None, names=(), private_included=False,
        )  # fmt: skip

    one = Database(
        create_engine(world.db.app_url, application_name="t", pool_size=1, max_overflow=0,
                      pool_timeout=3.0)
    )  # fmt: skip
    provider = Waiting()
    register_conversation_source("incident", conversation)
    try:
        response = await stream_writing(
            record_type="incident",
            record_id=record,
            body=WritingIn(mode="draft", kind="note", instruction="Help"),
            subject=subject(world.tenant, "incidents.view", "incidents.reply", USE_WRITING),
            gateway=Gateway(provider, one),
            database=one,
            tenant=TenantContext(world.tenant),
        )
        # Our route yields bytes only (NDJSON lines).
        body = cast("AsyncIterator[bytes]", aiter(response.body_iterator))
        assert b"First words" in await anext(body)  # the stream is open, the model still writing
        # The one connection is free: a plain request gets it at once (pool_timeout is 3 s).
        async with one.tenant_session(TenantContext(world.tenant)) as session:
            assert (await session.execute(text("SELECT 1"))).scalar() == 1
        provider.release.set()
        rest = b"".join([piece async for piece in body])
        assert b"and the rest." in rest
        assert b'"done": true' in rest
    finally:
        unregister_conversation_source("incident")
        await one.dispose()


async def test_req_ai_022_a_harmful_phrase_split_across_pieces_never_reaches_the_client(
    world: World,
) -> None:
    """Lane B's #668 review: checked before it is shown. A phrase the word list catches, split
    across two pieces, is refused before either half is sent; the call is logged refused."""
    tech = subject(world.tenant, "incidents.reply", USE_WRITING)
    pieces = ["All is fine now, you useless bas", "tard. Restart the router."]
    shown: list[str] = []

    async def collect(session: AsyncSession) -> None:
        async for piece in world.gateway(Pieces(pieces)).stream(
            session, tech, feature="reply_draft", messages=[Message("user", "Help")]
        ):
            # One by one, not a comprehension: what was sent before the refusal must be kept.
            shown.append(piece)  # noqa: PERF401

    async with world.session() as session:
        with pytest.raises(ValidationFailed) as refused:
            await collect(session)
    assert refused.value.instance_code == "ai_output_unsafe"
    assert shown == []  # neither half, nor the safe text before it (held back to be sure)
    [call] = await world.calls()
    assert (call.status, call.error_code) == ("refused", "ai_output_unsafe")


async def test_req_ai_022_a_long_safe_stream_still_flows_while_the_tail_is_held(
    world: World,
) -> None:
    """Holding back the last HARM_HOLD characters never stops a safe answer from streaming."""
    tech = subject(world.tenant, "incidents.reply", USE_WRITING)
    words = [f"word{i} " for i in range(60)]
    async with world.session() as session:
        shown = [
            piece
            async for piece in world.gateway(Pieces(words)).stream(
                session, tech, feature="reply_draft", messages=[Message("user", "Help")]
            )
        ]
    assert len(shown) > 10  # it streamed in pieces, not all at the end
    assert "".join(shown) == "".join(words)
