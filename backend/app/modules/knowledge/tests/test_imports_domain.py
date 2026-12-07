"""Article import rules, no I/O (WP-060 S7; REQ-KB-088): paths, rows, header and file limits."""

import io
import zipfile
from datetime import date

import pytest

from app.modules.knowledge.domain.imports import (
    MAX_BODY_CHARS,
    MAX_IMPORT_ROWS,
    ImportRefused,
    KbImportMode,
    RowProblem,
    check_row,
    header,
    path_key,
    read_rows,
    topic_path,
)
from app.modules.knowledge.domain.knowledge import KbLanguage
from app.shared import sheets

TODAY = date(2026, 12, 2)
HEAD = "title,topic_path,body_html"


def _row(**values: str) -> dict[str, str]:
    return {"title": "VPN", "topic_path": "Network / VPN", "body_html": "<p>Hi</p>", **values}


def _problem(
    values: dict[str, str], mode: KbImportMode = KbImportMode.CREATE_UPDATE
) -> tuple[str, str]:
    with pytest.raises(RowProblem) as caught:
        check_row(2, values, mode, TODAY)
    return caught.value.field, caught.value.code


# --- topic paths -------------------------------------------------------------------------------


def test_a_path_is_split_on_slashes_and_trimmed() -> None:
    assert topic_path("  Network /  Remote   access / VPN ") == ("Network", "Remote access", "VPN")
    assert topic_path("Single") == ("Single",)


def test_a_path_with_an_empty_part_is_refused() -> None:
    for value in ("A //B", "/A", "A/", "A / / B"):
        with pytest.raises(RowProblem) as caught:
            topic_path(value)
        assert (caught.value.field, caught.value.code) == ("topic_path", "topic_path_empty_part")


def test_a_path_deeper_than_six_levels_is_refused() -> None:
    assert len(topic_path("1/2/3/4/5/6")) == 6
    with pytest.raises(RowProblem) as caught:
        topic_path("1/2/3/4/5/6/7")
    assert caught.value.code == "topic_too_deep"


def test_an_empty_path_or_a_long_name_is_refused() -> None:
    with pytest.raises(RowProblem) as caught:
        topic_path("   ")
    assert caught.value.code == "required"
    with pytest.raises(RowProblem) as caught:
        topic_path("A / " + "x" * 121)
    assert caught.value.code == "topic_name_too_long"


def test_paths_compare_without_case() -> None:
    assert path_key(topic_path("Network / VPN")) == path_key(topic_path("network/vpn"))


# --- the row validator ------------------------------------------------------------------------


def test_a_good_row_is_read_with_its_defaults() -> None:
    row = check_row(
        3,
        _row(keywords="vpn; Remote ;VPN;;", review_on="2027-01-01", owner_email=" A@X.ORG "),
        KbImportMode.CREATE,
        TODAY,
    )
    assert row.number == 3
    assert row.language == KbLanguage.EN
    assert row.topic_path == ("Network", "VPN")
    assert row.keywords == ("vpn", "Remote")
    assert row.review_on == date(2027, 1, 1)
    assert row.owner_email == "a@x.org"
    assert row.display_id is None
    assert row.type_code is None


def test_required_columns_are_checked_in_order() -> None:
    assert _problem(_row(title=" ")) == ("title", "required")
    assert _problem(_row(topic_path="")) == ("topic_path", "required")
    assert _problem(_row(body_html="  ")) == ("body_html", "required")


def test_bad_values_are_refused_by_column() -> None:
    assert _problem(_row(language="fr")) == ("language", "invalid_choice")
    assert _problem(_row(title="t" * 251)) == ("title", "value_too_long")
    assert _problem(_row(owner_email="nobody")) == ("owner_email", "invalid_email")
    assert _problem(_row(review_on="01/02/2027")) == ("review_on", "invalid_date")
    assert _problem(_row(review_on="2026-01-01")) == ("review_on", "review_date_past")
    assert _problem(_row(review_on="2027-02-01", expires_on="2027-01-01")) == (
        "expires_on",
        "expiry_before_review",
    )
    many = ";".join(f"k{i}" for i in range(31))
    assert _problem(_row(keywords=many)) == ("keywords", "too_many_keywords")


def test_a_display_id_updates_only_in_create_update_mode() -> None:
    assert _problem(_row(display_id="KB-12"), KbImportMode.CREATE) == (
        "display_id",
        "kb_import_update_not_allowed",
    )
    assert _problem(_row(display_id="twelve")) == ("display_id", "invalid_display_id")
    row = check_row(2, _row(display_id="kb-12"), KbImportMode.CREATE_UPDATE, TODAY)
    assert row.display_id == "KB-12"


def test_arabic_rows_and_excel_dates_are_read() -> None:
    row = check_row(
        2, _row(language="AR", expires_on="2027-03-01 00:00:00"), KbImportMode.CREATE, TODAY
    )
    assert row.language == KbLanguage.AR
    assert row.expires_on == date(2027, 3, 1)


# --- the header and the file ------------------------------------------------------------------


def test_the_header_is_fixed() -> None:
    assert header(["Title", "topic_path", "BODY_HTML", ""]) == [
        "title",
        "topic_path",
        "body_html",
        "",
    ]
    with pytest.raises(ImportRefused) as caught:
        header(["title", "topic_path", "body_html", "audience"])
    assert (caught.value.code, caught.value.detail) == ("unknown_column", "4")
    with pytest.raises(ImportRefused) as caught:
        header(["title", "body_html"])
    assert (caught.value.code, caught.value.detail) == ("missing_column", "topic_path")
    with pytest.raises(ImportRefused) as caught:
        header(["title", "title", "topic_path", "body_html"])
    assert caught.value.code == "duplicate_column"


def test_rows_are_numbered_as_in_the_file_and_blank_rows_skipped() -> None:
    rows = read_rows("csv", f"{HEAD}\nA,T,<p>a</p>\n,,\nB,T,<p>b</p>\n".encode())
    assert [number for number, _ in rows] == [2, 4]
    assert rows[1][1]["title"] == "B"


def test_a_body_of_100000_characters_passes_and_one_more_is_refused() -> None:
    body = "x" * MAX_BODY_CHARS
    rows = read_rows("csv", f'{HEAD}\nA,T,"{body}"\n'.encode())
    assert len(rows[0][1]["body_html"]) == MAX_BODY_CHARS
    with pytest.raises(ImportRefused) as caught:
        read_rows("csv", f'{HEAD}\nA,T,"{body}y"\n'.encode())
    assert (caught.value.code, caught.value.detail) == (sheets.CELL_TOO_LONG, "2")


def test_only_the_cell_cap_is_knowledge_s_own() -> None:
    from app.modules.knowledge.domain.imports import IMPORT_LIMITS  # noqa: PLC0415

    assert IMPORT_LIMITS.max_cell_chars == 100_000
    assert IMPORT_LIMITS.max_rows == 10_000
    assert IMPORT_LIMITS.max_file_bytes == sheets.MAX_FILE_BYTES
    assert IMPORT_LIMITS.max_columns == sheets.MAX_COLUMNS
    assert IMPORT_LIMITS.max_unpacked_bytes == sheets.MAX_UNPACKED_BYTES


def test_too_many_rows_or_bytes_are_refused() -> None:
    lines = "\n".join(f"T{i},P,b" for i in range(MAX_IMPORT_ROWS + 1))
    with pytest.raises(ImportRefused) as caught:
        read_rows("csv", f"{HEAD}\n{lines}\n".encode())
    assert caught.value.code == sheets.TOO_MANY_ROWS
    with pytest.raises(ImportRefused) as caught:
        read_rows("csv", b"x" * (sheets.MAX_FILE_BYTES + 1))
    assert caught.value.code == sheets.FILE_TOO_LARGE


def test_an_xlsx_zip_bomb_is_refused_by_the_shared_check() -> None:
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/worksheets/sheet1.xml", b"0" * (20 * 1024 * 1024))
    with pytest.raises(ImportRefused) as caught:
        read_rows("xlsx", packed.getvalue())
    assert caught.value.code == sheets.FILE_UNSAFE


def test_an_empty_file_is_refused() -> None:
    with pytest.raises(ImportRefused) as caught:
        read_rows("csv", f"{HEAD}\n".encode())
    assert caught.value.code == sheets.FILE_EMPTY
