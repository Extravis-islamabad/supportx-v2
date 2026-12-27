"""Alembic environment (WP-005): async engine, supportx_migrator, direct to PostgreSQL.

URL precedence: `config.attributes["database_url"]` (tests and tooling pass it in code), then
SUPPORTX_MIGRATION_DATABASE_URL from settings. The application role never runs migrations.
"""

import asyncio
import re
import ssl

from alembic import context
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

import app.shared.action_links.infra.models
import app.shared.api.idempotency
import app.shared.db.display_ids
import app.shared.files.infra.models
import app.shared.imports.models
import app.shared.list_settings.infra.models
import app.shared.mail.infra.models  # noqa: F401 - registers the mail tables (WP-039)
from app.core.config import Settings
from app.core.database import database_ssl, to_async_url
from app.core.modules import discover_modules
from app.shared.db.models import Base

# Importing every module registers its tables on Base.metadata (for autogenerate and checks).
discover_modules()
target_metadata = Base.metadata


# Monthly partitions of audit_entries (and its default partition) are created at run time by
# audit_ensure_partitions() (migration 0014, ADR-027); they are not models.
_PARTITION = re.compile(r"^audit_entries_(p\d{6}|default)$")


def _include_name(name: str | None, type_: str, _parent_names: object) -> bool:
    if name is None:
        return True
    # Custom field indexes are tenant data, built by the index worker (D-088), not migrations.
    if type_ == "index" and name.startswith("ix_cf_"):
        return False
    return not (type_ == "table" and _PARTITION.fullmatch(name))


def _database_url() -> str:
    explicit = context.config.attributes.get("database_url")
    if isinstance(explicit, str):
        return explicit
    configured = Settings().migration_database_url
    if configured is None:
        msg = "SUPPORTX_MIGRATION_DATABASE_URL is not set (run `make backend-env` for local dev)"
        raise RuntimeError(msg)
    return configured.get_secret_value()


def _configure(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
        include_name=_include_name,
        transaction_per_migration=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def _database_ssl() -> ssl.SSLContext | None:
    """verify-full TLS (audit row 5): the deploy Job passes its context; otherwise the setting."""
    explicit = context.config.attributes.get("database_ssl")
    if isinstance(explicit, ssl.SSLContext):
        return explicit
    if "database_url" in context.config.attributes:
        return None  # tests and tooling pass the URL in code, and the context with it if any
    return database_ssl(Settings().database_ssl_root_cert)


async def _run_online() -> None:
    found = _database_ssl()
    engine = create_async_engine(
        to_async_url(_database_url()),
        poolclass=NullPool,
        connect_args={"ssl": found} if found is not None else {},
    )
    try:
        async with engine.connect() as connection:
            await connection.run_sync(_configure)
            await connection.commit()
    finally:
        await engine.dispose()


if context.is_offline_mode():
    context.configure(url=_database_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(_run_online())
