"""Which heavy CI work a change needs, and whether a run did it (the required summary checks).

On PRs #673, #687, #688 and #689 (2026-12-01/02) the required checks were green while the
backend shards, Semgrep and every dependency-audit step had been skipped. Each PR got a push
and `gh pr ready` a few seconds apart; GitHub created the runs in the same second, the run
carrying the *push's* event payload (`pull_request.draft: true`) landed in the per-PR
concurrency group after the `ready_for_review` run and cancelled it, and the survivor took the
draft path ("fast set") from its stale payload: shards skipped, and `backend` passed because
it allowed skipped shards on `DRAFT == true` (CI runs 46691107982, 46823343396, 46830101056,
46832124888; Security runs 46691107941, 46823343610, 46830101166, 46832125832).

So the decisions here never use the event payload's draft flag or labels: the workflows read
the PR's live state from the API (`gh api repos/<repo>/pulls/<n>`) and pass it in. A draft may
still skip the heavy work (the fast set), but only while it is a draft *now*; once it is ready,
a run that skipped required work fails its summary check.

The path rules live only here; `.github/workflows/ci.yml` and `security.yml` call this file and
`tests/test_ci_required_jobs.py` imports it, so the regexes are never written twice.

Standard library only, so the workflows run it with the runner's own Python 3.12 without
installing the backend: `python3 backend/tooling/ci_required.py <command> ...`.
"""

import argparse
import re
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

# Never needs heavy work: documentation (as in .github/actions/changes).
LIGHT = re.compile(r"^(docs/|.*\.(md|mdx)$)")
# What the backend shards test: the backend, the dev stack it is tested against, the build and
# the CI files the shards use. The Helm chart, k3s/k3d files, other workflows, the frontend and
# the mobile app alone do not (option A, coordinator 2026-11-11).
BACKEND = re.compile(
    r"^(backend/|deploy/compose/|Makefile$|\.github/actions/|\.github/workflows/ci\.yml$"
    r"|\.pre-commit-config\.yaml$)"
)
# Security-relevant paths (Haider, 2026-12-02): sign-in and identity, the BFF, the core,
# migrations, deployment, CI itself, and the dependency manifests and lockfiles.
SECURITY = re.compile(
    r"^(backend/app/modules/identity_access/|backend/app/core/|backend/migrations/|deploy/"
    r"|\.github/|backend/pyproject\.toml$|backend/uv\.lock$|frontend/pnpm-lock\.yaml$"
    r"|mobile/pnpm-lock\.yaml$)"
    r"|(^|/)bff/|(^|/)package\.json$"
)
# What changes the deployment and its images (Cluster: images, k3d smoke, k3d HA smoke; CI's pdf
# image), so those run on a PR only when one of these changed (the CI-load fix, Haider
# 2026-12-03). Not only deploy/: a new dependency, an entrypoint or the licence core is exactly
# what breaks an image (lane B's review).
DEPLOYMENT = re.compile(
    r"^(deploy/|\.dockerignore$|Makefile$|licence-core/"
    r"|\.github/workflows/cluster\.yml$|\.github/actions/"
    r"|backend/pyproject\.toml$|backend/uv\.lock$|backend/app/main\.py$|backend/workers/"
    r"|frontend/pnpm-lock\.yaml$|frontend/pnpm-workspace\.yaml$)"
    r"|(^|/)[^/]*Dockerfile[^/]*$|^frontend/(.*/)?package\.json$"
)
# CI's `valkey failover` (the chart's Valkey and Sentinel scripts): the deployment, plus the
# backend code that talks to Valkey and keeps sessions in it.
VALKEY = re.compile(
    r"^(backend/app/core/valkey\.py$|backend/app/modules/identity_access/infra/store\.py$"
    r"|backend/app/modules/identity_access/service/session_keys\.py$|backend/tests/ha/"
    r"|\.github/workflows/ci\.yml$)"
)
# Sign-in, sessions and tenancy end to end (Stack smoke's core profile and e2e run on a PR only
# when one of these changed). The back end, the BFF, the Keycloak realm and tooling, and the
# front ends' and mobile app's sign-in and session code (lane B's review). The Sign-in journeys
# check (signin.yml) still runs on every non-docs PR and in the queue.
SIGN_IN = re.compile(
    r"^(backend/app/modules/identity_access/|backend/app/core/(recent_auth|tenancy|config)\.py$"
    r"|backend/tooling/keycloak[^/]*\.py$|deploy/helm/supportx/files/keycloak/"
    r"|deploy/helm/supportx/templates/keycloak[^/]*$|deploy/compose/|Makefile$"
    r"|\.github/workflows/stack-smoke\.yml$|\.github/workflows/signin\.yml$"
    r"|frontend/packages/api-client/src/(client|session)\.ts$"
    r"|frontend/packages/ui/src/(SessionGate|DevSignInPage|SignedInSessionsCard)\.tsx$"
    r"|frontend/packages/ui/src/(devSignIn\.ts$|reauth/)"
    r"|frontend/apps/(console|portal)/src/(App|main|router)\.tsx$"
    r"|frontend/e2e/tests/(login|sign-in-security|confirm-identity|sso)\.spec\.ts$"
    r"|mobile/src/(auth|session)\.ts$|mobile/app/signin\.tsx$|mobile/src/screens/SignInScreen\.tsx$)"
    r"|(^|/)bff/"
)

# The console and portal journeys end to end (D-206, Haider 2026-12-04, option C): Stack smoke's
# core profile and e2e also run on a ready PR that changes the front ends' or their shared
# packages' sources, or the e2e journeys themselves. Unit tests alone don't need them. Stack
# smoke stays a check that is not required, and the queue rule is unchanged. What decides the
# bundled code counts too (the coordinator, 12-22): a front end's or package's package.json
# (`sideEffects`, `exports`, a dependency; #1031's sideEffects change skipped the journeys), and
# the workspace's package.json, pnpm-workspace.yaml (its overrides) and lockfile, and each front
# end's or package's build-shaping files (vite.config.*, tsconfig*.json, an app's index.html).
# The queue runs no browser journeys (D-225), so without this they got none anywhere.
UI = re.compile(
    r"^frontend/(apps/(console|portal)/src/"
    r"|packages/(ui|api-client|realtime|forms|flow|charts)/src/|e2e/"
    r"|(apps|packages)/[^/]+/(package\.json|vite\.config\.[^/]+|tsconfig[^/]*\.json)$"
    r"|apps/[^/]+/index\.html$"
    r"|package\.json$|pnpm-workspace\.yaml$|pnpm-lock\.yaml$)"
)
UNIT_TEST = re.compile(r"\.test\.tsx?$")
# The tests that validate committed files under docs/, by the paths each one reads. Docs-only
# changes skip the backend shards, on a PR and in a docs-only queue group alike, so `backend
# paths` runs these itself: on a PR the ones its docs changes reach, everywhere else all of them
# (#707 merged a malformed progress-log entry and every later queue group failed on main).
# tests/test_ci_required_jobs.py fails when a top-level test reading docs/ is missing here.
DOCS_TESTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"^docs/(decisions/|progress-log/|lanes/|(DECISIONS|PROGRESS|LANES)\.md$)"),
        "tests/test_docs_entries.py",
    ),
    (re.compile(r"^docs/architecture/event-schemas\.json$"), "tests/test_event_schemas.py"),
    (
        re.compile(r"^docs/architecture/openapi-accepted-breaks\.json$"),
        "tests/test_openapi_diff.py",
    ),
    (re.compile(r"^docs/security/route-permissions\.md$"), "tests/test_route_permission_map.py"),
    (re.compile(r"^docs/api/keys\.md$"), "tests/test_gitleaks_rules.py"),
    (re.compile(r"^docs/brand/"), "tests/test_brand_assets.py"),
    (re.compile(r"^docs/dev-setup\.md$"), "tests/test_qa_wp035.py"),
    # D-215: the Nuitka pin must stay recorded by a decision, so a decision change reruns it.
    (re.compile(r"^docs/decisions/"), "tests/test_nuitka_pin.py"),
)


def docs_tests(paths: Sequence[str] | None) -> list[str]:
    """The docs-validating test files `paths` reach (None: unknown, which means all of them)."""
    if paths is None or len(paths) >= MAX_FILES:
        return sorted({test for _, test in DOCS_TESTS})
    return sorted({test for rule, test in DOCS_TESTS if any(rule.match(p) for p in paths)})


# The pull request files API lists at most 3000 files (the compare API 300): a change that big,
# or an unknown list, needs everything.
MAX_FILES = 3000
ALL_SHARDS = 8


@dataclass(frozen=True)
class Required:
    """The heavy work a change needs before its required checks may pass."""

    backend_tests: bool  # every selected backend shard (all 8 on a full run)
    security_scan: bool  # Semgrep, the dependency audit and Trivy
    # Not required checks: what a PR's optional heavy jobs need (the CI-load fix).
    deployment: bool = True  # Cluster's images, k3d smoke and HA smoke; CI's pdf image
    valkey: bool = True  # CI's valkey failover
    sign_in: bool = True  # Stack smoke's core profile and e2e
    ui: bool = True  # the same, for the front ends' journeys (D-206)


EVERYTHING = Required(backend_tests=True, security_scan=True)


def required_jobs(paths: Sequence[str] | None) -> Required:
    """The work `paths` (repository-relative; both names of a rename) need. None: unknown."""
    if paths is None or len(paths) >= MAX_FILES:
        return EVERYTHING
    heavy = [p for p in paths if p and not LIGHT.match(p)]
    backend = any(BACKEND.match(p) for p in heavy)
    # .semgrep.yml has TS/JS rules (sx.inner-html, sx.ts-eval) and .semgrepignore doesn't exclude
    # mobile/, so the frontend and the mobile app are scanned too; Semgrep ran on every ready PR
    # before this gate (lane C's #693 review). Any heavy path needs the scans.
    security = bool(heavy)
    deployment = any(DEPLOYMENT.match(p) for p in heavy)
    return Required(
        backend_tests=backend,
        security_scan=security,
        deployment=deployment,
        valkey=deployment or any(VALKEY.match(p) for p in heavy),
        sign_in=any(SIGN_IN.match(p) for p in heavy),
        ui=any(UI.match(p) and not UNIT_TEST.search(p) for p in heavy),
    )


@dataclass(frozen=True)
class Expected:
    """What one run is expected to do: the CI-load fix's table (tests/test_ci_required_jobs.py).

    `shards`: "all" (every one of the 8), "selection" (the PR's test selection) or "none".
    The merge queue, nightly and manual runs are always full: whatever the paths, every shard
    and every scan. (A docs-only queue group's shards skip their test steps; its docs are
    tested by the docs checks in `backend paths` instead, DOCS_TESTS.)
    A PR runs its selection; its subset is never the last test before a merge,
    because a merge only happens through the queue.
    """

    shards: str
    security_scan: bool
    deployment: bool
    valkey: bool
    sign_in: bool
    ui: bool


def expected_work(event: str, paths: Sequence[str] | None, *, full_label: bool) -> Expected:
    """The work `event` must do for `paths` (None: unknown, which means everything)."""
    if event != "pull_request":
        return Expected(
            "all", security_scan=True, deployment=True, valkey=True, sign_in=True, ui=True
        )
    needed = required_jobs(paths)
    shards = "all" if full_label else ("selection" if needed.backend_tests else "none")
    if full_label and not needed.backend_tests:
        shards = "all"  # the label asks for everything
    return Expected(
        shards,
        security_scan=needed.security_scan,
        deployment=needed.deployment or full_label,
        valkey=needed.valkey or full_label,
        sign_in=needed.sign_in or full_label,
        ui=needed.ui or full_label,
    )


@dataclass(frozen=True)
class BackendRun:
    """What the required `backend` check sees at decision time.

    `draft_live` and `full_live` are the PR's state read from the API when the check decides,
    never the event payload's copy. Job results are GitHub's `needs.<job>.result` strings.
    `paths` are a PR's or queue group's changed files (None: unknown or another event).
    `tested` counts the shards that proved they ran their tests (a marker written only after
    the test step passed): a shard whose steps were all skipped still ends `success`.
    """

    event: str
    draft_live: bool
    full_live: bool
    paths: Sequence[str] | None
    paths_job: str
    checks: str
    tests: str
    pdf: str
    shards: str
    partial: bool
    tested: int


def backend_gate(run: BackendRun) -> list[str]:
    """Why the required `backend` check fails (empty: it passes)."""
    errors: list[str] = []
    if run.checks != "success":
        errors.append(f"backend checks: {run.checks}")
    if run.pdf not in ("success", "skipped"):  # pdf runs nightly, manually and with full-ci
        errors.append(f"pdf (worker image): {run.pdf}")
    if run.paths_job != "success":
        errors.append(
            f"backend paths: {run.paths_job} "
            "(the shards' decision is unknown, or the docs checks failed)"
        )
    full = run.event != "pull_request" or run.full_live
    if full and (run.shards != str(ALL_SHARDS) or run.partial):
        errors.append(
            f"a full run (merge queue, nightly, manual or full-ci) must run all {ALL_SHARDS} "
            f"shards with no test selection; this run ran {run.shards or 'none'}"
            + (" selected" if run.partial else "")
            + " (was full-ci added after it started? run it again)"
        )
    return errors + _shard_errors(run)


def _shard_errors(run: BackendRun) -> list[str]:
    needed = required_jobs(run.paths).backend_tests
    if run.tests == "success":
        expected = int(run.shards) if run.shards.isdigit() else ALL_SHARDS
        if needed and run.tested < expected:
            return [
                (
                    f"only {run.tested} of {expected} backend shards tested (the others skipped "
                    "their test step; a superseded queue group, or a stale run: run it again)"
                )
            ]
        return []
    if run.tests != "skipped":
        return [f"backend tests: {run.tests}"]
    if run.event != "pull_request":
        return ["backend tests were skipped outside a pull request (the queue runs all 8)"]
    if run.draft_live or not needed:
        return []  # a draft right now (the fast set), or nothing the shards test
    return [
        (
            "backend tests were skipped, but this change needs them and the PR is not a draft "
            "now (a run that decided on a stale draft state; run it again)"
        )
    ]


def security_gate(
    *,
    event: str,
    draft_live: bool,
    paths: Sequence[str] | None,
    results: dict[str, str],
    scanned: dict[str, bool],
) -> list[str]:
    """Why the required security summary fails (empty: it passes).

    `results` maps each scan job to its result, `scanned` to whether its scan steps actually
    ran (a job whose steps were all skipped on a draft still ends `success`).
    """
    errors = [f"{name}: {result}" for name, result in results.items() if result != "success"]
    pr = event == "pull_request"
    if pr and draft_live:
        return errors  # a draft right now: the fast set
    if required_jobs(paths).security_scan:
        errors += [
            f"{name}: the scan did not run, but this change needs it and the PR is not a draft "
            "now (a run that decided on a stale draft state; run it again)"
            for name in results
            if not scanned.get(name, False)
        ]
    return errors


def _read_paths(path: str | None) -> list[str] | None:
    if not path:
        return None
    file = Path(path)
    if not file.is_file():
        return None
    return [line.strip() for line in file.read_text(encoding="utf-8").splitlines()]


def _flag(value: str) -> bool:
    return value.strip().lower() == "true"


def _report(errors: Iterable[str], title: str) -> int:
    found = list(errors)
    for error in found:
        sys.stdout.write(f"::error title={title}::{error}\n")
    if not found:
        sys.stdout.write(f"{title}: every required job ran and passed\n")
    return 1 if found else 0


def main(argv: Sequence[str] | None = None) -> int:
    """The command line the workflows call; the exit code is the check's verdict."""
    parser = argparse.ArgumentParser(description="The heavy CI work a change needs.")
    commands = parser.add_subparsers(dest="command", required=True)

    paths = commands.add_parser("paths", help="print the needed work as key=value lines")
    paths.add_argument("--changed", required=True, help="file with one changed path a line")

    docs = commands.add_parser(
        "docs-tests", help="print the docs-validating test files (no --changed: all of them)"
    )
    docs.add_argument("--changed", default="", help="file with one changed path a line")

    backend = commands.add_parser("backend-gate", help="decide the required backend check")
    backend.add_argument("--event", required=True)
    backend.add_argument("--draft-live", required=True)
    backend.add_argument("--full-live", required=True)
    backend.add_argument("--changed", default="", help="changed paths file (PR, queue)")
    backend.add_argument("--paths-job", required=True)
    backend.add_argument("--checks", required=True)
    backend.add_argument("--tests", required=True)
    backend.add_argument("--pdf", required=True)
    backend.add_argument("--shards", default="")
    backend.add_argument("--partial", default="false")
    backend.add_argument("--tested", type=int, default=0, help="shards that proved they tested")

    security = commands.add_parser("security-gate", help="decide the security summary check")
    security.add_argument("--event", required=True)
    security.add_argument("--draft-live", required=True)
    security.add_argument("--changed", default="", help="changed paths file (PR, queue)")
    security.add_argument(
        "--job",
        action="append",
        default=[],
        metavar="NAME=RESULT=SCANNED",
        help="a scan job, its result and whether its scan ran (repeat per job)",
    )

    args = parser.parse_args(argv)
    if args.command == "paths":
        needed = required_jobs(_read_paths(args.changed))
        sys.stdout.write(f"backend_tests={str(needed.backend_tests).lower()}\n")
        sys.stdout.write(f"security_scan={str(needed.security_scan).lower()}\n")
        sys.stdout.write(f"deployment={str(needed.deployment).lower()}\n")
        sys.stdout.write(f"valkey={str(needed.valkey).lower()}\n")
        sys.stdout.write(f"sign_in={str(needed.sign_in).lower()}\n")
        sys.stdout.write(f"ui={str(needed.ui).lower()}\n")
        return 0
    if args.command == "docs-tests":
        sys.stdout.write(" ".join(docs_tests(_read_paths(args.changed))) + "\n")
        return 0
    if args.command == "backend-gate":
        return _report(
            backend_gate(
                BackendRun(
                    event=args.event,
                    draft_live=_flag(args.draft_live),
                    full_live=_flag(args.full_live),
                    paths=_read_paths(args.changed),
                    paths_job=args.paths_job,
                    checks=args.checks,
                    tests=args.tests,
                    pdf=args.pdf,
                    shards=args.shards,
                    partial=_flag(args.partial),
                    tested=args.tested,
                )
            ),
            "backend",
        )
    results: dict[str, str] = {}
    scanned: dict[str, bool] = {}
    for job in args.job:
        name, result, ran = job.rsplit("=", 2)
        results[name], scanned[name] = result, _flag(ran)
    if not results:
        parser.error("security-gate needs at least one --job")
    return _report(
        security_gate(
            event=args.event,
            draft_live=_flag(args.draft_live),
            paths=_read_paths(args.changed),
            results=results,
            scanned=scanned,
        ),
        "security",
    )


if __name__ == "__main__":
    sys.exit(main())
