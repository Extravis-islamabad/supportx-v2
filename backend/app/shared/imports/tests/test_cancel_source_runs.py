"""cancel_source_runs' shape, without a database (the DB tests in tests/db prove the stop)."""

import uuid
from dataclasses import dataclass, field

import pytest

from app.shared.imports import scheduling


@dataclass
class _Run:
    id: uuid.UUID = field(default_factory=uuid.uuid4)
    cancel_requested: bool = False
    version: int = 1


class _Session:
    def __init__(self, runs: list[_Run]) -> None:
        self.runs = runs
        self.flushes = 0
        self.queries: list[str] = []

    async def scalars(self, query: object) -> list[_Run]:
        self.queries.append(str(query))
        return self.runs

    async def flush(self) -> None:
        self.flushes += 1


async def test_each_active_run_is_asked_once_bumped_and_announced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    announced: list[_Run] = []

    async def changed(session: object, run: _Run) -> None:
        del session
        announced.append(run)

    monkeypatch.setattr(scheduling, "changed", changed)
    runs = [_Run(), _Run(version=4)]
    session = _Session(runs)
    tenant = uuid.uuid4()

    asked = await scheduling.cancel_source_runs(session, uuid.uuid4(), tenant_id=tenant)  # type: ignore[arg-type]  # a fake session

    assert asked == 2
    assert [(r.cancel_requested, r.version) for r in runs] == [(True, 2), (True, 5)]
    assert announced == runs
    assert session.flushes == 2
    sql = session.queries[0]
    # Only active, live, not-yet-asked runs of this source (and tenant), locked one by one.
    for part in (
        "source_id",
        "status IN",
        "deleted_at IS NULL",
        "cancel_requested IS NOT",
        "tenant_id",
        "FOR UPDATE",
    ):
        assert part in sql, part


async def test_nothing_active_is_nothing_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    async def changed(session: object, run: object) -> None:
        del session, run
        raise AssertionError

    monkeypatch.setattr(scheduling, "changed", changed)
    session = _Session([])
    assert await scheduling.cancel_source_runs(session, uuid.uuid4()) == 0  # type: ignore[arg-type]  # a fake session
    assert "tenant_id =" not in session.queries[0].split("WHERE", 1)[1]
