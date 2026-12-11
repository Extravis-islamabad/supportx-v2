# ruff: noqa: INP001 - the installer's own module, beside supportx_install.py (run by path)
"""`supportx-install support-bundle`: logs and versions for remote help, never a secret.

What an operator sends Extravis when something is wrong (POC runbook). Standard library only, as
the rest of the installer. The CLI was agreed with lane B (2026-12-11):

    supportx-install support-bundle --out FILE.tar.gz [--namespace supportx]
                                    [--kubectl kubectl] [--since 24h] [--json]

Exit codes, the same meanings as the installer's other commands:
- 0: written, everything collected;
- 1: written, but some collectors failed (each named in index.json and on stdout);
- 2: refused, nothing written (bad flags, the output exists or isn't writable, kubectl missing,
  or the namespace can't be read).

**Collected**, all as text and every line through one redactor (the rules of
deploy/scripts/ci-log-lines.sh): the tool's own index, kubectl's and the nodes' versions, the
namespace's pods, deployments, statefulsets, jobs and PVCs (`get -o wide`), its events (plain
`get`, since an event can quote an environment value), each container's state by jsonpath
fields, and each container's log since `--since` (at most 2,000 lines each).

**Never collected:** Secrets, ConfigMaps, any `-o yaml` (environment values could hold secrets),
or Keycloak's logs (it can echo client secrets and passwords).
"""

from __future__ import annotations

import io
import json
import os
import re
import sys
import tarfile
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import argparse

Run = Callable[[Sequence[str]], tuple[int, str]]

VERSION = 1
MAX_SINCE_HOURS = 168
LOG_TAIL = 2000
LINE_MAX = 2000
SINCE = re.compile(r"^([1-9][0-9]{0,5})([hm])$")
KEYCLOAK = "keycloak"
OK, PARTIAL, REFUSED = 0, 1, 2

# The ci-log-lines.sh rules, one for one (lane C's review of #879), in Python's re.
# A pattern of secret NAMES (the redactor's), never a secret itself.
_SECRET_NAME = (
    r"(?:[A-Za-z0-9_]*(?:password|passwd|secret|token|api[_-]?key|credential)[A-Za-z0-9_]*"  # noqa: S105 - a pattern
    r"|code|auth_code|state)"
)
REDACTIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(\b[a-z][a-z0-9+.-]*://)[^/\s@\"']+@", re.IGNORECASE), r"\1<redacted>@"),
    (re.compile(r"\?[^\s\"'<>]*"), "?<redacted>"),
    (re.compile(r"\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]+", re.IGNORECASE), r"\1 <redacted>"),
    (
        re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}(?:\.[A-Za-z0-9_-]*)?"),
        "<redacted-jwt>",
    ),
    (
        re.compile(rf"(\b{_SECRET_NAME}\b[\"']?\s*[=:]\s*[\"']?)[^\s\"'&,;}}]+", re.IGNORECASE),
        r"\1<redacted>",
    ),
)


def redact(text: str) -> str:
    """Every line cut to LINE_MAX characters and redacted."""
    out = []
    for line in text.splitlines():
        line = line[:LINE_MAX]  # noqa: PLW2901 - the cut line is the one kept
        for pattern, replacement in REDACTIONS:
            line = pattern.sub(replacement, line)  # noqa: PLW2901 - each rule in turn
        out.append(line)
    return "\n".join(out) + ("\n" if out else "")


def parse_since(raw: str) -> str | None:
    """`<n>h` or `<n>m`, at most a week; None when refused."""
    found = SINCE.match(raw)
    if found is None:
        return None
    number, unit = int(found.group(1)), found.group(2)
    hours = number if unit == "h" else number / 60
    return raw if hours <= MAX_SINCE_HOURS else None


@dataclass
class Collected:
    """What went into the bundle, and what could not be read."""

    files: dict[str, str] = field(default_factory=dict)
    failed: dict[str, str] = field(default_factory=dict)

    def add(self, name: str, code: int, output: str) -> None:
        """A collector's output kept (redacted), or its failure recorded with its last line."""
        if code == 0:
            self.files[name] = redact(output)
        else:
            lines = redact(output).strip().splitlines()
            self.failed[name] = lines[-1] if lines else f"exit {code}"  # its last word, redacted


_PODS = (
    "jsonpath={range .items[*]}{.metadata.name}{'\\t'}"
    "{.metadata.labels.app\\.kubernetes\\.io/component}{'\\t'}"
    "{range .spec.containers[*]}{.name}{' '}{end}{'\\n'}{end}"
)
_STATES = (
    "jsonpath={range .items[*]}{.metadata.name}{':'}{range .status.containerStatuses[*]}"
    " {.name} ready={.ready} restarts={.restartCount} waiting={.state.waiting.reason}"
    " last={.lastState.terminated.reason}{end}{'\\n'}{end}"
)


def _pods(run: Run, kubectl: str, namespace: str) -> tuple[int, list[tuple[str, str, list[str]]]]:
    code, out = run([kubectl, "-n", namespace, "get", "pods", "-o", _PODS])
    if code != 0:
        return code, []
    pods = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and parts[0]:  # noqa: PLR2004 - name, component, containers
            pods.append((parts[0], parts[1], parts[2].split()))
    return 0, pods


def collect(run: Run, kubectl: str, namespace: str, since: str) -> Collected | None:
    """Everything the bundle holds; None when the namespace can't be read at all."""
    code, pods = _pods(run, kubectl, namespace)
    if code != 0:
        return None
    got = Collected()
    got.add("versions/kubectl.txt", *run([kubectl, "version"]))
    got.add("versions/nodes.txt", *run([kubectl, "get", "nodes", "-o", "wide"]))
    for kind in ("pods", "deployments", "statefulsets", "jobs", "pvc"):
        got.add(f"cluster/{kind}.txt", *run([kubectl, "-n", namespace, "get", kind, "-o", "wide"]))
    got.add("cluster/events.txt", *run([kubectl, "-n", namespace, "get", "events"]))
    got.add(
        "cluster/container-states.txt",
        *run([kubectl, "-n", namespace, "get", "pods", "-o", _STATES]),
    )
    for pod, component, containers in pods:
        if KEYCLOAK in component or KEYCLOAK in pod:
            continue  # never Keycloak's log
        for container in containers:
            got.add(
                f"logs/{pod}/{container}.log",
                *run([
                    kubectl, "-n", namespace, "logs", pod, "-c", container,
                    f"--since={since}", f"--tail={LOG_TAIL}",
                ]),
            )  # fmt: skip
    return got


def _index(got: Collected, args: argparse.Namespace, stamp: str) -> str:
    return json.dumps(
        {
            "format": VERSION,
            "created_at": stamp,
            "namespace": args.namespace,
            "since": args.since,
            "files": sorted(got.files),
            "failed": got.failed,
        },
        indent=2,
    )


def write(out: Path, got: Collected, index: str, top: str) -> None:
    """The archive, 0600, through a temporary file in the same folder, then renamed."""
    fd, temp = tempfile.mkstemp(prefix=".support-", suffix=".tar.gz", dir=out.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as raw, tarfile.open(fileobj=raw, mode="w:gz") as tar:
            for name, text in [("index.json", index), *sorted(got.files.items())]:
                data = text.encode()
                info = tarfile.TarInfo(f"{top}/{name}")
                info.size, info.mode, info.mtime = len(data), 0o600, int(time.time())
                tar.addfile(info, io.BytesIO(data))
        Path(temp).replace(out)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def register(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Adds `support-bundle` to the installer's commands."""
    cmd = commands.add_parser("support-bundle", help="Collect logs and versions (no secrets)")
    cmd.add_argument("--out", required=True, type=Path)
    cmd.add_argument("--namespace", default="supportx")
    cmd.add_argument("--kubectl", default="kubectl", help="kubectl's path (one executable)")
    cmd.add_argument("--since", default="24h", help="<n>h or <n>m, at most 168h")
    cmd.add_argument("--json", action="store_true", help="print the index as JSON")


def _flags_refused(args: argparse.Namespace) -> str | None:
    """Why the flags are refused, before anything is read or written."""
    out: Path = args.out
    if parse_since(args.since) is None:
        return f"--since {args.since!r}: use <n>h or <n>m, at most {MAX_SINCE_HOURS}h"
    if not out.name.endswith(".tar.gz"):
        return f"--out {out}: the file name must end .tar.gz"
    if out.exists() or out.is_symlink():
        return f"--out {out}: already exists"
    if not out.parent.is_dir() or not os.access(out.parent, os.W_OK):
        return f"--out {out}: its folder isn't writable"
    return None


def run(args: argparse.Namespace, runner: Run | None = None) -> int:
    """0 written; 1 written with failed collectors; 2 refused, nothing written."""
    if (why := _flags_refused(args)) is not None:
        return _refuse(why)
    out: Path = args.out
    since = str(parse_since(args.since))
    if runner is None:
        from supportx_install import _runner  # noqa: PLC0415 - the installer's own runner

        runner = _runner()
    try:
        got = collect(runner, args.kubectl, args.namespace, since)
    except FileNotFoundError:
        return _refuse(f"kubectl not found: {args.kubectl}")
    if got is None:
        return _refuse(f"namespace {args.namespace} can't be read with {args.kubectl}")
    # timezone.utc, not datetime.UTC (3.11+): the installer runs on the host's Python 3.9 too.
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")  # noqa: UP017
    index = _index(got, args, stamp)
    write(out, got, index, f"supportx-support-{stamp}")
    if args.json:
        sys.stdout.write(index + "\n")
    else:
        sys.stdout.write(f"written: {out} ({len(got.files)} files)\n")
        for name, why in sorted(got.failed.items()):
            sys.stdout.write(f"not collected: {name}: {why}\n")
    return PARTIAL if got.failed else OK


def _refuse(why: str) -> int:
    sys.stdout.write(f"refused: {why}\n")
    return REFUSED
