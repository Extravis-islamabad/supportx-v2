"""`python -m workers.licence_check`: a failing check never stops the loop or the start (S2b-3)."""

import asyncio
from typing import Any

import pytest

from app.core import database
from workers import licence_check as worker


class FakeDatabase:
    async def dispose(self) -> None:
        return None


@pytest.fixture(autouse=True)
def quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(database.Database, "from_settings", staticmethod(lambda _s: FakeDatabase()))
    monkeypatch.setattr(worker, "configure_logging", lambda _s: None)


async def test_once_runs_one_check_and_exits(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Any] = []

    async def check(_database: object, settings: object, *, now: object) -> str:
        seen.append((settings, now))
        return "active"

    monkeypatch.setattr(worker, "run_licence_check", check)
    assert await worker.main(once=True) == 0
    assert len(seen) == 1


async def test_outside_a_cluster_is_a_code_not_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """No service account (a dev machine): the real check answers a code and the worker exits 0."""
    monkeypatch.delenv("KUBERNETES_SERVICE_HOST", raising=False)
    assert await worker.main(once=True) == 0


async def test_a_failing_check_is_logged_and_the_loop_goes_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[int] = []

    async def check(*_: object, **__: object) -> str:
        calls.append(1)
        if len(calls) == 1:
            msg = "the API server answered nonsense"
            raise RuntimeError(msg)
        raise SystemExit(0)  # stops the test's loop on the second round

    async def no_wait(_seconds: float) -> None:
        return None

    monkeypatch.setattr(worker, "run_licence_check", check)
    monkeypatch.setattr(asyncio, "sleep", no_wait)
    with pytest.raises(SystemExit):
        await worker.main(once=False)
    assert len(calls) == 2  # the first failure did not stop it
