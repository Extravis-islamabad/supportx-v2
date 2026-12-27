"""Answering surveys once, from the portal or the mail link (survey engine SV2; PRT-012, D-191).

Real PostgreSQL. An invite is made the way the consumer makes it (a closure delivered to
SURVEY_SENDING); the link's token is then set to a known one, as the mail step will (the token
itself is never stored, only its hash). Once from any channel; another person's survey reads as
not found; an expired one says so; the link page never names the record; the answered event
carries the level and channel, and never the requester of an anonymous survey.
"""

import json
import uuid
from types import SimpleNamespace
from typing import Any

import asyncpg
import httpx
import pytest

from app.core.tenancy import TenantContext
from app.modules import licensing
from app.modules.work_items.domain import survey_sending as sending
from app.modules.work_items.service import realtime
from app.shared.events import EventEnvelope
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_branding_api import slug_of
from tests.db.test_incidents_api import CONSOLE, Org, World, make_org, problem
from tests.db.test_survey_sending import SURVEYS, _closed, _deliver, _survey

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, used by name

PORTAL = {"X-SupportX-Client": "portal"}
PUBLIC = "/api/v1/public/survey-links"


async def _invite(world: World, org: Org, **survey: Any) -> uuid.UUID:  # noqa: ANN401 - overrides
    """One sent invite for a closed incident of `org.requester`."""
    await _survey(world, org, **survey)
    item = await world.create(org, org.admin)
    assert await _deliver(world, _closed(org, item))
    rows = await world.sql(
        "SELECT id FROM survey_invites WHERE tenant_id = $1 AND work_item_id = $2",
        org.tenant,
        uuid.UUID(item["id"]),
    )
    return uuid.UUID(str(rows[0]["id"]))


async def _token(world: World, org: Org, invite: uuid.UUID) -> str:
    token, hashed = sending.new_token()
    await world.sql(
        "UPDATE survey_invites SET token_hash = $1 WHERE tenant_id = $2 AND id = $3",
        hashed,
        org.tenant,
        invite,
    )
    return token


async def _answer(world: World, org: Org, user: uuid.UUID, invite: uuid.UUID) -> httpx.Response:
    return await world.call(
        "POST", f"/portal/surveys/{invite}/answer", org, user,
        json={"answers": {"overall": "good"}}, headers=PORTAL,
    )  # fmt: skip


async def test_req_adm_070_ac3_a_level_added_keeps_past_answers_on_their_level(
    world: World,
) -> None:
    """REQ-ADM-070 AC3 (lane A's recipe, 2026-12-16): answers store the level's code, so adding
    a level in the middle of the scale (and relabelling one) keeps a past answer on its own
    level, in the record and in the results, never moved by position."""
    org = await make_org(world, f"Scale grows {uuid.uuid4().hex[:6]}")
    three = [
        {"code": "poor", "label": {"en": "Poor"}},
        {"code": "good", "label": {"en": "Good"}},
        {"code": "great", "label": {"en": "Great"}},
    ]
    first = await _invite(world, org, scale=three)
    answered = await world.call(
        "POST", f"/portal/surveys/{first}/answer", org, org.requester,
        json={"answers": {"overall": "good"}}, headers=PORTAL,
    )  # fmt: skip
    assert answered.status_code == 204, answered.text
    (invite,) = await world.sql("SELECT definition_id FROM survey_invites WHERE id = $1", first)
    definition = str(invite["definition_id"])
    row = (await world.call("GET", f"{SURVEYS}/{definition}", org, org.admin)).json()
    opened = await world.call(
        "POST", f"{SURVEYS}/{definition}/draft", org, org.admin,
        headers={"If-Match": f'"{row["version"]}"', **CONSOLE},
    )  # fmt: skip
    assert opened.status_code == 200, opened.text
    four = [
        {"code": "poor", "label": {"en": "Poor"}},
        {"code": "ok", "label": {"en": "OK"}},  # added in the middle
        {"code": "good", "label": {"en": "Fine"}},  # relabelled
        {"code": "great", "label": {"en": "Great"}},
    ]
    checked = await world.call(
        "POST", f"{SURVEYS}/validate?definition_id={definition}", org, org.admin,
        json={**opened.json()["draft"], "scale": four}, headers=CONSOLE,
    )  # fmt: skip
    assert checked.status_code == 200, checked.text
    assert checked.json()["warnings"] == []  # an added level is no warning; only a dropped one
    changed = await world.call(
        "PATCH", f"{SURVEYS}/{definition}", org, org.admin, json={"scale": four},
        headers={"If-Match": f'"{opened.json()["version"]}"', **CONSOLE},
    )  # fmt: skip
    assert changed.status_code == 200, changed.text
    published = await world.call(
        "POST", f"{SURVEYS}/{definition}/publish", org, org.admin,
        headers={"If-Match": f'"{changed.json()["version"]}"', **CONSOLE},
    )  # fmt: skip
    assert published.status_code == 200, published.text
    assert published.json()["published_version"] == 2
    item = await world.create(org, org.admin)
    assert await _deliver(world, _closed(org, item))
    (second,) = await world.sql(
        "SELECT id, version_number FROM survey_invites WHERE tenant_id = $1 AND work_item_id = $2",
        org.tenant,
        uuid.UUID(item["id"]),
    )
    assert second["version_number"] == 2
    answered = await world.call(
        "POST", f"/portal/surveys/{second['id']}/answer", org, org.requester,
        json={"answers": {"overall": "ok"}}, headers=PORTAL,
    )  # fmt: skip
    assert answered.status_code == 204, answered.text
    stored = await world.sql(
        "SELECT invite_id, level FROM survey_responses WHERE tenant_id = $1", org.tenant
    )
    assert {(r["invite_id"], r["level"]) for r in stored} == {(first, "good"), (second["id"], "ok")}
    results = await world.call(
        "POST", "/reports/run", org, org.admin, headers=CONSOLE,
        json={"definition": {
            "entity": "survey_response",
            "filter": {"field": "survey", "op": "eq", "value": definition},
            "group_by": [{"field": "survey_level"}],
        }},
    )  # fmt: skip
    assert results.status_code == 200, results.text
    counts = {r["keys"][0].rsplit(":", 1)[-1]: r["values"][0] for r in results.json()["rows"]}
    assert counts == {"good": 1, "ok": 1}  # the old answer is still "good", not shifted to "ok"


async def test_req_adm_070_ac2_the_api_refuses_an_answer_without_a_required_one(
    world: World,
) -> None:
    """REQ-ADM-070 AC2, the API half (the browser half is the portal's surveys.test.tsx): no
    answer to the required rating is refused with the field named, and nothing is saved."""
    org = await make_org(world, f"Answer required {uuid.uuid4().hex[:6]}")
    invite = await _invite(world, org)
    refused = await world.call(
        "POST", f"/portal/surveys/{invite}/answer", org, org.requester,
        json={"answers": {}}, headers=PORTAL,
    )  # fmt: skip
    assert refused.status_code == 422, refused.text
    assert [(e["field"], e["code"]) for e in refused.json()["errors"]] == [
        ("body.answers.overall", "required")
    ], refused.text
    saved = await world.sql(
        "SELECT count(*) AS n FROM survey_responses WHERE tenant_id = $1", org.tenant
    )
    assert saved[0]["n"] == 0


async def _answered_events(world: World, org: Org) -> list[dict[str, Any]]:
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1 AND event_type = $2 ORDER BY id",
        org.tenant,
        "work_items.survey.answered",
    )
    return [json.loads(r["envelope"])["payload"] for r in rows]


async def test_the_portal_lists_and_answers_once_and_never_someone_elses(world: World) -> None:
    org = await make_org(world, f"Answer portal {uuid.uuid4().hex[:6]}")
    invite = await _invite(world, org)

    listed = await world.call("GET", "/portal/surveys", org, org.requester, headers=PORTAL)
    assert listed.status_code == 200, listed.text
    assert [s["invite_id"] for s in listed.json()] == [str(invite)]
    others = await world.call("GET", "/portal/surveys", org, org.requester2, headers=PORTAL)
    assert others.json() == []

    assert problem(await _answer(world, org, org.requester2, invite)) == (
        404, "survey_invite_not_found",
    )  # fmt: skip
    done = await _answer(world, org, org.requester, invite)
    assert done.status_code == 204, done.text
    assert problem(await _answer(world, org, org.requester, invite)) == (
        409, "survey_already_answered",
    )  # fmt: skip
    after = await world.call("GET", "/portal/surveys", org, org.requester, headers=PORTAL)
    assert after.json() == []

    responses = await world.sql(
        "SELECT level, channel FROM survey_responses WHERE tenant_id = $1", org.tenant
    )
    assert [(r["level"], r["channel"]) for r in responses] == [("good", "portal")]
    events = await _answered_events(world, org)
    assert [(e["level"], e["channel"], e["requester_id"]) for e in events] == [
        ("good", "portal", str(org.requester))
    ]


async def test_the_link_answers_once_names_no_record_and_an_anonymous_event_no_one(
    world: World,
) -> None:
    org = await make_org(world, f"Answer link {uuid.uuid4().hex[:6]}")
    invite = await _invite(world, org, anonymous=True)
    token, slug = await _token(world, org, invite), await slug_of(world, org)

    seen = await world.client.post(f"{PUBLIC}/peek", json={"token": token, "tenant": slug})
    assert seen.status_code == 200, seen.text
    assert seen.headers["Cache-Control"] == "no-store"
    assert "work_item_id" not in seen.text  # no sign-in: never the record
    assert "display_id" not in seen.text

    done = await world.client.post(
        f"{PUBLIC}/answer",
        json={"token": token, "tenant": slug, "answers": {"overall": "poor"}},
    )
    assert done.status_code == 204, done.text
    again = await world.client.post(f"{PUBLIC}/peek", json={"token": token, "tenant": slug})
    assert again.status_code == 404  # the link works once: its token is cleared on answering
    unknown = await world.client.post(
        f"{PUBLIC}/peek", json={"token": sending.new_token()[0], "tenant": slug}
    )
    assert unknown.status_code == 404

    events = await _answered_events(world, org)
    assert [(e["level"], e["channel"], e["requester_id"]) for e in events] == [
        ("poor", "mail", None)
    ]


async def test_an_expired_survey_says_so(world: World) -> None:
    org = await make_org(world, f"Answer late {uuid.uuid4().hex[:6]}")
    invite = await _invite(world, org)
    await world.sql(
        "UPDATE survey_invites SET expires_at = now() - interval '1 minute'"
        " WHERE tenant_id = $1 AND id = $2",
        org.tenant,
        invite,
    )
    assert problem(await _answer(world, org, org.requester, invite)) == (409, "survey_expired")
    listed = await world.call("GET", "/portal/surveys", org, org.requester, headers=PORTAL)
    assert listed.json() == []


async def test_the_live_update_reaches_results_and_only_the_requesters_own_channel(
    world: World,
) -> None:
    org = await make_org(world, f"Answer live {uuid.uuid4().hex[:6]}")
    invite = await _invite(world, org, anonymous=True)
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1 AND event_type = $2",
        org.tenant,
        "work_items.survey.sent",
    )
    envelope = EventEnvelope.model_validate(json.loads(rows[0]["envelope"]))
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        effects = await realtime._survey_results_changed(envelope, session)  # noqa: SLF001 - the route itself
    sent = {(p.channel.name, p.type, p.ids) for p in effects.publications}
    assert sent == {
        (
            f"t:{org.tenant}:queue:survey_results",
            realtime.SURVEY_RESULTS_CHANGED,
            (envelope.payload["definition_id"],),
        ),
        (f"t:{org.tenant}:user:{org.requester}", realtime.MY_SURVEYS_CHANGED, (str(invite),)),
    }  # the anonymous event names no one; the requester still hears it on their own channel


async def test_d201_a_read_only_licence_refuses_the_link_answer_as_the_portal_does(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    org = await make_org(world, f"Answer ro {uuid.uuid4().hex[:6]}")
    invite = await _invite(world, org)
    token, slug = await _token(world, org, invite), await slug_of(world, org)

    async def read_only(_tenant: uuid.UUID) -> SimpleNamespace:
        return SimpleNamespace(allows_writes=False, reason=None)

    monkeypatch.setattr(licensing, "current_state", read_only)
    refused = await world.client.post(
        f"{PUBLIC}/answer",
        json={"token": token, "tenant": slug, "answers": {"overall": "good"}},
    )
    assert problem(refused) == (403, "read_only_mode")
    answered = await world.sql(
        "SELECT answered_at FROM survey_invites WHERE tenant_id = $1 AND id = $2",
        org.tenant,
        invite,
    )
    assert answered[0]["answered_at"] is None  # nothing recorded; the link still works later


async def test_adm074_a_test_send_has_no_record_and_reaches_no_record_scoped_place(
    world: World,
) -> None:
    org = await make_org(world, f"Answer test {uuid.uuid4().hex[:6]}")
    invite = await _invite(world, org)  # a real one, to borrow its definition and version
    rows = await world.sql(
        "SELECT definition_id, version_number FROM survey_invites WHERE tenant_id = $1 AND id = $2",
        org.tenant,
        invite,
    )
    token, hashed = sending.new_token()
    test = uuid.uuid4()
    await world.sql(
        "INSERT INTO survey_invites (id, tenant_id, definition_id, version_number, work_item_id,"
        " requester_id, token_hash, expires_at, is_test)"
        " VALUES ($1, $2, $3, $4, NULL, $5, $6, now() + interval '1 day', true)",
        test, org.tenant, rows[0]["definition_id"], rows[0]["version_number"], org.admin, hashed,
    )  # fmt: skip
    with pytest.raises(asyncpg.CheckViolationError):  # only a test may have no record
        await world.sql(
            "INSERT INTO survey_invites (id, tenant_id, definition_id, version_number,"
            " work_item_id, requester_id, expires_at)"
            " VALUES ($1, $2, $3, $4, NULL, $5, now() + interval '1 day')",
            uuid.uuid4(), org.tenant, rows[0]["definition_id"], rows[0]["version_number"],
            org.admin,
        )  # fmt: skip

    # Not in the portal's pending list (record-scoped), even for its own sender.
    listed = await world.call("GET", "/portal/surveys", org, org.admin, headers=PORTAL)
    assert str(test) not in listed.text

    before = len(await _answered_events(world, org))
    slug = await slug_of(world, org)
    done = await world.client.post(
        f"{PUBLIC}/answer",
        json={"token": token, "tenant": slug, "answers": {"overall": "good"}},
    )
    assert done.status_code == 204, done.text
    kept = await world.sql(
        "SELECT r.work_item_id, i.is_test FROM survey_responses r JOIN survey_invites i"
        " ON i.tenant_id = r.tenant_id AND i.id = r.invite_id WHERE r.tenant_id = $1"
        " AND r.invite_id = $2",
        org.tenant,
        test,
    )
    assert [(k["work_item_id"], k["is_test"]) for k in kept] == [(None, True)]  # marked a test
    assert len(await _answered_events(world, org)) == before  # announced nowhere (no record)


async def test_req_adm_072_a_closed_survey_says_so_in_its_own_words(world: World) -> None:
    """REQ-ADM-072 AC1-AC2: expired and already-answered refusals carry the survey's own message
    in the reader's language, else English; a survey with none leaves the generic label."""
    org = await make_org(world, f"Own words {uuid.uuid4().hex[:6]}")
    messages = {
        "expired": {"en": "This survey has closed.", "ar": "انتهى هذا الاستبيان."},
        "answered": {"en": "We already have your answer, thank you."},
        "thanks": {"en": "Thank you!"},
    }
    invite = await _invite(world, org, messages=messages)
    token, slug = await _token(world, org, invite), await slug_of(world, org)
    seen = await world.client.post(f"{PUBLIC}/peek", json={"token": token, "tenant": slug})
    assert seen.json()["survey"]["thanks"] == "Thank you!"

    # Answered (portal): then the same invite refuses with its own "answered" words, in Arabic
    # falling back to English (no Arabic was written).
    assert (await _answer(world, org, org.requester, invite)).status_code == 204
    again = await world.call(
        "POST", f"/portal/surveys/{invite}/answer?language=ar", org, org.requester,
        json={"answers": {"overall": "good"}}, headers=PORTAL,
    )  # fmt: skip
    assert problem(again) == (409, "survey_already_answered")
    assert again.json()["params"] == {"message": "We already have your answer, thank you."}

    # Expired: in the reader's language when written (one enabled survey per kind: its own org).
    org = await make_org(world, f"Own words late {uuid.uuid4().hex[:6]}")
    late = await _invite(world, org, messages=messages)
    await world.sql(
        "UPDATE survey_invites SET expires_at = now() - interval '1 minute'"
        " WHERE tenant_id = $1 AND id = $2",
        org.tenant,
        late,
    )
    refused = await world.call(
        "POST", f"/portal/surveys/{late}/answer?language=ar", org, org.requester,
        json={"answers": {"overall": "good"}}, headers=PORTAL,
    )  # fmt: skip
    assert problem(refused) == (409, "survey_expired")
    assert refused.json()["params"] == {"message": "انتهى هذا الاستبيان."}

    # A survey with no message of its own: no param, so the screen keeps its generic label.
    org = await make_org(world, f"Own words plain {uuid.uuid4().hex[:6]}")
    plain = await _invite(world, org)
    await world.sql(
        "UPDATE survey_invites SET expires_at = now() - interval '1 minute'"
        " WHERE tenant_id = $1 AND id = $2",
        org.tenant,
        plain,
    )
    generic = await _answer(world, org, org.requester, plain)
    assert problem(generic) == (409, "survey_expired")
    assert generic.json()["params"] == {}
