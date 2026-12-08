"""The test database's text locale is production's, and Unicode text behaves the same under it.

pg_trgm, the full-text parser, lower()/upper() and ILIKE all classify characters by the
database's LC_CTYPE. Under C or POSIX (CloudNativePG's initdb default) Arabic and Urdu have no
letters: no trigrams, so no typo or word-form search (nightly 47833431169, search.spec:40).
These tests pin C.UTF-8, the ctype tooling/sql/database.sql gives every SupportX database, and
what each of those functions does under it, so a locale change shows here first.
"""

from collections.abc import AsyncIterator

import asyncpg
import pytest
import pytest_asyncio

from app.modules.system.domain.readiness import FailureReason, ProbeFailedError
from app.modules.system.infra.probes import DatabaseLocaleProbe
from tooling import db_testing

pytestmark = pytest.mark.db


@pytest_asyncio.fixture
async def conn(migrated_db: db_testing.ThrowawayDatabase) -> AsyncIterator[asyncpg.Connection]:
    connection = await asyncpg.connect(migrated_db.app_direct_url)
    try:
        yield connection
    finally:
        await connection.close()


async def test_the_database_is_created_with_a_unicode_ctype(conn: asyncpg.Connection) -> None:
    row = await conn.fetchrow(
        "SELECT datctype, datcollate, pg_encoding_to_char(encoding) AS encoding"
        " FROM pg_database WHERE datname = current_database()"
    )
    assert row is not None
    assert (row["datctype"], row["datcollate"], row["encoding"]) == ("C.UTF-8", "C.UTF-8", "UTF8")


async def test_readiness_reports_no_locale_warning(
    migrated_db: db_testing.ThrowawayDatabase,
) -> None:
    probe = DatabaseLocaleProbe(migrated_db.app_direct_url)
    await probe.check(5)  # raises ProbeFailedError(TEXT_LOCALE) under C or POSIX
    probe._ctype = "POSIX"  # noqa: SLF001 - the same probe, as an external server would answer
    with pytest.raises(ProbeFailedError) as raised:
        await probe.check(5)
    assert raised.value.reason is FailureReason.TEXT_LOCALE


async def test_trigrams_see_arabic_and_urdu_letters(conn: asyncpg.Connection) -> None:
    for text in ("الطابعه", "کمپیوٹر", "printer"):
        trigrams = await conn.fetchval("SELECT show_trgm($1)", text)
        assert trigrams, text
    # "the printer" (normalised) against "the printers": the typo path search.spec relies on.
    close = await conn.fetchval("SELECT word_similarity('الطابعه', 'الطابعات لا تعمل')")
    assert close >= 0.5
    assert await conn.fetchval("SELECT word_similarity('printr', 'printer down')") >= 0.5


async def test_the_full_text_parser_keeps_arabic_and_urdu_words(conn: asyncpg.Connection) -> None:
    simple = await conn.fetchval("SELECT to_tsvector('simple', 'الطابعات لا تعمل')::text")
    assert simple == "'الطابعات':1 'تعمل':3 'لا':2"
    urdu = await conn.fetchval("SELECT to_tsvector('simple', 'کمپیوٹروں میں مسئلہ')::text")
    assert urdu == "'مسئلہ':3 'میں':2 'کمپیوٹروں':1"  # lexemes in byte order
    arabic = await conn.fetchval("SELECT to_tsvector('arabic', 'الطابعات')::text")
    assert arabic == "'طابع':1"
    english = await conn.fetchval("SELECT to_tsvector('english', 'Printers jammed')::text")
    assert english == "'jam':2 'printer':1"


async def test_case_mapping_of_unicode_letters(conn: asyncpg.Connection) -> None:
    row = await conn.fetchrow(
        "SELECT lower('CAFÉ ÄÖÜ') AS lower, upper('café äöü') AS upper,"
        " lower('الطابعة') AS arabic, upper('کمپیوٹر') AS urdu"
    )
    assert row is not None
    assert (row["lower"], row["upper"]) == ("café äöü", "CAFÉ ÄÖÜ")
    assert (row["arabic"], row["urdu"]) == ("الطابعة", "کمپیوٹر")  # no case: unchanged


async def test_ilike_matches_unicode_case_insensitively(conn: asyncpg.Connection) -> None:
    row = await conn.fetchrow(
        "SELECT 'Café Crème' ILIKE '%CRÈME%' AS latin, 'PRINTER' ILIKE 'print%' AS ascii,"
        " 'الطابعات لا تعمل' ILIKE '%طابع%' AS arabic, 'الطابعات' ILIKE '%طابعة%' AS no_stem"
    )
    assert row is not None
    assert (row["latin"], row["ascii"], row["arabic"]) == (True, True, True)
    assert row["no_stem"] is False  # ILIKE is literal: word forms are search's job, not ILIKE's
