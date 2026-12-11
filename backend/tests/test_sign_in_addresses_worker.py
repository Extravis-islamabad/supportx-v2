"""`workers.sign_in_addresses`: the deploy run waits for a database that is not up yet (#869).

Lane A's air-gap proof installed without `helm --wait` (run 48463691779): the post-install hook ran
at once, the database was not ready, and the hook failed after 27 s. The deploy run now waits for
the database as it waits for Keycloak, within its deadline; the cron run still fails loudly.
"""

import socket
from types import SimpleNamespace
from typing import Any

import asyncpg
import pytest
from sqlalchemy.exc import OperationalError

from app.core import database
from workers import sign_in_addresses as worker


class FakeDatabase:
    async def dispose(self) -> None:
        return None


@pytest.fixture
def setup(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    monkeypatch.setattr(worker, "DEPLOY_RETRY_SECONDS", 0.0)
    monkeypatch.setattr(database.Database, "from_settings", staticmethod(lambda _s: FakeDatabase()))
    monkeypatch.setattr(worker, "configure_logging", lambda _s: None)
    return []


def _job(answers: list[Any], calls: list[str]) -> Any:  # noqa: ANN401 - the job's stand-in
    async def run(*_args: object, mode: str) -> SimpleNamespace:
        calls.append(mode)
        answer = answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return SimpleNamespace(outcome=answer, details={})

    return run


async def test_deploy_waits_for_the_database_then_succeeds(
    setup: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = setup
    answers: list[Any] = [ConnectionRefusedError("refused"), TimeoutError(), "applied"]
    monkeypatch.setattr(worker, "run_sign_in_address_job", _job(answers, calls))
    assert await worker.main("deploy") == 0
    assert calls == ["deploy", "deploy", "deploy"]


async def test_the_cron_run_still_fails_loudly(
    setup: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        worker, "run_sign_in_address_job", _job([ConnectionRefusedError("refused")], setup)
    )
    with pytest.raises(ConnectionRefusedError):
        await worker.main("cron")


async def test_deploy_gives_up_at_its_deadline(
    setup: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(worker, "DEPLOY_WAIT_SECONDS", 0.0)  # the deadline has passed at once
    monkeypatch.setattr(
        worker, "run_sign_in_address_job", _job([ConnectionRefusedError("refused")], setup)
    )
    with pytest.raises(ConnectionRefusedError):
        await worker.main("deploy")


async def test_an_error_that_is_not_the_database_is_never_retried(
    setup: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(worker, "run_sign_in_address_job", _job([KeyError("bug")], setup))
    with pytest.raises(KeyError):
        await worker.main("deploy")
    assert setup == ["deploy"]


@pytest.mark.parametrize(
    "error",
    [
        FileNotFoundError("/run/secrets/sign-in-key/private-key.pem"),  # a missing key file
        PermissionError("key file"),
        OperationalError("connect", {}, asyncpg.InvalidPasswordError("wrong password")),
        OperationalError("select", {}, asyncpg.UndefinedTableError("no such table")),
    ],
)
async def test_what_is_not_a_connection_never_made_fails_at_once(
    setup: list[str], monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    """Lane C's review of #884: a wrong password or a missing key file never waits 480 s."""
    monkeypatch.setattr(worker, "run_sign_in_address_job", _job([error, "applied"], setup))
    with pytest.raises(type(error)):
        await worker.main("deploy")
    assert setup == ["deploy"]  # no second try


@pytest.mark.parametrize(
    "error",
    [
        OperationalError("connect", {}, ConnectionRefusedError("refused")),  # wrapped by SQLAlchemy
        socket.gaierror("name not known yet"),
        asyncpg.CannotConnectNowError("the database system is starting up"),
    ],
)
async def test_a_connection_never_made_is_waited_on_however_wrapped(
    setup: list[str], monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    monkeypatch.setattr(worker, "run_sign_in_address_job", _job([error, "applied"], setup))
    assert await worker.main("deploy") == 0
    assert setup == ["deploy", "deploy"]
