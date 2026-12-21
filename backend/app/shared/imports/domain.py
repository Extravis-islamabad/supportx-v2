"""The import core's pure rules (ADR-061; REQ-ADM-085..088). No I/O.

A run reads rows from a reader, checks them (a dry run) and applies them through a module's
Target. This module holds what a run is (its trigger, actor, mode, status, counts), what a row's
outcome is, the caps every reader keeps (D-092), and the mapping from file columns to a target's
fields. Codes are stable lowercase strings; the UI shows them through labels (rule 5d).
"""

from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

# The D-092 caps (app/shared/sheets.py holds the same numbers for the file readers). A target may
# lower them, never raise them past these.
MAX_ROWS = 50_000
MAX_COLUMNS = 40
MAX_CELL_CHARS = 5_000
MAX_LINE_CHARS = MAX_COLUMNS * (MAX_CELL_CHARS + 3)  # a CSV line: every cell full, quoted
BATCH = 100  # rows per transaction at most (the asset import's number)
BATCH_SECONDS = 2.0  # and at most about this long, so the locks a save holds stay short
PREVIEW_ROWS = 5


class ImportTrigger(StrEnum):
    """Who started a run: a person, or a source's schedule (discovery)."""

    MANUAL = "manual"
    SCHEDULED = "scheduled"


class ImportActorType(StrEnum):
    """A person (their own rights), or a source's system identity (ADR-043 §6)."""

    USER = "user"
    SYSTEM = "system"


class ImportRunMode(StrEnum):
    """Add new records only, update matched ones only, or both (REQ-ADM-087)."""

    ADD = "add"
    UPDATE = "update"
    ADD_UPDATE = "add_update"


class ImportRunStatus(StrEnum):
    """queued → reading → checked (a dry run) | running → done | failed | cancelled."""

    QUEUED = "queued"
    READING = "reading"
    CHECKED = "checked"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


FINISHED = frozenset(
    {
        ImportRunStatus.CHECKED,
        ImportRunStatus.DONE,
        ImportRunStatus.FAILED,
        ImportRunStatus.CANCELLED,
    }
)
ACTIVE = frozenset({ImportRunStatus.QUEUED, ImportRunStatus.READING, ImportRunStatus.RUNNING})


class ImportOutcome(StrEnum):
    """What became of one row."""

    CREATED = "created"
    UPDATED = "updated"
    UNCHANGED = "unchanged"
    SKIPPED = "skipped"
    FAILED = "failed"
    NEEDS_REVIEW = "needs_review"


# Kept as import_rows: only what a person may need to look at again.
KEPT = frozenset({ImportOutcome.FAILED, ImportOutcome.NEEDS_REVIEW, ImportOutcome.SKIPPED})


class ImportDecision(StrEnum):
    """A person's answer to a row in review (ADR-061 §5, resolve)."""

    ACCEPT = "accept"  # add it as a new record
    MERGE = "merge"  # apply it to a named record
    REJECT = "reject"


class ImportRowState(StrEnum):
    """A kept row's state: awaiting review, decided, or expired unreviewed (B6)."""

    OPEN = "open"
    ACCEPTED = "accepted"
    MERGED = "merged"
    REJECTED = "rejected"
    EXPIRED = "expired"


# Problem codes of the core itself (a target adds its own; each has an errors.field.* label).
NOT_MAPPED = "import_not_mapped"
DUPLICATE_IN_FILE = "import_duplicate_in_file"
OUT_OF_SCOPE = "out_of_scope"
SOURCE_BUSY = "import_source_busy"
# A run whose source kind has no registered reader fails with this (ADR-061 §6, lane A's I1).
READER_MISSING = "import_reader_missing"
UNKNOWN_VALUE = "unknown_value"


@dataclass(frozen=True, slots=True)
class Limits:
    """One run's caps; a target's are min()-ed with the core's."""

    max_rows: int = MAX_ROWS
    max_columns: int = MAX_COLUMNS
    max_cell_chars: int = MAX_CELL_CHARS

    def within(self, other: "Limits") -> "Limits":
        """These limits, never above `other` (the core's)."""
        return Limits(
            max_rows=min(self.max_rows, other.max_rows),
            max_columns=min(self.max_columns, other.max_columns),
            max_cell_chars=min(self.max_cell_chars, other.max_cell_chars),
        )


class LimitExceeded(Exception):
    """A reader went past a cap: the run fails with this code (and the row, when known)."""

    def __init__(self, code: str, row: int | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.row = row


class ReaderRefused(Exception):
    """A reader won't read this run (a scheduled source's identity disabled, say).

    The run fails with the reader's own labelled code, nothing applied (lane A's I1, lane B's
    condition 1).
    """

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class ReaderNotReady(Exception):
    """The source can't be read yet (an upload still being scanned): try on the next tick."""


TOO_MANY_ROWS = "too_many_rows"
TOO_MANY_COLUMNS = "too_many_columns"
CELL_TOO_LONG = "cell_too_long"


@dataclass(frozen=True, slots=True)
class SourceRow:
    """One row as a reader gives it: its number in the source and its cells by column."""

    number: int
    cells: Sequence[str]


class RowReader(Protocol):
    """Where a run's rows come from: an upload, a file drop, a REST pull (ADR-061 §3).

    `replayable`: the same rows in the same order again (an upload, a file drop), so a run that
    dies resumes after its last committed row; a REST pull of a live system is not, and a run
    of it restarts its read and relies on its match key.
    """

    @property
    def replayable(self) -> bool:
        """Whether a second read gives the same rows in the same order."""
        ...

    def header(self) -> Sequence[str]:
        """The column headings (empty when the source has none)."""
        ...

    def rows(self) -> AsyncIterator[SourceRow]:
        """The data rows, in order, with their numbers in the source."""
        ...


async def limited(rows: AsyncIterator[SourceRow], limits: Limits) -> AsyncIterator[SourceRow]:
    """`rows`, refused at the first row past a cap: every reader goes through this (§3)."""
    count = 0
    async for row in rows:
        count += 1
        if count > limits.max_rows:
            raise LimitExceeded(TOO_MANY_ROWS, row.number)
        if len(row.cells) > limits.max_columns:
            raise LimitExceeded(TOO_MANY_COLUMNS, row.number)
        if any(len(cell) > limits.max_cell_chars for cell in row.cells):
            raise LimitExceeded(CELL_TOO_LONG, row.number)
        yield row


def mapped(cells: Sequence[str], mapping: Sequence[str]) -> dict[str, str]:
    """A row's cells by the target field each column maps to ("" = not imported)."""
    found: dict[str, str] = {}
    for position, key in enumerate(mapping):
        if key and position < len(cells):
            found[key] = cells[position].strip()
    return found


def mapping_problems(
    mapping: Sequence[str], fields: Mapping[str, "FieldSpec"], match_key: str | None
) -> list[tuple[str, str]]:
    """What is wrong with a mapping before any row is read: (field, code) pairs."""
    chosen = [key for key in mapping if key]
    problems: list[tuple[str, str]] = [(key, UNKNOWN_VALUE) for key in chosen if key not in fields]
    if len(chosen) != len(set(chosen)):
        problems.append(("mapping", "duplicate_value"))
    for key, spec in fields.items():
        if spec.required and key not in chosen:
            problems.append((key, NOT_MAPPED))
    if match_key is not None:
        key_spec = fields.get(match_key)
        if key_spec is None or not key_spec.match_key:
            problems.append(("match_on", UNKNOWN_VALUE))
        elif match_key not in chosen:
            problems.append(("match_on", NOT_MAPPED))
    return problems


@dataclass(frozen=True, slots=True)
class FieldSpec:
    """One field a target takes (its key and label).

    Whether it is required, whether it can be the match key (REQ-ADM-087), and the header
    words that suggest it in a preview.
    """

    key: str
    label_key: str
    required: bool = False
    match_key: bool = False
    words: frozenset[str] = frozenset()


def suggest(header: Sequence[str], fields: Sequence[FieldSpec]) -> list[str]:
    """A mapping suggested from a file's header (a preview; the person confirms it)."""
    taken: set[str] = set()
    found: list[str] = []
    for heading in header:
        word = " ".join(heading.lower().replace("_", " ").split())
        chosen = ""
        for spec in fields:
            if spec.key in taken:
                continue
            if word in {spec.key.replace("_", " ")} | spec.words:
                chosen = spec.key
                break
        if chosen:
            taken.add(chosen)
        found.append(chosen)
    return found


@dataclass(slots=True)
class Counts:
    """A run's tally (ADR-061 §2). `total` is None while unknown (a REST pull)."""

    total: int | None = None
    processed: int = 0
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    skipped: int = 0
    failed: int = 0
    needs_review: int = 0
    awaiting_review: int = 0

    def add(self, outcome: ImportOutcome) -> None:
        """One row more, counted under its outcome."""
        self.processed += 1
        if outcome is ImportOutcome.NEEDS_REVIEW:
            self.needs_review += 1
            self.awaiting_review += 1
            return
        setattr(self, outcome.value, getattr(self, outcome.value) + 1)


@dataclass
class DuplicateKeys:
    """Match keys already seen in this file (ADR-061 §4).

    A rolled-back batch can't show the next one a row it "added", so the core remembers the
    keys itself across batches.
    """

    seen: dict[str, int] = field(default_factory=dict)

    def first_row(self, key: str, row: int) -> int | None:
        """The row that already had `key`, or None (and `row` is remembered for it).

        Asking again for the row that first had the key answers None: a row the target left
        for the next batch is split again, and must not be refused as a copy of itself.
        """
        if not key:
            return None
        earlier = self.seen.setdefault(key, row)
        return None if earlier == row else earlier


def default_match_key(fields: Sequence["FieldSpec"], match_key: str | None) -> str | None:
    """The run's match key: the one asked for, else the target's first possible one.

    The core refuses a key twice in one file (§4) by the run's match key, so a run of a target
    that matches records must have one (lane A's #988 review, point 3).
    """
    if match_key is not None:
        return match_key
    return next((spec.key for spec in fields if spec.match_key), None)


def next_status(
    status: ImportRunStatus, *, dry_run: bool, failed: bool, cancelled: bool
) -> ImportRunStatus:
    """Where a run goes when its rows are done."""
    if cancelled:
        return ImportRunStatus.CANCELLED
    if failed:
        return ImportRunStatus.FAILED
    if status in FINISHED:
        return status
    return ImportRunStatus.CHECKED if dry_run else ImportRunStatus.DONE
