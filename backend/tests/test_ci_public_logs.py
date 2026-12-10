"""Public job logs (the repository is public, the coordinator 2026-12-11).

A failure step never prints Keycloak's log (it can echo client secrets and the test passwords)
and never a service log whole: every `logs` or `.log` tail goes through
`deploy/scripts/ci-log-lines.sh` (warnings and errors only) or a keyword `grep`.
"""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = sorted([*ROOT.glob(".github/workflows/*.yml"), *ROOT.glob(".github/actions/*/action.yml")])
FILTER = "deploy/scripts/ci-log-lines.sh"
GUARD = '[ "$name" = keycloak ] ||'  # a restarted container's log, never Keycloak's


def _commands() -> list[tuple[str, int, str]]:
    """Every non-comment line of every workflow, continuation lines joined to the command."""
    found: list[tuple[str, int, str]] = []
    for path in FILES:
        pending, start = "", 0
        for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            line = raw.strip()
            if line.startswith("#") or not line:
                continue
            if not pending:
                start = number
            if line.endswith("\\"):
                pending += line[:-1] + " "
                continue
            if line.endswith("|"):  # a pipe continued on the next line
                pending += line + " "
                continue
            found.append((path.name, start, pending + line))
            pending = ""
    return found


LOGS = re.compile(r"\b(kubectl|docker)\b.*\blogs\b|\bcompose\b.*\blogs\b")
TAIL = re.compile(r"\btail\b[^|]*\.log\b")


def test_no_workflow_prints_keycloaks_log() -> None:
    for name, line, command in _commands():
        if LOGS.search(command):
            assert "keycloak" not in command.replace(GUARD, "").lower(), f"{name}:{line}"


def test_a_keycloak_deployment_never_feeds_a_log_loop() -> None:
    for path in FILES:
        text = path.read_text(encoding="utf-8")
        for loop in re.finditer(r"for \w+ in ([^;]+); do\n([^\n]*\n){0,2}", text):
            if LOGS.search(loop.group(0)):
                assert "keycloak" not in loop.group(1), f"{path.name}: {loop.group(1)}"


def test_every_service_log_is_filtered() -> None:
    for name, line, command in _commands():
        if LOGS.search(command) or TAIL.search(command):
            assert FILTER in command or "| grep" in command, f"{name}:{line}: {command[:120]}"


def test_the_filter_keeps_warnings_and_errors_only() -> None:
    lines = [
        "2026 [info     ] signed_in",
        "2026 [warning  ] slow_query",
        '{"level":"error","msg":"x"}',
        "KC_BOOTSTRAP_ADMIN_PASSWORD=not-a-real-one",
        "Traceback (most recent call last):",
    ]
    kept = subprocess.run(  # noqa: S603 - the repo's own script, fixed arguments
        ["/bin/bash", str(ROOT / FILTER)],
        input="\n".join(lines),
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert kept == [
        "2026 [warning  ] slow_query",
        '{"level":"error","msg":"x"}',
        "Traceback (most recent call last):",
    ]
