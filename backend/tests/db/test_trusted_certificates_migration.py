"""Migration 0291 (D-250): the downgrade refuses while the installation trusts an uploaded CA.

Rule 5h (lane A's #1103 review): a downgrade never drops certificates an admin uploaded. The
table forces RLS for the app role only, so the check lifts FORCE first; otherwise the migrator
would see no rows and drop them silently. With none live (removed ones are soft-deleted), 0291
goes down and up again.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0291-1"  # 0291's down revision, whichever main's head it is re-pointed onto
FINGERPRINT = ":".join(["CD"] * 32)


async def _sql(url: str, statement: str, *args: object) -> None:
    conn = await asyncpg.connect(url)
    try:
        await conn.execute(statement, *args)
    finally:
        await conn.close()


def test_0291_downgrade_refuses_while_a_certificate_is_trusted(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to="0291")
    try:
        url, row = database.admin_url, uuid.uuid4()
        asyncio.run(
            _sql(
                url,
                "INSERT INTO installation_trusted_certificates (id, certificate_pem, fingerprint,"
                " subject, issuer, not_before, not_after) VALUES ($1, 'PEM', $2, 'Root', 'Root',"
                " now() - interval '1 day', now() + interval '1 year')",
                row,
                FINGERPRINT,
            )
        )
        with pytest.raises(Exception, match="downgrade refused: trusted CA certificates exist"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        # Removed in the console (a soft delete): nothing is trusted, so 0291 may go.
        asyncio.run(
            _sql(
                url,
                "UPDATE installation_trusted_certificates SET deleted_at = now() WHERE id = $1",
                row,
            )
        )
        db_testing.downgrade(database.migrator_url, BEFORE)
        db_testing.migrate(database.migrator_url, "0291")
    finally:
        db_testing.destroy(db_config, database)
