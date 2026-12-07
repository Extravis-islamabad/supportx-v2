"""Survey definitions over HTTP (survey engine SV1; ADM-069 to ADM-074) and the survey tables' RLS.

Real PostgreSQL with RLS. Lane C's designer needs (2026-11-30) and the coordinator's conditions:
validate without saving; publish an immutable version; edit a published survey as one call
(409 when a draft is open); one enabled survey per record type (409); If-Match on every change;
the preview in a language with English fallback; `surveys.manage` for all of it; every new table
tenant-isolated (rule 5a, condition 3).
"""

import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import text

from app.core.tenancy import TenantContext
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import CONSOLE, Org, World, problem

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, used by name

BASE = "/surveys/definitions"
TABLES = (
    "survey_definitions",
    "survey_versions",
    "survey_counters",
    "survey_invites",
    "survey_responses",
    "survey_answers",
    "survey_free_text",
    "work_item_survey_settings",  # SV2 (0216, D-199)
)


def _body(**changes: Any) -> dict[str, Any]:  # noqa: ANN401 - test overrides
    body: dict[str, Any] = {
        "names": {"en": f"After closure {uuid.uuid4().hex[:6]}", "ar": "بعد الإغلاق"},
        "record_types": ["service_request"],
        "scale": [
            {"code": "poor", "label": {"en": "Poor"}},
            {"code": "good", "label": {"en": "Good", "ar": "جيد"}},
        ],
        "questions": [
            {
                "key": "overall",
                "kind": "rating",
                "label": {"en": "How did we do?"},
                "required": True,
            }
        ],
        "rules": {"mode": "every", "cooldown_days": 0, "expiry_days": 14},
        "low_rating_level": "poor",
    }
    body.update(changes)
    return body


async def _create(world: World, org: Org, **changes: Any) -> dict[str, Any]:  # noqa: ANN401 - overrides
    made = await world.call(
        "POST", BASE, org, org.admin, json=_body(**changes),
        headers={"Idempotency-Key": uuid.uuid4().hex, **CONSOLE},
    )  # fmt: skip
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _act(
    world: World, org: Org, row: dict[str, Any], action: str, user: uuid.UUID | None = None
) -> httpx.Response:
    return await world.call(
        "POST", f"{BASE}/{row['id']}/{action}", org, user or org.admin,
        headers={"If-Match": f'"{row["version"]}"', **CONSOLE},
    )  # fmt: skip


async def _published(world: World, org: Org, **changes: Any) -> dict[str, Any]:  # noqa: ANN401 - overrides
    row = await _create(world, org, **changes)
    done = await _act(world, org, row, "publish")
    assert done.status_code == 200, done.text
    return dict(done.json())


async def test_a_draft_saves_incomplete_validates_and_publishes_once_clean(world: World) -> None:
    a = world.a
    row = await _create(world, a, questions=[], scale=[])
    assert (row["status"], row["has_draft"], row["enabled"]) == ("draft", True, False)
    checked = await world.call(
        "POST", f"{BASE}/validate", a, a.admin, json={**row["draft"]}, headers=CONSOLE
    )
    assert checked.status_code == 200, checked.text
    codes = {(p["field"], p["code"]) for p in checked.json()["problems"]}
    assert ("questions", "invalid_count") in codes
    assert ("scale", "invalid_count") in codes
    refused = await _act(world, a, row, "publish")
    assert refused.status_code == 422  # never published with problems
    fixed = await world.call(
        "PATCH", f"{BASE}/{row['id']}", a, a.admin,
        json={"scale": _body()["scale"], "questions": _body()["questions"]},
        headers={"If-Match": f'"{row["version"]}"', **CONSOLE},
    )  # fmt: skip
    assert fixed.status_code == 200, fixed.text
    stale = await world.call(
        "PATCH", f"{BASE}/{row['id']}", a, a.admin, json={"anonymous": True},
        headers={"If-Match": f'"{row["version"]}"', **CONSOLE},
    )  # fmt: skip
    assert stale.status_code == 409  # If-Match: the save before it moved the version on
    done = await _act(world, a, fixed.json(), "publish")
    assert done.status_code == 200, done.text
    assert (done.json()["status"], done.json()["published_version"], done.json()["has_draft"]) == (
        "published", 1, False,
    )  # fmt: skip


async def test_edit_published_opens_one_draft_and_versions_stay_immutable(world: World) -> None:
    a = world.a
    row = await _published(world, a)
    opened = await _act(world, a, row, "draft")
    assert opened.status_code == 200, opened.text
    assert opened.json()["has_draft"] is True
    copied = opened.json()["draft"]["questions"]
    assert [(q["key"], q["label"]["en"]) for q in copied] == [("overall", "How did we do?")]
    again = await _act(world, a, opened.json(), "draft")
    assert problem(again) == (409, "survey_draft_exists")
    renamed = await world.call(
        "PATCH", f"{BASE}/{row['id']}", a, a.admin,
        json={"questions": [{"key": "overall", "kind": "rating", "label": {"en": "Rate us"}}]},
        headers={"If-Match": f'"{opened.json()["version"]}"', **CONSOLE},
    )  # fmt: skip
    assert renamed.status_code == 200, renamed.text
    v1 = await world.call("GET", f"{BASE}/{row['id']}/preview?version=1", a, a.admin)
    assert v1.json()["questions"][0]["label"] == "How did we do?"  # version 1 never changed
    draft = await world.call("GET", f"{BASE}/{row['id']}/preview", a, a.admin)
    assert draft.json()["questions"][0]["label"] == "Rate us"
    published = await _act(world, a, renamed.json(), "publish")
    assert published.json()["published_version"] == 2


async def test_one_enabled_survey_per_record_type(world: World) -> None:
    a = world.a
    first = await _published(world, a, record_types=["incident"])
    on = await _act(world, a, first, "enable")
    assert on.status_code == 200, on.text
    second = await _published(world, a, record_types=["incident"])
    clash = await _act(world, a, second, "enable")
    assert problem(clash) == (409, "survey_definition_conflict")
    checked = await world.call(
        "POST", f"{BASE}/validate?definition_id={second['id']}", a, a.admin,
        json={**_body(record_types=["incident"])}, headers=CONSOLE,
    )  # fmt: skip
    assert checked.status_code == 200
    assert {"field": "record_types", "code": "survey_definition_conflict"} not in (
        checked.json()["problems"]
    )
    off = await _act(world, a, on.json(), "disable")
    assert off.status_code == 200, off.text
    now = await _act(world, a, second, "enable")
    assert now.status_code == 200, now.text
    retired = await _act(world, a, now.json(), "retire")
    assert (retired.json()["status"], retired.json()["enabled"]) == ("retired", False)
    unpublished = await _create(world, a)
    assert problem(await _act(world, a, unpublished, "enable")) == (409, "survey_not_published")


async def test_lists_filter_and_preview_falls_back_to_english(world: World) -> None:
    a = world.a
    row = await _published(world, a, anonymous=True)
    listed = await world.call(
        "GET", f"{BASE}?status=published&record_type=service_request", a, a.admin
    )
    assert listed.status_code == 200, listed.text
    mine = next(d for d in listed.json() if d["id"] == row["id"])
    assert mine["anonymous"] is True
    drafts = await world.call("GET", f"{BASE}?status=draft", a, a.admin)
    assert row["id"] not in {d["id"] for d in drafts.json()}
    ar = await world.call("GET", f"{BASE}/{row['id']}/preview?language=ar&version=1", a, a.admin)
    assert [lvl["label"] for lvl in ar.json()["scale"]] == ["Poor", "جيد"]  # Arabic, else English
    bad = await world.call("GET", f"{BASE}/{row['id']}/preview?language=fr", a, a.admin)
    assert bad.status_code == 422


async def test_only_surveys_manage_reaches_any_of_it(world: World) -> None:
    a = world.a
    row = await _create(world, a)
    for method, path in (("GET", BASE), ("GET", f"{BASE}/{row['id']}"),
                         ("GET", f"{BASE}/{row['id']}/preview")):  # fmt: skip
        refused = await world.call(method, path, a, a.tech_a)
        assert refused.status_code == 403, (path, refused.text)
    made = await world.call(
        "POST", BASE, a, a.tech_a, json=_body(),
        headers={"Idempotency-Key": uuid.uuid4().hex, **CONSOLE},
    )  # fmt: skip
    assert made.status_code == 403


async def test_a_change_is_an_event_and_an_audit_entry(world: World) -> None:
    a = world.a
    row = await _published(world, a)
    events = await world.sql(
        "SELECT envelope->'payload'->>'change' AS change FROM outbox_events WHERE tenant_id = $1"
        " AND envelope->>'event_type' = 'work_items.survey_definition.changed'"
        " AND envelope->'payload'->>'definition_id' = $2 ORDER BY id",
        a.tenant, row["id"],
    )  # fmt: skip
    assert [e["change"] for e in events] == ["created", "published"]
    audits = await world.sql(
        "SELECT action FROM audit_entries WHERE tenant_id = $1 AND object_id = $2 ORDER BY id",
        a.tenant, row["id"],
    )  # fmt: skip
    assert [r["action"] for r in audits] == [
        "surveys.definition_created", "surveys.definition_published",
    ]  # fmt: skip


@pytest.mark.parametrize("table", TABLES)
async def test_every_survey_table_is_isolated_by_rls(world: World, table: str) -> None:
    a, b = world.a, world.b
    row = await _published(world, a)
    item = await world.create(a, a.admin)
    ids = {k: uuid.uuid4() for k in ("counter", "invite", "response", "answer", "text")}
    await world.sql(
        "INSERT INTO survey_counters (id, tenant_id, definition_id, count) VALUES ($1, $2, $3, 1)",
        ids["counter"], a.tenant, uuid.UUID(row["id"]),
    )  # fmt: skip
    await world.sql(
        "INSERT INTO survey_invites (id, tenant_id, definition_id, version_number, work_item_id,"
        " requester_id, expires_at) VALUES ($1, $2, $3, 1, $4, $5, now() + interval '1 day')",
        ids["invite"], a.tenant, uuid.UUID(row["id"]), uuid.UUID(item["id"]), a.requester,
    )  # fmt: skip
    await world.sql(
        "INSERT INTO survey_responses (id, tenant_id, invite_id, definition_id, work_item_id,"
        " level, channel) VALUES ($1, $2, $3, $4, $5, 'good', 'portal')",
        ids["response"], a.tenant, ids["invite"], uuid.UUID(row["id"]), uuid.UUID(item["id"]),
    )  # fmt: skip
    await world.sql(
        "INSERT INTO survey_answers (id, tenant_id, response_id, question_key, value_code)"
        " VALUES ($1, $2, $3, 'overall', 'good')",
        ids["answer"], a.tenant, ids["response"],
    )  # fmt: skip
    await world.sql(
        "INSERT INTO survey_free_text (id, tenant_id, response_id, question_key, body)"
        " VALUES ($1, $2, $3, 'why', 'all good')",
        ids["text"], a.tenant, ids["response"],
    )  # fmt: skip
    await world.sql(
        "INSERT INTO work_item_survey_settings (tenant_id) VALUES ($1) ON CONFLICT DO NOTHING",
        a.tenant,
    )
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        assert (await session.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one() > 0  # noqa: S608 - fixed table names
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        seen = await session.execute(
            text(f"SELECT count(*) FROM {table} WHERE tenant_id = :a"),  # noqa: S608 - fixed table names
            {"a": a.tenant},
        )
        assert seen.scalar_one() == 0
        changed = await session.execute(
            text(f"UPDATE {table} SET version = version WHERE tenant_id = :a"),  # noqa: S608 - fixed table names
            {"a": a.tenant},
        )
        assert changed.rowcount == 0
    other = await world.call("GET", f"{BASE}/{row['id']}", b, b.admin)
    assert problem(other) == (404, "survey_definition_not_found")


async def test_two_concurrent_enables_for_one_type_let_only_one_through(world: World) -> None:
    """Lane C's #654 review: the check is serialised per tenant (an advisory lock)."""
    import asyncio  # noqa: PLC0415 - only this test races

    a = world.a
    first = await _published(world, a, record_types=["incident"])
    second = await _published(world, a, record_types=["incident"])
    for row in (first, second):  # nothing else enabled for incidents in this tenant's run
        await world.sql(
            "UPDATE survey_definitions SET enabled = false WHERE tenant_id = $1 AND id <> $2"
            " AND 'incident' = ANY(record_types)",
            a.tenant, uuid.UUID(row["id"]),
        )  # fmt: skip
    results = await asyncio.gather(
        _act(world, a, first, "enable"), _act(world, a, second, "enable")
    )
    codes = sorted(r.status_code for r in results)
    assert codes == [200, 409], [r.text for r in results]
    enabled = await world.sql(
        "SELECT count(*) AS n FROM survey_definitions WHERE tenant_id = $1 AND enabled"
        " AND 'incident' = ANY(record_types)",
        a.tenant,
    )
    assert enabled[0]["n"] == 1


async def test_anonymity_once_published_is_never_taken_back(world: World) -> None:
    a = world.a
    row = await _published(world, a, anonymous=True)
    opened = await _act(world, a, row, "draft")
    refused = await world.call(
        "PATCH", f"{BASE}/{row['id']}", a, a.admin, json={"anonymous": False},
        headers={"If-Match": f'"{opened.json()["version"]}"', **CONSOLE},
    )  # fmt: skip
    assert problem(refused) == (409, "survey_anonymity_locked")
    version = await world.call("GET", f"{BASE}/{row['id']}/versions/1", a, a.admin)
    assert version.status_code == 200, version.text
    assert version.json()["content"]["anonymous"] is True  # the version says what was promised
    assert version.json()["content"]["questions"][0]["key"] == "overall"


async def test_republish_warns_of_dropped_levels_and_changed_kinds(world: World) -> None:
    a = world.a
    row = await _published(world, a)
    draft = _body(
        scale=[
            {"code": "good", "label": {"en": "Good"}},
            {"code": "great", "label": {"en": "Great"}},
        ],
        questions=[{"key": "overall", "kind": "yes_no", "label": {"en": "OK?"}}],
        low_rating_level=None,
    )
    checked = await world.call(
        "POST", f"{BASE}/validate?definition_id={row['id']}", a, a.admin, json=draft,
        headers=CONSOLE,
    )  # fmt: skip
    assert checked.status_code == 200, checked.text
    warned = {(w["field"], w["code"]) for w in checked.json()["warnings"]}
    assert ("scale.poor", "level_dropped") in warned
    assert ("questions[0].kind", "kind_changed") in warned


async def test_a_partial_validate_body_warns_of_nothing_it_did_not_send(world: World) -> None:
    """Lane C's #654 note 1: omitting the scale is not dropping every level."""
    a = world.a
    row = await _published(world, a)
    checked = await world.call(
        "POST", f"{BASE}/validate?definition_id={row['id']}", a, a.admin,
        json={"names": {"en": "Renamed"}, "record_types": ["service_request"]}, headers=CONSOLE,
    )  # fmt: skip
    assert checked.status_code == 200, checked.text
    assert checked.json()["warnings"] == []
