# ruff: noqa: INP001 - a standalone script (the release workflow and the Dockerfile run it by path)
"""Install the pinned licence core wheel into an image's venv, or do nothing (WP-014c S2).

Run by the backend Dockerfile in its worker and runtime stages:

    python install_licence_core.py <wheel dir> <licence-core.lock> <site-packages>

The release workflow passes the pinned wheel as the `licence` build context; public and dev
builds pass none, the directory is empty and nothing is installed (the app then runs its
licence-file provider read-only, D-212). A wheel that is not in the lock, or whose SHA-256 is
not the pinned one, fails the build. The wheel is an abi3 extension with no scripts or data, so
it is unpacked straight into site-packages (no pip in the runtime image); every member path is
checked to stay inside it. Standard library only.
"""

import hashlib
import sys
import tomllib
import zipfile
from pathlib import Path, PurePosixPath


def install(wheels: Path, lock: Path, site_packages: Path) -> str:
    """The wheel installed, or a line saying none was given. Raises SystemExit on any problem."""
    found = sorted(wheels.glob("*.whl")) if wheels.is_dir() else []
    if not found:
        return "licence core: none in this build (public or dev image)"
    if len(found) != 1:
        msg = f"licence core: expected one wheel, found {len(found)}"
        raise SystemExit(msg)
    wheel = found[0]
    pinned = tomllib.loads(lock.read_text(encoding="utf-8"))["wheels"]
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    if pinned.get(wheel.name) != digest:
        msg = f"licence core: {wheel.name} ({digest}) is not the pinned wheel"
        raise SystemExit(msg)
    with zipfile.ZipFile(wheel) as archive:
        for member in archive.namelist():
            path = PurePosixPath(member)
            if path.is_absolute() or ".." in path.parts:
                msg = f"licence core: unsafe path in the wheel: {member}"
                raise SystemExit(msg)
        archive.extractall(site_packages)
    return f"licence core: installed {wheel.name} ({digest})"


if __name__ == "__main__":
    if len(sys.argv) != 4:  # noqa: PLR2004 - three arguments
        msg = "usage: install_licence_core.py <wheel dir> <lock> <site-packages>"
        raise SystemExit(msg)
    sys.stdout.write(install(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])) + "\n")
