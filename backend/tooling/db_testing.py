"""Throwaway PostgreSQL databases for the test suite (WP-005).

Each test session creates its own `supportx_test_<random>` database on the real server (dev stack
locally, service container in CI), creates the roles exactly like CI does (tooling.db_bootstrap),
migrates it to head as supportx_migrator, and drops it afterwards. Existing databases and data are
never touched (CLAUDE.md rule h).

Connection settings, in order:
1. env: SUPPORTX_TEST_ADMIN_URL (superuser, any database), SUPPORTX_TEST_APP_PASSWORD,
   SUPPORTX_TEST_MIGRATOR_PASSWORD, SUPPORTX_TEST_RELAY_PASSWORD, optional SUPPORTX_TEST_PGBOUNCER
   (host:port);
2. otherwise the dev stack's deploy/compose/.env.
The application role connects through PgBouncer when one is configured (as in production).
"""

import asyncio
import hashlib
import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import asyncpg
from alembic import command
from alembic.config import Config

from app.shared.db.rls import ADDRESSES_ROLE, APP_ROLE, MIGRATOR_ROLE, RELAY_ROLE
from app.shared.db.rls import PLATFORM_AUDIT_WRITER_ROLE as WRITER_ROLE
from tooling.db_bootstrap import (
    BOOTSTRAP_LOCK,
    TEST_DATABASE_PREFIX,
    RolePasswords,
    bootstrap,
    drop_test_database,
    with_credentials,
    with_database,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
STACK_ENV = BACKEND_DIR.parent / "deploy" / "compose" / ".env"


@dataclass(frozen=True)
class DbTestConfig:
    """Where the test databases live and how to log in."""

    admin_url: str
    app_password: str
    migrator_password: str
    relay_password: str
    pgbouncer: str | None  # "host:port" or None to connect the app role directly
    # The dev stack's own (deploy/compose/.env SUPPORTX_ADDRESSES_PASSWORD); else derived.
    addresses_given: str = ""
    writer_given: str = ""  # likewise SUPPORTX_PLATFORM_AUDIT_WRITER_PASSWORD

    @property
    def addresses_password(self) -> str:
        """The sign-in address job's role (D-190), derived so no new variable is needed."""
        if self.addresses_given:
            return self.addresses_given
        return hashlib.sha256(f"{self.app_password}:supportx_addresses".encode()).hexdigest()

    @property
    def platform_audit_writer_password(self) -> str:
        """The realm Job's platform audit role (ADR-054), derived as the address job's is."""
        if self.writer_given:
            return self.writer_given
        return hashlib.sha256(f"{self.app_password}:{WRITER_ROLE}".encode()).hexdigest()

    @property
    def passwords(self) -> RolePasswords:
        """Passwords for the bootstrap (used only when a role does not exist yet)."""
        return RolePasswords(
            app=self.app_password,
            migrator=self.migrator_password,
            relay=self.relay_password,
            addresses=self.addresses_password,
            platform_audit_writer=self.platform_audit_writer_password,
        )


@dataclass(frozen=True)
class ThrowawayDatabase:
    """One migrated throwaway database."""

    name: str
    admin_url: str
    migrator_url: str
    app_url: str  # through PgBouncer when configured
    app_direct_url: str
    relay_url: str  # always direct to PostgreSQL (LISTEN/NOTIFY needs a real session)
    addresses_url: str = ""  # the sign-in address job's role (D-190), direct
    platform_audit_writer_url: str = ""  # the realm Job's platform audit role (ADR-054), direct


def _read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    return values


ALLOW_DEV_STACK = "SUPPORTX_TEST_ALLOW_DEV_STACK"


def dev_stack_env() -> dict[str, str] | None:
    """The shared dev stack's settings for tests, only with SUPPORTX_TEST_ALLOW_DEV_STACK=1.

    Every test fallback to the dev stack (PostgreSQL, Valkey, NATS, MinIO) goes through here, so
    none writes to a stack people share unless asked to (the 2026-11-20 incident).
    """
    if os.environ.get(ALLOW_DEV_STACK) != "1" or not STACK_ENV.is_file():
        return None
    return _read_env_file(STACK_ENV)


def load_config(*, allow_dev_stack: bool | None = None) -> DbTestConfig | None:
    """Test database settings from the environment, or None.

    The shared dev stack (deploy/compose/.env) is used only when asked for: `allow_dev_stack`
    (`make db-bootstrap`, which sets that stack up), or `SUPPORTX_TEST_ALLOW_DEV_STACK=1` for
    tests. Tests create and drop throwaway databases, and since the 2026-11-20 incident they never
    land on a stack people share by default: point SUPPORTX_TEST_ADMIN_URL (and the role
    passwords) at a standalone throwaway PostgreSQL instead.
    """
    if admin_url := os.environ.get("SUPPORTX_TEST_ADMIN_URL"):
        return DbTestConfig(
            admin_url=admin_url,
            app_password=os.environ["SUPPORTX_TEST_APP_PASSWORD"],
            migrator_password=os.environ["SUPPORTX_TEST_MIGRATOR_PASSWORD"],
            relay_password=os.environ["SUPPORTX_TEST_RELAY_PASSWORD"],
            pgbouncer=os.environ.get("SUPPORTX_TEST_PGBOUNCER") or None,
        )
    allowed = os.environ.get(ALLOW_DEV_STACK) == "1" if allow_dev_stack is None else allow_dev_stack
    if not allowed or not STACK_ENV.is_file():
        return None
    env = _read_env_file(STACK_ENV)
    return DbTestConfig(
        admin_url=(
            f"postgresql://{env['POSTGRES_SUPERUSER']}:{env['POSTGRES_SUPERUSER_PASSWORD']}"
            f"@127.0.0.1:{env['POSTGRES_PORT']}/postgres"
        ),
        app_password=env["SUPPORTX_APP_PASSWORD"],
        migrator_password=env["SUPPORTX_MIGRATOR_PASSWORD"],
        relay_password=env["SUPPORTX_RELAY_PASSWORD"],
        pgbouncer=f"127.0.0.1:{env['PGBOUNCER_PORT']}",
        addresses_given=env.get("SUPPORTX_ADDRESSES_PASSWORD", ""),
        writer_given=env.get("SUPPORTX_PLATFORM_AUDIT_WRITER_PASSWORD", ""),
    )


async def server_reachable(config: DbTestConfig) -> bool:
    """Whether the admin login works (used to skip locally when the stack is down)."""
    try:
        conn = await asyncpg.connect(config.admin_url, timeout=3)
    except (OSError, asyncpg.PostgresError, TimeoutError):
        return False
    await conn.close()
    return True


def _via(url: str, hostport: str) -> str:
    """Same login and database, different host:port (e.g. PgBouncer instead of PostgreSQL)."""
    parts = urlsplit(url)
    return urlunsplit(parts._replace(netloc=f"{parts.username}:{parts.password}@{hostport}"))


def describe(config: DbTestConfig, name: str) -> ThrowawayDatabase:
    """URLs for database `name` as each role."""
    in_db = with_database(config.admin_url, name)
    app_direct = with_credentials(in_db, APP_ROLE, config.app_password)
    return ThrowawayDatabase(
        name=name,
        admin_url=in_db,
        migrator_url=with_credentials(in_db, MIGRATOR_ROLE, config.migrator_password),
        app_url=_via(app_direct, config.pgbouncer) if config.pgbouncer else app_direct,
        app_direct_url=app_direct,
        relay_url=with_credentials(in_db, RELAY_ROLE, config.relay_password),
        addresses_url=with_credentials(in_db, ADDRESSES_ROLE, config.addresses_password),
        platform_audit_writer_url=with_credentials(
            in_db, WRITER_ROLE, config.platform_audit_writer_password
        ),
    )


def alembic_config(url: str) -> Config:
    """Alembic config for backend/alembic.ini against `url`."""
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    config.attributes["database_url"] = url
    return config


def migrate(url: str, revision: str = "head") -> None:
    """Upgrade to `revision` (sync; runs its own event loop)."""
    command.upgrade(alembic_config(url), revision)


def downgrade(url: str, revision: str = "base") -> None:
    """Downgrade to `revision` (sync)."""
    command.downgrade(alembic_config(url), revision)


async def _test_logins(config: DbTestConfig) -> None:
    """Test servers only: the address job's and the writer's roles log in with derived passwords.

    The bootstrap sets a password only the first time; a throwaway server may hold the roles from
    another run, so the harness re-asserts them, under the bootstrap's own advisory lock: role
    rows are cluster-wide, and two xdist workers' role DDL at once fails with "tuple concurrently
    updated" (#655's DB run: this ALTER raced another worker's roles.sql).
    """
    conn = await asyncpg.connect(config.admin_url)
    try:
        await conn.execute("SELECT pg_advisory_lock($1)", BOOTSTRAP_LOCK)
        for role, password in (
            (ADDRESSES_ROLE, config.addresses_password),
            (WRITER_ROLE, config.platform_audit_writer_password),
        ):
            await conn.execute(f"ALTER ROLE {role} LOGIN PASSWORD '{password}'")
    finally:
        await conn.close()  # the session lock goes with the connection


def create(config: DbTestConfig, *, migrate_to: str | None = "head") -> ThrowawayDatabase:
    """Create, bootstrap and (optionally) migrate a fresh throwaway database."""
    name = f"{TEST_DATABASE_PREFIX}{secrets.token_hex(6)}"
    asyncio.run(bootstrap(config.admin_url, name, config.passwords))
    asyncio.run(_test_logins(config))
    database = describe(config, name)
    if migrate_to is not None:
        migrate(database.migrator_url, migrate_to)
    return database


def clone(config: DbTestConfig, source: ThrowawayDatabase) -> ThrowawayDatabase:
    """A fresh throwaway copy of `source` (data included), for tests that share costly set-up.

    PostgreSQL copies a database only while nobody is connected to it, so the source's
    remaining sessions (PgBouncer keeps server connections) are ended first. Only throwaway
    databases are ever a source. Database-level grants are not part of a copy: the bootstrap
    adds them again, as for any new throwaway database.
    """
    if not source.name.startswith(TEST_DATABASE_PREFIX) or not source.name.isidentifier():
        msg = f"refusing to copy {source.name!r}: only throwaway databases"
        raise ValueError(msg)
    name = f"{TEST_DATABASE_PREFIX}{secrets.token_hex(6)}"

    async def _copy() -> None:
        conn = await asyncpg.connect(config.admin_url)
        try:
            await conn.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                " WHERE datname = $1 AND pid <> pg_backend_pid()",
                source.name,
            )
            await conn.execute(
                f'CREATE DATABASE "{name}" OWNER supportx_migrator TEMPLATE "{source.name}"'
            )
        finally:
            await conn.close()
        await bootstrap(config.admin_url, name, config.passwords)

    asyncio.run(_copy())
    return describe(config, name)


def destroy(config: DbTestConfig, database: ThrowawayDatabase) -> None:
    """Drop a throwaway database created by `create`."""

    async def _drop() -> None:
        conn = await asyncpg.connect(config.admin_url)
        try:
            await drop_test_database(conn, database.name)
        finally:
            await conn.close()

    asyncio.run(_drop())
