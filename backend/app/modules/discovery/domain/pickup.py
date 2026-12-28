"""Folder pickup's pure rules (D-248; WP-065; ADR-059 "Folder pickup"). No I/O.

A folder source reads CSV or Excel files that an installation's operator lets arrive in a folder
on the server (a bank's share mounted read-only, no inbound internet). Where files may be read
from is never a tenant's choice: the operator lists named folders under one root, each bound to
one tenant, in the installation's settings. A source names one of its tenant's folders; no path
ever comes from the API or the UI, and none is shown (the coordinator's D-248 plan review).

After the bytes are read, a file goes through the file drop's own chain (scan, sniff, strict
decode, the shared sheet reader): only the transport differs. So the settings mirror a file
drop's, with `folder` (a name) in place of `url`, and there is never a credential.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import PurePosixPath

from app.modules.discovery.domain import file_drop
from app.modules.discovery.domain.file_drop import SettingProblem

KEYS = ("folder", "format", "header_row", "encoding")
REQUIRED = ("folder", "format")
DEFAULTS: Mapping[str, object] = file_drop.DEFAULTS

# A folder's name, as the operator writes it and a source stores it: plain, short, shown in
# history and audit, so no path separators and nothing that could read as a path.
FOLDER_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,59}$")

SETTLE_SECONDS = 60  # a file younger than this may still be written: the next run takes it
LOOK_MAX = 200  # folder entries looked at per run, so a huge folder never stalls the worker
READS_MAX = 5  # files read per run while looking for one not imported before (duplicates)
PER_DAY = 50  # files imported per source per day: a dump drains over days, never in a burst
NAME_MAX = 255  # a file name's length (most filesystems' limit)

EXTENSIONS: Mapping[str, str] = {".csv": "csv", ".xlsx": "xlsx"}
# Names that an exporter or an editor writes while a file is not finished.
TEMPORARY = (".tmp", ".part", ".crdownload", ".partial", ".swp")

SETTING_INVALID = file_drop.SETTING_INVALID
SETTING_REQUIRED = file_drop.SETTING_REQUIRED
SETTINGS_NOT_ALLOWED = file_drop.SETTINGS_NOT_ALLOWED
FOLDER_NOT_OFFERED = "import_pickup_folder_not_offered"
NO_CREDENTIAL = "import_pickup_no_credential"

# Why a run skipped a folder entry: counted per run in its log, never failing it.
SKIP_NOT_REGULAR = "not_regular"
SKIP_NAME = "name"
SKIP_TYPE = "type"
SKIP_UNSETTLED = "unsettled"
SKIP_SEEN = "seen"

# Why the installation's folder list is refused at start-up.
CONFIG_ROOT_RELATIVE = "root_relative"
CONFIG_NAME = "folder_name"
CONFIG_PATH = "folder_path"
CONFIG_DUPLICATE_NAME = "duplicate_name"
CONFIG_OVERLAP = "overlap"


@dataclass(frozen=True)
class Folder:
    """One operator-listed folder: its name, the tenant it belongs to, its path under the root."""

    name: str
    tenant: str  # the tenant's ID, as text
    path: str  # relative to the root, "/"-separated


@dataclass(frozen=True)
class Entry:
    """A folder entry as listed: its name, whether it is a regular file, its size and mtime."""

    name: str
    regular: bool
    size: int
    mtime: datetime


def _value_ok(key: str, value: object) -> bool:
    if key == "folder":
        return isinstance(value, str) and FOLDER_NAME.fullmatch(value) is not None
    return file_drop._value_ok(key, value)  # noqa: SLF001 - the same bounded values, one rule


def problems(settings: Mapping[str, object]) -> list[SettingProblem]:
    """Every problem with a folder source's settings (its tenant is the service's check)."""
    found: list[SettingProblem] = []
    if any(key not in KEYS for key in settings):
        found.append(SettingProblem("settings", SETTINGS_NOT_ALLOWED))
    found += [SettingProblem(key, SETTING_REQUIRED) for key in REQUIRED if key not in settings]
    found += [
        SettingProblem(key, SETTING_INVALID)
        for key in KEYS
        if key in settings and not _value_ok(key, settings[key])
    ]
    return found


def with_defaults(settings: Mapping[str, object]) -> dict[str, object]:
    """The settings a run reads: the stored ones over the defaults."""
    return {**DEFAULTS, **settings}


def offered(folders: Sequence[Folder], tenant: str) -> list[str]:
    """The folder names a tenant may pick, sorted (never another tenant's)."""
    return sorted(f.name for f in folders if f.tenant == tenant)


def folder_for(folders: Sequence[Folder], tenant: str, name: object) -> Folder | None:
    """The tenant's folder by name, or None (gone from the list, or another tenant's)."""
    return next((f for f in folders if f.tenant == tenant and f.name == name), None)


def _parts(path: str) -> tuple[str, ...] | None:
    """A relative path's parts, or None when it is absolute, empty or climbs ("..")."""
    # Split by hand: PurePosixPath drops "." and empty parts, which must be refused, not cleaned.
    if not path or path.startswith("/") or "\\" in path or "\x00" in path:
        return None
    parts = tuple(path.split("/"))
    if any(p in {"", ".", ".."} for p in parts):
        return None
    return parts


def config_problems(root: str | None, folders: Sequence[Folder]) -> list[str]:
    """What is wrong with the installation's folder list, as `"<code>: <folder name>"` lines.

    Checked when the settings load, so a list that lets two tenants share files, or a folder
    climb out of the root, never starts. Symlinks are resolved and checked again on the disk at
    every run (infra), as a rename after start-up must not open a way out either.
    """
    found: list[str] = []
    if folders and (root is None or not root.startswith("/")):
        found.append(f"{CONFIG_ROOT_RELATIVE}: the pickup root must be an absolute path")
    seen: dict[str, Folder] = {}
    paths: list[tuple[tuple[str, ...], Folder]] = []
    for folder in folders:
        if FOLDER_NAME.fullmatch(folder.name) is None:
            found.append(f"{CONFIG_NAME}: {folder.name!r}")
            continue
        key = f"{folder.tenant}/{folder.name}"
        if key in seen:
            found.append(f"{CONFIG_DUPLICATE_NAME}: {folder.name}")
        seen[key] = folder
        parts = _parts(folder.path)
        if parts is None:
            found.append(f"{CONFIG_PATH}: {folder.name}")
            continue
        for other_parts, other in paths:
            shorter = min(len(parts), len(other_parts))
            if parts[:shorter] == other_parts[:shorter]:
                found.append(f"{CONFIG_OVERLAP}: {folder.name} and {other.name}")
        paths.append((parts, folder))
    return found


def skip_reason(entry: Entry, file_format: str, now: datetime, settle_seconds: int) -> str | None:
    """Why a run leaves this entry alone, or None when it may be read.

    Only plain files with a visible, finished name of the source's own kind, untouched for the
    settle time: a file still growing changes its mtime, so it waits for the next run.
    """
    if not entry.regular:
        return SKIP_NOT_REGULAR
    name = entry.name
    if (
        not name
        or len(name) > NAME_MAX
        or name.startswith((".", "~$"))
        or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in name)  # noqa: PLR2004 - C0 and DEL
        or name.lower().endswith(TEMPORARY)
    ):
        return SKIP_NAME
    if EXTENSIONS.get(PurePosixPath(name.lower()).suffix) != file_format:
        return SKIP_TYPE
    if now - entry.mtime < timedelta(seconds=settle_seconds):
        return SKIP_UNSETTLED
    return None


def oldest_first(entries: Sequence[Entry]) -> list[Entry]:
    """The order files are taken in: oldest first, then by name (stable across runs)."""
    return sorted(entries, key=lambda e: (e.mtime, e.name))


def unchanged(listed: Entry, size: int, mtime: datetime) -> bool:
    """Whether the file read is the file listed: one that changed meanwhile waits for a run."""
    return listed.size == size and listed.mtime == mtime
