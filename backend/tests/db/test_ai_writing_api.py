"""Writing help over HTTP (WP-038, REQ-INC-136), with the recorded fake.

- A draft or an improved text comes back for the review panel; nothing is sent or saved.
- The prompt holds only what the person may see, and their instruction. A reply never reads
  private notes, even when the admin chose them for summaries; a note does then.
- Missing input, a translation without a language, and a switched-off feature are refused;
  someone who may not open the record gets 404, and someone who may not reply is refused.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_ai_summaries_api import (
    PRIVATE_NOTE,
    PUBLIC_REPLY,
    ai_settings,
    incident_with_talk,
)
from tests.db.test_conversation_api import say
from tests.db.test_incidents_api import CONSOLE, Org, World, problem, role
from tests.db.test_users_api import seed_users

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixture, re-used

ALL_SOURCES = ["description", "replies", "public_notes", "private_notes"]


def path(item: dict[str, Any]) -> str:
    return f"/ai/writing/incident/{item['id']}"


async def write(world: World, org: Org, user: Any, item: dict[str, Any], **body: Any) -> Any:  # noqa: ANN401 - JSON
    return await world.call("POST", path(item), org, user, json=body, headers=CONSOLE)


async def prompts(world: World, org: Org, feature: str) -> list[str]:
    rows = await world.sql(
        "SELECT masked_input FROM ai_calls WHERE tenant_id = $1 AND feature = $2"
        # The prompts only: a reply draft's knowledge search is logged under its feature too.
        " AND masked_input LIKE '[system]%' ORDER BY created_at",
        org.tenant,
        feature,
    )
    return [str(r["masked_input"]) for r in rows]


async def test_req_inc_136_a_reply_draft_never_reads_private_notes(world: World) -> None:
    a = world.a
    await ai_settings(world, a, summary_sources=ALL_SOURCES)
    item = await incident_with_talk(world, a)
    made = await write(
        world, a, a.tech_a, item, mode="draft", kind="reply", instruction="Say we are on it"
    )
    assert made.status_code == 200, made.text
    body = made.json()
    assert body["text"].startswith("[reply_draft]")
    assert (body["model"], len(body["call_id"])) == ("fake", 36)
    assert body["external"] is False  # REQ-AI-013: the model runs in the installation
    (sent,) = await prompts(world, a, "reply_draft")
    assert "Outlook keeps asking" in sent  # the public reply
    assert "expired certificate" not in sent  # the private note: never for a reply
    assert "Say we are on it" in sent
    assert "@" not in sent  # display names only
    note = await write(
        world, a, a.tech_a, item, mode="draft", kind="note", instruction="Summarise for the team"
    )
    assert note.status_code == 200, note.text
    assert "expired certificate" in (await prompts(world, a, "reply_draft"))[-1]
    assert PUBLIC_REPLY  # the texts the assertions above look for
    assert PRIVATE_NOTE


async def test_req_inc_136_improving_text_and_translating(world: World) -> None:
    a = world.a
    item = await incident_with_talk(world, a)
    better = await write(
        world,
        a,
        a.tech_a,
        item,
        mode="improve",
        kind="reply",
        text="we fix it soon",
        style="formal",
    )
    assert better.status_code == 200, better.text
    (sent,) = await prompts(world, a, "text_improve")
    assert "we fix it soon" in sent
    assert "more formal" in sent
    no_language = await write(
        world, a, a.tech_a, item, mode="improve", kind="reply", text="Hello", style="translate"
    )
    assert problem(no_language) == (422, "ai_writing_language_required")
    translated = await write(
        world,
        a,
        a.tech_a,
        item,
        mode="improve",
        kind="reply",
        text="Hello",
        style="translate",
        language="ar",
    )
    assert translated.status_code == 200, translated.text
    assert "Write in Arabic" in (await prompts(world, a, "text_improve"))[-1]


async def test_missing_input_and_switches_are_refused(world: World) -> None:
    a = world.a
    item = await incident_with_talk(world, a)
    assert problem(await write(world, a, a.tech_a, item, mode="draft", kind="reply")) == (
        422,
        "ai_writing_instruction_required",
    )
    assert problem(await write(world, a, a.tech_a, item, mode="improve", kind="note")) == (
        422,
        "ai_writing_text_required",
    )
    await ai_settings(world, a, disabled_features=["reply_draft"])
    off = await write(world, a, a.tech_a, item, mode="draft", kind="reply", instruction="Hi")
    assert problem(off) == (403, "ai_feature_off")
    still = await write(world, a, a.tech_a, item, mode="improve", kind="reply", text="hi there")
    assert still.status_code == 200, still.text  # the other feature has its own switch


async def test_not_visible_is_404_and_requesters_are_refused(world: World) -> None:
    a, b = world.a, world.b
    item = await incident_with_talk(world, a)
    for org, user in ((a, a.tech_b), (b, b.admin)):
        hidden = await write(world, org, user, item, mode="draft", kind="reply", instruction="Hi")
        assert hidden.status_code == 404, hidden.text
    refused = await write(world, a, a.requester, item, mode="draft", kind="reply", instruction="Hi")
    # Refused before any prompt: the staff record is not theirs to open (404, no existence leak).
    assert refused.status_code in {403, 404}, refused.text
    assert await prompts(world, a, "reply_draft") == []


async def test_req_ai_028_writing_help_needs_the_roles_ai_access(world: World) -> None:
    """REQ-AI-028 AC1, REQ-ADM-029 AC1: a role that may reply but not "use writing help" is
    refused with the permission named; giving the role that access lets it draft."""
    a = world.a
    item = await incident_with_talk(world, a)
    (person,) = await seed_users(world.db, a.tenant, [{"user_type": "technician"}])
    replies = await role(
        world, a, "Replies, no AI", [("incidents.view", "all"), ("incidents.reply", "all")]
    )
    given = await world.call("PUT", f"/users/{person}/roles/{replies}", a, a.admin)
    assert given.status_code == 204, given.text
    refused = await write(world, a, person, item, mode="draft", kind="reply", instruction="Hi")
    assert problem(refused) == (403, "permission_denied"), refused.text
    assert refused.json()["params"]["permission"] == "ai.use_writing"
    ai = await role(world, a, "Writing help", [("ai.use_writing", "all")])
    assert (await world.call("PUT", f"/users/{person}/roles/{ai}", a, a.admin)).status_code == 204
    drafted = await write(world, a, person, item, mode="draft", kind="reply", instruction="Hi")
    assert drafted.status_code == 200, drafted.text


# --- Haider, 2026-12-03: a reply draft greets, uses the record's context and the articles ------


async def test_a_reply_draft_greets_by_name_in_the_requesters_language_with_context(
    world: World,
) -> None:
    a = world.a
    item = await incident_with_talk(world, a)
    (before,) = await world.sql(
        "SELECT ui_locale FROM users WHERE tenant_id = $1 AND id = $2", a.tenant, a.requester
    )
    await world.sql(
        "UPDATE users SET ui_locale = 'ar' WHERE tenant_id = $1 AND id = $2", a.tenant, a.requester
    )
    try:
        made = await write(world, a, a.tech_a, item, mode="draft", kind="reply", instruction="Help")
        assert made.status_code == 200, made.text
    finally:
        await world.sql(
            "UPDATE users SET ui_locale = $3 WHERE tenant_id = $1 AND id = $2",
            a.tenant, a.requester, before["ui_locale"],
        )  # fmt: skip
    sent = (await prompts(world, a, "reply_draft"))[-1]
    assert "Write in Arabic." in sent  # no language chosen: the requester's
    assert "The requester's first name is ⟦PERSON_" in sent  # the log keeps it masked
    assert "greet the requester by first name" in sent
    assert "Never just restate the problem" in sent
    for line in ("Priority: ", "Status: ", "Group: "):
        assert line in sent, line
    note = await write(world, a, a.tech_a, item, mode="draft", kind="note", instruction="Help")
    assert note.status_code == 200, note.text
    assert "greet the requester" not in (await prompts(world, a, "reply_draft"))[-1]


async def test_the_record_context_never_says_what_the_persons_field_rules_withhold(
    world: World,
) -> None:
    """ADR-047 (lane A's condition): a hidden or masked field is left out of the context."""
    from dataclasses import replace  # noqa: PLC0415 - this test only
    from types import MappingProxyType  # noqa: PLC0415

    from app.core.tenancy import TenantContext  # noqa: PLC0415
    from app.modules.identity_access import subject_for  # noqa: PLC0415
    from app.modules.work_items.service.ai_sources import conversation_for  # noqa: PLC0415

    a = world.a
    item = await world.create(a, a.tech_a, group_id=str(a.ga), technician_id=str(a.tech_a))
    record = uuid.UUID(item["id"])
    async with world.app.state.db.tenant_session(TenantContext(a.tenant, a.tech_a)) as session:
        tech = await subject_for(session, a.tenant, a.tech_a)
        seen = await conversation_for(session, tech, record, ALL_SOURCES)
        rules = {
            "incident": {"technician_id": "hidden", "group_id": "masked", "priority": "hidden"}
        }
        narrowed = replace(tech, field_access=MappingProxyType(rules))
        hidden = await conversation_for(session, narrowed, record, ALL_SOURCES)
    assert seen.owner
    assert seen.group
    assert seen.priority
    assert (hidden.owner, hidden.group, hidden.priority) == ("", "", "")
    assert hidden.status == seen.status  # what no rule withholds stays


async def test_a_reply_draft_draws_only_on_articles_the_requester_may_read_too(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A reply reaches the requester: a technician-only article never feeds it (lane B's review,
    as private notes never do; REQ-AI-025, D-077), an article for all requesters does."""
    from app.modules.ai.service import writing  # noqa: PLC0415 - this test only
    from tests.db.test_ai_knowledge_index import _index  # noqa: PLC0415
    from tests.db.test_knowledge_api import _topic  # noqa: PLC0415
    from tests.db.test_knowledge_visibility import _published  # noqa: PLC0415

    # The fake model's vectors are not about meaning: take any article the search returns.
    monkeypatch.setattr(writing, "ARTICLE_MIN_SCORE", -1.0)
    # Every readable article comes back, whatever else the shared world holds (REQ-AI-026 AC2).
    monkeypatch.setattr(writing, "ARTICLES_MAX", 200)
    a = world.a
    mark = uuid.uuid4().hex[:6]
    staff = await _topic(world, a, f"Internal {mark}")
    everyone = await _topic(world, a, f"Remote {mark}", requesters="all")
    internal = await _published(world, a, a.tech_a, staff, title=f"Staff only {mark}")
    public = await _published(world, a, a.tech_a, everyone, title=f"For everyone {mark}")
    expired = await _published(world, a, a.tech_a, everyone, title=f"Expired {mark}")
    for article in (internal, public, expired):
        assert await _index(world, a, uuid.UUID(article["id"])) >= 1
    # Still indexed, but nobody may open it any more (the reader rule hides expired articles).
    await world.sql(
        "UPDATE kb_articles SET review_on = NULL, expires_on = $1 WHERE tenant_id = $2 AND id = $3",
        datetime.now(UTC).date() - timedelta(days=1),
        a.tenant,
        uuid.UUID(expired["id"]),
    )
    item = await incident_with_talk(world, a)
    made = await write(world, a, a.tech_a, item, mode="draft", kind="reply", instruction="Help")
    assert made.status_code == 200, made.text
    sent = (await prompts(world, a, "reply_draft"))[-1]
    assert "Knowledge articles that may help" in sent
    assert f"For everyone {mark}" in sent
    assert f"Staff only {mark}" not in sent  # the technician may read it; the requester may not
    # REQ-AI-026 AC2: the logged search lists only documents the technician may open.
    (search,) = await world.sql(
        "SELECT sources FROM ai_calls WHERE tenant_id = $1 AND feature = 'reply_draft'"
        " AND output LIKE '% found' ORDER BY created_at DESC LIMIT 1",
        a.tenant,
    )
    raw = search["sources"]
    logged = {entry["id"] for entry in (json.loads(raw) if isinstance(raw, str) else raw)}
    assert {internal["id"], public["id"]} <= logged
    assert expired["id"] not in logged


async def test_a_streamed_draft_comes_in_pieces_with_its_call_last(world: World) -> None:
    import json  # noqa: PLC0415 - this test only

    a = world.a
    item = await incident_with_talk(world, a)
    streamed = await world.call(
        "POST", f"{path(item)}/stream", a, a.tech_a, headers=CONSOLE,
        json={"mode": "draft", "kind": "reply", "instruction": "Say we are on it"},
    )  # fmt: skip
    assert streamed.status_code == 200, streamed.text
    lines = [json.loads(x) for x in streamed.text.splitlines() if x.strip()]
    # A short answer may come as one piece: the stream holds its last 64 characters back for the
    # word list (REQ-AI-022, #668) and sends them at the end. The words arrive whole, the call last.
    assert "".join(x["t"] for x in lines if "t" in x).startswith("[reply_draft]")
    assert lines[-1]["done"] is True
    assert len(lines[-1]["call_id"]) == 36  # for the outcome (accepted, edited, discarded)
    refused = await world.call(
        "POST", f"{path(item)}/stream", a, a.tech_a, headers=CONSOLE,
        json={"mode": "draft", "kind": "reply", "instruction": " "},
    )  # fmt: skip
    assert problem(refused) == (422, "ai_writing_instruction_required"), refused.text


# --- D-207: no e-mail address or phone number reaches any model ----------------------------------

CONTACT_VALUES = ("ali.raza@example.com", "sara@example.org", "300 1234567", "0300-7654321")
_ANY_EMAIL = r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"


async def test_d207_no_prompt_holds_an_email_or_phone_masked_or_not(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Haider, 2026-12-04: never an e-mail address or phone number to any model, whatever the
    masking setting. Summaries and drafts, whole and streamed, with local masking off and on:
    every request the model gets is checked, the texts written into the record included."""
    import re  # noqa: PLC0415 - this test only

    from app.modules.ai import GATEWAY_STATE  # noqa: PLC0415 - this test only
    from app.modules.ai.service.providers import ChatRequest, ChatResult  # noqa: PLC0415

    a = world.a
    item = await world.create(
        a,
        a.tech_a,
        group_id=str(a.ga),
        description="<p>Call me on +92 300 1234567 or mail ali.raza@example.com.</p>",
    )
    reply = await say(
        world, a, a.tech_a, item, kind="reply", body="<p>Reach sara@example.org, 0300-7654321.</p>"
    )
    assert reply.status_code == 201, reply.text
    provider = getattr(world.app.state, GATEWAY_STATE).provider
    seen: list[ChatRequest] = []
    chat, stream = provider.chat, provider.stream

    async def recording_chat(request: ChatRequest) -> ChatResult:
        seen.append(request)
        result: ChatResult = await chat(request)
        return result

    async def recording_stream(request: ChatRequest) -> Any:  # noqa: ANN401 - an async generator
        seen.append(request)
        async for piece in stream(request):
            yield piece

    monkeypatch.setattr(provider, "chat", recording_chat)
    monkeypatch.setattr(provider, "stream", recording_stream)
    summary = f"/ai/summaries/incident/{item['id']}/refresh"
    draft = {"mode": "draft", "kind": "reply", "instruction": "Tell them we are on it"}
    for mask_local in (False, True):
        await ai_settings(world, a, mask_local=mask_local)
        for method_path, body in (
            (summary, None),
            (f"{summary}/stream", None),
            (path(item), draft),
            (f"{path(item)}/stream", draft),
        ):
            answered = await world.call(
                "POST", method_path, a, a.tech_a, json=body, headers=CONSOLE
            )
            assert answered.status_code == 200, answered.text
    # 8 answers, each followed by its own harmful-output check (REQ-AI-022): every request the
    # model gets is checked, the checks' prompts included.
    assert len([r for r in seen if r.feature != "safety_check"]) == 8
    assert len([r for r in seen if r.feature == "safety_check"]) == 8
    for request in seen:
        for message in request.messages:
            for value in CONTACT_VALUES:
                assert value not in message.content, (request.feature, message.content)
            assert not re.search(_ANY_EMAIL, message.content), message.content
    # The record's own texts did reach the model, with the contact details taken out.
    assert any("Call me on ⟦PHONE⟧" in m.content for r in seen for m in r.messages)


async def test_req_ai_031_ac1_a_reply_draft_is_one_log_entry_with_every_field(world: World) -> None:
    """Tenant, feature, person, record, provider, model, masked input, output, tools, sources,
    latency, tokens, guardrail events and the human outcome. The cost estimate stays empty for a
    model with no price (the local model, the fake): `null` means "no price", by design."""
    a = world.a
    item = await incident_with_talk(world, a)
    before = await world.sql(
        "SELECT count(*) AS n FROM ai_calls WHERE tenant_id = $1 AND feature = 'reply_draft'"
        " AND masked_input LIKE '[system]%'",
        a.tenant,
    )
    made = await write(world, a, a.tech_a, item, mode="draft", kind="reply", instruction="Help")
    assert made.status_code == 200, made.text
    call_id = made.json()["call_id"]
    kept = await world.call(
        "POST",
        f"/ai/calls/{call_id}/outcome",
        a,
        a.tech_a,
        json={"outcome": "accepted"},
        headers=CONSOLE,
    )
    assert kept.status_code < 300, kept.text
    rows = await world.sql(
        "SELECT * FROM ai_calls WHERE tenant_id = $1 AND feature = 'reply_draft'"
        " AND masked_input LIKE '[system]%'",
        a.tenant,
    )
    assert len(rows) == before[0]["n"] + 1  # one entry for the draft
    (row,) = [r for r in rows if str(r["id"]) == call_id]
    assert row["tenant_id"] == a.tenant
    assert (row["feature"], row["user_id"]) == ("reply_draft", a.tech_a)
    assert (row["record_type"], str(row["record_id"])) == ("incident", item["id"])
    assert (row["provider"], row["model"]) == ("fake", "fake")
    assert row["masked_input"]
    assert row["output"]
    assert row["tools"] is not None
    assert row["sources"] is not None
    assert row["guardrail_events"] is not None
    assert row["latency_ms"] >= 0
    assert row["input_tokens"]
    assert row["output_tokens"]
    assert (row["status"], row["outcome"]) == ("ok", "accepted")
