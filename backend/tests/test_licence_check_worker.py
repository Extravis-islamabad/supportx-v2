"""`python -m workers.licence_check`: a failing check never stops the loop or the start (S2b-3)."""

import asyncio
from typing import Any

import pytest

from app.core import database
from app.modules.licensing import LicenceImportRefused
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


async def test_an_import_answers_one_json_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def imported(_database: object, _settings: object, raw: bytes, *, now: object) -> Any:  # noqa: ANN401 - the answer
        del now
        assert raw == b"{}"
        return {"outcome": "imported", "licence_id": "LIC-1", "state": "active"}

    monkeypatch.setattr(worker, "import_licence", imported)
    assert await worker.import_file(b"{}") == 0
    import json  # noqa: PLC0415 - this test only

    assert json.loads(capsys.readouterr().out) == {
        "licence_id": "LIC-1",
        "outcome": "imported",
        "state": "active",
    }


async def test_an_import_refusal_or_an_unreadable_file_is_a_code(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import json  # noqa: PLC0415 - this test only

    async def refused(*_: object, **__: object) -> Any:  # noqa: ANN401 - never returns
        raise LicenceImportRefused("licence_older")  # noqa: EM101 - the code under test

    monkeypatch.setattr(worker, "import_licence", refused)
    assert await worker.import_file(b"{}") == 1
    assert json.loads(capsys.readouterr().out) == {"error": "licence_older"}
    assert await worker.import_file(None) == 1
    assert json.loads(capsys.readouterr().out) == {"error": "licence_unreadable"}


async def test_until_activated_the_loop_checks_every_30_seconds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rehearsal 12-12: the first check after activation writes the seal an import needs."""
    sleeps: list[float] = []
    outcomes = iter(["skipped", "active"])

    async def check(*_: object, **__: object) -> str:
        try:
            return next(outcomes)
        except StopIteration:
            raise SystemExit(0) from None

    async def record(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr(worker, "run_licence_check", check)
    monkeypatch.setattr(asyncio, "sleep", record)
    with pytest.raises(SystemExit):
        await worker.main(once=False)
    from app.modules.licensing import LICENCE_CHECK_EVERY_SECONDS  # noqa: PLC0415

    assert sleeps == [worker.UNTIL_ACTIVATED_SECONDS, LICENCE_CHECK_EVERY_SECONDS]
