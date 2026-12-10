"""Async database access: engine, sessions, tenant context and unit of work (WP-005).

Two rules make tenant isolation hold even when application code is wrong (CLAUDE.md rule a):

1. Every transaction of a *tenant session* starts with
   `set_config('app.tenant_id', <tenant>, true)` (the parameterised form of `SET LOCAL`), written
   by an `after_begin` hook, so no code path can forget it. A tenant session without a tenant
   raises before any SQL is sent.
2. PostgreSQL row-level security on every business table compares `tenant_id` with that setting.
   Without it, queries see zero rows and writes are rejected (see app/shared/db/rls.py).

`SET LOCAL` matters with PgBouncer in transaction mode: the setting dies with the transaction, so
it can never leak to the next client that gets the same server connection.

PgBouncer + asyncpg (transaction pooling): asyncpg prepares every statement server-side and caches
it per connection, but in transaction mode consecutive transactions may run on different server
connections, which breaks with "prepared statement ... does not exist / already exists". We
disable asyncpg's statement cache and SQLAlchemy's prepared-statement cache, and give every
statement SQLAlchemy still prepares a unique name, as the SQLAlchemy asyncpg/PgBouncer guidance
recommends. This works with any transaction-mode pooler and PgBouncer version a customer runs
on-prem; the cost is one extra parse per statement. See docs/architecture/tenancy.md.
"""

import asyncio
import socket
import ssl
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, TypeVar

import asyncpg
from fastapi import Depends, Request
from sqlalchemy import event, text
from sqlalchemy import exc as sa_exc
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session, SessionTransaction
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.core.errors import ServiceUnavailable
from app.core.logging import get_logger
from app.core.request_context import current_request_id
from app.core.tenancy import TenantContext, resolve_tenant, with_support
from app.core.tls import verified_context

TENANT_SETTING = "app.tenant_id"
USER_SETTING = "app.user_id"
SESSION_TENANT_KEY = "supportx.tenant"
# The running app's (or worker's) Settings on each tenant session, so code deciding on
# configuration (is outgoing mail set up?) follows the process it runs in, never the
# developer's backend/.env (lane B, cfb44245).
SESSION_SETTINGS_KEY = "supportx.settings"
SESSION_PLATFORM_KEY = "supportx.platform"
AFTER_COMMIT_KEY = "supportx.after_commit"
# The HTTP request a request-scoped session serves, so code that writes in its transaction
# without a Request parameter (the audit entry of a save, WP-064) can still name its client.
SESSION_REQUEST_KEY = "supportx.request"
# Report transactions (WP-035, ADR-033): the statement time limit in milliseconds.
SESSION_REPORT_KEY = "supportx.report_timeout_ms"
REPORT_ROLE = "supportx_report"
# The request's open unit of work, so per-request helpers (the authorization subject) reuse its
# connection instead of taking a second one: N concurrent requests each holding one connection
# and waiting for another would exhaust a small pool (PgBouncer query_wait_timeout).
REQUEST_SESSION_STATE = "tenant_session"

log = get_logger(__name__)

# set_config(..., true) is SET LOCAL with bind parameters (SET itself cannot take parameters).
_SET_CONTEXT = text(
    "SELECT set_config('app.tenant_id', :tenant_id, true), "
    "set_config('app.user_id', :user_id, true)"
)
# The API's request transactions (the HA smoke's failover): PostgreSQL cancels a statement that
# runs longer than this. SET LOCAL, so it never outlives the transaction on a pooled connection.
SESSION_REQUEST_TIMEOUT_KEY = "supportx.request_statement_timeout_ms"
_SET_REQUEST_TIMEOUT = text("SELECT set_config('statement_timeout', :timeout_ms, true)")
# The API engine's client-side limit is the server's plus this: it only ends a wait on a server
# that stopped answering (a paused or failed-over primary), never a query PostgreSQL is running.
REQUEST_BACKSTOP_SECONDS = 5.0
# A report transaction cannot write (read-only transaction AND a role with SELECT only) and is
# cancelled in the database at its time limit, whatever SQL the report compiler produced.
_SET_REPORT = text(
    "SELECT set_config('statement_timeout', :timeout_ms, true), "
    "set_config('transaction_read_only', 'on', true)"
)
_SET_READ_ONLY = text("SELECT set_config('transaction_read_only', 'on', true)")
# nosemgrep: sx.sql-format - REPORT_ROLE is a constant role name in this module
_SET_REPORT_ROLE = text(f"SET LOCAL ROLE {REPORT_ROLE}")


# The two ways a request transaction fails on the database side (the HA smoke's failover), each
# with its own code: PostgreSQL cancelled a statement at the request bound (slow, not down), or
# the server never answered or the connection was lost (down, or failing over).
REQUEST_TOO_SLOW = "request_too_slow"
DATABASE_UNAVAILABLE = "database_unavailable"
_QUERY_CANCELED = "57014"  # PostgreSQL's query_canceled: statement_timeout fired


def _from_driver(error: BaseException) -> bool:
    """Whether a TimeoutError was raised inside asyncpg or SQLAlchemy (never the app's own)."""
    tb = error.__traceback__
    while tb is not None:
        module = str(tb.tb_frame.f_globals.get("__name__", ""))
        if module.startswith(("asyncpg", "sqlalchemy")):
            return True
        tb = tb.tb_next
    return False


def _chain(error: BaseException) -> Iterator[BaseException]:
    """`error` and everything behind it, each once.

    SQLAlchemy's wrapped driver error (`.orig`), the cause and the context.
    """
    seen: set[int] = set()
    pending: list[BaseException | None] = [error]
    while pending:
        current = pending.pop()
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        yield current
        if isinstance(current, sa_exc.DBAPIError):
            pending.append(current.orig)
        pending.extend((current.__cause__, current.__context__))


def database_failure(error: BaseException) -> str | None:
    """`request_too_slow`, `database_unavailable`, or None for anything else (never guessed).

    Looks through SQLAlchemy's wrapping (`.orig`) and the exception chain.
    """
    for current in _chain(error):
        if isinstance(current, asyncpg.QueryCanceledError) or (
            getattr(current, "sqlstate", None) == _QUERY_CANCELED
        ):
            return REQUEST_TOO_SLOW
        if isinstance(
            current,
            asyncpg.ConnectionDoesNotExistError
            | asyncpg.InterfaceError
            | asyncpg.CannotConnectNowError
            | ConnectionError
            | sa_exc.TimeoutError,  # the pool had no connection to give within pool_timeout
        ) or (isinstance(current, TimeoutError) and _from_driver(current)):
            return DATABASE_UNAVAILABLE
        if isinstance(current, sa_exc.DBAPIError) and current.connection_invalidated:
            return DATABASE_UNAVAILABLE
    return None


# What a server, or PgBouncer in front of it, answers while it starts, stops or fails over:
# SQLSTATE class 08, connection exception (PgBouncer sends its own "server login has been
# failing, try again later" and "no more connections allowed" as 08P01), and the shutdown and
# start-up states of class 57P. Never an authentication (28), permission or data error.
# 53300 (too many connections) is deliberately not waited for: it is a sizing fault, not a
# failover, and should end the start loudly (lane C, #774).
_STARTING_STATE_CLASS = "08"
_STARTING_STATES = frozenset({"57P01", "57P02", "57P03"})
# The API's wait for the database at start-up (the PG node-loss failover): capped exponential.
STARTUP_FIRST_WAIT_SECONDS = 1.0
STARTUP_MAX_WAIT_SECONDS = 10.0


def database_starting(error: BaseException) -> bool:
    """Whether a start-up step met a database that is not there yet (worth waiting for).

    A failover (the -rw Service has no endpoint for about 24 s, PgBouncer still on its failed
    login, a lost node's DNS) is transient; a configuration or data error is not, and
    RemovedKeysInUse (app/shared/fields/keycheck.py) never is.
    """
    if database_failure(error) is not None:
        return True
    for current in _chain(error):
        if isinstance(current, socket.gaierror):  # the Service's name, while cluster DNS moves
            return True
        state = getattr(current, "sqlstate", None)
        if isinstance(state, str) and (
            state.startswith(_STARTING_STATE_CLASS) or state in _STARTING_STATES
        ):
            return True
    return False


def _failure_code(error: BaseException) -> str:
    """What the start-up log names: our code, the SQLSTATE, or the error's type.

    Never the error's text, which may carry a host or a user name.
    """
    if (code := database_failure(error)) is not None:
        return code
    for current in _chain(error):
        state = getattr(current, "sqlstate", None)
        if isinstance(state, str):
            return f"sqlstate_{state}"
    return type(error).__name__


T = TypeVar("T")


async def wait_for_database(
    step: Callable[[], Awaitable[T]],
    *,
    what: str,
    wait_seconds: float,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> T:
    """Run a start-up step, waiting while the database is not there yet (`database_starting`).

    Retries with capped exponential back-off for at most `wait_seconds` in all, then raises the
    last error; any other error is raised at once. Each wait is logged with the step, the attempt
    and a code, never a secret. Exiting instead (before 2026-12) made a pod started during a
    failover crash-loop into Kubernetes' back-off (nightlies 45407944540, 47020531675).
    """
    started = clock()
    delay = STARTUP_FIRST_WAIT_SECONDS
    attempt = 0
    while True:
        attempt += 1
        try:
            result = await step()
        except Exception as error:
            waited = clock() - started
            remaining = wait_seconds - waited
            if not database_starting(error):
                raise
            if remaining <= 0:
                # Not log.exception: the error is raised on, and its text stays out of this line.
                log.error(  # noqa: TRY400
                    "database_not_ready_gave_up",
                    step=what,
                    attempts=attempt,
                    waited_seconds=round(waited, 1),
                    failure=_failure_code(error),
                )
                raise
            pause = min(delay, remaining)
            log.warning(
                "database_not_ready",
                step=what,
                attempt=attempt,
                waited_seconds=round(waited, 1),
                retry_in_seconds=round(pause, 1),
                failure=_failure_code(error),
            )
            await sleep(pause)
            delay = min(delay * 2, STARTUP_MAX_WAIT_SECONDS)
            continue
        if attempt > 1:
            log.info(
                "database_ready",
                step=what,
                attempts=attempt,
                waited_seconds=round(clock() - started, 1),
            )
        return result


class TenantContextMissingError(RuntimeError):
    """A tenant session tried to run SQL without a tenant. Always a programming error."""


def to_async_url(url: str) -> str:
    """`postgresql://...` (as configured) → `postgresql+asyncpg://...` (SQLAlchemy dialect)."""
    for prefix in ("postgresql+asyncpg://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+asyncpg://" + url[len(prefix) :]
    msg = "database URL must start with postgresql://"
    raise ValueError(msg)


def database_ssl(root_cert: Path | None) -> ssl.SSLContext | None:
    """Asyncpg's `ssl` for verify-full against `root_cert`; None leaves asyncpg's default.

    asyncpg takes the context as it is: a checked chain and host name is sslmode verify-full
    (audit row 5). The URL cannot carry sslmode here: SQLAlchemy would pass it to asyncpg as an
    unknown keyword.
    """
    return verified_context(root_cert) if root_cert is not None else None


def _unique_statement_name() -> str:
    return f"__supportx_{uuid.uuid4().hex}__"


def pgbouncer_safe_connect_args(application_name: str) -> dict[str, Any]:
    """Connect arguments for asyncpg that are safe behind a transaction-mode pooler."""
    return {
        "statement_cache_size": 0,  # asyncpg: no named statement cache per connection
        "prepared_statement_cache_size": 0,  # SQLAlchemy dialect: no prepared statement cache
        "prepared_statement_name_func": _unique_statement_name,  # no name clashes across clients
        "server_settings": {"application_name": application_name},
    }


# A connection to a pod that vanished (its node lost) gets no reset: without these, a pooled
# connection waits out the whole command timeout (120 s) before it fails, and a request can meet
# several of them (Cluster run 43135183726: the write came back after 294 s of 300). With them,
# the kernel gives up on an unanswered connection in about 15 s and the pool's pre-ping or the
# next command fails fast, so the request gets a fresh connection to a live pooler copy.
TCP_USER_TIMEOUT_MS = 15_000  # unacknowledged data: the connection is dead after 15 s
TCP_KEEPALIVE = (10, 5, 3)  # idle 10 s, then a probe every 5 s, dead after 3 missed


def _detect_dead_peers(dbapi_connection: Any) -> None:  # noqa: ANN401 - the dialect's adapted connection
    """Kernel-level dead-peer detection on one new asyncpg connection's TCP socket.

    asyncpg has no setting for these, so they are set on the socket itself; each option only
    where the platform has it (Linux in every image; a developer's macOS lacks some), and never
    on a Unix socket. Best effort: a connection without them still works, as before.
    """
    raw = getattr(dbapi_connection, "driver_connection", None)
    transport = getattr(raw, "_transport", None)  # asyncpg keeps no public handle on it
    sock = transport.get_extra_info("socket") if transport is not None else None
    if sock is None or sock.family not in (socket.AF_INET, socket.AF_INET6):
        return
    idle, interval, count = TCP_KEEPALIVE
    options = [
        (socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1),
        (socket.IPPROTO_TCP, getattr(socket, "TCP_KEEPIDLE", None), idle),
        (socket.IPPROTO_TCP, getattr(socket, "TCP_KEEPINTVL", None), interval),
        (socket.IPPROTO_TCP, getattr(socket, "TCP_KEEPCNT", None), count),
        (socket.IPPROTO_TCP, getattr(socket, "TCP_USER_TIMEOUT", None), TCP_USER_TIMEOUT_MS),
    ]
    for level, name, value in options:
        if name is None:
            continue
        try:
            sock.setsockopt(level, name, value)
        except OSError:  # pragma: no cover - a platform that has the name but refuses it
            log.debug("db_socket_option_refused", option=name)


def create_engine(  # noqa: PLR0913 - keyword-only pool settings, all optional
    url: str,
    *,
    application_name: str,
    pool_size: int = 10,
    max_overflow: int = 10,
    pool_timeout: float = 10.0,
    use_null_pool: bool = False,
    connect_timeout: float | None = None,
    command_timeout: float | None = None,
    ssl: ssl.SSLContext | None = None,
) -> AsyncEngine:
    """Async engine for the application role. `use_null_pool` is for tests and one-shot tools.

    `connect_timeout` and `command_timeout` (seconds) bound how long asyncpg waits on a server
    that stopped answering; None keeps asyncpg's own behaviour (no limit on commands), for work
    that may legitimately run long, such as index builds. `ssl` comes from `database_ssl`.
    """
    connect_args = pgbouncer_safe_connect_args(application_name)
    if connect_timeout is not None:
        connect_args["timeout"] = connect_timeout
    if command_timeout is not None:
        connect_args["command_timeout"] = command_timeout
    if ssl is not None:
        connect_args["ssl"] = ssl
    pool_args: dict[str, Any] = (
        {"poolclass": NullPool}
        if use_null_pool
        else {
            "pool_size": pool_size,
            "max_overflow": max_overflow,
            "pool_timeout": pool_timeout,
            "pool_pre_ping": True,
        }
    )
    engine = create_async_engine(
        to_async_url(url),
        connect_args=connect_args,
        **pool_args,
    )
    event.listen(engine.sync_engine, "connect", lambda conn, _record: _detect_dead_peers(conn))
    return engine


def reporting_command_timeout(settings: Settings) -> float:
    """The reporting pool's command limit: always above the longest report.

    PostgreSQL's own statement_timeout ends a slow report first (as report_timeout), never this.
    """
    return max(settings.db_command_timeout_seconds, settings.report_background_timeout_seconds + 60)


class TenantAwareSession(Session):
    """Sync session class behind every AsyncSession we create; see `_apply_context`."""


@event.listens_for(TenantAwareSession, "after_begin")
def _apply_context(
    session: Session, _transaction: SessionTransaction, connection: Connection
) -> None:
    """Write the tenant into the transaction before the first statement runs."""
    request_ms = session.info.get(SESSION_REQUEST_TIMEOUT_KEY)
    if request_ms is not None:
        connection.execute(_SET_REQUEST_TIMEOUT, {"timeout_ms": str(int(request_ms))})
    if session.info.get(SESSION_PLATFORM_KEY):
        return
    context = session.info.get(SESSION_TENANT_KEY)
    if not isinstance(context, TenantContext):
        msg = "tenant session used without a TenantContext; use Database.tenant_session()"
        raise TenantContextMissingError(msg)
    connection.execute(
        _SET_CONTEXT,
        {
            "tenant_id": str(context.tenant_id),
            "user_id": str(context.user_id) if context.user_id else "",
        },
    )
    if context.previewed_by is not None:
        # PRT-032 (D-143): a preview's transactions cannot write, whatever the code path tries.
        connection.execute(_SET_READ_ONLY)
    timeout_ms = session.info.get(SESSION_REPORT_KEY)
    if timeout_ms is not None:
        connection.execute(_SET_REPORT, {"timeout_ms": str(int(timeout_ms))})
        connection.execute(_SET_REPORT_ROLE)


TRANSACTION_MEMO_KEY = "supportx.transaction_memo"


def transaction_memo(session: AsyncSession, namespace: str) -> dict[Any, Any] | None:
    """A dict that lives until the session's transaction ends, for reads repeated within it.

    Cleared on commit, rollback and savepoint rollback (below), so a memo never outlives what
    it read, and a later transaction always reads again. Whoever writes the memoised rows pops
    their entry in the same transaction. None for a platform session, which may switch tenant
    between statements: nothing is memoised there.
    """
    info = session.info
    if not isinstance(info.get(SESSION_TENANT_KEY), TenantContext):
        return None
    memos: dict[str, dict[Any, Any]] = info.setdefault(TRANSACTION_MEMO_KEY, {})
    return memos.setdefault(namespace, {})


def _forget_memos(session: Session, *_args: object) -> None:
    session.info.pop(TRANSACTION_MEMO_KEY, None)


# after_soft_rollback also covers a rolled-back savepoint, whose writes the memo may have seen.
for _name in ("after_commit", "after_rollback", "after_soft_rollback"):
    event.listen(TenantAwareSession, _name, _forget_memos)


class Database:
    """Engine plus session factories for one process."""

    def __init__(
        self,
        engine: AsyncEngine,
        settings: Settings | None = None,
        *,
        request_timeout_seconds: float | None = None,
    ) -> None:
        self.engine = engine
        self.settings = settings
        # Set for the API's request path only (`from_settings(..., request_path=True)`).
        self._request_ms = (
            None if request_timeout_seconds is None else request_timeout_seconds * 1000
        )
        self._sessions = async_sessionmaker(
            engine, expire_on_commit=False, sync_session_class=TenantAwareSession
        )

    @classmethod
    def from_settings(cls, settings: Settings, *, request_path: bool = False) -> "Database | None":
        """The application database, or None when SUPPORTX_DATABASE_URL is not configured.

        `request_path` (the API process): each transaction gets PostgreSQL's statement_timeout
        and the connections a client limit just above it, so a request answers within a bound
        when the server is slow or has stopped answering (a failover). Workers, jobs and reports
        keep db_command_timeout_seconds.
        """
        if settings.database_url is None:
            return None
        request = settings.db_request_statement_timeout_seconds if request_path else None
        command = (
            request + REQUEST_BACKSTOP_SECONDS
            if request is not None
            else settings.db_command_timeout_seconds
        )
        return cls(
            create_engine(
                settings.database_url.get_secret_value(),
                application_name=settings.service_name,
                pool_size=settings.db_pool_size,
                max_overflow=settings.db_max_overflow,
                pool_timeout=settings.db_pool_timeout_seconds,
                connect_timeout=settings.db_connect_timeout_seconds,
                command_timeout=command,
                ssl=database_ssl(settings.database_ssl_root_cert),
            ),
            settings,
            request_timeout_seconds=request,
        )

    @asynccontextmanager
    async def tenant_session(self, context: TenantContext) -> AsyncIterator[AsyncSession]:
        """One unit of work for one tenant: commits on success, rolls back on any exception.

        Inside a vendor support request, the context carries its grant and masking (fail closed).
        """
        info: dict[str, object] = {SESSION_TENANT_KEY: with_support(context)}
        if self.settings is not None:
            info[SESSION_SETTINGS_KEY] = self.settings
        if self._request_ms is not None:
            info[SESSION_REQUEST_TIMEOUT_KEY] = self._request_ms
        async with self._bounded(), self._sessions(info=info) as session, session.begin():
            yield session

    @asynccontextmanager
    async def _bounded(self) -> AsyncIterator[None]:
        """On the request path, a database failure is a labelled 503, never a 500 or a hang."""
        try:
            yield
        except ServiceUnavailable:
            raise
        except Exception as error:
            # Only while an HTTP request is served (its request ID is bound): startup hooks and
            # in-process tasks keep the driver's own error, which some catch on purpose (a
            # database that is down at start is retried at the next one).
            serving = self._request_ms is not None and current_request_id() is not None
            code = database_failure(error) if serving else None
            if code is None:
                raise
            # IDs and codes only: the statement and its values never reach the log.
            log.warning("request_database_failure", code=code, error=type(error).__name__)
            raise ServiceUnavailable(code=code) from error

    @asynccontextmanager
    async def platform_session(self) -> AsyncIterator[AsyncSession]:
        """A session with no tenant. RLS still applies: business tables return no rows."""
        info: dict[str, object] = {SESSION_PLATFORM_KEY: True}
        if self._request_ms is not None:
            info[SESSION_REQUEST_TIMEOUT_KEY] = self._request_ms
        async with self._bounded(), self._sessions(info=info) as session, session.begin():
            yield session

    @classmethod
    def reporting_from_settings(cls, settings: Settings) -> "Database | None":
        """The reporting pool (WP-035, ADR-033): a replica when configured, else the database."""
        url = settings.reporting_database_url or settings.database_url
        if url is None:
            return None
        return cls(
            create_engine(
                url.get_secret_value(),
                application_name=f"{settings.service_name}-reports",
                pool_size=settings.reporting_pool_size,
                max_overflow=settings.reporting_max_overflow,
                pool_timeout=settings.db_pool_timeout_seconds,
                connect_timeout=settings.db_connect_timeout_seconds,
                command_timeout=reporting_command_timeout(settings),
                ssl=database_ssl(settings.database_ssl_root_cert),
            )
        )

    @asynccontextmanager
    async def reporting_session(
        self, context: TenantContext, *, timeout_seconds: float
    ) -> AsyncIterator[AsyncSession]:
        """A read-only tenant transaction as supportx_report, cancelled after `timeout_seconds`."""
        info = {SESSION_TENANT_KEY: context, SESSION_REPORT_KEY: timeout_seconds * 1000}
        async with self._sessions(info=info) as session, session.begin():
            yield session

    def session_without_context(self) -> AsyncSession:
        """A raw tenant session with no context; any SQL on it raises. For tests of the guard."""
        return self._sessions()

    async def dispose(self) -> None:
        """Close all pooled connections."""
        await self.engine.dispose()


def get_database(request: Request) -> Database:
    """The process database; 503 if the API runs without SUPPORTX_DATABASE_URL."""
    database: Database | None = getattr(request.app.state, "db", None)
    if database is None:
        raise ServiceUnavailable(code="database_not_configured")
    return database


async def tenant_unit_of_work(
    request: Request,
    database: Annotated[Database, Depends(get_database)],
    tenant: Annotated[TenantContext, Depends(resolve_tenant)],
) -> AsyncIterator[AsyncSession]:
    """Provide one transaction per request.

    Committed after the endpoint returns and before the response is sent; rolled back if the
    endpoint (or the commit) raises.
    """
    async with database.tenant_session(tenant) as session:
        setattr(request.state, REQUEST_SESSION_STATE, session)
        session.info[SESSION_REQUEST_KEY] = request
        try:
            yield session
        finally:
            setattr(request.state, REQUEST_SESSION_STATE, None)
    # Committed. Run what must only happen for committed data (cache invalidation, WP-016).
    for callback in session.info.get(AFTER_COMMIT_KEY, ()):
        try:
            await callback()
        except Exception:
            log.warning("after_commit_failed", exc_info=True)


def after_commit(session: AsyncSession, callback: Callable[[], Awaitable[None]]) -> None:
    """Run `callback` once this request's transaction has committed (never if it rolls back).

    Only for best-effort side effects with a reliable backstop: for anything that must happen,
    write an event to the outbox instead (CLAUDE.md rule b).
    """
    session.info.setdefault(AFTER_COMMIT_KEY, []).append(callback)


# scope="function": the commit happens before the response is sent, so a failed commit becomes
# an error response instead of a 200 for data that was never saved.
TenantSession = Annotated[AsyncSession, Depends(tenant_unit_of_work, scope="function")]
