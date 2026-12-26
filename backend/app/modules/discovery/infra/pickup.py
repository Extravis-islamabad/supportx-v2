"""Folder pickup's reads on the server's own disk (D-248; ADR-059 "Folder pickup").

The server reads files a stranger may have placed, from a folder an operator mounted, so every
step assumes a hostile folder (the coordinator's D-248 plan review):
- the root is the operator's (resolved once, a symlink there is the operator's own choice); below
  it, the folder is opened one part at a time with O_NOFOLLOW | O_DIRECTORY, each part relative
  to the one before, so no symlink anywhere below the root is ever followed and a rename after
  the check gains nothing;
- entries are listed through that folder's descriptor and only regular files are taken (no
  symlinks, devices, FIFOs or sockets), each with exactly one name (a hard link could reach a
  file outside the folder on the same filesystem);
- a file is opened relative to the folder with O_NOFOLLOW | O_NONBLOCK (a symlink or FIFO swapped
  in after the listing is refused, never followed or blocked on), then checked again by fstat;
- its size is capped before and during the read (the import's own file limit), never read whole
  first; a file that changed between listing and reading waits for the next run;
- after a run, a file is moved into `.archive/<day>/` only when the operator mounted the folder
  writable and asked for it; anything else, including a failed move, leaves it in place. Nothing
  is ever deleted.

Failures are labelled codes only: no path, file content or OS error text leaves this module (the
repository is public and runs are shown to users).

Everything here is blocking: the service calls it through `asyncio.to_thread`.
"""

import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime

from app.modules.discovery.domain import pickup as rules
from app.shared.imports import domain as core

UNAVAILABLE = "import_pickup_unavailable"
FOLDER_INVALID = "import_pickup_folder_invalid"
TOO_LARGE = "import_pickup_too_large"
NOT_REGULAR = "import_pickup_not_regular"
UNREADABLE = "import_pickup_unreadable"

ARCHIVE = ".archive"
_CHUNK = 64 * 1024
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC
_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


class PickupRefused(core.ReaderRefused):
    """The folder or a file can't be read: a labelled code, nothing applied."""


class FileChanged(Exception):
    """The file changed between listing and reading: the next run takes it."""


@dataclass(frozen=True)
class ReadFile:
    """A file's bytes as read, with the size and mtime it had while being read."""

    content: bytes
    size: int
    mtime: datetime


def _mtime(st: os.stat_result) -> datetime:
    return datetime.fromtimestamp(st.st_mtime, tz=UTC)


class FolderStore:
    """One operator-listed folder under the pickup root, opened safely for one run."""

    def __init__(self, root: str, path: str) -> None:
        self._root = root
        self._path = path

    @contextmanager
    def opened(self) -> Iterator["OpenFolder"]:
        """The folder's descriptor for the run; closed afterwards whatever happens."""
        fd = self._open()
        try:
            yield OpenFolder(fd)
        finally:
            os.close(fd)

    def _open(self) -> int:
        try:
            root = os.path.realpath(self._root, strict=True)
            fd = os.open(root, _DIR_FLAGS)
        except OSError:
            raise PickupRefused(UNAVAILABLE) from None
        parts = self._path.split("/")  # by hand: PurePosixPath would drop "." and "" silently
        if any(p in {"", ".", ".."} or "\x00" in p for p in parts):
            os.close(fd)
            raise PickupRefused(FOLDER_INVALID)
        for part in parts:
            try:
                child = os.open(part, _DIR_FLAGS | os.O_NOFOLLOW, dir_fd=fd)
            except OSError:  # missing, a symlink (ELOOP) or not a directory (ENOTDIR)
                os.close(fd)
                raise PickupRefused(FOLDER_INVALID) from None
            os.close(fd)
            fd = child
        return fd


class OpenFolder:
    """A folder opened by FolderStore: list, read and archive, all relative to its descriptor."""

    def __init__(self, fd: int) -> None:
        self._fd = fd

    def entries(self, limit: int = rules.LOOK_MAX) -> list[rules.Entry]:
        """Up to `limit` entries, as listed (never following a symlink)."""
        found: list[rules.Entry] = []
        try:
            with os.scandir(self._fd) as listing:
                for item in listing:
                    if len(found) >= limit:
                        break
                    try:
                        st = item.stat(follow_symlinks=False)
                    except OSError:
                        continue  # gone since listed
                    found.append(
                        rules.Entry(item.name, stat.S_ISREG(st.st_mode), st.st_size, _mtime(st))
                    )
        except OSError:
            raise PickupRefused(UNREADABLE) from None
        return found

    def read(self, entry: rules.Entry, max_bytes: int) -> ReadFile:
        """The file's bytes, refused past `max_bytes`; FileChanged when it moved under us."""
        try:
            fd = os.open(entry.name, _FILE_FLAGS, dir_fd=self._fd)
        except FileNotFoundError:
            raise FileChanged from None
        except OSError:  # ELOOP: a symlink swapped in; EACCES; ENXIO: a FIFO with no writer
            raise PickupRefused(NOT_REGULAR) from None
        try:
            before = os.fstat(fd)
            # A hard link is a second name for a file that may live outside the folder (on the
            # same filesystem): only a file with exactly one name is read.
            if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
                raise PickupRefused(NOT_REGULAR)
            if before.st_size > max_bytes:
                raise PickupRefused(TOO_LARGE)
            chunks: list[bytes] = []
            total = 0
            while chunk := os.read(fd, min(_CHUNK, max_bytes + 1 - total)):
                chunks.append(chunk)
                total += len(chunk)
                if total > max_bytes:
                    raise PickupRefused(TOO_LARGE)
            after = os.fstat(fd)
        except OSError:
            raise PickupRefused(UNREADABLE) from None
        finally:
            os.close(fd)
        size, mtime = after.st_size, _mtime(after)
        if total != size or not rules.unchanged(entry, size, mtime) or _mtime(before) != mtime:
            raise FileChanged
        return ReadFile(b"".join(chunks), size, mtime)

    def archive(self, name: str, day: str) -> bool:
        """Move the file into `.archive/<day>/`; False (left in place) when that can't be done.

        A rename within the folder: atomic, never a copy and delete. A name already archived that
        day gets a " (2)", " (3)", … before its extension. Nothing is deleted on any path.
        """
        try:
            archive = self._subfolder(self._fd, ARCHIVE)
            try:
                dated = self._subfolder(archive, day)
            finally:
                os.close(archive)
            try:
                target = self._free_name(dated, name)
                os.rename(name, target, src_dir_fd=self._fd, dst_dir_fd=dated)
            finally:
                os.close(dated)
        except OSError:
            return False
        return True

    @staticmethod
    def _subfolder(parent: int, name: str) -> int:
        with suppress(FileExistsError):
            os.mkdir(name, 0o750, dir_fd=parent)
        return os.open(name, _DIR_FLAGS | os.O_NOFOLLOW, dir_fd=parent)

    @staticmethod
    def _free_name(folder: int, name: str) -> str:
        stem, suffix = os.path.splitext(name)  # noqa: PTH122 - a bare name, no path
        candidate, n = name, 1
        while True:
            try:
                os.stat(candidate, dir_fd=folder, follow_symlinks=False)
            except FileNotFoundError:
                return candidate
            n += 1
            candidate = f"{stem} ({n}){suffix}"
