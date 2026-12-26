"""Bulk actions, merges and imports of assets (WP-049b S4b; REQ-AST-051, 052, 053). Pure.

- **Bulk (051):** at most MAX_BULK assets per job (architecture.md §10), run in batches of
  BULK_BATCH per transaction. Edit takes only the fields in EDIT_FIELDS (never money, never an
  identifier: those are one asset at a time); move takes a state; assign a holder; delete is the
  trash, never a hard delete.
- **Merge (052):** which fields a person chooses between, and which asset is suggested to survive:
  the discovered one over one added by hand or from a PO, and the newest scan between discovered
  ones (the spec's default). The merged asset's open loan and live bookings move to the survivor
  unless that would lend it twice or double-book it (`merge_hold_refusal`).
- **Import (053):** the columns of each kind, read with WP-021's limits (app/shared/sheets.py),
  up to MAX_IMPORT_ROWS rows. Either the file's headings name the fields (the fixed headings
  below), or the import carries a mapping (REQ-AST-053 "field mapping"): one field per file
  column, by position ("" = not imported), so the headings may be anything, blank or repeated.
  A row's problem then names the column (its position and the file's heading).
"""

import json
import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from app.modules.assets.domain.catalogue import Problem
from app.modules.assets.domain.loans import Period, overlaps
from app.shared import sheets

# --- bulk actions (REQ-AST-051) ---------------------------------------------------------------

MAX_BULK = 1000  # architecture.md §10: bulk ≤ 1,000 items, as background jobs
BULK_BATCH = 50  # assets per transaction; lists refresh once per batch (as work items')
BULK_TOO_MANY = "asset_bulk_too_many"  # the existing error code (and label)


class AssetBulkAction(StrEnum):
    """What a bulk job does to each asset."""

    EDIT = "edit"
    MOVE = "move"
    ASSIGN = "assign"
    DELETE = "delete"


class AssetBulkStatus(StrEnum):
    """Where a bulk job is."""

    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"  # the job itself broke (logged); assets already done stay done


class AssetBulkOutcome(StrEnum):
    """What happened to one asset of a bulk job."""

    DONE = "done"
    SKIPPED = "skipped"  # with the reason as an error code and params, shown in words


# The fields a bulk edit may set: what many assets share. Money (D-157), identifiers (unique)
# and custom fields stay one asset at a time.
EDIT_FIELDS = frozenset(
    {
        "product_id",
        "vendor_id",
        "site_id",
        "location",
        "building",  # BID-005 (0293)
        "floor",
        "room",
        "description",
        "cost_centre",
        "cost_centre_id",  # WP-065 B7: the picker's cost centre
        "gl_code",
        "acquired_on",
        "warranty_expires_on",
        "expires_on",
    }
)
HOLDER_KINDS = ("user", "department", "location")  # BID-011: a location too
# Where in a location's site a bulk assignment puts the assets (BID-011, 0293).
PLACE_FIELDS = ("building", "floor", "room")
_KEYS: Mapping[AssetBulkAction, frozenset[str]] = {
    AssetBulkAction.EDIT: EDIT_FIELDS,
    AssetBulkAction.MOVE: frozenset({"to_state_id", "reason"}),
    AssetBulkAction.ASSIGN: frozenset({"holder_kind", "holder_id", *PLACE_FIELDS}),
    AssetBulkAction.DELETE: frozenset(),
}


def bulk_change_problems(action: AssetBulkAction, changes: Mapping[str, Any]) -> list[Problem]:
    """What is wrong with a job's changes before any asset is touched."""
    problems: list[Problem] = []
    unknown = sorted(set(changes) - _KEYS[action])
    problems += [Problem(f"changes.{name}", "invalid_choice") for name in unknown]
    if action == AssetBulkAction.EDIT and not changes:
        problems.append(Problem("changes", "required"))  # only what the person changed, and some
    if action == AssetBulkAction.MOVE and not changes.get("to_state_id"):
        problems.append(Problem("changes.to_state_id", "required"))
    if action == AssetBulkAction.ASSIGN:
        kind = changes.get("holder_kind")
        if kind is not None and kind not in HOLDER_KINDS:
            problems.append(Problem("changes.holder_kind", "invalid_choice"))
        if (kind is None) != (changes.get("holder_id") is None):
            problems.append(Problem("changes.holder_id", "required"))
        if kind != "location":  # a building, floor or room only with a location
            problems += [
                Problem(f"changes.{name}", "invalid_choice")
                for name in PLACE_FIELDS
                if changes.get(name) is not None
            ]
    return problems


# --- merging duplicates (REQ-AST-052) ---------------------------------------------------------


class MergeSide(StrEnum):
    """Whose value a merged field keeps."""

    SURVIVOR = "survivor"
    MERGED = "merged"


# The fields a merge chooses between. Identifiers stay on each asset: the merged asset's tag,
# serial and barcode find the survivor through the merge's alias instead (they stay unique,
# trash included). MONEY_CHOICES need assets.view_financials (D-157).
MERGE_FIELDS: tuple[str, ...] = (
    "name",
    "product_id",
    "site_id",
    "location",
    "building",
    "floor",
    "room",
    "vendor_id",
    "purchase_order_id",
    "acquired_on",
    "warranty_expires_on",
    "expires_on",
    "description",
    "cost_centre",
    "gl_code",
    "currency",
    "purchase_price",
    "purchase_tax",
)
MONEY_CHOICES = frozenset({"purchase_price", "purchase_tax"})


@dataclass(frozen=True, slots=True)
class MergeCandidate:
    """What decides the suggested survivor: discovered, and when last scanned."""

    discovered: bool
    last_scanned_at: datetime | None


def suggest_survivor(first: MergeCandidate, second: MergeCandidate) -> int:
    """0 or 1: which asset should survive (the spec's default; the person may swap them)."""
    if first.discovered != second.discovered:
        return 0 if first.discovered else 1
    if first.discovered and first.last_scanned_at != second.last_scanned_at:
        if first.last_scanned_at is None:
            return 1
        if second.last_scanned_at is None:
            return 0
        return 0 if first.last_scanned_at >= second.last_scanned_at else 1
    return 0


def default_side(survivor_value: object, merged_value: object) -> MergeSide:
    """Keep the survivor's value unless it has none and the merged asset has one."""
    if survivor_value in (None, "") and merged_value not in (None, ""):
        return MergeSide.MERGED
    return MergeSide.SURVIVOR


def merge_choice_problems(choices: Mapping[str, str], *, sees_money: bool) -> list[Problem]:
    """Unknown fields or sides, and money chosen by someone who may not see it."""
    problems: list[Problem] = []
    for field, side in choices.items():
        if field not in MERGE_FIELDS or side not in {s.value for s in MergeSide}:
            problems.append(Problem(f"choices.{field}", "invalid_choice"))
        elif field in MONEY_CHOICES and side == MergeSide.MERGED and not sees_money:
            problems.append(Problem(f"choices.{field}", "permission_denied"))
    return problems


# What holds an asset for a while, as a merge moves it (R1, lane B): the merged asset's open
# loan and its live bookings go to the survivor, unless the survivor is lent too or one of them
# would share a moment with something already holding the survivor. Never a silent double booking.
MERGE_BOTH_ON_LOAN = "asset_merge_both_on_loan"
MERGE_BOOKING_CLASH = "asset_merge_booking_clash"  # with a booking of the survivor
MERGE_LOAN_CLASH = "asset_merge_loan_clash"  # with the survivor's open loan


class HoldKind(StrEnum):
    """What holds an asset for a period."""

    LOAN = "loan"
    BOOKING = "booking"


@dataclass(frozen=True, slots=True)
class Hold:
    """A booking or an open loan of one asset, and the period it holds it for.

    An open loan holds until it is due, or until now while overdue (as a new booking sees it).
    """

    kind: HoldKind
    id: uuid.UUID
    period: Period


@dataclass(frozen=True, slots=True)
class MergeHoldRefusal:
    """Why the merged asset's holds cannot move: the code, and the survivor's hold in the way."""

    code: str
    moving: Hold
    held: Hold


def merge_hold_refusal(moving: Sequence[Hold], survivor: Sequence[Hold]) -> MergeHoldRefusal | None:
    """None when every hold of the merged asset can move to the survivor.

    Both lent: refused (one asset is never out twice). Otherwise the first of the survivor's holds
    (earliest start) that shares a moment with a moving one; touching ends do not overlap. The
    moving holds never clash among themselves: they already held one asset together.
    """
    lent = next((h for h in survivor if h.kind == HoldKind.LOAN), None)
    moving_loan = next((h for h in moving if h.kind == HoldKind.LOAN), None)
    if lent is not None and moving_loan is not None:
        return MergeHoldRefusal(MERGE_BOTH_ON_LOAN, moving_loan, lent)
    for held in sorted(survivor, key=lambda h: (h.period.starts_at, str(h.id))):
        for hold in moving:
            if overlaps(hold.period, held.period):
                code = MERGE_LOAN_CLASH if held.kind == HoldKind.LOAN else MERGE_BOOKING_CLASH
                return MergeHoldRefusal(code, hold, held)
    return None


MERGE_SURVIVOR_HELD = "asset_merge_survivor_held"


def survivor_held_by_another(
    survivor_holder: tuple[str, uuid.UUID] | None, borrower: tuple[str, uuid.UUID] | None
) -> bool:
    """Whether moving the duplicate's loan would take the survivor from someone who holds it.

    `borrower` is who the moving loan gives the asset to (person or department), None when no
    loan moves. The survivor held by that same holder, or by no one, is fine; held by anyone
    else (a person, a department, or fitted in another asset) the merge is refused, never a
    silent hand-over.
    """
    if borrower is None or survivor_holder is None:
        return False
    return survivor_holder != borrower


def moving_counts(moving: Sequence[Hold]) -> dict[str, int]:
    """How many open loans and bookings a merge moves (the preview and the audit entry)."""
    return {
        "loans": sum(1 for h in moving if h.kind == HoldKind.LOAN),
        "bookings": sum(1 for h in moving if h.kind == HoldKind.BOOKING),
    }


# --- imports (REQ-AST-053)--------------------------------------------------------------------

MAX_IMPORT_ROWS = 20_000  # the spec's target (AC1)
# An interim limit (coordinator, 2026-11-11): 25 MB, below Appendix A's 50 MB with no row cap,
# so a 20,000-row sheet fits while each import stays one bounded job. WP-021's column, cell,
# zip-entry and ratio limits stay as they are; the unpacked cap grows with the file (10x).
MAX_IMPORT_FILE_BYTES = 25 * 1024 * 1024
IMPORT_LIMITS = sheets.SheetLimits(
    max_rows=MAX_IMPORT_ROWS,
    max_file_bytes=MAX_IMPORT_FILE_BYTES,
    max_unpacked_bytes=10 * MAX_IMPORT_FILE_BYTES,
)
MAX_IMPORT_PROBLEMS = 5000  # kept on the import (the error file); the counts stay exact beyond


class ImportKind(StrEnum):
    """What a file holds."""

    ASSETS = "assets"
    CONSUMABLES = "consumables"
    VENDORS = "vendors"


class ImportMode(StrEnum):
    """What a row does (no "delete existing and add" mode: the spec's BETTER)."""

    ADD = "add"
    UPDATE = "update"
    ADD_UPDATE = "add_update"


class ImportMatch(StrEnum):
    """How a row finds the record it updates."""

    TAG = "tag"
    SERIAL_NUMBER = "serial_number"
    PRODUCT = "product"  # consumables: one per product
    NAME = "name"  # vendors: names are unique


class AssetImportStatus(StrEnum):
    """Where an import is. `checked`: a dry run finished; the file waits to be run."""

    QUEUED = "queued"
    RUNNING = "running"
    CHECKED = "checked"
    DONE = "done"
    FAILED = "failed"


class ImportRowOutcome(StrEnum):
    """What a row did (or, in a dry run, would do)."""

    CREATED = "created"
    UPDATED = "updated"


MATCHES: Mapping[ImportKind, tuple[ImportMatch, ...]] = {
    ImportKind.ASSETS: (ImportMatch.TAG, ImportMatch.SERIAL_NUMBER),
    ImportKind.CONSUMABLES: (ImportMatch.PRODUCT,),
    ImportKind.VENDORS: (ImportMatch.NAME,),
}

# Column heading (lowercase, spaces or underscores) -> field. Field codes and English headings.
_ASSET_COLUMNS = {
    "name": "name",
    "product": "product",
    "tag": "tag",
    "asset tag": "tag",
    "serial number": "serial_number",
    "serial": "serial_number",
    "barcode": "barcode",
    "site": "site",
    "location": "location",
    "building": "building",
    "floor": "floor",
    "room": "room",
    "vendor": "vendor",
    "acquired on": "acquired_on",
    "warranty expires on": "warranty_expires_on",
    "expires on": "expires_on",
    "description": "description",
    "cost centre": "cost_centre",
    "cost center": "cost_centre",
    "gl code": "gl_code",
    "purchase price": "purchase_price",
    "purchase tax": "purchase_tax",
    "currency": "currency",
}
_CONSUMABLE_COLUMNS = {
    "product": "product",
    "batch tracked": "batch_tracked",
    "barcode": "barcode",
    "vendor": "vendor",
    "unit cost": "unit_cost",
    "comment": "comment",
}
_VENDOR_COLUMNS = {
    "name": "name",
    "currency": "currency",
    "description": "description",
    "contact person": "contact_person",
    "address": "address",
    "email": "email",
    "phone": "phone",
    "fax": "fax",
    "website": "website",
}
COLUMNS: Mapping[ImportKind, Mapping[str, str]] = {
    ImportKind.ASSETS: _ASSET_COLUMNS,
    ImportKind.CONSUMABLES: _CONSUMABLE_COLUMNS,
    ImportKind.VENDORS: _VENDOR_COLUMNS,
}
# A file must name these (the key the rows are found or made by).
REQUIRED_COLUMNS: Mapping[ImportKind, frozenset[str]] = {
    ImportKind.ASSETS: frozenset(),  # checked per match: the tag or serial column, see below
    ImportKind.CONSUMABLES: frozenset({"product"}),
    ImportKind.VENDORS: frozenset({"name"}),
}
NO_HEADER = "no_header"
UNKNOWN_COLUMN = "unknown_column"
NO_KEY_COLUMN = "no_key_column"
MAPPING_COLUMNS = "mapping_columns"
TRUE_WORDS = frozenset({"yes", "y", "true", "1", "x"})
FALSE_WORDS = frozenset({"no", "n", "false", "0"})


class ImportRefused(Exception):
    """The file cannot be imported at all: a sheet code or one of the header codes above."""

    def __init__(self, code: str, detail: str | None = None) -> None:
        """`detail`: the unknown column's heading, or the row with a long cell."""
        super().__init__(code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class Column:
    """Where a mapped field came from: its position (1 = the first column) and its heading."""

    position: int
    heading: str  # the file's own heading, "" when blank


@dataclass(frozen=True)
class ImportRows:
    """The mapped header and the data rows (row numbers as in the file, header = 1).

    `columns`: in a mapped import, each read field's column (for its rows' problems).
    """

    fields: list[str]
    rows: list[tuple[int, dict[str, str]]]
    columns: dict[str, Column]


def _mapped_fields(
    kind: ImportKind, match: ImportMatch, cells: list[str], mapping: Sequence[str]
) -> list[str]:
    """The header through a mapping: each column's field by position, "" (ignored) for none.

    Checked when the import was started; checked again here, as the job reads the file later.
    """
    if len(cells) != len(mapping):
        raise ImportRefused(MAPPING_COLUMNS)
    fields = list(mapping)
    taken = [f for f in fields if f]
    if not taken:
        raise ImportRefused(NO_HEADER)
    needed = set(REQUIRED_COLUMNS[kind])
    if kind == ImportKind.ASSETS:
        needed.add(match.value)
    if needed - set(fields):
        raise ImportRefused(NO_KEY_COLUMN, min(needed - set(fields)))
    if len(taken) != len(set(taken)):
        raise ImportRefused(MAPPING_COLUMNS)
    return fields


def _fields(kind: ImportKind, match: ImportMatch, cells: list[str]) -> list[str]:
    known = COLUMNS[kind]
    fields: list[str] = []
    for cell in cells:
        heading = " ".join(cell.strip().lower().replace("_", " ").split())
        if not heading:
            fields.append("")
            continue
        field = known.get(heading)
        if field is None and (code := heading.replace(" ", "_")) in known.values():
            field = code  # the field code itself (serial_number) is a heading too
        if field is None:
            raise ImportRefused(UNKNOWN_COLUMN, cell.strip()[:100])
        fields.append(field)
    if not any(fields):
        raise ImportRefused(NO_HEADER)
    needed = set(REQUIRED_COLUMNS[kind])
    if kind == ImportKind.ASSETS:
        needed.add(match.value)
    if needed - set(fields):
        raise ImportRefused(NO_KEY_COLUMN, min(needed - set(fields)))
    return fields


def read_import(
    kind: ImportKind,
    match: ImportMatch,
    file_format: str,
    content: bytes,
    mapping: Sequence[str] | None = None,
) -> ImportRows:
    """Every data row as {field: text}; refuses the whole file when a limit is crossed.

    `mapping` (one field per column, "" = not read): the mapped columns only; None: the fixed
    headings.
    """
    header: list[str] | None = None
    columns: dict[str, Column] = {}
    rows: list[tuple[int, dict[str, str]]] = []
    try:
        for number, cells in enumerate(sheets.raw_rows(file_format, content, IMPORT_LIMITS), 1):
            if header is None:
                if mapping is None:
                    header = _fields(kind, match, cells)
                else:
                    header = _mapped_fields(kind, match, cells, mapping)
                    columns = {
                        name: Column(index + 1, heading_of(cells[index]))
                        for index, name in enumerate(header)
                        if name
                    }
                continue
            if not any(cell.strip() for cell in cells):
                continue
            values = {
                field: cells[index].strip()
                for index, field in enumerate(header)
                if field and index < len(cells)
            }
            rows.append((number, values))
    except sheets.SheetRefused as refused:
        raise ImportRefused(refused.code, refused.detail) from refused
    if header is None:
        raise ImportRefused(NO_HEADER)
    if not rows:
        raise ImportRefused(sheets.FILE_EMPTY)
    return ImportRows([f for f in header if f], rows, columns)


def flag(value: str) -> bool | None:
    """Yes/no cells; None when the cell says neither."""
    word = value.strip().lower()
    if word in TRUE_WORDS:
        return True
    if word in FALSE_WORDS:
        return False
    return None


def day(value: str) -> date | None:
    """A date cell: ISO (2026-11-11), or Excel's date as openpyxl writes it (with a time)."""
    text = value.strip()
    if len(text) < 10:  # noqa: PLR2004 - YYYY-MM-DD
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


# --- field mapping (REQ-AST-053) ------------------------------------------------------------------

CUSTOM_PREFIX = "custom."  # a custom field in a mapping: custom.<key> (assets only)
MAX_HEADING_CHARS = 100  # a heading is shown on its first 100 characters (trimmed)
MAX_MAPPING_CHARS = 4000  # a backstop: the mapping travels in the query string by the raw file
PREVIEW_ROWS = 5
PREVIEW_CELL_CHARS = 100
# What a mapping must fill: the match key (as the fixed headings need it) and, for a file that
# adds records, what every new record needs (an asset's name and product).
_CREATE_NEEDS: Mapping[ImportKind, frozenset[str]] = {
    ImportKind.ASSETS: frozenset({"name", "product"}),
    ImportKind.CONSUMABLES: frozenset({"product"}),
    ImportKind.VENDORS: frozenset({"name"}),
}


class MappingRefused(Exception):
    """A mapping that cannot be used: its error code and the values its message names."""

    def __init__(self, *, code: str, params: Mapping[str, int] | None = None) -> None:
        """`code`: an error code (asset_import_mapping_*); `params`: column numbers, counts."""
        super().__init__(code)
        self.code = code
        self.params = dict(params or {})


def heading_of(cell: str) -> str:
    """A heading as shown: trimmed, its first MAX_HEADING_CHARS characters."""
    return cell.strip()[:MAX_HEADING_CHARS].strip()


def _plain(text: str) -> str:
    return " ".join(text.strip().casefold().replace("_", " ").split())


def import_fields(kind: ImportKind) -> list[str]:
    """The fixed fields a file of this kind can fill, in a stable order."""
    return list(dict.fromkeys(COLUMNS[kind].values()))


def required_fields(kind: ImportKind, match: ImportMatch, mode: ImportMode) -> list[str]:
    """The fields a mapping must fill, sorted: the match key, and what a new record needs."""
    needed = set(REQUIRED_COLUMNS[kind])
    if kind == ImportKind.ASSETS:
        needed.add(match.value)
    if mode != ImportMode.UPDATE:
        needed |= _CREATE_NEEDS[kind]
    return sorted(needed)


def parse_mapping(raw: str) -> list[str]:
    """The mapping sent as JSON text: an array of field keys, one per column ("" = none)."""
    if len(raw) > MAX_MAPPING_CHARS:
        raise MappingRefused(code="asset_import_mapping_invalid")
    try:
        found = json.loads(raw)
    except ValueError:
        raise MappingRefused(code="asset_import_mapping_invalid") from None
    if not isinstance(found, list) or not found or len(found) > sheets.MAX_COLUMNS:
        raise MappingRefused(code="asset_import_mapping_invalid")
    if not all(isinstance(entry, str) for entry in found):
        raise MappingRefused(code="asset_import_mapping_invalid")
    return [entry.strip() for entry in found]


def check_mapping(
    mapping: Sequence[str], allowed: Collection[str], required: Collection[str]
) -> None:
    """The first thing wrong with a mapping, before any row is read.

    A field no file of this kind can fill, a field in two columns, or a required field in none.
    Columns are named by their position (1 = the first), whatever their headings say.
    """
    seen: set[str] = set()
    for index, field_key in enumerate(mapping):
        if not field_key:
            continue  # "don't import": the column is ignored
        if field_key not in allowed:
            raise MappingRefused(
                code="asset_import_mapping_unknown_field", params={"column": index + 1}
            )
        if field_key in seen:
            raise MappingRefused(
                code="asset_import_mapping_duplicate", params={"column": index + 1}
            )
        seen.add(field_key)
    if set(required) - seen:
        raise MappingRefused(code="asset_import_mapping_required")


def check_columns(mapping: Sequence[str], header: Sequence[str]) -> None:
    """One mapping entry per column of the file's first row."""
    if len(mapping) != len(header):
        raise MappingRefused(
            code="asset_import_mapping_columns",
            params={"expected": len(header), "found": len(mapping)},
        )


@dataclass(frozen=True)
class SheetPreview:
    """A file's headings (first row, in order, blank or repeated as they are) and samples."""

    headings: list[str]
    samples: list[list[str]]  # per column, up to PREVIEW_ROWS non-empty values, each capped


def preview_sheet(file_format: str, content: bytes) -> SheetPreview:
    """The first row and up to PREVIEW_ROWS data rows, with the import's limits (sheets refuse)."""
    header: list[str] | None = None
    data: list[list[str]] = []
    rows = sheets.raw_rows(file_format, content, IMPORT_LIMITS)
    try:
        for cells in rows:
            if header is None:
                header = cells
                continue
            if any(cell.strip() for cell in cells):
                data.append(cells)
            if len(data) >= PREVIEW_ROWS:
                break  # the rest of the file is never read
    finally:
        rows.close()  # closes the workbook at once
    if header is None:
        raise sheets.SheetRefused(sheets.FILE_EMPTY)
    if not any(cell.strip() for cell in header):
        raise sheets.SheetRefused(NO_HEADER)
    samples = [
        [
            row[index].strip()[:PREVIEW_CELL_CHARS]
            for row in data
            if index < len(row) and row[index].strip()
        ]
        for index in range(len(header))
    ]
    return SheetPreview([heading_of(cell) for cell in header], samples)


def suggest_mapping(
    kind: ImportKind, headings: Sequence[str], custom: Mapping[str, Mapping[str, str]]
) -> list[str]:
    """A mapping to start from, by position: the field each heading names ("" for none).

    Matched, case and spacing aside: a fixed heading or field code (as the fixed-heading import
    reads them), then a custom field's key or its name in any language. Once per field: the
    first column that names it. `custom`: key -> names.
    """
    fixed = COLUMNS[kind]
    by_name: dict[str, str] = {}
    for key, names in custom.items():
        by_name.setdefault(_plain(key), f"{CUSTOM_PREFIX}{key}")
        for name in names.values():
            if name:
                by_name.setdefault(_plain(name), f"{CUSTOM_PREFIX}{key}")
    suggested: list[str] = []
    for heading in headings:
        plain = _plain(heading)
        field_key = fixed.get(plain)
        if field_key is None and (code := plain.replace(" ", "_")) in fixed.values():
            field_key = code
        if field_key is None:
            field_key = by_name.get(plain)
        suggested.append(field_key if field_key and field_key not in suggested else "")
    return suggested


def problem_column(field_key: str, columns: Mapping[str, Column]) -> Column | None:
    """The file column a row problem's field came from (None: the row as a whole).

    The services name some fields by their stored column (product_id); the file mapped product.
    """
    if field_key in columns:
        return columns[field_key]
    return columns.get(field_key.removesuffix("_id"))
