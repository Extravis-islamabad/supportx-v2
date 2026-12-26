"""Scheduled reports (WP-035 session 4, D-100 D3). Test names cite parity file 09.

The incident world of test_reports_api.py (the real incident source). Mail goes through the real
mail foundation (app.shared.mail) into `mail_messages`; nothing connects to a mail server. The
worker's run is called directly with identity_access.subject_for, as the consumers worker does.
"""

import csv
import io
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import text

from app.core.config import Settings
from app.core.database import Database, create_engine
from app.core.tenancy import TenantContext
from app.modules.analytics.service.exports import SubjectLoader, Worker
from app.modules.analytics.service.schedules import enqueue_due, run_schedule
from app.modules.identity_access import mail_recipients, subject_for
from tests.db import test_report_exports, test_reports_api
from tests.db.test_incidents_api import CONSOLE, Org, World
from tooling.db_testing import ThrowawayDatabase

pytestmark = pytest.mark.db
world = test_reports_api.world
reports = test_reports_api.reports

OPEN = {"field": "status_category", "op": "in", "value": ["open", "paused"]}


@pytest_asyncio.fixture
async def mailing(reports: World) -> AsyncIterator[tuple[World, Settings]]:
    """The world with outgoing mail set up (the mail catcher's address, never contacted)."""
    original: Settings = reports.app.state.settings
    configured = original.model_copy(
        update={"mail_smtp_host": "127.0.0.1", "mail_from_address": "reports@supportx.test"}
    )
    reports.app.state.settings = configured
    try:
        yield reports, configured
    finally:
        reports.app.state.settings = original


def _body(org: Org, **extra: Any) -> dict[str, Any]:  # noqa: ANN401 - JSON
    return {
        "title": "Open incidents",
        "report_ref": "builtin:incidents_open_by_priority",
        "frequency": "weekly",
        "at_time": "07:00",
        "time_zone": "Asia/Riyadh",
        "start_date": "2026-10-01",
        "weekdays": [0],
        "recipient_users": [str(org.tech_a)],
        "recipient_groups": [str(org.gb)],
        "format": "csv",
        **extra,
    }


async def _run_due(
    world: World,
    migrated_db: ThrowawayDatabase,
    org: Org,
    settings: Settings,
    load_subject: SubjectLoader = subject_for,
) -> None:
    """What the minute sweep and the consumers worker do, a minute after the next run is due.

    The clock moves to the latest run due within a day of the earliest one, never further: a sweep
    more than 24 hours after a run's due time records it as skipped instead (ADR-055 §6).
    """
    database = Database(
        create_engine(migrated_db.app_url, application_name="t", use_null_pool=True)
    )
    week = datetime.now(UTC) + timedelta(days=8)
    # The runs due together: the earliest one in the week and any within a day of it. One clock
    # for all, so none of them is over a day old and recorded as skipped (lane B, #813). A run due
    # later is not due yet: on a Sunday after the weekly run's hour, the week reaches the NEXT
    # Monday, where an already-sent schedule's next run sits 7 days after a new one's (queue
    # 2026-12-13, #914). It waits for its own sweep.
    window = await world.sql(
        "SELECT max(next_run_at) AS at FROM report_schedules"
        " WHERE tenant_id = $1 AND status = 'active' AND deleted_at IS NULL"
        " AND next_run_at <= LEAST($2, ("
        "   SELECT min(next_run_at) FROM report_schedules"
        "   WHERE tenant_id = $1 AND status = 'active' AND deleted_at IS NULL"
        " ) + interval '24 hours')",
        org.tenant,
        week,
    )
    clock = week if window[0]["at"] is None else window[0]["at"] + timedelta(minutes=1)
    try:
        async with database.tenant_session(TenantContext(org.tenant)) as session:
            await enqueue_due(session, clock)
        due = await world.sql(
            "SELECT aggregate_id FROM outbox_events"
            " WHERE tenant_id = $1 AND event_type = 'analytics.report_schedule.due'",
            org.tenant,
        )
        ids = {row["aggregate_id"] for row in due}
        for schedule_id in ids:
            async with database.tenant_session(TenantContext(org.tenant)) as session:
                await run_schedule(
                    session,
                    uuid.UUID(str(schedule_id)),
                    Worker(
                        reporting=database,
                        storage=None,
                        load_subject=load_subject,
                        render_pdf=None,
                        timeout_seconds=30,
                        max_rows=1000,
                        link_days=7,
                    ),
                    settings,
                )
    finally:
        await database.dispose()


async def test_req_rpt_055_without_mail_a_schedule_cannot_be_made(reports: World) -> None:
    world = reports
    a = world.a
    listed = await world.call("GET", "/reports/schedules", a, a.admin)
    assert listed.json() == {"mail_configured": False, "items": []}
    refused = await world.call(
        "POST", "/reports/schedules", a, a.admin, json=_body(a), headers=CONSOLE
    )
    assert refused.status_code == 409
    assert refused.json()["code"] == "mail_not_configured"


async def test_req_rpt_053_each_recipient_gets_their_own_scope_and_language(
    mailing: tuple[World, Settings], migrated_db: ThrowawayDatabase
) -> None:
    world, settings = mailing
    a = world.a
    await test_reports_api.seed(world)
    await world.sql("UPDATE users SET locale = 'ar' WHERE id = $1", a.tech_b)
    tech = await world.call(
        "POST", "/reports/schedules", a, a.tech_a, json=_body(a), headers=CONSOLE
    )
    assert tech.status_code == 403  # reports.schedule is for administrators by default
    made = await world.call(
        "POST", "/reports/schedules", a, a.admin, json=_body(a), headers=CONSOLE
    )
    assert made.status_code == 201, made.text
    schedule = made.json()
    next_run = datetime.fromisoformat(schedule["next_run_at"])
    assert next_run.astimezone(UTC).weekday() == 0  # Monday
    assert next_run.astimezone(UTC).hour == 4  # 07:00 in Riyadh

    await _run_due(world, migrated_db, a, settings)

    mails = await world.sql(
        "SELECT m.recipients, m.language, m.subject, a.content FROM mail_messages m"
        " JOIN mail_attachments a ON a.message_id = m.id"
        " WHERE m.tenant_id = $1 AND m.kind = 'report'",
        a.tenant,
    )
    by_person = {m["recipients"][0]: m for m in mails}
    emails = {
        r["id"]: r["email"]
        for r in await world.sql(
            "SELECT id, email FROM users WHERE id = ANY($1::uuid[])", [a.tech_a, a.tech_b, a.tech_c]
        )
    }
    assert set(by_person) == {emails[a.tech_a], emails[a.tech_b], emails[a.tech_c]}  # user + GB
    assert by_person[emails[a.tech_b]]["language"] == "ar"
    assert by_person[emails[a.tech_a]]["language"] == "en"

    def total(content: bytes) -> str:
        rows = list(csv.reader(io.StringIO(content.decode("utf-8-sig"))))
        return rows[-1][1]  # the total row's count: the first measure after the grouping

    for person in (a.tech_a, a.tech_b):
        visible = await test_reports_api.listed(world, a, person, OPEN)
        assert total(by_person[emails[person]]["content"]) == str(len(visible))  # their own scope
    listed = (await world.call("GET", "/reports/schedules", a, a.admin)).json()
    item = listed["items"][0]
    assert (item["last_result"], item["last_sent"], item["last_failed"]) == ("sent", 3, 0)


async def test_req_rpt_056_failures_are_recorded_and_pause_the_schedule(
    mailing: tuple[World, Settings], migrated_db: ThrowawayDatabase
) -> None:
    world, settings = mailing
    a = world.a
    saved = await world.call(
        "POST",
        "/reports",
        a,
        a.admin,
        json={"name": "Mine", "definition": {"entity": "incident"}},
        headers=CONSOLE,
    )
    made = await world.call(
        "POST",
        "/reports/schedules",
        a,
        a.admin,
        json=_body(a, report_ref=saved.json()["id"]),
        headers=CONSOLE,
    )
    assert made.status_code == 201, made.text
    await world.call(
        "DELETE",
        f"/reports/{saved.json()['id']}",
        a,
        a.admin,
        headers={**CONSOLE, "If-Match": f'"{saved.json()["version"]}"'},
    )
    await _run_due(world, migrated_db, a, settings)
    item = (await world.call("GET", "/reports/schedules", a, a.admin)).json()["items"][0]
    assert (item["status"], item["paused_reason"], item["last_result"]) == (
        "paused",
        "report_removed",
        "report_removed",
    )
    events = await world.sql(
        "SELECT 1 FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'analytics.report_schedule.ran'",
        a.tenant,
    )
    assert events  # the owner is told live (personal channel)
    resumed = await world.call(
        "POST",
        f"/reports/schedules/{item['id']}/resume",
        a,
        a.admin,
        headers={**CONSOLE, "If-Match": f'"{item["version"]}"'},
    )
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["status"] == "active"


async def test_schedule_validation_names_each_problem(mailing: tuple[World, Settings]) -> None:
    world, _settings = mailing
    a = world.a
    bad = await world.call(
        "POST",
        "/reports/schedules",
        a,
        a.admin,
        json=_body(
            a,
            weekdays=[],
            recipient_users=[str(uuid.uuid4())],
            recipient_groups=[],
            report_ref="builtin:nope",
            time_zone="Mars/Base",
        ),
        headers=CONSOLE,
    )
    assert bad.status_code == 422
    codes = {e["field"]: e["code"] for e in bad.json()["errors"]}
    assert codes == {
        "body.weekdays": "one_day_required",
        "body.time_zone": "invalid_choice",
        "body.recipient_users": "unknown_recipient",
        "body.report_ref": "report_not_found",
    }


async def test_mail_recipients_active_users_with_an_address_in_their_language(
    reports: World, migrated_db: ThrowawayDatabase
) -> None:
    world = reports
    a = world.a
    await world.sql("UPDATE users SET locale = 'ar', ui_locale = NULL WHERE id = $1", a.tech_a)
    await world.sql("UPDATE users SET status = 'disabled' WHERE id = $1", a.tech_b)
    await world.sql("UPDATE users SET deleted_at = now() WHERE id = $1", a.tech_c)
    await world.sql("UPDATE users SET email = NULL WHERE id = $1", a.requester)
    database = Database(
        create_engine(migrated_db.app_url, application_name="t", use_null_pool=True)
    )
    try:
        async with database.tenant_session(TenantContext(a.tenant)) as session:
            found = await mail_recipients(
                session, [a.tech_a, a.tech_b, a.tech_c, a.requester, a.lead, uuid.uuid4()]
            )
    finally:
        await database.dispose()
    assert set(found) == {a.tech_a, a.lead}
    assert found[a.tech_a].language == "ar"
    assert found[a.lead].language == "en"


async def test_report_schedules_table_is_isolated_by_rls(mailing: tuple[World, Settings]) -> None:
    world, _settings = mailing
    a, b = world.a, world.b
    made = await world.call(
        "POST", "/reports/schedules", a, a.admin, json=_body(a), headers=CONSOLE
    )
    assert made.status_code == 201, made.text
    schedule_id = uuid.UUID(made.json()["id"])
    listed = await world.call("GET", "/reports/schedules", b, b.admin)
    assert listed.json()["items"] == []
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        rows = (
            await session.execute(
                text("SELECT id FROM report_schedules WHERE id = :id"), {"id": schedule_id}
            )
        ).all()
        assert rows == []
        updated = await session.execute(
            text("UPDATE report_schedules SET status = 'paused' WHERE id = :id"),
            {"id": schedule_id},
        )
        assert updated.rowcount == 0
    foreign = await world.call(
        "POST",
        f"/reports/schedules/{schedule_id}/pause",
        b,
        b.admin,
        headers={**CONSOLE, "If-Match": '"1"'},
    )
    assert foreign.status_code == 404
    mine = (await world.call("GET", "/reports/schedules", a, a.admin)).json()["items"][0]
    assert mine["status"] == "active"


async def test_req_rpt_056_a_worker_missing_a_service_records_a_failed_run(
    mailing: tuple[World, Settings], migrated_db: ThrowawayDatabase
) -> None:
    world, settings = mailing
    a = world.a
    made = await world.call(
        "POST", "/reports/schedules", a, a.admin, json=_body(a), headers=CONSOLE
    )
    assert made.status_code == 201, made.text
    await _run_due(
        world, migrated_db, a, settings, load_subject=test_report_exports.no_entitlements
    )
    item = (await world.call("GET", "/reports/schedules", a, a.admin)).json()["items"][0]
    # Recorded (counts towards the pause after 3), not dead-lettered unseen.
    assert (item["status"], item["last_result"], item["last_sent"]) == (
        "active",
        "report_failed",
        0,
    )
    assert item["last_run_at"] is not None


async def test_a_money_report_is_never_mailed_to_someone_who_may_not_see_money(
    mailing: tuple[World, Settings], migrated_db: ThrowawayDatabase
) -> None:
    """Assets' money (WP-048b S4 bundle): each recipient's file is built with their rights, so
    a technician without assets.view_financials gets nothing; the admin still gets theirs, and
    the run says one recipient could not be sent to (lane B's #379 review)."""
    world, settings = mailing
    a = world.a
    made = await world.call(
        "POST",
        "/reports/schedules",
        a,
        a.admin,
        json=_body(
            a,
            title="Book value",
            report_ref="builtin:assets_book_value_by_cost_centre",
            recipient_users=[str(a.admin), str(a.tech_a)],
            recipient_groups=[],
        ),
        headers=CONSOLE,
    )
    assert made.status_code == 201, made.text
    await _run_due(world, migrated_db, a, settings)
    mails = await world.sql(
        "SELECT m.recipients FROM mail_messages m"
        " WHERE m.tenant_id = $1 AND m.kind = 'report' AND m.subject LIKE '%Book value%'",
        a.tenant,
    )
    emails = {
        r["id"]: r["email"]
        for r in await world.sql(
            "SELECT id, email FROM users WHERE id = ANY($1::uuid[])", [a.admin, a.tech_a]
        )
    }
    sent_to = {m["recipients"][0] for m in mails}
    assert emails[a.admin] in sent_to
    assert emails[a.tech_a] not in sent_to
    item = next(
        i
        for i in (await world.call("GET", "/reports/schedules", a, a.admin)).json()["items"]
        if i["title"] == "Book value"
    )
    assert (item["last_sent"], item["last_failed"]) == (1, 1)


async def test_d201_scheduled_reports_pause_for_a_read_only_tenant_only(
    mailing: tuple[World, Settings], migrated_db: ThrowawayDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D-201 (ADR-055): a read-only tenant's due schedule is not handed to the worker; a writable
    tenant's is, in the same sweep. Its next run is kept, so it goes out once writable again."""
    from app.modules.analytics.service.schedules import due_sweep  # noqa: PLC0415 - this test
    from app.shared import tenants  # noqa: PLC0415 - patched for this test only

    world, settings = mailing
    a, b = world.a, world.b
    for org in (a, b):
        made = await world.call(
            "POST", "/reports/schedules", org, org.admin, json=_body(org), headers=CONSOLE
        )
        assert made.status_code == 201, made.text
        await world.sql(
            "UPDATE report_schedules SET next_run_at = now() - interval '1 minute'"
            " WHERE tenant_id = $1 AND id = $2",
            org.tenant, uuid.UUID(made.json()["id"]),
        )  # fmt: skip

    async def state(tenant: uuid.UUID, _session: object) -> tenants.WriteState:
        if tenant == a.tenant:
            return tenants.WriteState(writable=False, state="read_only", reason="suspended")
        return tenants.WriteState(writable=True, state="active")

    monkeypatch.setattr(tenants, "_write_state", [state])
    monkeypatch.setattr(tenants, "_last_seen", {})
    database = Database(
        create_engine(migrated_db.app_url, application_name="t", use_null_pool=True)
    )
    try:
        await due_sweep(database, settings)
    finally:
        await database.dispose()

    async def due(org: Org) -> int:
        rows = await world.sql(
            "SELECT count(*) AS n FROM outbox_events WHERE tenant_id = $1"
            " AND event_type = 'analytics.report_schedule.due'"
            " AND created_at > now() - interval '1 minute'",
            org.tenant,
        )
        return int(rows[0]["n"])

    assert await due(a) == 0  # read-only: paused
    assert await due(b) >= 1  # writable: sent as before


async def _sweep(migrated_db: ThrowawayDatabase, org: Org, now: datetime) -> None:
    database = Database(
        create_engine(migrated_db.app_url, application_name="t", use_null_pool=True)
    )
    try:
        async with database.tenant_session(TenantContext(org.tenant)) as session:
            await enqueue_due(session, now)
    finally:
        await database.dispose()


async def test_adr_055_a_run_due_over_a_day_ago_is_recorded_not_mailed_late(
    mailing: tuple[World, Settings], migrated_db: ThrowawayDatabase
) -> None:
    """ADR-055 §6: after a read-only spell, a run due more than 24 hours ago is skipped, visibly."""
    world, _settings = mailing
    a = world.a
    stale = await world.call(
        "POST", "/reports/schedules", a, a.admin, json=_body(a), headers=CONSOLE
    )
    fresh = await world.call(
        "POST", "/reports/schedules", a, a.admin, json=_body(a, title="Fresh"), headers=CONSOLE
    )
    assert stale.status_code == 201, stale.text
    assert fresh.status_code == 201, fresh.text
    now = datetime.now(UTC)
    due_long_ago, due_lately = now - timedelta(days=3), now - timedelta(hours=23)
    for schedule, due in ((stale, due_long_ago), (fresh, due_lately)):
        await world.sql(
            "UPDATE report_schedules SET next_run_at = $1, failures = 1"
            " WHERE tenant_id = $2 AND id = $3",
            due,
            a.tenant,
            uuid.UUID(schedule.json()["id"]),
        )

    await _sweep(migrated_db, a, now)

    due_events = await world.sql(
        "SELECT aggregate_id FROM outbox_events"
        " WHERE tenant_id = $1 AND event_type = 'analytics.report_schedule.due'",
        a.tenant,
    )
    assert {str(row["aggregate_id"]) for row in due_events} == {fresh.json()["id"]}
    ran = await world.sql(
        "SELECT aggregate_id FROM outbox_events"
        " WHERE tenant_id = $1 AND event_type = 'analytics.report_schedule.ran'",
        a.tenant,
    )
    assert [str(row["aggregate_id"]) for row in ran] == [stale.json()["id"]]
    listed = await world.call("GET", "/reports/schedules", a, a.admin)
    body = next(item for item in listed.json()["items"] if item["id"] == stale.json()["id"])
    assert body["last_result"] == "skipped_too_late"
    assert datetime.fromisoformat(body["last_run_at"]) == due_long_ago
    assert datetime.fromisoformat(body["next_run_at"]) > now  # the next run goes as planned
    assert body["status"] == "active"
    rows = await world.sql(
        "SELECT failures, last_sent, last_failed FROM report_schedules"
        " WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(stale.json()["id"]),
    )
    assert dict(rows[0]) == {"failures": 1, "last_sent": 0, "last_failed": 0}  # not a failure


@pytest.mark.parametrize(
    "leaving",
    [
        "UPDATE users SET status = 'disabled' WHERE tenant_id = $1 AND id = $2",
        # D-209: blocked in SupportX (the reason goes with the time, 0236's check).
        (
            "UPDATE users SET sign_in_blocked_at = now(), sign_in_block_reason_text = 'Left'"
            " WHERE tenant_id = $1 AND id = $2"
        ),
    ],
    ids=["deactivated", "blocked"],
)
async def test_req_rpt_049_a_leavers_schedule_never_runs_with_their_rights(
    mailing: tuple[World, Settings], migrated_db: ThrowawayDatabase, leaving: str
) -> None:
    """A schedule whose owner was deactivated or blocked in SupportX (D-209) builds and mails
    nothing: the run compiles the owner now (identity_access.subject_for), and someone not
    active holds no right, so it is paused as owner_not_allowed and the reason is recorded."""
    world, settings = mailing
    a = world.a
    await test_reports_api.seed(world)
    made = await world.call(
        "POST", "/reports/schedules", a, a.admin, json=_body(a), headers=CONSOLE
    )
    assert made.status_code == 201, made.text
    await world.sql(leaving, a.tenant, a.admin)

    await _run_due(world, migrated_db, a, settings)

    rows = await world.sql(
        "SELECT status, paused_reason, last_result, last_sent FROM report_schedules"
        " WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(made.json()["id"]),
    )
    assert dict(rows[0]) == {
        "status": "paused",
        "paused_reason": "owner_not_allowed",
        "last_result": "owner_not_allowed",
        "last_sent": 0,
    }
    mails = await world.sql(
        "SELECT count(*) AS n FROM mail_messages WHERE tenant_id = $1", a.tenant
    )
    assert mails[0]["n"] == 0
