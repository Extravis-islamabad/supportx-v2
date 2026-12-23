"""The import core's pure rules (ADR-061). No I/O."""

from collections.abc import AsyncIterator

import pytest

from app.shared.imports import domain
from app.shared.imports.domain import Counts, FieldSpec, ImportOutcome, Limits, SourceRow

FIELDS = {
    "tag": FieldSpec(
        "tag", "f.tag", required=False, match_key=True, words=frozenset({"asset tag"})
    ),
    "name": FieldSpec("name", "f.name", required=True),
    "serial": FieldSpec("serial", "f.serial", match_key=True, words=frozenset({"serial no"})),
}


async def _rows(*rows: list[str]) -> AsyncIterator[SourceRow]:
    for number, cells in enumerate(rows, start=2):
        yield SourceRow(number, cells)


async def _all(rows: AsyncIterator[SourceRow]) -> list[SourceRow]:
    return [row async for row in rows]


async def test_limited_passes_rows_within_the_caps() -> None:
    got = await _all(domain.limited(_rows(["a", "b"], ["c", "d"]), Limits(max_rows=2)))
    assert [r.number for r in got] == [2, 3]


@pytest.mark.parametrize(
    ("limits", "rows", "code", "row"),
    [
        (Limits(max_rows=1), (["a"], ["b"]), domain.TOO_MANY_ROWS, 3),
        (Limits(max_columns=1), (["a", "b"],), domain.TOO_MANY_COLUMNS, 2),
        (Limits(max_cell_chars=3), (["abcd"],), domain.CELL_TOO_LONG, 2),
    ],
)
async def test_limited_refuses_the_first_row_past_a_cap(
    limits: Limits, rows: tuple[list[str], ...], code: str, row: int
) -> None:
    with pytest.raises(domain.LimitExceeded) as refused:
        await _all(domain.limited(_rows(*rows), limits))
    assert (refused.value.code, refused.value.row) == (code, row)


def test_a_targets_limits_never_go_past_the_cores() -> None:
    mine = Limits(max_rows=10**9, max_columns=3, max_cell_chars=10**9)
    assert mine.within(Limits()) == Limits(
        max_rows=domain.MAX_ROWS, max_columns=3, max_cell_chars=domain.MAX_CELL_CHARS
    )


def test_mapped_takes_mapped_columns_only_trimmed() -> None:
    assert domain.mapped([" A1 ", "x", "Laptop"], ["tag", "", "name"]) == {
        "tag": "A1",
        "name": "Laptop",
    }


def test_mapping_problems_name_what_is_wrong() -> None:
    assert domain.mapping_problems(["tag", "name"], FIELDS, "tag") == []
    assert ("nope", domain.UNKNOWN_VALUE) in domain.mapping_problems(["nope", "name"], FIELDS, None)
    assert ("name", domain.NOT_MAPPED) in domain.mapping_problems(["tag"], FIELDS, None)
    assert ("mapping", "duplicate_value") in domain.mapping_problems(["name", "name"], FIELDS, None)
    assert ("match_on", domain.UNKNOWN_VALUE) in domain.mapping_problems(["name"], FIELDS, "name")
    assert ("match_on", domain.NOT_MAPPED) in domain.mapping_problems(["name"], FIELDS, "serial")


def test_suggest_maps_headers_by_key_or_words_once_each() -> None:
    assert domain.suggest(["Asset tag", "Name", "Serial no", "name"], list(FIELDS.values())) == [
        "tag",
        "name",
        "serial",
        "",
    ]


def test_counts_tally_each_outcome_and_reviews_await() -> None:
    counts = Counts()
    for outcome in (
        ImportOutcome.CREATED,
        ImportOutcome.UPDATED,
        ImportOutcome.NEEDS_REVIEW,
        ImportOutcome.FAILED,
    ):
        counts.add(outcome)
    assert (counts.processed, counts.created, counts.updated, counts.failed) == (4, 1, 1, 1)
    assert (counts.needs_review, counts.awaiting_review, counts.total) == (1, 1, None)


def test_duplicate_keys_are_remembered_across_batches() -> None:
    seen = domain.DuplicateKeys()
    assert seen.first_row("A1", 2) is None
    assert seen.first_row("A1", 900) == 2  # a later batch still knows
    assert seen.first_row("", 3) is None  # no key: never a duplicate


@pytest.mark.parametrize(
    ("dry", "failed", "cancelled", "expected"),
    [
        (True, False, False, domain.ImportRunStatus.CHECKED),
        (False, False, False, domain.ImportRunStatus.DONE),
        (False, True, False, domain.ImportRunStatus.FAILED),
        (False, True, True, domain.ImportRunStatus.CANCELLED),
    ],
)
def test_next_status(
    dry: bool, failed: bool, cancelled: bool, expected: domain.ImportRunStatus
) -> None:
    got = domain.next_status(
        domain.ImportRunStatus.RUNNING, dry_run=dry, failed=failed, cancelled=cancelled
    )
    assert got is expected


def test_a_row_left_for_later_is_not_a_copy_of_itself() -> None:
    keys = domain.DuplicateKeys()
    assert keys.first_row("K1", 3) is None
    assert keys.first_row("K1", 3) is None  # split again after the target left it
    assert keys.first_row("K1", 9) == 3


def test_a_run_with_no_key_takes_the_targets_first_match_key() -> None:
    fields = [
        domain.FieldSpec("name", "f.name"),
        domain.FieldSpec("tag", "f.tag", match_key=True),
        domain.FieldSpec("serial", "f.serial", match_key=True),
    ]
    assert domain.default_match_key(fields, None) == "tag"
    assert domain.default_match_key(fields, "serial") == "serial"
    assert domain.default_match_key(fields[:1], None) is None
