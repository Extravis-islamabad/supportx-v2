# The installer's modules sit beside supportx_install.py (no package); a step's ok is a plain
# positional flag (answer.add(name, ok, detail)); BundleChanged carries its file's name.
# ruff: noqa: INP001, FBT003
"""What `init`, `up` and the licence commands share (WP-014c; POC, Haider 12-11).

Standard library only: the installer runs on the customer's host with its own python3. Every
outside tool (k3s, kubectl, helm, openssl) is called by path, never through a shell. A command
answers in steps: each has a name, ok or not, and one plain line; `--json` prints them as one
object. Exit status, the same for every command: 0 done, 1 a step failed (it is named), 2 refused
before anything was changed (bad flags, not root, a failed pre-flight).
"""

from __future__ import annotations  # runs on the host's python3, 3.9 too (lane B's rehearsal)

import json
import os
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

OK, FAILED, REFUSED = 0, 1, 2
STATE = Path(os.environ.get("SUPPORTX_INSTALL_STATE", "/etc/supportx/install.json"))
KUBECONFIG = "/etc/rancher/k3s/k3s.yaml"
NAMESPACE = "supportx"
RELEASE = "supportx"

# (exit code, stdout + stderr). `stdin` feeds the command (a licence file, never a secret value
# on a command line, where `ps` would show it).
Run = Callable[..., tuple[int, str]]


def runner(timeout: int = 2700) -> Run:  # above helm's own --timeout 30m, so helm reports first
    """Run a command by path (no shell); kubectl and helm find k3s's kubeconfig."""

    def run(command: Sequence[str], *, stdin: bytes | None = None) -> tuple[int, str]:
        env = {**os.environ, "KUBECONFIG": os.environ.get("KUBECONFIG", KUBECONFIG)}
        try:
            done = subprocess.run(  # noqa: S603 - our own arguments, by path
                list(command), input=stdin, capture_output=True, timeout=timeout,
                check=False, env=env,
            )  # fmt: skip
        except FileNotFoundError:
            return 127, f"{command[0]}: not found"
        except subprocess.TimeoutExpired:
            return 124, f"{command[0]}: no answer in {timeout} s"
        out = done.stdout.decode("utf-8", "replace") + done.stderr.decode("utf-8", "replace")
        return done.returncode, out

    return run


@dataclass
class Step:
    """One thing a command did (or refused), in one plain line."""

    name: str
    ok: bool
    detail: str


@dataclass
class Answer:
    """A command's result: its steps, and the commands to run next."""

    command: str
    steps: list[Step] = field(default_factory=list)
    next: list[str] = field(default_factory=list)
    refused: bool = False
    # The first admin's one-time password: printed once, to this terminal only (never logged).
    secret: str | None = None

    @property
    def ok(self) -> bool:  # noqa: D102
        return not self.refused and all(step.ok for step in self.steps)

    def add(self, name: str, ok: bool, detail: str) -> bool:  # noqa: FBT001 - a step's outcome
        """Record a step; returns `ok`, so a caller can stop at the first failure."""
        self.steps.append(Step(name, ok, detail))
        return ok

    def refuse(self, name: str, detail: str) -> Answer:
        """Refused before any change (exit 2)."""
        self.refused = True
        self.steps.append(Step(name, False, detail))
        return self

    def exit_code(self) -> int:  # noqa: D102
        return REFUSED if self.refused else (OK if self.ok else FAILED)

    def print(self, as_json: bool) -> int:  # noqa: FBT001 - the --json flag
        """Print the steps (or one JSON object) and the next commands; the exit status."""
        if as_json:
            body = {"command": self.command, "ok": self.ok, "refused": self.refused,
                    "steps": [asdict(s) for s in self.steps], "next": self.next}  # fmt: skip
            if self.secret:
                body["one_time_password"] = self.secret
            sys.stdout.write(json.dumps(body, sort_keys=True) + "\n")
            return self.exit_code()
        for step in self.steps:
            sys.stdout.write(f"{'ok  ' if step.ok else 'FAIL'} {step.name}: {step.detail}\n")
        if self.secret:
            sys.stdout.write(
                "\nOne-time password for the administrator (shown once; changed at first"
                f" sign-in):\n  {self.secret}\n"
            )
        if self.next and self.ok:
            sys.stdout.write("\nNext:\n")
            for line in self.next:
                sys.stdout.write(f"  {line}\n")
        return self.exit_code()


def last_line(output: str, limit: int = 300) -> str:
    """A tool's last non-empty line, cut short: enough to name a failure, never a whole log."""
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return (lines[-1] if lines else "(no output)")[:limit]


def read_state(path: Path | None = None) -> dict[str, object] | None:
    """What `init` recorded (host, mode, bundle, version), or None before `init`."""
    try:
        found = json.loads((path or STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def write_state(state: dict[str, object], path: Path | None = None) -> None:
    """Write the state file (0600, root's), atomically."""
    path = path or STATE
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = path.with_suffix(".tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(state, indent=2, sort_keys=True) + "\n")
    temp.replace(path)
