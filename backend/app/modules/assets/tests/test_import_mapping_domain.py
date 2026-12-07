"""Import field mapping (REQ-AST-053): suggestion, checks, reading by position. No I/O."""

import io
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Any

import pytest

from app.modules.assets.domain.batch import (
    MAPPING_COLUMNS,
    MAX_MAPPING_CHARS,
    NO_KEY_COLUMN,
    PREVIEW_CELL_CHARS,
    PREVIEW_ROWS,
    Column,
    ImportKind,
    ImportMatch,
    ImportMode,
    ImportRefused,
    MappingRefused,
    check_columns,
    check_mapping,
    import_fields,
    parse_mapping,
    preview_sheet,
    problem_column,
    read_import,
    required_fields,
    suggest_mapping,
)
from app.modules.assets.service.imports import custom_cell
from app.modules.metadata import Definition, FieldType
from app.shared import sheets

ASSETS = import_fields(ImportKind.ASSETS)
ALLOWED = [*ASSETS, "custom.contract_ref"]
NEEDED = required_fields(ImportKind.ASSETS, ImportMatch.SERIAL_NUMBER, ImportMode.ADD_UPDATE)


@dataclass(frozen=True)
class _Choice:
    """A choice as metadata's Definition holds it (its domain type is not public to assets)."""

    code: str
    labels: Mapping[str, str]
    retired: bool = False


def _choices(*choices: _Choice) -> Sequence[Any]:
    # Any: metadata.Choice has this shape; only metadata's package root may be imported here.
    return choices


def _refused(call: Callable[[], object]) -> tuple[str, dict[str, int]]:
    with pytest.raises(MappingRefused) as caught:
        call()
    return caught.value.code, caught.value.params


def test_required_fields_follow_the_kind_match_and_mode() -> None:
    assert NEEDED == ["name", "product", "serial_number"]
    update = required_fields(ImportKind.ASSETS, ImportMatch.TAG, ImportMode.UPDATE)
    assert update == ["tag"]  # an update needs only the key the rows are found by
    assert required_fields(ImportKind.VENDORS, ImportMatch.NAME, ImportMode.ADD) == ["name"]
    assert required_fields(ImportKind.CONSUMABLES, ImportMatch.PRODUCT, ImportMode.UPDATE) == [
        "product"
    ]


def test_suggestion_is_by_position_and_once_per_field() -> None:
    custom = {"contract_ref": {"en": "Contract reference", "ar": "مرجع العقد"}}
    headings = [
        "ASSET NAME",  # no fixed heading: nothing suggested
        "name",
        "Serial_Number",
        "  Asset   Tag ",
        "serial",  # serial_number is taken already: once per field
        "مرجع العقد",  # a custom field by its Arabic name
        "",  # a blank heading
        "Notes",
    ]
    assert suggest_mapping(ImportKind.ASSETS, headings, custom) == [
        "",
        "name",
        "serial_number",
        "tag",
        "",
        "custom.contract_ref",
        "",
        "",
    ]
    by_key = suggest_mapping(ImportKind.ASSETS, ["contract ref"], custom)
    assert by_key == ["custom.contract_ref"]
    # Custom fields are an asset's only: vendors get none.
    assert suggest_mapping(ImportKind.VENDORS, ["Website", "Name"], {}) == ["website", "name"]


def test_a_mapping_is_checked_before_any_row_is_read() -> None:
    good = ["name", "product", "serial_number", ""]
    check_mapping(good, ALLOWED, NEEDED)
    assert _refused(lambda: check_mapping([*good, "colour"], ALLOWED, NEEDED)) == (
        "asset_import_mapping_unknown_field",
        {"column": 5},
    )
    assert _refused(lambda: check_mapping([*good, "serial_number"], ALLOWED, NEEDED)) == (
        "asset_import_mapping_duplicate",
        {"column": 5},
    )
    assert _refused(lambda: check_mapping(["name", "", "serial_number"], ALLOWED, NEEDED)) == (
        "asset_import_mapping_required",
        {},
    )
    # A custom field this file may not fill is unknown.
    assert _refused(lambda: check_mapping([*good, "custom.other"], ALLOWED, NEEDED))[0] == (
        "asset_import_mapping_unknown_field"
    )


def test_one_mapping_entry_per_column_of_the_first_row() -> None:
    check_columns(["name", "", "product"], ["A", "", "A"])  # blank and repeated headings: fine
    assert _refused(lambda: check_columns(["name"], ["A", "B"])) == (
        "asset_import_mapping_columns",
        {"expected": 2, "found": 1},
    )


def test_the_mapping_text_must_be_an_array_of_text() -> None:
    assert parse_mapping('[" serial_number ", "", "custom.x"]') == ["serial_number", "", "custom.x"]
    for bad in ("{}", "[", "[]", '["a", 1]', '{"a": "name"}', json.dumps(["x"] * 41)):
        assert _refused(partial(parse_mapping, bad))[0] == "asset_import_mapping_invalid"
    too_long = json.dumps(["name" * 100] * 11)
    assert len(too_long) > MAX_MAPPING_CHARS
    assert _refused(lambda: parse_mapping(too_long))[0] == "asset_import_mapping_invalid"


def test_a_mapped_file_reads_renamed_reordered_extra_and_repeated_columns() -> None:
    content = (
        b"Notes,S/N,Asset,Model,,Notes\n"
        b"ignored,SN-1,Laptop 1,ThinkPad,C-9,x\n"
        b",,,,,\n"
        b"x,SN-2,Laptop 2,ThinkPad,,y\n"
    )
    mapping = ["", "serial_number", "name", "product", "custom.ref", ""]
    sheet = read_import(ImportKind.ASSETS, ImportMatch.SERIAL_NUMBER, "csv", content, mapping)
    assert sheet.fields == ["serial_number", "name", "product", "custom.ref"]
    first = {
        "serial_number": "SN-1",
        "name": "Laptop 1",
        "product": "ThinkPad",
        "custom.ref": "C-9",
    }
    second = {"serial_number": "SN-2", "name": "Laptop 2", "product": "ThinkPad", "custom.ref": ""}
    assert sheet.rows == [(2, first), (4, second)]
    assert sheet.columns["product"] == Column(4, "Model")
    assert sheet.columns["custom.ref"] == Column(5, "")  # a blank heading
    # Without a mapping the same file is refused as before: "Notes" is no fixed heading.
    with pytest.raises(ImportRefused) as unknown:
        read_import(ImportKind.ASSETS, ImportMatch.SERIAL_NUMBER, "csv", content)
    assert (unknown.value.code, unknown.value.detail) == ("unknown_column", "Notes")
    fixed = read_import(ImportKind.ASSETS, ImportMatch.SERIAL_NUMBER, "csv", b"Serial number\nA\n")
    assert fixed.columns == {}


def test_a_mapped_file_still_needs_its_key_and_its_column_count() -> None:
    content = b"Asset,S/N\nA,1\n"
    with pytest.raises(ImportRefused) as no_key:
        read_import(ImportKind.ASSETS, ImportMatch.TAG, "csv", content, ["name", ""])
    assert no_key.value.code == NO_KEY_COLUMN
    with pytest.raises(ImportRefused) as count:
        read_import(ImportKind.ASSETS, ImportMatch.SERIAL_NUMBER, "csv", content, ["serial_number"])
    assert count.value.code == MAPPING_COLUMNS


def test_preview_reads_every_heading_in_order_and_a_few_capped_samples() -> None:
    rows = ["Name,S/N,,Name,Notes"] + [f"PC {i},{i},,dup,{'y' * 300}" for i in range(20)]
    found = preview_sheet("csv", "\n".join(rows).encode())
    assert found.headings == ["Name", "S/N", "", "Name", "Notes"]  # blank and repeated kept
    assert found.samples[0] == [f"PC {i}" for i in range(PREVIEW_ROWS)]
    assert found.samples[2] == []
    assert all(len(v) == PREVIEW_CELL_CHARS for v in found.samples[4])


def test_preview_keeps_the_import_limits() -> None:
    from openpyxl import Workbook  # noqa: PLC0415 - only this test writes workbooks

    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(["Asset", "Serial"])
    sheet.append(["PC", 7])
    out = io.BytesIO()
    book.save(out)
    found = preview_sheet("xlsx", out.getvalue())
    assert (found.headings, found.samples) == (["Asset", "Serial"], [["PC"], ["7"]])
    with pytest.raises(sheets.SheetRefused) as wide:
        preview_sheet("csv", (",".join(f"c{i}" for i in range(41)) + "\n").encode())
    assert wide.value.code == sheets.TOO_MANY_COLUMNS
    with pytest.raises(sheets.SheetRefused) as empty:
        preview_sheet("csv", b"")
    assert empty.value.code == sheets.FILE_EMPTY
    with pytest.raises(sheets.SheetRefused) as broken:
        preview_sheet("xlsx", b"PK\x03\x04broken")
    assert broken.value.code == sheets.FILE_NOT_READABLE


def test_a_row_problem_names_the_files_column() -> None:
    columns = {"product": Column(3, "Model"), "custom.ref": Column(5, ""), "site": Column(1, "B")}
    assert problem_column("product_id", columns) == Column(3, "Model")
    assert problem_column("site", columns) == Column(1, "B")
    assert problem_column("custom.ref", columns) == Column(5, "")
    assert problem_column("row", columns) is None
    assert problem_column("name", {}) is None


def test_custom_cells_are_read_as_their_field_takes_them() -> None:
    choice = Definition(
        key="tier",
        type=FieldType.CHOICE,
        choices=_choices(
            _Choice("gold", {"en": "Gold", "ar": "ذهبي"}), _Choice("silver", {"en": "Silver"})
        ),
    )
    assert custom_cell(choice, "ذهبي") == "gold"
    assert custom_cell(choice, " silver ") == "silver"
    assert custom_cell(choice, "Bronze") == "Bronze"  # metadata refuses it as invalid_choice
    multi = Definition(key="tags", type=FieldType.MULTI_CHOICE, choices=choice.choices)
    assert custom_cell(multi, "Gold; silver;") == ["gold", "silver"]
    assert custom_cell(Definition(key="ok", type=FieldType.YES_NO), "Yes") is True
    assert custom_cell(Definition(key="ok", type=FieldType.YES_NO), "maybe") == "maybe"
    assert custom_cell(Definition(key="d", type=FieldType.DATE), "2026-11-11 00:00:00") == (
        "2026-11-11"
    )
    assert custom_cell(Definition(key="n", type=FieldType.INTEGER), "1,200") == "1200"
    assert custom_cell(Definition(key="t", type=FieldType.TEXT), "free text") == "free text"
