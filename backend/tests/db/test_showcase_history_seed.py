"""The showcase history step (coordinator, 2026-12-24): two months of it, on a throwaway.

The seed runs through the API as for real, with the history step for two months
(SUPPORTX_SHOWCASE_HISTORY_MONTHS=2). Checked:
- each planned incident and request is made, worked, resolved and placed in its month, its
  times in order, nothing in the future;
- about the planned share of incidents breached their resolution SLA, the rest met it;
- the declared majors, the priorities' spread;
- a second run makes nothing and moves nothing;
- an incident a person made is never moved, nor anything of the base seed's (step 5's 30 days
  still hold for those).
"""

import asyncio
import copy
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import asyncpg
import httpx
import pytest

from app.core.database import Database, create_engine
from app.core.tenancy import TenantContext
from app.modules import licensing
from app.modules.work_items.service import survey_sending
from app.shared.events import Actor, EventEnvelope, claim
from conftest import make_settings
from tests.db.test_showcase_seed import IMPORTED, FakeKeycloak, _by_hand
from tooling import db_testing
from tooling import showcase_history as history
from tooling import showcase_seed as seed

pytestmark = [pytest.mark.db, pytest.mark.timeout(1800)]

MONTHS = 2


async def _run(database: db_testing.ThrowawayDatabase, keycloak: FakeKeycloak) -> seed.Report:
    settings = make_settings(
        database_url=database.app_url, migration_database_url=database.migrator_url
    )
    target = seed.KeycloakTarget("http://kc", "admin", "pw", "Showcase-Pass-2026!")
    report = seed.Report()
    report.tenant = await seed.ensure_tenant(database.migrator_url)
    transport = httpx.MockTransport(keycloak.handle)
    async with httpx.AsyncClient(base_url="http://kc", transport=transport) as client:
        found = await seed.ensure_keycloak(client, target)
    report.keycloak = found.made
    await seed.fill(settings, found.subjects, report)  # the showcase, history included
    report.backdated = await seed.backdate(database.migrator_url, report.made)
    return report


@dataclass(frozen=True)
class Run:
    database: db_testing.ThrowawayDatabase
    keycloak: FakeKeycloak
    first: seed.Report
    started: datetime


@pytest.fixture(scope="module")
def ran(db_config: db_testing.DbTestConfig) -> Iterator[Run]:
    database = db_testing.create(db_config)
    before = os.environ.get(seed.HISTORY_MONTHS_ENV)
    os.environ[seed.HISTORY_MONTHS_ENV] = str(MONTHS)
    try:
        keycloak = FakeKeycloak()
        keycloak.users[IMPORTED] = {"id": IMPORTED, "email": seed.TECHNICIAN.email}
        keycloak.roles[IMPORTED] = set()
        started = datetime.now(UTC)
        first = asyncio.run(_run(database, keycloak))
        yield Run(database, keycloak, first, started)
    finally:
        if before is None:
            os.environ.pop(seed.HISTORY_MONTHS_ENV, None)
        else:
            os.environ[seed.HISTORY_MONTHS_ENV] = before
        db_testing.destroy(db_config, database)


async def _history_rows(url: str) -> list[asyncpg.Record]:
    subjects = [s for s, _ in history.INCIDENT_SUBJECTS] + list(history.REQUEST_SUBJECTS)
    conn = await asyncpg.connect(url)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(seed.TENANT_ID))
            return list(
                await conn.fetch(
                    "SELECT id, type, subject, priority, status_category, created_at,"
                    " first_responded_at, resolved_at, closed_at, updated_at,"
                    " resolution_breached, major_declared_at"
                    " FROM work_items WHERE tenant_id = $1 AND subject = ANY($2::text[])"
                    " AND type IN ('incident', 'service_request')",
                    seed.TENANT_ID,
                    subjects,
                )
            )
    finally:
        await conn.close()


def test_the_planned_history_is_made_worked_and_placed_in_its_months(ran: Run) -> None:
    plans = [p for p in history.plan(ran.started, MONTHS) if p.kind != "change"]
    rows = asyncio.run(_history_rows(ran.database.migrator_url))
    incidents = [r for r in rows if r["type"] == "incident"]
    requests = [r for r in rows if r["type"] == "service_request"]
    assert len(incidents) == sum(p.kind == "incident" for p in plans)
    assert len(requests) == sum(p.kind == "request" for p in plans)
    assert any("incidents" in line for line in ran.first.history)
    # Haider, 12-25: every record made is logged with its display ID and seed key.
    planned_all = history.plan(ran.started, MONTHS)
    logged = [line.split("\t") for line in ran.first.history_records]
    assert len(logged) == len(planned_all)
    assert all(display != "?" and key for display, _, _, key, _ in logged)
    assert {record_id for *_, record_id in logged} >= {str(r["id"]) for r in rows}
    months = {p.month for p in plans}
    first_day = min(datetime.strptime(m, "%Y-%m").replace(tzinfo=UTC) for m in months)
    this_month = ran.started.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    wrong: list[str] = []
    for r in rows:
        if not first_day <= r["created_at"] < this_month:
            wrong.append(f"{r['id']} created {r['created_at']} outside its months")
        if r["status_category"] not in {"resolved", "closed"}:
            wrong.append(f"{r['id']} left {r['status_category']}")
        times = [r["created_at"], r["first_responded_at"], r["resolved_at"], r["closed_at"]]
        present = [t for t in times if t is not None]
        if present != sorted(present):
            wrong.append(f"{r['id']} times out of order")
        if max(present) > ran.started + timedelta(minutes=1):
            wrong.append(f"{r['id']} has a time in the future")
    assert wrong == []


def test_breaches_and_majors_follow_the_plan(ran: Run) -> None:
    plans = {
        (p.subject, p.month): p for p in history.plan(ran.started, MONTHS) if p.kind == "incident"
    }
    rows = [
        r for r in asyncio.run(_history_rows(ran.database.migrator_url)) if r["type"] == "incident"
    ]
    breached = sum(bool(r["resolution_breached"]) for r in rows)
    planned = sum(p.breach for p in history.plan(ran.started, MONTHS) if p.kind == "incident")
    # Each breach is planned past its target in working time on either week (the 12-month dry
    # run breached 39 of 79 before that): the product's own clocks agree with the plan.
    assert abs(breached - planned) <= max(2, planned // 5), (breached, planned)
    assert 0 < breached < len(rows) // 4
    majors = sum(r["major_declared_at"] is not None for r in rows)
    assert majors == sum(p.major for p in history.plan(ran.started, MONTHS))
    assert plans  # the plan has incidents at all


def test_a_second_run_makes_nothing_and_moves_nothing(
    db_config: db_testing.DbTestConfig, ran: Run
) -> None:
    copy_db = db_testing.clone(db_config, ran.database)
    try:
        before = {
            r["id"]: r["updated_at"] for r in asyncio.run(_history_rows(copy_db.migrator_url))
        }
        by_hand = asyncio.run(_by_hand(copy_db))
        again = asyncio.run(_run(copy_db, copy.deepcopy(ran.keycloak)))
        assert again.history in ([], [  # nothing made, nothing placed, no invites to answer
            "0 incidents (0 major)", "0 service requests", "0 changes", "0 placed in their months",
            "satisfaction survey published now: 0",
            "0 satisfaction answers (sign-in requesters; a later run answers the rest)",
            "0 invites and answers placed after their record",
        ])  # fmt: skip
        after = {r["id"]: r["updated_at"] for r in asyncio.run(_history_rows(copy_db.migrator_url))}
        assert after == before
        assert by_hand  # the person's incident: step 5 and the history leave it as it was
    finally:
        db_testing.destroy(db_config, copy_db)


async def _send_invites(url: str) -> int:
    """What the VM's consumer does after run 1: an invite per closed history record."""
    conn = await asyncpg.connect(url)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(seed.TENANT_ID))
            rows = await conn.fetch(
                "SELECT id, type FROM work_items WHERE tenant_id = $1 AND subject = ANY($2::text[])"
                " AND resolved_at IS NOT NULL",
                seed.TENANT_ID,
                [s for s, _ in history.INCIDENT_SUBJECTS] + list(history.REQUEST_SUBJECTS),
            )
    finally:
        await conn.close()
    database = Database(create_engine(url, application_name="tests", use_null_pool=True))
    sent = 0
    try:
        for row in rows:
            envelope = EventEnvelope(
                event_id=uuid.uuid4(),
                event_type="work_items.work_item.status_changed",
                schema_version=1,
                tenant_id=seed.TENANT_ID,
                actor=Actor.system("tests"),
                occurred_at=datetime.now(UTC),
                aggregate_type="work_item",
                aggregate_id=str(row["id"]),
                payload={
                    "work_item_id": str(row["id"]),
                    "type": row["type"],
                    "status_category": "resolved",
                },
            )
            async with database.tenant_session(TenantContext(seed.TENANT_ID)) as session:
                if not await claim(session, survey_sending.SURVEY_SENDING.name, envelope):
                    continue
                sent += await survey_sending.on_closed(envelope, session, None) is not None
    finally:
        await database.dispose()
    return sent


async def _off_plan(url: str) -> uuid.UUID:
    """One sign-in requester's history incident, moved a second off its planned start."""
    conn = await asyncpg.connect(url)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(seed.TENANT_ID))
            found: uuid.UUID = await conn.fetchval(
                "SELECT w.id FROM work_items w JOIN users u ON u.id = w.requester_id"
                " WHERE w.tenant_id = $1 AND w.type = 'incident' AND u.email = $2"
                " AND w.subject = ANY($3::text[]) AND w.resolved_at IS NOT NULL"
                " ORDER BY w.created_at LIMIT 1",
                seed.TENANT_ID,
                seed.REQUESTER.email,
                [s for s, _ in history.INCIDENT_SUBJECTS],
            )
            await conn.execute(
                "UPDATE work_items SET created_at = created_at + interval '1 second'"
                " WHERE tenant_id = $1 AND id = $2",
                seed.TENANT_ID,
                found,
            )
            return found
    finally:
        await conn.close()


async def _answers(url: str) -> list[asyncpg.Record]:
    conn = await asyncpg.connect(url)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(seed.TENANT_ID))
            return list(
                await conn.fetch(
                    "SELECT w.id, i.sent_at, i.answered_at, r.answered_at AS response_at,"
                    " w.resolved_at, w.requester_id FROM survey_invites i"
                    " JOIN work_items w ON w.id = i.work_item_id"
                    " LEFT JOIN survey_responses r ON r.invite_id = i.id"
                    " WHERE i.tenant_id = $1 AND w.subject = ANY($2::text[])",
                    seed.TENANT_ID,
                    [s for s, _ in history.INCIDENT_SUBJECTS] + list(history.REQUEST_SUBJECTS),
                )
            )
    finally:
        await conn.close()


def test_satisfaction_fills_on_the_second_run_dated_by_each_record(
    db_config: db_testing.DbTestConfig, ran: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Coordinator, 12-25: run 1 publishes, the consumer sends, run 2 answers and places."""

    # The consumer asks the licence first (D-201); this process holds no licence service, and
    # the licence is not what is under test (the survey tests stub it the same way).
    async def writable(_tenant: uuid.UUID) -> SimpleNamespace:
        return SimpleNamespace(allows_writes=True)

    monkeypatch.setattr(licensing, "current_state", writable)
    assert any(line == "satisfaction survey published now: 1" for line in ran.first.history)
    copy_db = db_testing.clone(db_config, ran.database)
    try:
        # Lane B's #1086 review: a hand-raised record with a history subject (same subject, same
        # person, a sign-in requester) is not the history's. One persona's record moved a second
        # off its planned start stands for it: pass 2 must leave its survey alone.
        stranger = asyncio.run(_off_plan(copy_db.migrator_url))
        sent = asyncio.run(_send_invites(copy_db.migrator_url))
        assert sent > 0
        again = asyncio.run(_run(copy_db, copy.deepcopy(ran.keycloak)))
        answered = int(again.history[5].split()[0])
        rows = [r for r in asyncio.run(_answers(copy_db.migrator_url)) if r["id"] != stranger]
        assert len(rows) == sent - 1
        left = [r for r in asyncio.run(_answers(copy_db.migrator_url)) if r["id"] == stranger]
        assert len(left) == 1
        assert left[0]["answered_at"] is None  # never answered by a persona
        assert left[0]["sent_at"] > left[0]["resolved_at"] + timedelta(days=2)  # never re-dated
        done = [r for r in rows if r["answered_at"] is not None]
        assert len(done) == answered > 0  # the sign-in requesters' share
        for r in rows:  # every invite dated by its record, never by the run
            assert r["resolved_at"] < r["sent_at"] <= r["resolved_at"] + timedelta(minutes=5)
        for r in done:
            assert r["sent_at"] < r["answered_at"] <= r["resolved_at"] + timedelta(hours=48)
            assert r["response_at"] == r["answered_at"]
        third = asyncio.run(_run(copy_db, copy.deepcopy(ran.keycloak)))
        assert third.history[5].startswith("0 satisfaction answers")
        assert third.history[6].startswith("0 invites and answers placed")
    finally:
        db_testing.destroy(db_config, copy_db)
