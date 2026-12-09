# ruff: noqa: INP001 - a standalone script (the release workflow and the Dockerfile run it by path)
"""Write an offline bundle's manifest over a staged directory (WP-014c S2; S1's format 1).

    python deploy/release/build_bundle.py <bundle dir> <version>

The release workflow stages the bundle first (images as OCI archives, the chart with its pinned
image digests, the installer, SBOMs, the licence-core lock), then runs this, then signs
`manifest.json` with cosign (`sign-blob --bundle manifest.sigstore.json`, key-based, no tlog),
then checks the result with `supportx-install verify`. Every regular file is listed with its
SHA-256 and size; a symlink, device or FIFO anywhere refuses the bundle (the installer would);
an existing manifest or signature is never listed. Standard library only.
"""

import hashlib
import json
import os
import stat
import sys
from datetime import UTC, datetime
from pathlib import Path

FORMAT = 1
MANIFEST = "manifest.json"
SIGNATURE = "manifest.sigstore.json"
CHUNK = 1024 * 1024


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(CHUNK):
            digest.update(block)
    return digest.hexdigest()


def entries(root: Path) -> list[dict[str, object]]:
    """Every regular file under `root` but the manifest and its signature, sorted by path."""
    if root.is_symlink() or not root.is_dir():
        msg = f"build_bundle: {root} is not a plain directory"
        raise SystemExit(msg)
    found: list[dict[str, object]] = []
    for folder, dirs, files in os.walk(root, followlinks=False):
        for name in (*dirs, *files):
            path = Path(folder) / name
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode) or not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                msg = f"build_bundle: not a plain file or folder: {path}"
                raise SystemExit(msg)
        for name in files:
            path = Path(folder) / name
            rel = path.relative_to(root).as_posix()
            if rel in {MANIFEST, SIGNATURE}:
                continue
            found.append({"path": rel, "sha256": _sha256(path), "size": path.stat().st_size})
    return sorted(found, key=lambda e: str(e["path"]))


def write(root: Path, version: str, now: datetime | None = None) -> Path:
    """Write `manifest.json` for `root`; returns its path."""
    created = (now or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest = {"format": FORMAT, "version": version, "created_at": created,
                "files": entries(root)}  # fmt: skip
    path = root / MANIFEST
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


if __name__ == "__main__":
    if len(sys.argv) != 3:  # noqa: PLR2004 - two arguments
        msg = "usage: build_bundle.py <bundle dir> <version>"
        raise SystemExit(msg)
    written = write(Path(sys.argv[1]), sys.argv[2])
    sys.stdout.write(f"build_bundle: wrote {written}\n")
