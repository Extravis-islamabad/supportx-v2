"""Migration 0213 (the sign-in address job's tables, D-190) runs up, down and up again.

The tables' behaviour is in tests/db/test_client_addresses.py; here the chain only. The three
tables hold derived state (what the job registered and its run records), rebuilt by the next run.
"""

from collections.abc import Iterator

import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0205"  # 0213's down revision (re-pointed at its queue turn)


@pytest.fixture
def before(db_config: db_testing.DbTestConfig) -> Iterator[db_testing.ThrowawayDatabase]:
    """A throwaway database migrated to just before 0213."""
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        yield database
    finally:
        db_testing.destroy(db_config, database)


def test_0213_upgrades_downgrades_and_upgrades_again(
    before: db_testing.ThrowawayDatabase,
) -> None:
    db_testing.migrate(before.migrator_url, "0213")
    db_testing.downgrade(before.migrator_url, BEFORE)
    db_testing.migrate(before.migrator_url, "0213")
