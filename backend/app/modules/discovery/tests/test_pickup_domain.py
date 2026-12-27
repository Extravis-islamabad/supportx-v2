"""Folder pickup's pure rules (D-248): settings, the folder list, which entries a run takes."""

from datetime import UTC, datetime, timedelta

import pytest

from app.modules.discovery.domain import pickup as rules
from app.modules.discovery.domain.sources import ConnectorKind, shape_problems

NOW = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
OLD = NOW - timedelta(minutes=5)
T1, T2 = "01900000-0000-7000-8000-000000000001", "01900000-0000-7000-8000-000000000002"


def _entry(name: str, *, regular: bool = True, mtime: datetime = OLD) -> rules.Entry:
    return rules.Entry(name, regular, 10, mtime)


def test_settings_are_a_closed_list_with_a_folder_name_never_a_path() -> None:
    ok = {"folder": "EPM exports", "format": "csv"}
    assert rules.problems(ok) == []
    assert [p.key for p in rules.problems({"format": "csv"})] == ["folder"]
    for bad in ("../etc", "/var/lib", "a/b", ".hidden", "", "x" * 61, "a\\b"):
        found = rules.problems({"folder": bad, "format": "csv"})
        assert [(p.key, p.code) for p in found] == [("folder", rules.SETTING_INVALID)], bad
    assert rules.problems({**ok, "url": "https://x"})[0].code == rules.SETTINGS_NOT_ALLOWED
    assert rules.problems({**ok, "header_row": 0})[0].key == "header_row"


def test_the_source_rules_check_a_folder_sources_settings() -> None:
    assert ConnectorKind.FOLDER.value == "folder"
    assert shape_problems({}, {"folder": "EPM", "format": "xlsx"}, "folder") == []
    found = shape_problems({}, {"folder": "../x", "format": "xlsx"}, "folder")
    assert [p.field for p in found] == ["settings.folder"]


def test_a_tenant_is_offered_only_its_own_folders() -> None:
    folders = [
        rules.Folder("EPM", T1, "bank/epm"),
        rules.Folder("HR", T1, "bank/hr"),
        rules.Folder("EPM", T2, "other/epm"),
    ]
    assert rules.offered(folders, T1) == ["EPM", "HR"]
    assert rules.folder_for(folders, T2, "EPM") == folders[2]
    assert rules.folder_for(folders, T2, "HR") is None  # T1's, never T2's
    assert rules.folder_for(folders, T1, "Gone") is None


@pytest.mark.parametrize(
    ("folders", "code"),
    [
        ([rules.Folder("A", T1, "../up")], rules.CONFIG_PATH),
        ([rules.Folder("A", T1, "/abs")], rules.CONFIG_PATH),
        ([rules.Folder("A", T1, "a/./b")], rules.CONFIG_PATH),
        ([rules.Folder("A", T1, "")], rules.CONFIG_PATH),
        ([rules.Folder("../A", T1, "a")], rules.CONFIG_NAME),
        ([rules.Folder("A", T1, "a"), rules.Folder("A", T1, "b")], rules.CONFIG_DUPLICATE_NAME),
        ([rules.Folder("A", T1, "a"), rules.Folder("B", T2, "a/sub")], rules.CONFIG_OVERLAP),
        ([rules.Folder("A", T1, "a"), rules.Folder("B", T2, "a")], rules.CONFIG_OVERLAP),
    ],
)
def test_a_folder_list_that_climbs_out_or_shares_files_is_refused(
    folders: list[rules.Folder], code: str
) -> None:
    found = rules.config_problems("/srv/pickup", folders)
    assert any(line.startswith(f"{code}:") for line in found), found


def test_a_clean_folder_list_passes_and_needs_an_absolute_root() -> None:
    folders = [rules.Folder("EPM", T1, "bank/epm"), rules.Folder("EPM", T2, "bank/epm2")]
    assert rules.config_problems("/srv/pickup", folders) == []
    assert rules.config_problems(None, []) == []  # nothing listed: nothing offered
    assert rules.config_problems("srv", folders)[0].startswith(rules.CONFIG_ROOT_RELATIVE)
    assert rules.config_problems(None, folders)[0].startswith(rules.CONFIG_ROOT_RELATIVE)


@pytest.mark.parametrize(
    ("entry", "reason"),
    [
        (_entry("assets.csv"), None),
        (_entry("ASSETS.CSV"), None),
        (_entry("assets.csv", regular=False), rules.SKIP_NOT_REGULAR),
        (_entry(".assets.csv"), rules.SKIP_NAME),
        (_entry("~$assets.csv"), rules.SKIP_NAME),
        (_entry("assets.csv.part"), rules.SKIP_NAME),
        (_entry("assets.tmp"), rules.SKIP_NAME),
        (_entry("as\nsets.csv"), rules.SKIP_NAME),
        (_entry("x" * 252 + ".csv"), rules.SKIP_NAME),
        (_entry("assets.xlsx"), rules.SKIP_TYPE),
        (_entry("assets"), rules.SKIP_TYPE),
        (_entry("assets.csv", mtime=NOW - timedelta(seconds=59)), rules.SKIP_UNSETTLED),
    ],
)
def test_a_run_takes_only_finished_plain_files_of_its_kind(
    entry: rules.Entry, reason: str | None
) -> None:
    assert rules.skip_reason(entry, "csv", NOW, rules.SETTLE_SECONDS) == reason


def test_files_are_taken_oldest_first_then_by_name() -> None:
    a, b, c = _entry("b.csv"), _entry("a.csv"), _entry("c.csv", mtime=OLD - timedelta(hours=1))
    assert [e.name for e in rules.oldest_first([a, b, c])] == ["c.csv", "a.csv", "b.csv"]


def test_a_file_that_changed_since_it_was_listed_is_not_the_file_listed() -> None:
    listed = rules.Entry("a.csv", regular=True, size=10, mtime=OLD)
    assert rules.unchanged(listed, 10, OLD)
    assert not rules.unchanged(listed, 11, OLD)
    assert not rules.unchanged(listed, 10, OLD + timedelta(seconds=1))
