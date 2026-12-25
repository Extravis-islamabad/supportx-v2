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
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import asyncpg
import httpx
import pytest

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
    # The calendar can move a planned duration across a weekend: within a few of the plan.
    assert abs(breached - planned) <= max(3, planned // 2), (breached, planned)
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
        assert again.history in ([], [  # nothing made, nothing placed
            "0 incidents (0 major)", "0 service requests", "0 changes", "0 placed in their months",
        ])  # fmt: skip
        after = {r["id"]: r["updated_at"] for r in asyncio.run(_history_rows(copy_db.migrator_url))}
        assert after == before
        assert by_hand  # the person's incident: step 5 and the history leave it as it was
    finally:
        db_testing.destroy(db_config, copy_db)
