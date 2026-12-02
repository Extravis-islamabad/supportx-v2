"""A Skip consumer and a read-only tenant, against real PostgreSQL (ADR-055 §3 and §7, D-201).

- read-only: the event is claimed once as `skipped_read_only` with its type, the system log gets
  one coalesced line, the handler never runs, and a redelivery is a duplicate (never replayed);
- grace and Keep: the handler runs as before.

The licence state comes from a fake port (the licensing module's own answer is unit-tested in
app/modules/licensing/tests/test_service.py); the processing is the runner's own `outcome`,
without NATS (acknowledging is the runner's `handle`, covered in test_consumers.py).
"""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import Database
from app.core.tenancy import TenantContext
from app.modules import audit  # noqa: F401 - registers the skipped-events recorder at import
from app.shared import tenants
from app.shared.events import BusNames, ConsumerSpec, EventEnvelope
from app.shared.tenants import Keep, PausedCategory, Skip, WriteState
from tests.events.conftest import emit
from workers.consumers.runner import ConsumerRunner, RetryPolicy

pytestmark = [pytest.mark.db]

NAME = "probe__read_only"


@pytest.fixture
def licence(monkeypatch: pytest.MonkeyPatch) -> dict[uuid.UUID, WriteState]:
    """Per-tenant write states (missing: active)."""
    states: dict[uuid.UUID, WriteState] = {}

    async def port(tenant: uuid.UUID, _session: object) -> WriteState:
        return states.get(tenant, WriteState(writable=True, state="active"))

    monkeypatch.setattr(tenants, "_write_state", [port])
    return states


def _runner(db: Database, handled: list[str], policy: Keep | Skip) -> ConsumerRunner:
    async def handler(envelope: EventEnvelope, session: AsyncSession | None) -> None:
        assert session is not None
        handled.append(str(envelope.event_id))

    spec = ConsumerSpec(
        name=NAME, event_types=("probe.item.happened",), handler=handler, when_read_only=policy
    )
    return ConsumerRunner(
        spec,
        js=None,  # type: ignore[arg-type]  # `outcome` never talks to NATS
        names=BusNames(""),
        database=db,
        retry=RetryPolicy(max_attempts=1, initial=1, maximum=1),
        ack_wait=30,
    )


async def _claims(db: Database, tenant: uuid.UUID) -> list[tuple[str, str | None]]:
    async with db.tenant_session(TenantContext(tenant)) as session:
        rows = await session.execute(
            text("SELECT outcome, event_type FROM processed_events WHERE consumer = :c"),
            {"c": NAME},
        )
        return [(r.outcome, r.event_type) for r in rows]


async def _skip_lines(db: Database, tenant: uuid.UUID) -> list[dict[str, object]]:
    async with db.tenant_session(TenantContext(tenant)) as session:
        rows = await session.execute(
            text(
                "SELECT params FROM system_log_entries"
                " WHERE code = 'licensing.read_only.events_skipped'"
            )
        )
        return [dict(r.params) for r in rows]


async def test_a_read_only_tenants_event_is_acked_recorded_once_and_never_handled(
    app_db: Database, tenant: uuid.UUID, licence: dict[uuid.UUID, WriteState]
) -> None:
    licence[tenant] = WriteState(writable=False, state="read_only", reason="suspended")
    first, second = await emit(app_db, tenant, count=2)
    handled: list[str] = []
    runner = _runner(app_db, handled, Skip(PausedCategory.AUTOMATIONS))
    assert await runner.outcome(first) == "skipped_read_only"
    assert await runner.outcome(second) == "skipped_read_only"
    assert await runner.outcome(first) == "duplicate"  # a redelivery: never replayed
    assert handled == []
    assert await _claims(app_db, tenant) == [("skipped_read_only", "probe.item.happened")] * 2
    [line] = await _skip_lines(app_db, tenant)  # coalesced: one line for both
    assert line == {
        "consumer": NAME,
        "event_type": "probe.item.happened",
        "category": "automations",
        "state": "read_only",
        "first_event_id": str(first.event_id),
    }

    del licence[tenant]  # restored: new events run; the skipped ones stay skipped
    (third,) = await emit(app_db, tenant)
    assert await runner.outcome(first) == "duplicate"
    assert await runner.outcome(third) == "applied"
    assert handled == [str(third.event_id)]


async def test_grace_runs_a_skip_consumer(
    app_db: Database, tenant: uuid.UUID, licence: dict[uuid.UUID, WriteState]
) -> None:
    licence[tenant] = WriteState(writable=True, state="grace")
    (event,) = await emit(app_db, tenant)
    handled: list[str] = []
    assert await _runner(app_db, handled, Skip(PausedCategory.AI)).outcome(event) == "applied"
    assert handled == [str(event.event_id)]
    assert await _claims(app_db, tenant) == [("applied", None)]


async def test_keep_runs_for_a_read_only_tenant(
    app_db: Database, tenant: uuid.UUID, licence: dict[uuid.UUID, WriteState]
) -> None:
    licence[tenant] = WriteState(writable=False, state="read_only", reason="expired")
    (event,) = await emit(app_db, tenant)
    handled: list[str] = []
    runner = _runner(app_db, handled, Keep("D-201: test intake"))
    assert await runner.outcome(event) == "applied"
    assert handled == [str(event.event_id)]
    assert await _skip_lines(app_db, tenant) == []
