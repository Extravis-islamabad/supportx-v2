"""AI logging (WP-059a S4; REQ-AI-032, 033, 034): text kept or not, erasure, outcomes, the log.

Same world as test_incidents_api.py. A conversation summary is the AI call each test makes.
"""

import json
import uuid
from typing import Any

from app.core.tenancy import TenantContext
from app.modules.ai.service.erasure import on_status_changed
from app.shared.events import EventEnvelope
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_ai_summaries_api import ai_settings, incident_with_talk, summary_path
from tests.db.test_incidents_api import CONSOLE, Org, World, problem

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixture, re-used


async def _summarise(world: World, org: Org, item: dict[str, Any]) -> None:
    made = await world.call(
        "POST", f"{summary_path(item)}/refresh", org, org.tech_a, headers=CONSOLE
    )
    assert made.status_code == 200, made.text


async def _calls(world: World, org: Org) -> list[Any]:
    return await world.sql(
        "SELECT id, user_id, masked_input, output, text_purged_at, outcome, edit_ratio, rating"
        " FROM ai_calls WHERE tenant_id = $1 AND feature = 'conversation_summary'"
        " ORDER BY created_at",
        org.tenant,
    )


async def test_req_ai_032_ac3_with_no_text_kept_a_call_keeps_only_its_facts(world: World) -> None:
    a = world.a
    await ai_settings(world, a, store_text=False)
    try:
        await _summarise(world, a, await incident_with_talk(world, a))
        (call,) = await _calls(world, a)
        assert (call["masked_input"], call["output"]) == (None, None)
        assert call["user_id"] == a.tech_a  # the facts stay
    finally:
        await ai_settings(world, a, store_text=True)


async def test_req_ai_032_ac2_erasing_the_requester_clears_calls_about_them(world: World) -> None:
    """A technician summarised the requester's incident: erasing the requester clears it."""
    a = world.a
    await _summarise(world, a, await incident_with_talk(world, a))
    (call,) = await _calls(world, a)
    about = await world.sql(
        "SELECT person_id FROM ai_call_people WHERE tenant_id = $1 AND call_id = $2",
        a.tenant,
        call["id"],
    )
    assert {r["person_id"] for r in about} >= {a.tech_a, a.requester}
    envelope = EventEnvelope.model_validate(
        {
            "event_id": str(uuid.uuid4()),
            "event_type": "identity_access.user.status_changed",
            "schema_version": 1,
            "tenant_id": str(a.tenant),
            "aggregate_type": "user",
            "aggregate_id": str(a.requester),
            "occurred_at": "2026-12-01T00:00:00Z",
            "actor": {"type": "system", "id": "erasure"},
            "payload": {"user_id": str(a.requester), "reason": "erasure"},
        }
    )
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        await on_status_changed(envelope, session)
    (after,) = await _calls(world, a)
    assert (after["masked_input"], after["output"]) == (None, None)
    assert after["text_purged_at"] is not None
    audited = await world.sql(
        "SELECT details FROM audit_entries WHERE tenant_id = $1 AND action = 'ai.calls_erased'",
        a.tenant,
    )
    assert [json.loads(r["details"]) for r in audited] == [{"calls": 1}]


async def test_ai_call_people_are_tenant_isolated(world: World) -> None:
    """Rule 5a: another tenant's session sees none of these rows."""
    a, b = world.a, world.b
    await _summarise(world, a, await incident_with_talk(world, a))
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        from sqlalchemy import func, select  # noqa: PLC0415 - this test only

        from app.modules.ai.infra.models import AiCallPerson  # noqa: PLC0415

        seen = await session.scalar(select(func.count()).select_from(AiCallPerson))
    assert seen == 0


async def test_req_ai_034_outcomes_edited_with_its_share_rejected_ignored_and_rated(
    world: World,
) -> None:
    a = world.a
    item = await incident_with_talk(world, a)
    for _ in range(3):
        await _summarise(world, a, item)
    first, second, third = (c["id"] for c in await _calls(world, a))

    async def outcome(call: uuid.UUID, **body: Any) -> int:  # noqa: ANN401 - JSON
        done = await world.call(
            "POST", f"/ai/calls/{call}/outcome", a, a.tech_a, json=body, headers=CONSOLE
        )
        return done.status_code

    assert await outcome(first, outcome="edited", edit_ratio=35, rating=1) == 204
    assert await outcome(second, outcome="discarded") == 204  # the old word
    assert await outcome(third, outcome="ignored") == 204
    assert await outcome(third, outcome="edited", edit_ratio=101) == 422
    rows = {c["id"]: c for c in await _calls(world, a)}
    assert (rows[first]["outcome"], rows[first]["edit_ratio"], rows[first]["rating"]) == (
        "edited",
        35,
        1,
    )
    assert rows[second]["outcome"] == "rejected"
    assert (rows[third]["outcome"], rows[third]["edit_ratio"]) == ("ignored", None)


async def test_req_ai_033_the_log_needs_its_permission_and_opening_one_is_audited(
    world: World,
) -> None:
    a = world.a
    await _summarise(world, a, await incident_with_talk(world, a))
    refused = await world.call("GET", "/ai/calls", a, a.tech_a)
    assert problem(refused)[0] == 403
    listed = await world.call("GET", "/ai/calls?feature=conversation_summary", a, a.admin)
    assert listed.status_code == 200, listed.text
    (entry,) = listed.json()["items"]
    assert entry["masked_input"] is not None
    opened = await world.call("GET", f"/ai/calls/{entry['id']}", a, a.admin)
    assert opened.status_code == 200, opened.text
    audited = await world.sql(
        "SELECT object_id FROM audit_entries WHERE tenant_id = $1 AND action = 'ai.call_viewed'",
        a.tenant,
    )
    assert [str(r["object_id"]) for r in audited] == [entry["id"]]
    other = await world.call("GET", f"/ai/calls/{entry['id']}", world.b, world.b.admin)
    assert problem(other) == (404, "ai_call_not_found")


async def test_d207_the_stored_log_never_holds_an_email_or_phone(world: World) -> None:
    """The coordinator's #667 condition (D-207 at write): whatever the masking setting, the AI
    log keeps neither what was sent nor what came back with an e-mail address or phone number."""
    b = world.b
    item = await world.create(
        b,
        b.tech_a,
        group_id=str(b.ga),
        description="<p>Call +92 300 1234567 or mail ali.raza@bank.example about the VPN.</p>",
    )
    for mask_local in (False, True):
        await ai_settings(world, b, mask_local=mask_local)
        await _summarise(world, b, item)
    rows = await _calls(world, b)
    assert len(rows) >= 2
    for row in rows:
        stored = f"{row['masked_input'] or ''}\n{row['output'] or ''}"
        assert "ali.raza@bank.example" not in stored
        assert "1234567" not in stored
        assert "⟦EMAIL⟧" in (row["masked_input"] or "")  # removed, not kept


async def test_d207_a_contact_the_model_writes_itself_is_never_logged(
    world: World,
    monkeypatch: Any,  # noqa: ANN401 - pytest's MonkeyPatch
) -> None:
    """Lane B's #667 review: a model that saw only placeholders may still write a contact detail
    of its own; the log never keeps it, masking on or off."""
    from app.modules.ai import GATEWAY_STATE  # noqa: PLC0415 - this test only
    from app.modules.ai.service.providers import ChatRequest, ChatResult  # noqa: PLC0415

    b = world.b
    item = await world.create(b, b.tech_a, group_id=str(b.ga), description="<p>VPN drops.</p>")
    provider = getattr(world.app.state, GATEWAY_STATE).provider

    async def invents(request: ChatRequest) -> ChatResult:
        if request.feature == "safety_check":
            return ChatResult("SAFE", provider.model)
        return ChatResult("Ask helpdesk@vendor.example or call +1 202 555 0147.", provider.model)

    monkeypatch.setattr(provider, "chat", invents)
    for mask_local in (False, True):
        await ai_settings(world, b, mask_local=mask_local)
        await _summarise(world, b, item)
    rows = await _calls(world, b)
    assert len(rows) >= 2
    for row in rows[-2:]:
        output = row["output"] or ""
        assert "helpdesk@vendor.example" not in output
        assert "555 0147" not in output
        assert "⟦EMAIL⟧" in output
