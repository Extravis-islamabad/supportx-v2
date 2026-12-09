"""WP-048a S2 (0230): which source wins for service requests (REQ-SLA-008).

The catalog item's SLA wins by default (Appendix A); a tenant may let a matching condition
policy win instead. The record's SLA panel says which source chose the policy.
"""

import uuid
from typing import Any

import pytest

from tests.db.test_catalog_delivery import POLICIES
from tests.db.test_incidents_api import CONSOLE, Org, World, world
from tests.db.test_service_requests_api import SR, an_item, raise_request

__all__ = ["world"]

SETTINGS = "/sla/record-types/service_request/settings"
DAY = [{"kind": "resolution", "priority": None, "amount": 1, "unit": "business_days"}]


async def _policy(world: World, org: Org, conditions: dict[str, Any]) -> dict[str, Any]:
    made = await world.call(
        "POST",
        POLICIES,
        org,
        org.admin,
        json={"name": f"S2 {uuid.uuid4().hex[:6]}", "conditions": conditions, "targets": DAY},
        headers={"Idempotency-Key": str(uuid.uuid4()), **CONSOLE},
    )
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _panel(world: World, org: Org, record: dict[str, Any]) -> dict[str, Any]:
    read = await world.call("GET", f"{SR}/{record['id']}/sla", org, org.admin)
    assert read.status_code == 200, read.text
    return dict(read.json())


async def _raise(world: World, org: Org, item: dict[str, Any]) -> dict[str, Any]:
    made = await raise_request(
        world, org, org.requester, catalog_item_id=item["id"], answers={"model": "air"}
    )
    assert made.status_code == 201, made.text
    return dict(made.json())


async def test_req_sla_008_the_items_sla_wins_until_conditions_are_set_to_win(
    world: World,
) -> None:
    """AC1 (item wins by default) and AC2 (conditions win, and the panel says so)."""
    a = world.a
    own = await _policy(world, a, {"field": "priority", "op": "eq", "value": "p1"})
    matching = await _policy(
        world, a, {"field": "requester_id", "op": "eq", "value": str(a.requester)}
    )
    item = await an_item(world, a, sla_policy_id=own["id"])

    first = await _raise(world, a, item)
    assert first["sla_policy_id"] == own["id"]
    assert (await _panel(world, a, first))["chosen_by"] == "catalog_item"

    current = (await world.call("GET", SETTINGS, a, a.admin)).json()
    assert current["item_policy_wins"] is True  # Appendix A
    turned = await world.call(
        "PATCH",
        SETTINGS,
        a,
        a.admin,
        json={"item_policy_wins": False},
        headers={"If-Match": f'"{current["version"]}"', **CONSOLE},
    )
    assert turned.status_code == 200, turned.text

    second = await _raise(world, a, item)
    assert second["sla_policy_id"] == matching["id"]
    assert (await _panel(world, a, second))["chosen_by"] == "conditions"
    # The first request keeps what it was given.
    assert (await _panel(world, a, first))["chosen_by"] == "catalog_item"


async def test_req_sla_008_with_conditions_winning_the_item_still_applies_when_none_match(
    world: World,
) -> None:
    a = world.a
    own = await _policy(world, a, {"field": "priority", "op": "eq", "value": "p1"})
    item = await an_item(world, a, sla_policy_id=own["id"])
    current = (await world.call("GET", SETTINGS, a, a.admin)).json()
    turned = await world.call(
        "PATCH",
        SETTINGS,
        a,
        a.admin,
        json={"item_policy_wins": False},
        headers={"If-Match": f'"{current["version"]}"', **CONSOLE},
    )
    assert turned.status_code == 200, turned.text
    record = await _raise(world, a, item)
    assert record["sla_policy_id"] == own["id"]
    assert (await _panel(world, a, record))["chosen_by"] == "catalog_item"


async def test_req_sla_008_with_neither_the_default_policy_applies_and_says_so(
    world: World,
) -> None:
    """AC3 here: the tenant's fallback stands in for "no SLA" (it always exists, REQ-SLA-001)."""
    a = world.a
    record = await _raise(world, a, await an_item(world, a))
    assert (await _panel(world, a, record))["chosen_by"] == "default"


async def test_the_setting_is_for_requests_only(world: World) -> None:
    a = world.a
    path = "/sla/record-types/incident/settings"
    current = (await world.call("GET", path, a, a.admin)).json()
    refused = await world.call(
        "PATCH",
        path,
        a,
        a.admin,
        json={"item_policy_wins": False},
        headers={"If-Match": f'"{current["version"]}"', **CONSOLE},
    )
    assert refused.status_code == 422, refused.text
    assert {e["field"]: e["code"] for e in refused.json()["errors"]} == {
        "body.item_policy_wins": "not_allowed"
    }


# --- REQ-SLA-030: merge and conversion ------------------------------------------------------

INCIDENT_SETTINGS = "/sla/record-types/incident/settings"


async def _incident(world: World, org: Org, priority: str) -> dict[str, Any]:
    return await world.create(
        org,
        org.admin,
        priority=priority,
        priority_reason="S2",
        technician_id=str(org.tech_a),
        group_id=str(org.ga),
    )


async def _resolution(world: World, item: dict[str, Any]) -> dict[str, Any]:
    [row] = await world.sql(
        "SELECT state, due_at, breached_at, manual_due_at, target_seconds FROM sla_targets"
        " WHERE record_id = $1 AND kind = 'resolution'",
        uuid.UUID(item["id"]),
    )
    return dict(row)


async def _merge(
    world: World, org: Org, duplicate: dict[str, Any], survivor: dict[str, Any]
) -> None:
    fresh = (await world.get(org, org.admin, duplicate)).json()
    merged = await world.call(
        "POST",
        f"/incidents/{duplicate['id']}/merge",
        org,
        org.admin,
        json={"into_id": survivor["id"], "confirm_wider_audience": True},
        headers={"If-Match": f'"{fresh["version"]}"', **CONSOLE},
    )
    assert merged.status_code == 200, merged.text


async def test_req_sla_030_ac1_a_merge_stops_the_duplicate_and_keeps_the_survivors_dates(
    world: World,
) -> None:
    a = world.a
    duplicate = await _incident(world, a, "p1")
    survivor = await _incident(world, a, "p4")
    before = await _resolution(world, survivor)
    await _merge(world, a, duplicate, survivor)
    assert (await _resolution(world, duplicate))["state"] == "stopped"
    after = await _resolution(world, survivor)
    assert (after["due_at"], after["manual_due_at"]) == (before["due_at"], None)


async def test_req_sla_030_ac2_under_strictest_the_survivor_takes_the_earlier_date(
    world: World,
) -> None:
    a = world.a
    current = (await world.call("GET", INCIDENT_SETTINGS, a, a.admin)).json()
    turned = await world.call(
        "PATCH",
        INCIDENT_SETTINGS,
        a,
        a.admin,
        json={"merge_takes_strictest": True},
        headers={"If-Match": f'"{current["version"]}"', **CONSOLE},
    )
    assert turned.status_code == 200, turned.text
    duplicate = await _incident(world, a, "p1")
    survivor = await _incident(world, a, "p4")
    theirs = (await _resolution(world, duplicate))["due_at"]
    assert theirs < (await _resolution(world, survivor))["due_at"]
    await _merge(world, a, duplicate, survivor)
    after = await _resolution(world, survivor)
    assert after["due_at"] == theirs
    # History says why: the date and the merged record it came from.
    entries = await world.history(a, survivor)
    fields = {c["field"]: c["new"] for e in entries for c in e["changes"]}
    assert fields["due_from_merge"] == duplicate["display_id"]
    assert "resolution_due_at" in fields


async def test_req_sla_030_ac3_a_conversion_matches_request_policies_and_keeps_the_breach(
    world: World,
) -> None:
    a = world.a
    incident = await _incident(world, a, "p4")
    await world.sql(
        "UPDATE sla_targets SET running_since = running_since - interval '10 days'"
        " WHERE record_id = $1 AND kind = 'resolution'",
        uuid.UUID(incident["id"]),
    )
    fresh = (await world.get(a, a.tech_a, incident)).json()
    raised = await world.patch(a, a.tech_a, fresh, priority="p1", priority_reason="Breach it")
    assert raised.status_code == 200, raised.text
    assert (await _resolution(world, incident))["breached_at"] is not None
    item = await an_item(world, a, group_id=str(a.ga))
    fresh = (await world.get(a, a.admin, incident)).json()
    done = await world.call(
        "POST",
        f"/incidents/{incident['id']}/convert",
        a,
        a.admin,
        json={"catalog_item_id": item["id"], "answers": {"model": "air"}},
        headers={"If-Match": f'"{fresh["version"]}"', **CONSOLE},
    )
    assert done.status_code == 200, done.text
    new_id = done.json()["new_id"]
    request = (await world.call("GET", f"{SR}/{new_id}/sla", a, a.admin)).json()
    policies = await world.sql(
        "SELECT record_type FROM sla_policies WHERE id = $1", uuid.UUID(request["policy_id"])
    )
    assert policies[0]["record_type"] == "service_request"
    # The incident keeps its breach: the stamp and the flag on the record.
    assert (await _resolution(world, incident))["breached_at"] is not None
    old = (await world.get(a, a.admin, incident)).json()
    assert old["resolution_breached"] is True


# --- REQ-SLA-031: policy versions and re-applying --------------------------------------------


async def _run_reapply(world: World) -> None:
    from app.core.database import Database, create_engine  # noqa: PLC0415 - test-only
    from app.modules.sla.service.reapply import run_sla_reapply_jobs  # noqa: PLC0415

    database = Database(
        create_engine(world.db.app_url, application_name="test", use_null_pool=True)
    )
    try:
        await run_sla_reapply_jobs(database, world.app.state.settings)
    finally:
        await database.dispose()


async def _default_incident_policy(world: World, org: Org) -> dict[str, Any]:
    rows = (await world.call("GET", "/sla/record-types/incident/policies", org, org.admin)).json()
    return dict(next(p for p in rows if p["fallback"]))


async def test_req_sla_031_running_records_keep_their_version_until_re_applied(
    world: World,
) -> None:
    import json  # noqa: PLC0415

    from app.core.tenancy import TenantContext  # noqa: PLC0415
    from app.modules.sla.service.realtime import REAPPLY, ROUTES  # noqa: PLC0415
    from app.shared.events import EventEnvelope  # noqa: PLC0415
    from app.shared.realtime import personal  # noqa: PLC0415

    a = world.a
    item = await _incident(world, a, "p1")
    closed_later = await _incident(world, a, "p1")
    before = await _resolution(world, item)
    first = await _panel_incident(world, a, item)
    policy = await _default_incident_policy(world, a)
    assert first["policy_version"] == policy["version"]
    # AC1: a new version (P1 resolution 2 hours) leaves the running record as it was.
    changed = await world.call(
        "PATCH",
        f"/sla/policies/{policy['id']}",
        a,
        a.admin,
        json={"targets": [{"kind": "resolution", "priority": "p1", "amount": 2, "unit": "hours"}]},
        headers={"If-Match": f'"{policy["version"]}"', **CONSOLE},
    )
    assert changed.status_code == 200, changed.text
    assert (await _resolution(world, item))["due_at"] == before["due_at"]
    # One record closes before the job runs: skipped, never forced.
    closed = await world.act(a, a.tech_a, closed_later, "resolve")
    assert closed.status_code == 200, closed.text

    # The confirmation first says how many open records would move (QA 12-08, F3); nothing runs.
    counted = await world.call(
        "GET", f"/sla/record-types/incident/policies/{policy['id']}/reapply-count", a, a.admin
    )
    assert counted.status_code == 200, counted.text
    assert counted.json() == {"open_records": 1, "policy_version": policy["version"] + 1}
    assert (await _panel_incident(world, a, item))["policy_version"] == policy["version"]

    # AC2: re-apply as a background job.
    started = await world.call(
        "POST",
        f"/sla/record-types/incident/policies/{policy['id']}/reapply",
        a,
        a.admin,
        json={},
        headers={"Idempotency-Key": str(uuid.uuid4()), **CONSOLE},
    )
    assert started.status_code == 202, started.text
    job = started.json()
    assert (job["status"], job["total"]) == ("queued", 1)  # the closed one isn't asked for
    await _run_reapply(world)
    done = (await world.call("GET", f"/sla/reapply-jobs/{job['id']}", a, a.admin)).json()
    assert (done["status"], done["processed"], done["done_count"]) == ("done", 1, 1)
    after = await _panel_incident(world, a, item)
    assert (after["policy_version"], after["reason"]) == (policy["version"] + 1, "policy_changed")
    # The new version's target (2 hours), from the clock's start: its calendar may differ, so the
    # due date itself is not compared.
    assert before["target_seconds"] != 2 * 3600
    assert (await _resolution(world, item))["target_seconds"] == 2 * 3600
    # One history entry, from the SLA, naming the version moved to.
    lines = [
        c
        for e in await world.history(a, item)
        if e["source"] == "sla"
        for c in e["changes"]
        if c["field"] == "sla_policy_version"
    ]
    assert [(c["old"], c["new"]) for c in lines] == [(policy["version"], policy["version"] + 1)]
    # Progress went to the admin who asked, counts and IDs only.
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'sla.reapply.progressed'",
        a.tenant,
    )
    envelope = EventEnvelope.model_validate(json.loads(rows[-1]["envelope"]))
    assert set(envelope.payload) <= {"job_id", "requested_by", "status", "processed", "total"}
    route = next(r for r in ROUTES if "sla.reapply.progressed" in r.event_types)
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        effects = await route.route(envelope, session)
    assert [(p.channel, p.type) for p in effects.publications] == [
        (personal(a.tenant, a.admin), REAPPLY)
    ]


async def test_re_applying_needs_sla_manage(world: World) -> None:
    a = world.a
    policy = await _default_incident_policy(world, a)
    refused = await world.call(
        "POST",
        f"/sla/record-types/incident/policies/{policy['id']}/reapply",
        a,
        a.tech_a,
        json={},
        headers={"Idempotency-Key": str(uuid.uuid4()), **CONSOLE},
    )
    assert refused.status_code == 403, refused.text
    counted = await world.call(
        "GET", f"/sla/record-types/incident/policies/{policy['id']}/reapply-count", a, a.tech_a
    )
    assert counted.status_code == 403, counted.text


async def _panel_incident(world: World, org: Org, item: dict[str, Any]) -> dict[str, Any]:
    read = await world.call("GET", f"/incidents/{item['id']}/sla", org, org.admin)
    assert read.status_code == 200, read.text
    return dict(read.json())


# --- REQ-SLA-018 AC3 and REQ-SLA-039 ---------------------------------------------------------


async def test_req_sla_039_one_breach_event_and_the_record_shows_it_at_once(world: World) -> None:
    """AC1: one "breached" event through the outbox, and the record's result fields (which the
    reports read) carry it in the same transaction; AC2: those fields filter the list."""
    import json  # noqa: PLC0415

    import httpx  # noqa: PLC0415

    from tests.db.test_incidents_api import ids  # noqa: PLC0415

    a = world.a
    item = await _incident(world, a, "p4")
    await world.sql(
        "UPDATE sla_targets SET running_since = running_since - interval '10 days'"
        " WHERE record_id = $1 AND kind = 'resolution'",
        uuid.UUID(item["id"]),
    )
    fresh = (await world.get(a, a.tech_a, item)).json()
    raised = await world.patch(a, a.tech_a, fresh, priority="p1", priority_reason="Breach it")
    assert raised.status_code == 200, raised.text
    events = await world.sql(
        "SELECT event_type FROM outbox_events WHERE tenant_id = $1 AND aggregate_id = $2"
        " AND event_type = 'sla.target.breached'",
        a.tenant,
        item["id"],
    )
    assert len(events) == 1
    record = (await world.get(a, a.admin, item)).json()
    assert record["resolution_breached"] is True
    dsl = {"field": "resolution_breached", "op": "eq", "value": True}
    query = "?" + str(httpx.QueryParams({"filter": json.dumps(dsl)}))
    assert item["id"] in await ids(world, a, a.admin, query)


async def test_req_sla_018_ac3_paused_working_time_filters_the_list(world: World) -> None:
    import json  # noqa: PLC0415

    import httpx  # noqa: PLC0415

    from tests.db.test_incidents_api import ids  # noqa: PLC0415

    a = world.a
    item = await _incident(world, a, "p3")
    waiting = await world.act(a, a.tech_a, item, "wait_requester", "more_information", "Logs")
    assert waiting.status_code == 200, waiting.text
    # Superuser, the tenant filtered by hand: the pause began ten days ago, so it spans working
    # hours whatever the time of day the test runs.
    await world.sql(
        "UPDATE sla_targets SET paused_since = paused_since - interval '10 days'"
        " WHERE tenant_id = $1 AND record_id = $2 AND kind = 'resolution'",
        a.tenant,
        uuid.UUID(item["id"]),
    )
    fresh = (await world.get(a, a.tech_a, item)).json()
    resumed = await world.act(a, a.tech_a, fresh, "resume", None, None)
    assert resumed.status_code == 200, resumed.text
    stamped = (await world.get(a, a.admin, item)).json()["sla_paused_seconds"]
    assert stamped > 0
    dsl = {"field": "sla_paused_seconds", "op": "gte", "value": 1}
    query = "?" + str(httpx.QueryParams({"filter": json.dumps(dsl)}))
    assert item["id"] in await ids(world, a, a.admin, query)


# --- lane B's #757 review: rights at run time, and RLS on sla_reapply_jobs ------------------


async def _queued_job(
    world: World, org: Org, by: uuid.UUID
) -> tuple[dict[str, Any], dict[str, Any]]:
    """An open incident on an older version of the default policy, and a job `by` asked for."""
    item = await _incident(world, org, "p1")
    policy = await _default_incident_policy(world, org)
    changed = await world.call(
        "PATCH",
        f"/sla/policies/{policy['id']}",
        org,
        org.admin,
        json={"targets": [{"kind": "resolution", "priority": "p1", "amount": 2, "unit": "hours"}]},
        headers={"If-Match": f'"{policy["version"]}"', **CONSOLE},
    )
    assert changed.status_code == 200, changed.text
    started = await world.call(
        "POST",
        f"/sla/record-types/incident/policies/{policy['id']}/reapply",
        org,
        by,
        json={},
        headers={"Idempotency-Key": str(uuid.uuid4()), **CONSOLE},
    )
    assert started.status_code == 202, started.text
    assert started.json()["status"] == "queued"
    return item, dict(started.json())


async def _panel_version(world: World, org: Org, item: dict[str, Any]) -> int:
    return int((await _panel_incident(world, org, item))["policy_version"])


async def test_a_job_stops_when_its_admin_loses_sla_manage(world: World) -> None:
    from tests.db.test_incidents_api import role  # noqa: PLC0415

    a = world.a
    granted = await role(world, a, "SLA admin", [("sla.manage", "all"), ("sla.view", "all")])
    put = await world.call("PUT", f"/users/{a.tech_a}/roles/{granted}", a, a.admin)
    assert put.status_code in {200, 204}, put.text
    item, job = await _queued_job(world, a, a.tech_a)
    version = await _panel_version(world, a, item)
    removed = await world.call("DELETE", f"/users/{a.tech_a}/roles/{granted}", a, a.admin)
    assert removed.status_code in {200, 204}, removed.text
    await _run_reapply(world)
    done = (await world.call("GET", f"/sla/reapply-jobs/{job['id']}", a, a.admin)).json()
    assert (done["status"], done["failure_code"], done["processed"]) == ("failed", "rights_lost", 0)
    assert await _panel_version(world, a, item) == version  # untouched


async def test_a_job_stops_when_its_admin_is_deactivated(world: World) -> None:
    from tests.db.test_incidents_api import role  # noqa: PLC0415

    a = world.a
    granted = await role(world, a, "SLA admin 2", [("sla.manage", "all"), ("sla.view", "all")])
    put = await world.call("PUT", f"/users/{a.tech_a}/roles/{granted}", a, a.admin)
    assert put.status_code in {200, 204}, put.text
    item, job = await _queued_job(world, a, a.tech_a)
    version = await _panel_version(world, a, item)
    await world.sql(  # superuser: the tenant filtered by hand
        "UPDATE users SET status = 'disabled' WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        a.tech_a,
    )
    await _run_reapply(world)
    done = (await world.call("GET", f"/sla/reapply-jobs/{job['id']}", a, a.admin)).json()
    assert (done["status"], done["failure_code"]) == ("failed", "rights_lost")
    assert await _panel_version(world, a, item) == version


async def test_reapply_jobs_are_isolated_by_rls(world: World) -> None:
    import pytest  # noqa: PLC0415
    from sqlalchemy import text  # noqa: PLC0415

    from app.core.tenancy import TenantContext  # noqa: PLC0415

    a, b = world.a, world.b
    _, job = await _queued_job(world, a, a.admin)
    # Through the API: tenant B's admin never finds tenant A's job.
    seen = await world.call("GET", f"/sla/reapply-jobs/{job['id']}", b, b.admin)
    assert seen.status_code == 404, seen.text
    assert seen.json()["code"] == "sla_reapply_job_not_found"
    # As the app role in tenant B: nothing to read, update or delete, and no row for A.
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        assert await session.scalar(text("SELECT count(*) FROM sla_reapply_jobs")) == 0
        updated = await session.execute(text("UPDATE sla_reapply_jobs SET status = 'failed'"))
        assert updated.rowcount == 0
        with pytest.raises(Exception, match="row-level security"):
            await session.execute(
                text(
                    "INSERT INTO sla_reapply_jobs (id, tenant_id, record_type, policy_id,"
                    " policy_version, record_ids, total) VALUES (:id, :other, 'incident',"
                    " :policy, 1, '{}', 0)"
                ),
                {"id": uuid.uuid4(), "other": a.tenant, "policy": job["policy_id"]},
            )
    # DELETE is never granted: a job is kept as the record of what ran.
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        with pytest.raises(Exception, match="permission denied"):
            await session.execute(text("DELETE FROM sla_reapply_jobs"))
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        assert await session.scalar(text("SELECT count(*) FROM sla_reapply_jobs")) == 1


async def test_a_read_only_tenant_s_job_is_refused_and_can_run_again(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D-201 (lane C, #757): a job that comes to run while the licence is read-only fails with
    `read_only`, the records untouched; once restored, the admin starts it again and it runs."""
    from app.shared import tenants  # noqa: PLC0415

    a, b = world.a, world.b
    item, job = await _queued_job(world, a, a.admin)
    _, other_job = await _queued_job(world, b, b.admin)
    version = await _panel_version(world, a, item)

    async def state(tenant: uuid.UUID, _session: object) -> tenants.WriteState:
        if tenant == a.tenant:
            return tenants.WriteState(writable=False, state="read_only", reason="suspended")
        return tenants.WriteState(writable=True, state="active")

    monkeypatch.setattr(tenants, "_write_state", [state])
    await _run_reapply(world)
    refused = (await world.call("GET", f"/sla/reapply-jobs/{job['id']}", a, a.admin)).json()
    assert (refused["status"], refused["failure_code"], refused["processed"]) == (
        "failed",
        "read_only",
        0,
    )
    assert await _panel_version(world, a, item) == version  # untouched
    # Another tenant, writable, runs as normal in the same pass.
    ran = (await world.call("GET", f"/sla/reapply-jobs/{other_job['id']}", b, b.admin)).json()
    assert (ran["status"], ran["done_count"]) == ("done", 1)
    # Restored: the refused job never restarts by itself (the admin decides, as the card says).
    monkeypatch.setattr(tenants, "_write_state", [])
    await _run_reapply(world)
    still = (await world.call("GET", f"/sla/reapply-jobs/{job['id']}", a, a.admin)).json()
    assert (still["status"], still["failure_code"], still["processed"]) == (
        "failed",
        "read_only",
        0,
    )
    assert await _panel_version(world, a, item) == version
    # Asked again, it runs.
    policy = await _default_incident_policy(world, a)
    again = await world.call(
        "POST",
        f"/sla/record-types/incident/policies/{policy['id']}/reapply",
        a,
        a.admin,
        json={},
        headers={"Idempotency-Key": str(uuid.uuid4()), **CONSOLE},
    )
    assert again.status_code == 202, again.text
    await _run_reapply(world)
    done = (await world.call("GET", f"/sla/reapply-jobs/{again.json()['id']}", a, a.admin)).json()
    assert (done["status"], done["done_count"]) == ("done", 1)
    assert await _panel_version(world, a, item) == version + 1
