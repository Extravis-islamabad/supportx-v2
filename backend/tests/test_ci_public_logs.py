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


def _run_filter(lines: list[str], *flags: str) -> list[str]:
    return subprocess.run(  # noqa: S603 - the repo's own script, fixed arguments
        ["/bin/bash", str(ROOT / FILTER), *flags],
        input="\n".join(lines),
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()


# Credentials in made-up shapes (none was ever issued), as they could appear in a service log.
LEAKY = [
    "[warning ] GET /api/v1/auth/callback?code=4f1c.9a2e.77&state=Zk3q&session_state=x 302",
    "[error   ] postgresql://supportx_migrator:ci-migrator-4242@127.0.0.1:5432/supportx",
    "[error   ] upstream said Authorization: Bearer abcDEF123.ghi-456_jkl",
    # Built at run time: no token-shaped literal in the repository for gitleaks to find.
    "[warning ] token="
    + ".".join(["eyJ" + "hbGciOiJSUzI1NiJ9", "eyJ" + "zdWIiOiJ4eXoxMjMifQ", "x"]),
    '[error   ] {"client_secret": "not-a-real-secret-123", "level": "error"}',
    "[warning ] SUPPORTX_TEST_MIGRATOR_PASSWORD: ci-migrator-4242",
    "[warning ] api_key=sxk_live_0000 code=abc123 state=xyz",
]
SECRET_PARTS = [
    "4f1c.9a2e.77",
    "Zk3q",
    "ci-migrator-4242",
    "abcDEF123",
    "eyJhbGciOiJSUzI1NiJ9",
    "not-a-real-secret-123",
    "sxk_live_0000",
    "abc123",
]


def test_no_credential_survives_the_filter() -> None:
    """Lane C's review of #879: both modes redact before anything is printed or uploaded."""
    for flags in ((), ("--redact",)):
        shown = "\n".join(_run_filter(LEAKY, *flags))
        assert shown.count("\n") == len(LEAKY) - 1  # every line kept, only redacted
        for part in SECRET_PARTS:
            assert part not in shown, (flags, part)


def test_redaction_keeps_what_diagnoses() -> None:
    kept = _run_filter(
        ['[warning ] mfa_not_used_refusal amr=["otp"] acr=1 status_code=302 exit_code=1'],
        "--redact",
    )
    assert kept == ['[warning ] mfa_not_used_refusal amr=["otp"] acr=1 status_code=302 exit_code=1']


RUN_PASSWORD = re.compile(r"ci-(admin|app|migrator|relay)-\$\{\{ github\.run_id \}\}")


def test_each_job_with_run_passwords_masks_them_first() -> None:
    """Lane C: the per-run throwaway passwords are masked before any step that runs a script."""
    import yaml  # noqa: PLC0415 - only this test needs it

    for path in FILES:
        if "actions" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        jobs = yaml.safe_load(text).get("jobs", {})
        for name, job in jobs.items():
            if not RUN_PASSWORD.search(yaml.safe_dump(job, width=1000)):
                continue
            scripts = [step for step in job["steps"] if "run" in step]  # checkout prints none
            first = scripts[0]
            assert first.get("name") == "Mask this run's throwaway passwords", f"{path.name}:{name}"
            assert "::add-mask::" in first["run"]


def test_a_traceback_names_its_type_and_frame_never_its_text(tmp_path: Path) -> None:
    """PLAT-flake-1: a worker_failed's first line said nothing; each exception in a traceback now
    adds its type and the frame it was raised in, without its message or its source line."""
    log = tmp_path / "relay.log"
    relay = "/home/runner/work/x/backend/workers/outbox_relay/relay.py"
    SHUTDOWN = "asyncpg.exceptions.AdminShutdownError"  # noqa: N806 - a constant of this test
    pool = "/x/.venv/lib/python3.12/site-packages/asyncpg/pool.py"
    lines = [
        "2026 [error    ] worker_failed  [workers.runtime]",
        "Traceback (most recent call last):",
        f'  File "{relay}", line 204, in _loop',
        "    raise ConnectionResetError  # LISTEN connection lost",
        "ConnectionResetError",
        "",
        "During handling of the above exception, another exception occurred:",
        "",
        "Traceback (most recent call last):",
        f'  File "{pool}", line 99, in close',
        "    note = 'tenant 42 said a-private-thing'",
        f"{SHUTDOWN}: terminating a-private-thing",
    ]
    log.write_text("\n".join(lines) + "\n")
    shown = subprocess.run(  # noqa: S603 - the repo's own script, fixed arguments
        ["/bin/bash", str(ROOT / FILTER), str(log)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert [line for line in shown if line.startswith("traceback:")] == [
        "traceback: ConnectionResetError at workers/outbox_relay/relay.py:204 in _loop",
        f"traceback: {SHUTDOWN} at site-packages/asyncpg/pool.py:99 in close",
    ]
    assert "a-private-thing" not in "\n".join(shown)
