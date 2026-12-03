"""Importing articles from a CSV or Excel file (WP-060 S7; REQ-KB-088). Pure: no I/O.

The R1 trim (the coordinator, 2026-12-02): CSV or XLSX only, one row per article, with the body
as HTML in a cell, read through the shared sheets reader (app/shared/sheets.py: file size, rows,
columns, cell length and the zip-bomb check of an xlsx). The HTML package (zip) and Markdown are
post-R1. Fixed headers, no mapping step: a file names its columns by these codes.

- `display_id` (optional): an existing article's ID; a match updates it (create_update only).
- `title`, `language` (en or ar; empty: en), `topic_path` (`A / B / C`, at most 6 levels).
- `type` (optional): an article type's code (`how_to`); empty: the tenant's first live type.
- `keywords` (optional, `;`-separated), `body_html` (sanitised by the service before storage).
- `owner_email` (optional): a staff member of the tenant.
- `review_on`, `expires_on` (optional ISO dates).

No `audience` column in R1: an audience by group, site or department names needs lookups and
the "narrower than the topic" rule, which is not a trivial mapping; imported articles read
with their topic's audience (REQ-KB-044), and a topic the import creates inherits its parent's.

Problems are codes only, never the cell's value (the person has the file).
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from app.modules.knowledge.domain.knowledge import MAX_TOPIC_DEPTH, KbLanguage, date_problems
from app.shared import sheets

MAX_IMPORT_ROWS = 10_000  # file 08 Appendix A: 10,000 rows per job
MAX_BODY_CHARS = 100_000  # Q3 (approved 2026-12-02): knowledge's own cell cap, nothing else
IMPORT_LIMITS = sheets.SheetLimits(max_rows=MAX_IMPORT_ROWS, max_cell_chars=MAX_BODY_CHARS)
MAX_IMPORT_PROBLEMS = 1000  # problems kept per job; the counts stay exact
MAX_TITLE = 250  # kb_article_versions.title_length
MAX_TOPIC_NAME = 120  # topics.NAME_MAX
MAX_KEYWORDS = 30  # kb_article_versions.keywords_count
MAX_DISPLAY_ID = 30
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_DISPLAY_ID = re.compile(r"^[A-Za-z]{2,6}-\d{1,12}$")

COLUMNS = (
    "display_id",
    "title",
    "language",
    "topic_path",
    "type",
    "keywords",
    "body_html",
    "owner_email",
    "review_on",
    "expires_on",
)
REQUIRED_COLUMNS = ("title", "topic_path", "body_html")

# Why a whole file was refused, besides the sheets reader's codes.
NO_HEADER = "no_header"
UNKNOWN_COLUMN = "unknown_column"
MISSING_COLUMN = "missing_column"
DUPLICATE_COLUMN = "duplicate_column"
FILE_NOT_READY = "file_not_ready"  # the stored file is blocked by the virus scan, or gone
FILE_PURGED = "file_purged"  # the kept file passed FILE_RETENTION_DAYS and was deleted
IMPORTER_INACTIVE = "importer_inactive"  # deactivated or erased since the upload
IMPORTER_NOT_ALLOWED = "importer_not_allowed"  # no longer holds knowledge.import
# How long a finished import keeps its uploaded file (lane C's pre-review, 2026-12-02). The
# job's row, counts and problems stay; only the stored file goes.
FILE_RETENTION_DAYS = 90


class KbImportMode(StrEnum):
    """What rows may do: only make articles, or also update the ones they name."""

    CREATE = "create"
    CREATE_UPDATE = "create_update"


class KbImportStatus(StrEnum):
    """Where an import is. `checked`: a dry run finished; the file waits to be run."""

    QUEUED = "queued"
    RUNNING = "running"
    CHECKED = "checked"
    DONE = "done"
    FAILED = "failed"


class KbImportOutcome(StrEnum):
    """What a row did (or, in a dry run, would do)."""

    CREATED = "created"
    UPDATED = "updated"
    FAILED = "failed"


class ImportRefused(Exception):
    """The whole file cannot be imported: a sheets code or one of the header codes above."""

    def __init__(self, code: str, detail: str | None = None) -> None:
        """`detail`: the column code or the row number shown beside the reason (never a value)."""
        super().__init__(code)
        self.code = code
        self.detail = detail


class RowProblem(Exception):
    """One row cannot be applied: the column and the reason code."""

    def __init__(self, field: str, code: str) -> None:
        """`field`: the column the problem is in ("row" for the row as a whole)."""
        super().__init__(code)
        self.field = field
        self.code = code


@dataclass(frozen=True, slots=True)
class ArticleRow:
    """A row that passed the checks that need no database."""

    number: int
    display_id: str | None
    title: str
    language: KbLanguage
    topic_path: tuple[str, ...]
    type_code: str | None
    keywords: tuple[str, ...]
    body_html: str
    owner_email: str | None
    review_on: date | None
    expires_on: date | None


def topic_path(value: str) -> tuple[str, ...]:
    """`A / B / C` as its names, top first; RowProblem for an empty part or a path too deep."""
    text = value.strip()
    if not text:
        raise RowProblem(field="topic_path", code="required")
    parts = tuple(" ".join(part.split()) for part in text.split("/"))
    if any(not part for part in parts):
        raise RowProblem(field="topic_path", code="topic_path_empty_part")
    if len(parts) > MAX_TOPIC_DEPTH:
        raise RowProblem(field="topic_path", code="topic_too_deep")
    if any(len(part) > MAX_TOPIC_NAME for part in parts):
        raise RowProblem(field="topic_path", code="topic_name_too_long")
    return parts


def path_key(parts: tuple[str, ...]) -> tuple[str, ...]:
    """A path as compared with topic names (case and inner spacing ignored)."""
    return tuple(part.casefold() for part in parts)


def iso_day(name: str, value: str) -> date | None:
    """An optional ISO date cell (Excel's dates arrive as `2026-12-01 00:00:00`)."""
    text = value.strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        raise RowProblem(field=name, code="invalid_date") from None


def keyword_list(value: str) -> tuple[str, ...]:
    """`;`-separated keywords, blanks dropped, case-insensitively once each."""
    found: list[str] = []
    for part in value.split(";"):
        word = part.strip()
        if word and word.casefold() not in {f.casefold() for f in found}:
            found.append(word)
    if len(found) > MAX_KEYWORDS:
        raise RowProblem(field="keywords", code="too_many_keywords")
    return tuple(found)


def check_row(
    number: int, values: Mapping[str, str], mode: KbImportMode, today: date
) -> ArticleRow:
    """The row's own checks, in column order: the first problem found is the one reported."""
    display_id = values.get("display_id", "").strip() or None
    if display_id is not None and not _DISPLAY_ID.fullmatch(display_id):
        raise RowProblem(field="display_id", code="invalid_display_id")
    if display_id is not None and mode == KbImportMode.CREATE:
        raise RowProblem(field="display_id", code="kb_import_update_not_allowed")
    title = values.get("title", "").strip()
    if not title:
        raise RowProblem(field="title", code="required")
    if len(title) > MAX_TITLE:
        raise RowProblem(field="title", code="value_too_long")
    language_text = values.get("language", "").strip().lower() or KbLanguage.EN.value
    if language_text not in {lang.value for lang in KbLanguage}:
        raise RowProblem(field="language", code="invalid_choice")
    path = topic_path(values.get("topic_path", ""))
    type_code = values.get("type", "").strip().lower() or None
    keywords = keyword_list(values.get("keywords", ""))
    body = values.get("body_html", "")
    if not body.strip():
        raise RowProblem(field="body_html", code="required")
    owner_email = values.get("owner_email", "").strip().lower() or None
    if owner_email is not None and not _EMAIL.fullmatch(owner_email):
        raise RowProblem(field="owner_email", code="invalid_email")
    review_on = iso_day("review_on", values.get("review_on", ""))
    expires_on = iso_day("expires_on", values.get("expires_on", ""))
    dates = date_problems(review_on, expires_on, today)
    if dates:
        column = "review_on" if dates[0] == "review_date_past" else "expires_on"
        raise RowProblem(field=column, code=dates[0])
    return ArticleRow(
        number=number,
        display_id=display_id.upper() if display_id else None,
        title=title,
        language=KbLanguage(language_text),
        topic_path=path,
        type_code=type_code,
        keywords=keywords,
        body_html=body,
        owner_email=owner_email,
        review_on=review_on,
        expires_on=expires_on,
    )


def header(cells: list[str]) -> list[str]:
    """The fixed columns, as the file orders them; ImportRefused for anything else."""
    fields: list[str] = []
    for cell in cells:
        code = "_".join(cell.strip().lower().split())
        if not code:
            fields.append("")
            continue
        if code not in COLUMNS:
            raise ImportRefused(UNKNOWN_COLUMN, str(len(fields) + 1))
        if code in fields:
            raise ImportRefused(DUPLICATE_COLUMN, code)
        fields.append(code)
    if not any(fields):
        raise ImportRefused(NO_HEADER)
    missing = [c for c in REQUIRED_COLUMNS if c not in fields]
    if missing:
        raise ImportRefused(MISSING_COLUMN, missing[0])
    return fields


def read_rows(file_format: str, content: bytes) -> list[tuple[int, dict[str, str]]]:
    """Every data row as {column: text}, numbered as in the file (the header is row 1).

    Through the shared reader with knowledge's limits: the file, row and column caps and the
    xlsx zip check are the shared ones; only a cell may hold up to MAX_BODY_CHARS.
    """
    fields: list[str] | None = None
    rows: list[tuple[int, dict[str, str]]] = []
    try:
        for number, cells in enumerate(sheets.raw_rows(file_format, content, IMPORT_LIMITS), 1):
            if fields is None:
                fields = header(cells)
                continue
            if not any(cell.strip() for cell in cells):
                continue
            rows.append(
                (
                    number,
                    {f: cells[i] for i, f in enumerate(fields) if f and i < len(cells)},
                )
            )
    except sheets.SheetRefused as refused:
        raise ImportRefused(refused.code, refused.detail) from refused
    if fields is None:
        raise ImportRefused(NO_HEADER)
    if not rows:
        raise ImportRefused(sheets.FILE_EMPTY)
    return rows
