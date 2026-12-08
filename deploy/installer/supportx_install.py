#!/usr/bin/env python3
"""supportx-install: the SupportX offline installer (WP-014c, D-038). Slice 1: `verify`.

`verify` proves an offline bundle is the one Extravis signed, before anything is copied or
installed. Standard library only (it runs on the customer's host, later as a Nuitka binary);
the one outside tool is cosign, called by path.

**The bundle (format 1):**

    supportx-<version>/
      manifest.json            {"format": 1, "version", "created_at",
                                "files": [{"path", "sha256", "size"}]}
      manifest.sigstore.json   cosign's signature bundle for manifest.json (key-based, no tlog)
      ...                      every other file, each listed in the manifest

**What `verify` refuses** (one line per problem, a non-zero exit, nothing written):
- the signature bundle missing, or no `--key` it verifies against (signature first: nothing in
  the manifest is trusted until it holds);
- a manifest that is too large, not JSON, not format 1, with too many files, or naming a path
  twice or an unsafe path (absolute, `..`, empty parts, the manifest or its signature);
- a listed file missing, or with another size or sha256 (hashed in 1 MiB chunks: images are GBs);
- any file in the bundle the manifest does not list;
- a symlink, device or FIFO anywhere in the bundle, the bundle root included.

**Trust (docs/deployment.md, "Offline bundle"):** the public key is the trust anchor; there is
no transparency log offline, so cosign runs with `--insecure-ignore-tlog=true`. The key is
configuration only (`--key`, repeatable during a key rotation; or SUPPORTX_BUNDLE_PUBLIC_KEY),
never a default and never inside the bundle or an image. This verifier and cosign reach the
customer out of band with their checksums, like the key's fingerprint: a verifier shipped inside
the bundle would prove nothing. A verify run proves the bytes at that moment only: every later
step that copies from the bundle hashes while copying (lane C's review of the plan).
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

FORMAT = 1
MANIFEST = "manifest.json"
SIGNATURE = "manifest.sigstore.json"
OWN_FILES = frozenset({MANIFEST, SIGNATURE})
MAX_MANIFEST_BYTES = 16 * 1024 * 1024
MAX_FILES = 200_000
CHUNK = 1024 * 1024
MIN_COSIGN = (3, 0, 0)  # the Sigstore bundle format of `sign-blob --bundle`
COSIGN_TIMEOUT = 120  # seconds
KEY_ENV = "SUPPORTX_BUNDLE_PUBLIC_KEY"
COSIGN_ENV = "SUPPORTX_COSIGN"
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_VERSION = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")


@dataclass(frozen=True)
class Problem:
    """Why the bundle is refused: a stable code, the bundle path it concerns, and detail."""

    code: str
    path: str = ""
    detail: str = ""

    def line(self) -> str:
        """One human-readable line."""
        where = f" {self.path}" if self.path else ""
        more = f": {self.detail}" if self.detail else ""
        return f"refused: {self.code}{where}{more}"


@dataclass
class Report:
    """What `verify` found. `ok` only when there is no problem at all."""

    bundle: str
    problems: list[Problem] = field(default_factory=list)
    files: int = 0
    bytes: int = 0
    version: str | None = None
    key: str | None = None  # the key that verified the signature
    cosign: dict[str, str] = field(default_factory=dict)  # path, version, sha256

    @property
    def ok(self) -> bool:
        """No problem found."""
        return not self.problems

    def as_json(self) -> dict[str, Any]:
        """For `--json`: the installer's later steps and support bundles read it."""
        out = asdict(self)
        out["ok"] = self.ok
        return out


class Refused(Exception):
    """A problem that stops the check at once (nothing after it can be trusted)."""

    def __init__(self, problem: Problem) -> None:
        super().__init__(problem.line())
        self.problem = problem


def sha256_of(path: Path) -> str:
    """The file's sha256, read in chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _plain_file(path: Path) -> bool:
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return False
    return stat.S_ISREG(mode)


def cosign_identity(cosign: str) -> dict[str, str]:
    """The cosign binary that will run: its path, version and sha256 (for support bundles)."""
    found = shutil.which(cosign)
    if found is None:
        raise Refused(Problem("cosign_not_found", detail=cosign))
    try:
        run = subprocess.run(  # noqa: S603 - a fixed argument list, no shell
            [found, "version"], capture_output=True, text=True, timeout=COSIGN_TIMEOUT, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Refused(Problem("cosign_not_runnable", detail=str(error))) from error
    text = run.stdout + run.stderr
    match = next(
        (
            m
            for line in text.splitlines()
            if line.strip().startswith("GitVersion")
            if (m := _VERSION.search(line))
        ),
        None,
    )
    if match is None:
        raise Refused(Problem("cosign_version_unknown", detail=text.strip()[:200]))
    version = tuple(int(part) for part in match.groups())
    if version < MIN_COSIGN:
        wanted = ".".join(str(p) for p in MIN_COSIGN)
        raise Refused(Problem("cosign_too_old", detail=f"{match.group(0)} < {wanted}"))
    return {"path": found, "version": match.group(0), "sha256": sha256_of(Path(found))}


def _manifest_bytes(root: Path) -> bytes:
    """The manifest's bytes, read once (capped): the very bytes cosign checks and we parse."""
    manifest = root / MANIFEST
    if not _plain_file(manifest):
        raise Refused(Problem("manifest_missing", MANIFEST))
    with manifest.open("rb") as handle:
        data = handle.read(MAX_MANIFEST_BYTES + 1)
    if len(data) > MAX_MANIFEST_BYTES:
        raise Refused(Problem("manifest_too_large", MANIFEST))
    return data


def _check_signature(root: Path, keys: Sequence[Path], cosign: str, manifest: bytes) -> str:
    """The key the signature verifies `manifest` (the bytes read once) against.

    cosign checks a private copy of those bytes, never the file in the bundle again, so the
    manifest can't be swapped between the check and the parse (lane C's #819 note).
    """
    bundle = root / SIGNATURE
    if not _plain_file(bundle):
        raise Refused(Problem("signature_missing", SIGNATURE))
    for key in keys:
        if not _plain_file(key):
            raise Refused(Problem("key_not_found", str(key)))
    with tempfile.TemporaryDirectory(prefix="supportx-verify-") as private:
        copy = Path(private) / MANIFEST
        copy.write_bytes(manifest)
        for key in keys:
            try:
                run = subprocess.run(  # noqa: S603 - a fixed argument list, no shell
                    [
                        cosign, "verify-blob", "--key", str(key), "--bundle", str(bundle),
                        "--insecure-ignore-tlog=true", str(copy),
                    ],
                    capture_output=True, text=True, timeout=COSIGN_TIMEOUT, check=False,
                )  # fmt: skip
            except subprocess.TimeoutExpired as error:
                raise Refused(Problem("signature_check_timed_out", SIGNATURE)) from error
            if run.returncode == 0:
                return str(key)
    raise Refused(Problem("signature_invalid", SIGNATURE, "no --key verifies it"))


def _safe_path(raw: object) -> str | None:
    """The manifest path as a normalised POSIX path, or None when it is unsafe."""
    if not isinstance(raw, str) or not raw or "\\" in raw or "\x00" in raw:
        return None
    path = PurePosixPath(raw)
    if path.is_absolute() or any(part in ("", ".", "..") for part in raw.split("/")):
        return None
    if path.as_posix() in OWN_FILES:
        return None
    return path.as_posix()


def _read_manifest(raw: bytes) -> tuple[dict[str, Any], dict[str, tuple[str, int]]]:
    """The verified bytes, checked for shape: {path: (sha256, size)}. Refused at the first fault."""
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as error:
        raise Refused(Problem("manifest_not_json", MANIFEST, str(error)[:200])) from error
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise Refused(Problem("manifest_format_unsupported", MANIFEST))
    files = data.get("files")
    if not isinstance(files, list):
        raise Refused(Problem("manifest_files_missing", MANIFEST))
    if len(files) > MAX_FILES:
        raise Refused(Problem("manifest_too_many_files", MANIFEST, str(len(files))))
    listed: dict[str, tuple[str, int]] = {}
    for entry in files:
        path, digest, size = _entry(entry)
        if path in listed:
            raise Refused(Problem("manifest_path_twice", path))
        listed[path] = (digest, size)
    return data, listed


def _entry(entry: object) -> tuple[str, str, int]:
    """One manifest entry, checked: (path, sha256, size)."""
    path = _safe_path(entry.get("path")) if isinstance(entry, dict) else None
    if path is None or not isinstance(entry, dict):
        raise Refused(Problem("manifest_path_unsafe", detail=repr(entry)[:200]))
    digest, size = entry.get("sha256"), entry.get("size")
    if not isinstance(digest, str) or not _SHA256.match(digest):
        raise Refused(Problem("manifest_sha256_invalid", path))
    if not isinstance(size, int) or isinstance(size, bool) or size < 0:
        raise Refused(Problem("manifest_size_invalid", path))
    return path, digest, size


def _walk(root: Path) -> tuple[set[str], list[Problem]]:
    """Every regular file under the bundle (relative POSIX paths); anything else is a problem."""
    found: set[str] = set()
    problems: list[Problem] = []
    for current, dirs, names in os.walk(root, followlinks=False):
        here = Path(current)
        for name in sorted(dirs):
            if (here / name).is_symlink():
                rel = (here / name).relative_to(root).as_posix()
                problems.append(Problem("symlink_in_bundle", rel))
        dirs[:] = sorted(d for d in dirs if not (here / d).is_symlink())
        for name in sorted(names):
            path = here / name
            rel = path.relative_to(root).as_posix()
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                problems.append(Problem("symlink_in_bundle", rel))
            elif not stat.S_ISREG(mode):
                problems.append(Problem("not_a_plain_file", rel))
            else:
                found.add(rel)
    return found, problems


def _trusted_manifest(
    root: Path, keys: Sequence[Path], cosign: str, report: Report
) -> dict[str, tuple[str, int]]:
    """The bundle root, cosign, the signature, then the manifest's shape: in that order."""
    if not keys:
        raise Refused(Problem("key_required", detail=f"--key or {KEY_ENV}"))
    try:
        mode = root.lstat().st_mode
    except FileNotFoundError as error:
        raise Refused(Problem("bundle_not_found", str(root))) from error
    if stat.S_ISLNK(mode) or not stat.S_ISDIR(mode):
        raise Refused(Problem("bundle_not_a_directory", str(root)))
    raw = _manifest_bytes(root)
    report.cosign = cosign_identity(cosign)
    report.key = _check_signature(root, keys, report.cosign["path"], raw)
    data, listed = _read_manifest(raw)
    report.version = str(data["version"]) if data.get("version") is not None else None
    return listed


def verify(root: Path, keys: Sequence[Path], cosign: str = "cosign") -> Report:
    """Check the bundle at `root` against `keys`. Reads only; never writes or copies."""
    report = Report(bundle=str(root))
    try:
        listed = _trusted_manifest(root, keys, cosign, report)
    except Refused as refused:
        report.problems.append(refused.problem)
        return report
    present, problems = _walk(root)
    report.problems.extend(problems)
    for path in sorted(present - set(listed) - OWN_FILES):
        report.problems.append(Problem("file_not_listed", path))
    for path, (digest, size) in sorted(listed.items()):
        target = root / path
        if path not in present:
            report.problems.append(Problem("file_missing", path))
            continue
        actual = target.lstat().st_size
        if actual != size:
            report.problems.append(Problem("file_size_differs", path, f"{actual} != {size}"))
            continue
        if sha256_of(target) != digest:
            report.problems.append(Problem("file_sha256_differs", path))
            continue
        report.files += 1
        report.bytes += size
    return report


def _keys(given: Sequence[str] | None) -> list[Path]:
    if given:
        return [Path(k) for k in given]
    env = os.environ.get(KEY_ENV, "").strip()
    return [Path(env)] if env else []


def main(argv: Sequence[str] | None = None) -> int:
    """`supportx-install verify --bundle DIR --key KEY [--key KEY] [--json]`."""
    parser = argparse.ArgumentParser(prog="supportx-install")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("verify", help="Check an offline bundle's signature and files")
    check.add_argument("--bundle", required=True, type=Path)
    check.add_argument(
        "--key",
        action="append",
        help=f"cosign public key (repeat during a key rotation; or {KEY_ENV})",
    )
    check.add_argument("--cosign", default=os.environ.get(COSIGN_ENV, "cosign"))
    check.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)
    report = verify(args.bundle, _keys(args.key), args.cosign)
    if args.json:
        sys.stdout.write(json.dumps(report.as_json(), indent=2) + "\n")
    else:
        for problem in report.problems:
            sys.stdout.write(problem.line() + "\n")
        if report.ok:
            sys.stdout.write(
                f"verified: {report.files} files, {report.bytes} bytes, signed with {report.key}\n"
            )
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
