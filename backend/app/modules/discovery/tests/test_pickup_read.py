"""Folder pickup's disk reads (D-248), on a real folder: the hostile-folder cases the plan lists.

Each test builds its own folder under pytest's tmp_path (never a shared or user folder) and
calls the OS for real: symlinks, FIFOs, hard links, renames and permissions are what the
reader must withstand, so nothing here is faked.
"""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.modules.discovery.domain import pickup as rules
from app.modules.discovery.infra import pickup

MAX = 1024
OLD = datetime.now(UTC) - timedelta(minutes=10)


def _folder(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "root"
    folder = root / "bank" / "epm"
    folder.mkdir(parents=True)
    return root, folder


def _file(folder: Path, name: str, content: bytes = b"serial,name\nS1,PC-1\n") -> Path:
    path = folder / name
    path.write_bytes(content)
    stamp = OLD.timestamp()
    os.utime(path, (stamp, stamp))
    return path


def _entries(root: Path) -> dict[str, rules.Entry]:
    with pickup.FolderStore(str(root), "bank/epm").opened() as opened:
        return {e.name: e for e in opened.entries()}


def _read(root: Path, name: str, max_bytes: int = MAX) -> pickup.ReadFile:
    with pickup.FolderStore(str(root), "bank/epm").opened() as opened:
        entry = {e.name: e for e in opened.entries()}[name]
        return opened.read(entry, max_bytes)


def test_a_plain_file_is_listed_and_read_whole(tmp_path: Path) -> None:
    root, folder = _folder(tmp_path)
    _file(folder, "assets.csv")
    listed = _entries(root)["assets.csv"]
    assert listed.regular
    assert listed.size == len(b"serial,name\nS1,PC-1\n")
    got = _read(root, "assets.csv")
    assert got.content == b"serial,name\nS1,PC-1\n"
    assert got.size == listed.size


@pytest.mark.parametrize("path", ["../outside", "bank/../bank/epm", "/etc", "", "bank/./epm"])
def test_a_path_that_climbs_or_is_absolute_is_refused(tmp_path: Path, path: str) -> None:
    root, _ = _folder(tmp_path)
    (tmp_path / "outside").mkdir()
    with (
        pytest.raises(pickup.PickupRefused) as refused,
        pickup.FolderStore(str(root), path).opened(),
    ):
        pass
    assert refused.value.code == pickup.FOLDER_INVALID


def test_a_symlinked_folder_below_the_root_is_never_followed(tmp_path: Path) -> None:
    root = tmp_path / "root"
    (root / "bank").mkdir(parents=True)
    outside = tmp_path / "secret"
    outside.mkdir()
    _file(outside, "loot.csv")
    (root / "bank" / "epm").symlink_to(outside)
    with (
        pytest.raises(pickup.PickupRefused) as refused,
        pickup.FolderStore(str(root), "bank/epm").opened(),
    ):
        pass
    assert refused.value.code == pickup.FOLDER_INVALID


def test_a_symlinked_middle_folder_is_never_followed(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (tmp_path / "elsewhere" / "epm").mkdir(parents=True)
    (root / "bank").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(pickup.PickupRefused), pickup.FolderStore(str(root), "bank/epm").opened():
        pass


def test_a_missing_root_is_unavailable_not_a_crash(tmp_path: Path) -> None:
    with (
        pytest.raises(pickup.PickupRefused) as refused,
        pickup.FolderStore(str(tmp_path / "nope"), "bank/epm").opened(),
    ):
        pass
    assert refused.value.code == pickup.UNAVAILABLE


def test_a_symlinked_file_is_listed_as_not_regular_and_refused_on_read(tmp_path: Path) -> None:
    root, folder = _folder(tmp_path)
    secret = _file(tmp_path, "shadow.csv", b"root:x\n")
    (folder / "assets.csv").symlink_to(secret)
    listed = _entries(root)["assets.csv"]
    assert not listed.regular
    assert rules.skip_reason(listed, "csv", datetime.now(UTC), 60) == rules.SKIP_NOT_REGULAR
    with (
        pickup.FolderStore(str(root), "bank/epm").opened() as opened,
        pytest.raises(pickup.PickupRefused) as refused,
    ):
        opened.read(listed, MAX)
    assert refused.value.code == pickup.NOT_REGULAR


def test_a_file_swapped_for_a_symlink_after_listing_is_refused(tmp_path: Path) -> None:
    root, folder = _folder(tmp_path)
    _file(folder, "assets.csv")
    secret = _file(tmp_path, "shadow.csv", b"root:x\n")
    with pickup.FolderStore(str(root), "bank/epm").opened() as opened:
        entry = {e.name: e for e in opened.entries()}["assets.csv"]
        (folder / "assets.csv").unlink()
        (folder / "assets.csv").symlink_to(secret)  # the swap, between listing and reading
        with pytest.raises(pickup.PickupRefused) as refused:
            opened.read(entry, MAX)
    assert refused.value.code == pickup.NOT_REGULAR


def test_a_fifo_is_skipped_and_never_blocks_a_read(tmp_path: Path) -> None:
    root, folder = _folder(tmp_path)
    os.mkfifo(folder / "assets.csv")
    listed = _entries(root)["assets.csv"]
    assert not listed.regular
    with (
        pickup.FolderStore(str(root), "bank/epm").opened() as opened,
        pytest.raises(pickup.PickupRefused) as refused,
    ):
        opened.read(listed, MAX)  # O_NONBLOCK: returns at once, never waits for a writer
    assert refused.value.code == pickup.NOT_REGULAR


def test_a_hard_link_is_refused(tmp_path: Path) -> None:
    root, folder = _folder(tmp_path)
    secret = _file(tmp_path, "shadow.csv", b"root:x\n")
    os.link(secret, folder / "assets.csv")
    with pytest.raises(pickup.PickupRefused) as refused:
        _read(root, "assets.csv")
    assert refused.value.code == pickup.NOT_REGULAR


def test_a_file_over_the_limit_is_refused_without_reading_it_whole(tmp_path: Path) -> None:
    root, folder = _folder(tmp_path)
    _file(folder, "assets.csv", b"x" * (MAX + 1))
    with pytest.raises(pickup.PickupRefused) as refused:
        _read(root, "assets.csv")
    assert refused.value.code == pickup.TOO_LARGE
    _file(folder, "exact.csv", b"x" * MAX)
    assert len(_read(root, "exact.csv").content) == MAX


def test_a_file_that_grows_during_the_settle_window_waits_for_the_next_run(
    tmp_path: Path,
) -> None:
    # The coordinator's added case: an exporter still appending. Its mtime moves, so the run
    # skips it as unsettled; and one that grows between listing and reading is not read either.
    root, folder = _folder(tmp_path)
    path = _file(folder, "assets.csv")
    with path.open("ab") as growing:
        growing.write(b"S2,PC-2\n")  # mtime is now "just now"
    listed = _entries(root)["assets.csv"]
    assert rules.skip_reason(listed, "csv", datetime.now(UTC), 60) == rules.SKIP_UNSETTLED

    stamp = OLD.timestamp()
    os.utime(path, (stamp, stamp))  # settled again
    with pickup.FolderStore(str(root), "bank/epm").opened() as opened:
        entry = {e.name: e for e in opened.entries()}["assets.csv"]
        assert rules.skip_reason(entry, "csv", datetime.now(UTC), 60) is None
        with path.open("ab") as growing:
            growing.write(b"S3,PC-3\n")  # grows after listing, before reading
        with pytest.raises(pickup.FileChanged):
            opened.read(entry, MAX)


def test_a_file_gone_since_listing_waits_rather_than_failing(tmp_path: Path) -> None:
    root, folder = _folder(tmp_path)
    path = _file(folder, "assets.csv")
    with pickup.FolderStore(str(root), "bank/epm").opened() as opened:
        entry = {e.name: e for e in opened.entries()}["assets.csv"]
        path.unlink()
        with pytest.raises(pickup.FileChanged):
            opened.read(entry, MAX)


def test_a_huge_folder_is_looked_at_only_up_to_the_cap(tmp_path: Path) -> None:
    root, folder = _folder(tmp_path)
    for n in range(30):
        _file(folder, f"f{n:02}.csv")
    with pickup.FolderStore(str(root), "bank/epm").opened() as opened:
        assert len(opened.entries(limit=10)) == 10


def test_archive_moves_into_a_dated_folder_and_never_deletes(tmp_path: Path) -> None:
    root, folder = _folder(tmp_path)
    _file(folder, "assets.csv", b"first")
    with pickup.FolderStore(str(root), "bank/epm").opened() as opened:
        assert opened.archive("assets.csv", "2026-12-26")
    assert not (folder / "assets.csv").exists()
    assert (folder / ".archive" / "2026-12-26" / "assets.csv").read_bytes() == b"first"

    _file(folder, "assets.csv", b"second")  # the same name again the same day
    with pickup.FolderStore(str(root), "bank/epm").opened() as opened:
        assert opened.archive("assets.csv", "2026-12-26")
    dated = folder / ".archive" / "2026-12-26"
    assert (dated / "assets.csv").read_bytes() == b"first"  # never overwritten
    assert (dated / "assets (2).csv").read_bytes() == b"second"
    assert ".archive" not in {e.name for e in _entries(root).values() if e.regular}


def test_archive_never_overwrites_a_name_taken_after_it_looked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1108 review: a name that appears in the archive at the last moment is never replaced.

    Linking to a name that exists fails (EEXIST) where a rename would overwrite it, so a file
    another writer drops in between is kept and ours takes the next free name.
    """
    root, folder = _folder(tmp_path)
    _file(folder, "assets.csv", b"ours")
    dated = folder / ".archive" / "2026-12-26"
    real_link = os.link
    raced = False

    def link_after_a_race(*args: object, **kwargs: object) -> None:
        nonlocal raced
        if not raced:  # someone else's file lands under our name just before we link
            raced = True
            dated.mkdir(parents=True, exist_ok=True)
            (dated / "assets.csv").write_bytes(b"theirs")
        real_link(*args, **kwargs)  # type: ignore[arg-type] # passed through as given

    monkeypatch.setattr(os, "link", link_after_a_race)  # the module calls os.link
    with pickup.FolderStore(str(root), "bank/epm").opened() as opened:
        assert opened.archive("assets.csv", "2026-12-26")
    assert (dated / "assets.csv").read_bytes() == b"theirs"  # never overwritten
    assert (dated / "assets (2).csv").read_bytes() == b"ours"
    assert not (folder / "assets.csv").exists()


def test_a_file_is_opened_without_taking_a_terminal() -> None:
    assert pickup._FILE_FLAGS & os.O_NOCTTY  # noqa: SLF001 - the flags themselves are the rule


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")
def test_archive_on_a_read_only_folder_leaves_the_file_in_place(tmp_path: Path) -> None:
    root, folder = _folder(tmp_path)
    _file(folder, "assets.csv")
    folder.chmod(0o555)
    try:
        with pickup.FolderStore(str(root), "bank/epm").opened() as opened:
            assert not opened.archive("assets.csv", "2026-12-26")
        assert (folder / "assets.csv").exists()
    finally:
        folder.chmod(0o755)


def test_a_symlinked_archive_folder_is_never_followed(tmp_path: Path) -> None:
    root, folder = _folder(tmp_path)
    _file(folder, "assets.csv")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (folder / ".archive").symlink_to(elsewhere)
    with pickup.FolderStore(str(root), "bank/epm").opened() as opened:
        assert not opened.archive("assets.csv", "2026-12-26")
    assert (folder / "assets.csv").exists()
    assert list(elsewhere.iterdir()) == []
