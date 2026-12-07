"""The API's start-up waits for the database instead of exiting (the PG node-loss failover).

A pod started while PostgreSQL fails over met an unreachable database at its one start-up query
(the key check) and exited, into Kubernetes' crash back-off (nightlies 45407944540 and
47020531675). Now `wait_for_database` retries that step while the error says the database is not
there yet, with capped exponential back-off, for at most db_startup_wait_seconds; anything else,
RemovedKeysInUse above all, ends the start at once. No database: fake steps, sleep and clock.
"""

import socket
from collections.abc import Awaitable, Callable

import asyncpg
import pytest
from sqlalchemy import exc as sa_exc

import app.core.database as database_module
from app.core.database import (
    STARTUP_FIRST_WAIT_SECONDS,
    STARTUP_MAX_WAIT_SECONDS,
    database_starting,
    wait_for_database,
)
from app.main import _start_database
from app.shared.fields.keycheck import RemovedKeysInUse
from conftest import make_settings


class FakeTime:
    """A clock that only moves when the code under test sleeps."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _failing(
    errors: list[BaseException], result: str = "done"
) -> tuple[Callable[[], Awaitable[str]], list[int]]:
    """A step raising each of `errors` in turn, then returning `result`; counts its calls."""
    calls = [0]

    async def step() -> str:
        calls[0] += 1
        if errors:
            raise errors.pop(0)
        return result

    return step, calls


def _pgbouncer_login_retry() -> asyncpg.PostgresError:
    # PgBouncer's "server login has been failing, try again later (server_login_retry)".
    error = asyncpg.ProtocolViolationError("server login has been failing, try again later")
    error.sqlstate = "08P01"  # type: ignore[misc] # asyncpg sets it per class; set as PgBouncer sends it
    return error


def _wrapped(orig: BaseException) -> sa_exc.DBAPIError:
    """As SQLAlchemy raises a driver error."""
    return sa_exc.DBAPIError("SELECT kek_id, wraps FROM sx_kek_wraps()", None, orig)


@pytest.mark.parametrize(
    "error",
    [
        ConnectionRefusedError(111, "Connection refused"),
        asyncpg.CannotConnectNowError("the database system is starting up"),
        _wrapped(ConnectionResetError(104, "reset")),
        _pgbouncer_login_retry(),
        _wrapped(_pgbouncer_login_retry()),
        socket.gaierror(-2, "Name or service not known"),
    ],
    ids=["refused", "starting_up", "wrapped_reset", "pgbouncer_login", "wrapped_pgbouncer", "dns"],
)
def test_a_database_not_there_yet_is_worth_waiting_for(error: BaseException) -> None:
    assert database_starting(error)


@pytest.mark.parametrize(
    "error",
    [
        RemovedKeysInUse({"kek-1": 3}),
        asyncpg.InvalidPasswordError("password authentication failed"),
        asyncpg.UndefinedFunctionError("function sx_kek_wraps() does not exist"),
        ValueError("a bug"),
    ],
    ids=["removed_keys", "bad_password", "missing_function", "bug"],
)
def test_a_configuration_or_data_error_is_not(error: BaseException) -> None:
    assert not database_starting(error)


async def test_transient_errors_are_retried_with_capped_back_off_then_succeed() -> None:
    time = FakeTime()
    errors: list[BaseException] = [ConnectionRefusedError(111, "refused")] * 6 + [
        _pgbouncer_login_retry()
    ]
    step, calls = _failing(errors)
    result = await wait_for_database(
        step, what="key_check", wait_seconds=300, sleep=time.sleep, clock=time.clock
    )
    assert result == "done"
    assert calls[0] == 8
    assert time.sleeps == [1.0, 2.0, 4.0, 8.0, 10.0, 10.0, 10.0]
    assert time.sleeps[0] == STARTUP_FIRST_WAIT_SECONDS
    assert max(time.sleeps) == STARTUP_MAX_WAIT_SECONDS


async def test_removed_keys_end_the_start_at_once() -> None:
    time = FakeTime()
    step, calls = _failing([RemovedKeysInUse({"kek-old": 2})])
    with pytest.raises(RemovedKeysInUse):
        await wait_for_database(
            step, what="key_check", wait_seconds=300, sleep=time.sleep, clock=time.clock
        )
    assert calls[0] == 1
    assert time.sleeps == []


async def test_a_non_transient_error_after_transient_ones_is_raised_at_once() -> None:
    time = FakeTime()
    step, calls = _failing(
        [ConnectionRefusedError(111, "refused"), asyncpg.InvalidPasswordError("no")]
    )
    with pytest.raises(asyncpg.InvalidPasswordError):
        await wait_for_database(
            step, what="key_check", wait_seconds=300, sleep=time.sleep, clock=time.clock
        )
    assert calls[0] == 2
    assert time.sleeps == [1.0]


async def test_the_wait_is_bounded_then_the_last_error_is_raised() -> None:
    time = FakeTime()
    errors: list[BaseException] = [ConnectionRefusedError(111, "refused")] * 100
    step, calls = _failing(errors)
    with pytest.raises(ConnectionRefusedError):
        await wait_for_database(
            step, what="key_check", wait_seconds=30, sleep=time.sleep, clock=time.clock
        )
    # 1 + 2 + 4 + 8 = 15, then 10, then the last 5 s left of the 30: never past the bound.
    assert time.sleeps == [1.0, 2.0, 4.0, 8.0, 10.0, 5.0]
    assert sum(time.sleeps) == 30
    assert calls[0] == 7


async def test_no_wait_configured_means_one_try() -> None:
    time = FakeTime()
    step, calls = _failing([ConnectionRefusedError(111, "refused")])
    with pytest.raises(ConnectionRefusedError):
        await wait_for_database(
            step, what="key_check", wait_seconds=0, sleep=time.sleep, clock=time.clock
        )
    assert calls[0] == 1
    assert time.sleeps == []


class _State:
    db: object = None


class _App:
    state = _State()


async def test_the_api_start_waits_on_the_key_check(monkeypatch: pytest.MonkeyPatch) -> None:
    step, calls = _failing([ConnectionRefusedError(111, "refused")] * 2, result="ignored")

    async def key_check(_db: object, _settings: object) -> None:
        await step()

    monkeypatch.setattr("app.main.check_key_wraps", key_check)
    monkeypatch.setattr(database_module, "STARTUP_FIRST_WAIT_SECONDS", 0.001)
    await _start_database(_App(), make_settings())  # type: ignore[arg-type] # only app.state is used
    assert calls[0] == 3


async def test_the_api_start_still_refuses_removed_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = [0]

    async def key_check(_db: object, _settings: object) -> None:
        calls[0] += 1
        raise RemovedKeysInUse({"kek-old": 1})

    monkeypatch.setattr("app.main.check_key_wraps", key_check)
    with pytest.raises(RemovedKeysInUse):
        await _start_database(_App(), make_settings())  # type: ignore[arg-type] # only app.state is used
    assert calls[0] == 1
