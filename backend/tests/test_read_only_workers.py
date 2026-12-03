"""Read-only licences in the workers (ADR-055, D-201), without I/O: the consumer runner's skip
path, consumer declarations, and the Temporal `guarded` wrapper on the workflow timers.

The same paths against real PostgreSQL: tests/db/test_read_only_consumers.py.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.modules.automation.infra.temporal import WF_FIRE, WF_NEXT_WAKE, InstanceRef
from app.modules.automation.service import workflow_runtime
from app.shared import tenants
from app.shared.events import Actor, BusNames, ConsumerSpec, EventEnvelope
from app.shared.events.consumers import ConsumerRegistrationError, _check_read_only
from app.shared.tenants import Keep, PausedCategory, Refuse, Skip, WriteState
from workers import read_only
from workers.consumers import runner as runner_module
from workers.consumers.runner import ConsumerRunner, RetryPolicy
from workers.workflow_timers import activities as wf

TENANT = uuid.uuid4()
SKIP = Skip(PausedCategory.AUTOMATIONS)


def _state(monkeypatch: pytest.MonkeyPatch, *, writable: bool, state: str = "read_only") -> None:
    async def port(_tenant: uuid.UUID, _session: object) -> WriteState:
        return WriteState(writable=writable, state=state)

    monkeypatch.setattr(tenants, "_write_state", [port])


def _envelope() -> EventEnvelope:
    return EventEnvelope(
        event_id=uuid.uuid4(),
        event_type="probe.item.happened",
        schema_version=1,
        tenant_id=TENANT,
        actor=Actor.system("test"),
        occurred_at=datetime.now(UTC),
        aggregate_type="probe",
        aggregate_id="1",
        payload={},
    )


class _Database:
    """A tenant session that is just an object (the claim and recorder are faked)."""

    @asynccontextmanager
    async def tenant_session(self, _context: object) -> AsyncIterator[object]:
        yield object()


def _runner(spec: ConsumerSpec) -> ConsumerRunner:
    return ConsumerRunner(
        spec,
        js=None,  # type: ignore[arg-type]  # not used by process
        names=BusNames(""),
        database=_Database(),  # type: ignore[arg-type]  # a stand-in
        retry=RetryPolicy(max_attempts=1, initial=1, maximum=1),
        ack_wait=30,
    )


@pytest.fixture
def claims(monkeypatch: pytest.MonkeyPatch) -> list[tuple[uuid.UUID, str]]:
    """Fake claim (first time True, then False) and recorder; returns the claims made."""
    made: list[tuple[uuid.UUID, str]] = []
    recorded: list[tenants.SkippedEvent] = []

    async def claim(_session: object, _consumer: str, envelope: Any, **kw: Any) -> bool:  # noqa: ANN401 - the envelope
        outcome = kw.get("outcome", "applied")
        if any(event_id == envelope.event_id for event_id, _ in made):
            return False
        made.append((envelope.event_id, outcome))
        return True

    async def record(_session: object, skipped: tenants.SkippedEvent) -> None:
        recorded.append(skipped)

    monkeypatch.setattr(runner_module, "claim", claim)
    monkeypatch.setattr(tenants, "_skip_recorder", [record])
    monkeypatch.setattr(tenants, "_warned", set())
    return made


def _spec(handled: list[str], policy: Any = SKIP) -> ConsumerSpec:  # noqa: ANN401 - any policy
    async def handler(envelope: EventEnvelope, _session: object) -> None:
        handled.append(str(envelope.event_id))

    return ConsumerSpec(
        name="probe__read_only",
        event_types=("probe.item.happened",),
        handler=handler,
        when_read_only=policy,
    )


async def test_a_read_only_tenants_event_is_claimed_as_skipped_and_never_handled(
    monkeypatch: pytest.MonkeyPatch, claims: list[tuple[uuid.UUID, str]]
) -> None:
    _state(monkeypatch, writable=False)
    handled: list[str] = []
    runner = _runner(_spec(handled))
    event = _envelope()
    assert await runner.outcome(event) == "skipped_read_only"
    assert await runner.outcome(event) == "duplicate"  # a redelivery
    assert handled == []
    assert claims == [(event.event_id, "skipped_read_only")]


async def test_grace_and_keep_run_the_handler(
    monkeypatch: pytest.MonkeyPatch, claims: list[tuple[uuid.UUID, str]]
) -> None:
    handled: list[str] = []
    _state(monkeypatch, writable=True, state="grace")
    assert await _runner(_spec(handled)).outcome(_envelope()) == "applied"
    _state(monkeypatch, writable=False)
    assert await _runner(_spec(handled, Keep("D-201: test"))).outcome(_envelope()) == "applied"
    assert len(handled) == 2
    assert [outcome for _, outcome in claims] == ["applied", "applied"]


def test_a_consumer_cannot_refuse_or_skip_without_a_transaction() -> None:
    async def handler(_envelope: EventEnvelope, _session: object) -> None:
        return None

    for spec in (
        ConsumerSpec(
            "a__b", ("probe.item.happened",), handler, when_read_only=Refuse(SKIP.category)
        ),
        ConsumerSpec(
            "a__b", ("probe.item.happened",), handler, transactional=False, when_read_only=SKIP
        ),
    ):
        with pytest.raises(ConsumerRegistrationError):
            _check_read_only(spec)


# --- the workflow timers (Temporal) ---------------------------------------------------------------


class _Activities(wf.WorkflowActivities):
    """The real activities with the database parts replaced."""

    def __init__(self, wake_at: str | None) -> None:
        super().__init__(None)  # type: ignore[arg-type]  # no database: the parts are faked
        self.wake = wake_at
        self.fired = 0

    async def _wake_at(self, _ref: Any) -> str | None:  # noqa: ANN401 - InstanceRef
        return self.wake


def _ref() -> Any:  # noqa: ANN401 - InstanceRef
    return InstanceRef(str(TENANT), str(uuid.uuid4()))


async def test_read_only_fire_runs_nothing_and_next_wake_waits_15_minutes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run(*_args: object) -> object:
        raise AssertionError  # a read-only tenant's workflow never runs

    monkeypatch.setattr(workflow_runtime, "run", run)
    _state(monkeypatch, writable=False)
    past = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    activities = _Activities(past)
    assert await activities.fire(_ref()) is False
    wake = datetime.fromisoformat(str(await activities.next_wake(_ref())))
    assert timedelta(minutes=14) < wake - datetime.now(UTC) <= timedelta(minutes=15)  # no hot loop
    assert await _Activities(None).next_wake(_ref()) is None  # no timer: the waker ends


async def test_a_writable_tenants_timers_run_as_before(monkeypatch: pytest.MonkeyPatch) -> None:
    _state(monkeypatch, writable=True, state="active")
    past = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    assert await _Activities(past).next_wake(_ref()) == past


async def test_guarded_keep_returns_the_activity_itself() -> None:
    async def activity(_self: object, _arg: object) -> int:
        return 1

    wrapped = read_only.guarded(
        Keep("D-201: SLA keeps measuring"),
        purpose="sla__timers",
        tenant_of=lambda _arg: TENANT,
        when_skipped=activity,
    )(activity)
    assert wrapped is activity


def test_the_workflow_activities_keep_their_temporal_names() -> None:
    from temporalio import activity  # noqa: PLC0415 - beside the check

    names = {
        activity._Definition.must_from_callable(f).name  # noqa: SLF001 - Temporal's own lookup
        for f in (_Activities(None).fire, _Activities(None).next_wake)
    }
    assert names == {WF_FIRE, WF_NEXT_WAKE}
