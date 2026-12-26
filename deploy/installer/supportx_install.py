#!/usr/bin/env python3
"""supportx-install, the SupportX installer (WP-014c, D-038): `verify`, `init`, `up` and more.

`support-bundle` (what to send Extravis when something is wrong) lives in support_bundle.py.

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

**`signatures` (WP-014c S3):** the ClamAV signature databases are not in the bundle, because
their terms don't clearly allow redistribution (item 80). The customer fetches them on a
connected machine with ClamAV's own freshclam, carries the folder in, and runs
`supportx-install signatures --dir DIR`. Each file must pass ClamAV's own signature check
(`sigtool --info` reports "Verification OK.", run by the ClamAV pod's image, so the host needs
no ClamAV), because customer files have no checksum of ours to pin. Every file is checked
before any is put in place: one refused file loads none.
"""

from __future__ import annotations  # runs on the host's python3, 3.9 too (lane B's rehearsal)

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
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

# The installer's other commands, beside this file (the bundle's installer/ folder).
sys.path.insert(0, str(Path(__file__).resolve().parent))
import install_cluster
import install_licence
import install_trust
import support_bundle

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
CLAMAV_DIR = "/var/lib/clamav"  # the release's ClamAV volume (deploy/scripts/clamav-signatures.sh)
CLAMAV_CONTAINER = "freshclam"
CLAMAV_SELECTOR = "app.kubernetes.io/component=clamav"
SIGNATURE_DATABASES = ("main", "daily", "bytecode")
REQUIRED_DATABASES = frozenset({"main", "daily"})
KUBECTL_TIMEOUT = 300  # seconds: a daily.cvd copy is tens of MB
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


Run = Callable[[Sequence[str]], tuple[int, str]]


def _runner(timeout: int = KUBECTL_TIMEOUT) -> Run:
    """Run a command by path, never through a shell; (exit code, output)."""

    def run(command: Sequence[str]) -> tuple[int, str]:
        done = subprocess.run(  # noqa: S603 - kubectl by path, the arguments are ours
            list(command), capture_output=True, text=True, timeout=timeout, check=False
        )
        return done.returncode, done.stdout + done.stderr

    return run


@dataclass(frozen=True)
class SignatureFile:
    """One database, as ClamAV's own check reported it."""

    name: str
    version: str
    built: str


def _signature_files(folder: Path) -> tuple[list[Path], list[str]]:
    """The databases in `folder` (`.cvd`, or `.cld` as freshclam keeps them), and what's wrong."""
    found: list[Path] = []
    problems: list[str] = []
    for name in SIGNATURE_DATABASES:
        candidates = [folder / f"{name}.cvd", folder / f"{name}.cld"]
        present = [c for c in candidates if c.exists() or c.is_symlink()]
        if len(present) > 1:
            problems.append(f"{name}: both {name}.cvd and {name}.cld; keep one")
        elif present and not _plain_file(present[0]):
            problems.append(f"{present[0].name}: not a plain file")
        elif present:
            found.append(present[0])
        elif name in REQUIRED_DATABASES:
            problems.append(f"{name}.cvd: missing")
    return found, problems


def _sigtool_report(name: str, output: str) -> SignatureFile | None:
    """`sigtool --info`'s fields, or None unless ClamAV verified the signature."""
    if "Verification OK" not in output:
        return None
    fields = dict(
        line.split(":", 1) for line in output.splitlines() if ":" in line and not line[0].isspace()
    )
    return SignatureFile(
        name, fields.get("Version", "?").strip(), fields.get("Build time", "?").strip()
    )


def _clamav_pods(run: Run, kubectl: str, namespace: str) -> list[tuple[str, bool]]:
    """Every ClamAV pod that can take files, with whether clamd is Ready.

    HA runs two, each with its own signatures volume (lane B). A pod can take files when its
    freshclam container is running (it holds the writable volume): decided by that container's
    own state, never the pod phase, which reads Running for a crash-looping pod too (lane B).
    clamd need not be Ready: on a first offline install it waits for these very files
    (airgap run 48452632938).
    """
    template = (
        '{range .items[*]}{.metadata.name}{" "}'
        '{.status.conditions[?(@.type=="Ready")].status}{" "}'
        f'{{.status.containerStatuses[?(@.name=="{CLAMAV_CONTAINER}")].state.running.startedAt}}'
        '{"\\n"}{end}'
    )
    command = [kubectl, "-n", namespace, "get", "pods", "-l", CLAMAV_SELECTOR, "-o",
               f"jsonpath={template}"]  # fmt: skip
    code, output = run(command)
    if code != 0:
        return []
    pods = []
    for line in output.splitlines():
        name, ready, started = ([*line.split(), "", "", ""])[:3]
        if name and started:
            pods.append((name, ready == "True"))
    return pods


def _copy_and_check(
    run: Run, kubectl: str, namespace: str, pod: str, files: list[Path]
) -> tuple[list[tuple[str, SignatureFile]], list[str]]:
    """Each file copied beside the live ones and checked there by sigtool; what's wrong."""
    exec_ = [kubectl, "-n", namespace, "exec", pod, "-c", CLAMAV_CONTAINER, "--"]
    checked: list[tuple[str, SignatureFile]] = []
    problems: list[str] = []
    for file in files:
        incoming = f"{CLAMAV_DIR}/.incoming-{file.name}"
        code, output = run([kubectl, "-n", namespace, "cp", str(file), f"{pod}:{incoming}",
                            "-c", CLAMAV_CONTAINER])  # fmt: skip
        if code != 0:
            problems.append(f"{file.name}: could not copy into the ClamAV pod ({output.strip()})")
            continue
        code, output = run([*exec_, "sigtool", "--info", incoming])
        report = _sigtool_report(file.name, output) if code == 0 else None
        if report is None:
            problems.append(f"refused: {file.name}: ClamAV's signature check failed")
        checked.append((incoming, report or SignatureFile(file.name, "?", "?")))
    return checked, problems


def _counterpart(name: str) -> str:
    """The same database in the other form: clamd refuses both daily.cvd and daily.cld (lane B)."""
    stem, _, suffix = name.rpartition(".")
    return f"{stem}.{'cld' if suffix == 'cvd' else 'cvd'}"


def _swap(run: Run, exec_: list[str], checked: list[tuple[str, SignatureFile]]) -> list[str]:
    """Move the checked files in; anything failing puts the previous set back, never a mix.

    Each live file, and its other form (`.cvd`/`.cld`), is kept aside first; if any keeping
    fails, nothing is moved at all (lane B: a failed backup then a failed move lost `main`).
    """
    names = [r.name for _, r in checked] + [_counterpart(r.name) for _, r in checked]
    kept: list[str] = []
    for name in names:
        live = f"{CLAMAV_DIR}/{name}"
        code, output = run(
            [*exec_, "sh", "-c", f'[ ! -e "{live}" ] || mv -f "{live}" "{live}.previous"']
        )
        if code != 0:
            _restore(run, exec_, kept, checked)
            aside = f"{name}: could not set the current file aside ({output.strip()})"
            return [f"{aside}; nothing was changed"]
        kept.append(live)
    for incoming, report in checked:
        code, output = run([*exec_, "mv", "-f", incoming, f"{CLAMAV_DIR}/{report.name}"])
        if code != 0:
            _restore(run, exec_, kept, checked)
            return [
                f"{report.name}: could not put in place ({output.strip()})",
                "the previous signatures were put back",
            ]
    for live in kept:
        run([*exec_, "rm", "-f", f"{live}.previous"])
    return []


def _restore(
    run: Run, exec_: list[str], kept: list[str], checked: list[tuple[str, SignatureFile]]
) -> None:
    """Back to the files as they were: each kept file returns; new ones and incoming copies go."""
    for _, report in checked:
        run([*exec_, "rm", "-f", f"{CLAMAV_DIR}/{report.name}"])
    for live in kept:
        run([*exec_, "sh", "-c", f'[ ! -e "{live}.previous" ] || mv -f "{live}.previous" "{live}"'])
    for incoming, _ in checked:
        run([*exec_, "rm", "-f", incoming])


def load_signatures(
    folder: Path, namespace: str, kubectl: str = "kubectl", run: Run | None = None
) -> tuple[list[SignatureFile], list[str]]:
    """Check each database with ClamAV's own signature check in the ClamAV pods, then load them.

    Lane B's review: running pods (clamd may still wait for its first files); `kubectl cp` needs
    tar in the image; the files go to the
    signatures volume (`/var/lib/clamav`, the StatefulSet's PVC, so they survive a restart).
    Two phases, so HA's pods never end up on different sets by a problem we could see first:
    every pod gets its copies and sigtool's check before any pod swaps, and any problem there
    removes the copies from every pod and loads nothing. Then each pod swaps; a swap failing
    puts that pod's previous files back, and the result names the pods that did load (with
    problems, so the command exits non-zero). Returns what was loaded and the problems.
    """
    run = run or _runner()
    files, problems = _signature_files(folder)
    if problems:
        return [], problems
    pods = [name for name, _ in _clamav_pods(run, kubectl, namespace)]
    if not pods:
        return [], [f"no running ClamAV pod in namespace {namespace} (is clamav.enabled on?)"]
    staged, problems = _stage(run, kubectl, namespace, pods, files)
    if problems:
        return [], problems
    return _swap_all(run, staged)


Staged = list[tuple[str, list[str], list[tuple[str, SignatureFile]]]]
NOTHING_LOADED = "nothing was loaded on any pod"


def _clean(run: Run, entries: Staged) -> None:
    """The incoming copies off each of these pods."""
    for _, exec_, checked in entries:
        for incoming, _ in checked:
            run([*exec_, "rm", "-f", incoming])


def _stage(
    run: Run, kubectl: str, namespace: str, pods: list[str], files: list[Path]
) -> tuple[Staged, list[str]]:
    """Every pod's copies, each checked by sigtool; any problem cleans every pod (lane B, HA)."""
    staged: Staged = []
    for pod in pods:
        exec_ = [kubectl, "-n", namespace, "exec", pod, "-c", CLAMAV_CONTAINER, "--"]
        if run([*exec_, "tar", "--version"])[0] != 0:
            _clean(run, staged)
            return [], [
                f"{pod}: the ClamAV image has no tar, which kubectl cp needs",
                NOTHING_LOADED,
            ]
        checked, problems = _copy_and_check(run, kubectl, namespace, pod, files)
        staged.append((pod, exec_, checked))
        if problems:
            _clean(run, staged)
            return [], [*(f"{pod}: {problem}" for problem in problems), NOTHING_LOADED]
    return staged, []


def _swap_all(run: Run, staged: Staged) -> tuple[list[SignatureFile], list[str]]:
    """Each pod swaps in turn; one failing says which pods loaded (the command then fails)."""
    done: list[str] = []
    for at, (pod, exec_, checked) in enumerate(staged):
        problems = _swap(run, exec_, checked)
        if not problems:
            done.append(pod)
            continue
        rest = staged[at + 1 :]
        _clean(run, rest)
        said = [f"{pod}: {problem}" for problem in problems]
        said.append(f"loaded on: {', '.join(done)}" if done else NOTHING_LOADED)
        if rest:
            said.append(f"not loaded on: {', '.join(p for p, _, _ in rest)}")
        if done:
            said.append("the pods now hold different signatures: run this again once fixed")
        return ([r for _, r in checked] if done else []), said
    return [r for _, r in staged[0][2]], []


def reload_clamd(namespace: str, kubectl: str = "kubectl", run: Run | None = None) -> str:
    """Ask clamd to load the new databases now (otherwise its SelfCheck does within 10 minutes).

    A pod whose clamd is not Ready yet is waiting for its first signatures: it starts clamd on
    them by itself, so that is said, never "not confirmed" (lane B: a first load is no failure).
    """
    run = run or _runner()
    later = "it picks the files up within 10 minutes (SelfCheck)"
    pods = _clamav_pods(run, kubectl, namespace)
    if not pods:
        return f"clamd: no running pod to reload; {later}"
    reload = ["clamdscan", "--config-file=/etc/clamav-sx/clamdscan.conf", "--reload"]
    said = []
    for pod, ready in pods:
        if not ready:
            said.append(f"{pod}: clamd starts with the new files")
            continue
        command = [kubectl, "-n", namespace, "exec", pod, "-c", CLAMAV_CONTAINER, "--", *reload]
        code, output = run(command)
        said.append(f"{pod}: reloaded" if code == 0 else f"{pod}: not confirmed ({output.strip()})")
    if len(pods) == 1 and not said[0].endswith(")"):
        return "clamd: " + said[0].split(": ", 1)[1]
    failed = any(x.endswith(")") for x in said)
    return "clamd: " + "; ".join(said) + (f"; {later}" if failed else "")


def _keys(given: Sequence[str] | None) -> list[Path]:
    if given:
        return [Path(k) for k in given]
    env = os.environ.get(KEY_ENV, "").strip()
    return [Path(env)] if env else []


def _signatures(args: argparse.Namespace) -> int:
    """`supportx-install signatures`: load ClamAV databases, then reload clamd."""
    loaded, problems = load_signatures(args.dir, args.namespace, args.kubectl)
    for issue in problems:
        sys.stdout.write(f"{issue}\n")
    for item in loaded:
        sys.stdout.write(f"loaded: {item.name} version {item.version}, built {item.built}\n")
    if loaded:
        sys.stdout.write(reload_clamd(args.namespace, args.kubectl) + "\n")
    return 1 if problems else 0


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
    install_cluster.register(commands)
    install_licence.register(commands)
    install_trust.register(commands)
    sigs = commands.add_parser(
        "signatures", help="Load ClamAV signature databases fetched on a connected machine"
    )
    sigs.add_argument("--dir", required=True, type=Path)
    sigs.add_argument("--namespace", default="supportx")
    sigs.add_argument("--kubectl", default="kubectl")
    support_bundle.register(commands)
    args = parser.parse_args(argv)
    if args.command in {"init", "up"}:
        return install_cluster.run_command(args)
    if args.command in install_licence.COMMANDS:
        return install_licence.run_command(args)
    if args.command == "trust":
        return install_trust.run_command(args)
    if args.command == "support-bundle":
        return support_bundle.run(args)
    if args.command == "signatures":
        return _signatures(args)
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
