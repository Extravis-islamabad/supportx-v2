"""Migration 9002 (item 34 S2): vendor documents, up, down and up again.

The downgrade drops the tables and puts `file_links`' owner types back while no tenant has a
vendor document; a second upgrade applies cleanly.
"""

from collections.abc import Iterator

import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "9001"  # 9002's down revision (item 34 S1), re-pointed with it


@pytest.fixture
def before(db_config: db_testing.DbTestConfig) -> Iterator[db_testing.ThrowawayDatabase]:
    """A throwaway database migrated to just before 9002."""
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        yield database
    finally:
        db_testing.destroy(db_config, database)


def test_9002_upgrades_downgrades_and_upgrades_again(
    before: db_testing.ThrowawayDatabase,
) -> None:
    db_testing.migrate(before.migrator_url, "9002")
    db_testing.downgrade(before.migrator_url, BEFORE)
    db_testing.migrate(before.migrator_url, "9002")
