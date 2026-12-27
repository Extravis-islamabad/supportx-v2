"""The showcase seed moves every row of a record with it, or names why not (A-08, Haider 12-17).

`showcase_seed._shift` moves a record's times by one delta (step 5's backdating, step 7's
freshen) through `_BACKDATE_TARGETS`. A table left out keeps its old times while the record
moves: INC-1's AI summary read "Written by AI … 2 weeks ago" on an incident "made today",
because ai_summaries was not in the list. Here every table that points at a record (work_item_id
or record_id) and holds a time must be in that list, or in `_NOT_MOVED` with a reason, against
the real migrated schema, so a new table can't slip past either.
"""

import asyncpg
import pytest

from tooling import db_testing
from tooling import showcase_seed as seed

pytestmark = pytest.mark.db

PER_RECORD_TABLES = """
SELECT DISTINCT c.table_name
  FROM information_schema.columns c
  JOIN information_schema.columns t
    ON t.table_schema = c.table_schema AND t.table_name = c.table_name
   AND t.data_type = 'timestamp with time zone'
 WHERE c.table_schema = 'public' AND c.column_name IN ('work_item_id', 'record_id')
"""
# Moved through another link (their SLA target), so they carry neither column.
LINKED_OTHERWISE = {"work_items", "sla_pauses", "sla_escalation_runs"}


async def test_every_per_record_table_with_a_time_is_moved_or_named(
    migrated_db: db_testing.ThrowawayDatabase,
) -> None:
    conn = await asyncpg.connect(migrated_db.admin_url)
    try:
        tables = {row["table_name"] for row in await conn.fetch(PER_RECORD_TABLES)}
    finally:
        await conn.close()
    moved = {table for table, _ in seed._BACKDATE_TARGETS}  # noqa: SLF001 - the list under test
    named = set(seed._NOT_MOVED)  # noqa: SLF001 - the list under test
    assert not moved & named, "a table is both moved and not moved"
    assert not tables - moved - named, "add each to _BACKDATE_TARGETS, or to _NOT_MOVED with why"
    assert not (moved | named) - tables - LINKED_OTHERWISE, "a listed table is gone: drop it"
    assert "ai_summaries" in moved  # A-08 itself
