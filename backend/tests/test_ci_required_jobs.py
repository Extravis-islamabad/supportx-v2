"""The required summary checks fail when a change's heavy work was skipped (tooling/ci_required.py).

PRs #673 and #687-#689 (2026-12-01/02): a push and `gh pr ready` seconds apart left the run with
the push's stale payload (`draft: true`) as the survivor of the PR's concurrency group; it
skipped the backend shards, Semgrep and every audit step, and the required checks passed. The
rules below decide from the changed paths and the PR's LIVE draft state, never the payload.
"""

import ast
import re
from pathlib import Path

import pytest

from tooling.ci_required import (
    BACKEND,
    DOCS_TESTS,
    EVERYTHING,
    LIGHT,
    MAX_FILES,
    SECURITY,
    BackendRun,
    Expected,
    Required,
    backend_gate,
    docs_tests,
    expected_work,
    main,
    required_jobs,
    security_gate,
)

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
NOTHING = Required(backend_tests=False, security_scan=False)
SCAN_ONLY = Required(backend_tests=False, security_scan=True)

# Changed paths -> the heavy work the required checks insist on.
CASES: list[tuple[str, list[str], Required]] = [
    ("docs only", ["docs/PROGRESS.md", "docs/progress-log/2026-12-02-x.md"], NOTHING),
    ("markdown anywhere", ["backend/README.md", "deploy/README.md", ".github/x.md"], NOTHING),
    ("frontend source alone", ["frontend/apps/console/src/main.tsx"], SCAN_ONLY),
    ("frontend test alone", ["frontend/packages/ui/src/x.test.ts"], SCAN_ONLY),
    ("root config", ["tsconfig.base.json"], SCAN_ONLY),
    ("frontend lockfile", ["frontend/pnpm-lock.yaml"], SCAN_ONLY),
    ("frontend package.json", ["frontend/packages/ui/package.json"], SCAN_ONLY),
    ("mobile source", ["mobile/src/App.tsx"], SCAN_ONLY),
    ("mobile lockfile", ["mobile/pnpm-lock.yaml"], SCAN_ONLY),
    ("mobile package.json", ["mobile/package.json"], SCAN_ONLY),
    ("backend module", ["backend/app/modules/knowledge/service/articles.py"], EVERYTHING),
    ("backend test", ["backend/app/modules/knowledge/tests/test_articles.py"], EVERYTHING),
    ("identity_access", ["backend/app/modules/identity_access/service/mfa.py"], EVERYTHING),
    ("bff", ["backend/app/modules/identity_access/bff/session.py"], EVERYTHING),
    ("core", ["backend/app/core/security.py"], EVERYTHING),
    ("migration", ["backend/migrations/versions/0215_x.py"], EVERYTHING),
    ("backend pyproject", ["backend/pyproject.toml"], EVERYTHING),
    ("backend lockfile", ["backend/uv.lock"], EVERYTHING),
    ("deploy chart", ["deploy/helm/supportx/values.yaml"], SCAN_ONLY),
    ("deploy k3d", ["deploy/k3d/cluster.yaml"], SCAN_ONLY),
    ("dev compose stack", ["deploy/compose/docker-compose.yml"], EVERYTHING),
    ("another workflow", [".github/workflows/cluster.yml"], SCAN_ONLY),
    ("the ci workflow", [".github/workflows/ci.yml"], EVERYTHING),
    ("a composite action", [".github/actions/changes/action.yml"], EVERYTHING),
    ("codeowners", [".github/CODEOWNERS"], SCAN_ONLY),
    ("makefile", ["Makefile"], EVERYTHING),
    ("pre-commit", [".pre-commit-config.yaml"], EVERYTHING),
    ("docs plus backend", ["docs/PROGRESS.md", "backend/app/modules/sla/domain/x.py"], EVERYTHING),
    ("docs plus chart", ["docs/a.md", "deploy/helm/supportx/Chart.yaml"], SCAN_ONLY),
    (
        "frontend plus lockfile",
        ["frontend/apps/portal/x.tsx", "frontend/pnpm-lock.yaml"],
        SCAN_ONLY,
    ),
    ("empty", [], NOTHING),
]


@pytest.mark.parametrize(("paths", "needed"), [c[1:] for c in CASES], ids=[c[0] for c in CASES])
def test_the_path_rules(paths: list[str], needed: Required) -> None:
    found = required_jobs(paths)
    # The required checks' decision only (the optional jobs have their own table below).
    assert (found.backend_tests, found.security_scan) == (
        needed.backend_tests,
        needed.security_scan,
    )


def test_an_unknown_or_huge_file_list_needs_everything() -> None:
    assert required_jobs(None) == EVERYTHING
    assert required_jobs(["docs/x.md"] * MAX_FILES) == EVERYTHING


def test_the_regexes_are_written_once() -> None:
    """The workflows call the script; none of them carries its own copy of these rules."""
    texts = {p.name: p.read_text(encoding="utf-8") for p in WORKFLOWS.glob("*.yml")}
    for pattern in (BACKEND.pattern, SECURITY.pattern):
        for name, text in texts.items():
            assert pattern not in text, name
    # The old inline copy of the backend rule in backend-paths is gone.
    assert "needs: '^(backend/|deploy/compose/" not in texts["ci.yml"]
    assert LIGHT.match("docs/x")
    assert LIGHT.match("a/b.md")


# --- the backend summary -------------------------------------------------------------------

BACKEND_PR = ["backend/app/modules/knowledge/service/articles.py"]
PASSING = {
    "event": "pull_request",
    "draft_live": False,
    "full_live": False,
    "paths": BACKEND_PR,
    "paths_job": "success",
    "checks": "success",
    "tests": "success",
    "pdf": "skipped",
    "shards": "3",
    "partial": True,
    "tested": 3,
}


def _backend(**changes: object) -> list[str]:
    return backend_gate(BackendRun(**(PASSING | changes)))  # type: ignore[arg-type]  # test table: keys and types match the fields


def test_a_ready_pr_with_passing_shards_passes() -> None:
    assert _backend() == []


def test_the_draft_from_the_payload_is_never_a_reason_to_pass() -> None:
    """The #673/#687-#689 run: payload draft, live ready, shards skipped -> fail."""
    assert _backend(draft_live=False, tests="skipped") != []
    # With full-ci on, as on those PRs (FULL true, all 8 shards decided, none run).
    assert _backend(
        draft_live=False, full_live=True, tests="skipped", shards="8", partial=False, tested=0
    )


def test_a_pr_that_is_a_draft_now_may_skip_the_shards() -> None:
    draft = {"draft_live": True, "tests": "skipped", "shards": "8", "partial": False, "tested": 0}
    assert _backend(**draft) == []
    assert _backend(**draft, full_live=True) == []


@pytest.mark.parametrize(
    "paths",
    [["docs/a.md"], ["frontend/apps/console/src/x.tsx"], ["deploy/helm/supportx/values.yaml"]],
)
def test_a_ready_pr_without_a_backend_change_may_skip_the_shards(paths: list[str]) -> None:
    assert _backend(paths=paths, tests="skipped", shards="8", partial=False, tested=0) == []


@pytest.mark.parametrize(
    "paths",
    [
        ["backend/app/modules/identity_access/api/x.py"],
        ["backend/migrations/versions/0215_x.py"],
        ["docs/a.md", "backend/app/core/config.py"],
        [".github/workflows/ci.yml"],
        ["backend/uv.lock"],
    ],
)
def test_a_ready_pr_with_a_backend_change_must_run_the_shards(paths: list[str]) -> None:
    assert _backend(paths=paths, tests="skipped", tested=0) != []


@pytest.mark.parametrize("result", ["failure", "cancelled"])
def test_a_failed_or_cancelled_shard_always_fails(result: str) -> None:
    assert _backend(tests=result) != []
    assert _backend(tests=result, draft_live=True) != []
    assert _backend(tests=result, paths=["docs/a.md"]) != []


def test_a_failed_paths_job_never_lets_skipped_shards_pass() -> None:
    assert _backend(paths_job="failure", tests="skipped", paths=["docs/a.md"], tested=0) != []


def test_unknown_paths_need_the_shards() -> None:
    assert _backend(paths=None, tests="skipped", tested=0) != []


QUEUE = {"event": "merge_group", "draft_live": False, "full_live": True, "shards": "8"}


def test_the_merge_queue_runs_all_eight_shards() -> None:
    queue = QUEUE | {"paths": BACKEND_PR, "partial": False}
    assert _backend(**queue, tests="success", tested=8) == []
    assert _backend(**queue, tests="skipped", tested=0) != []
    assert _backend(**queue | {"shards": "3", "partial": True}, tests="success", tested=3) != []
    # Even a docs-only group: the queue gate never trusts a skipped shard job.
    assert _backend(**queue | {"paths": ["docs/a.md"]}, tests="skipped", tested=0) != []


# A shard job ends `success` when its changes step skipped every later step: only the marker
# written after its test step proves it tested (superseded queue runs 46546651061, 46739606822,
# 46793311568: 0/8 tested; 46790996272: 4/8; `backend` passed on all four).
SHARD_TESTED_CASES = [
    ("queue 0 of 8", QUEUE | {"paths": BACKEND_PR, "partial": False, "tested": 0}, False),
    ("queue 4 of 8", QUEUE | {"paths": BACKEND_PR, "partial": False, "tested": 4}, False),
    ("queue 8 of 8", QUEUE | {"paths": BACKEND_PR, "partial": False, "tested": 8}, True),
    ("queue unknown files 0", QUEUE | {"paths": None, "partial": False, "tested": 0}, False),
    (
        "nightly 7 of 8",
        QUEUE | {"event": "schedule", "paths": None, "partial": False, "tested": 7},
        False,
    ),
    (
        "docs-only queue group 0 of 8",
        QUEUE | {"paths": ["docs/a.md"], "partial": False, "tested": 0},
        True,
    ),
    ("pr 2 of 3 selected", {"tested": 2}, False),
    ("pr 3 of 3 selected", {"tested": 3}, True),
    (
        "pr security path 0 of 8",
        {"paths": ["backend/app/core/x.py"], "shards": "8", "partial": False, "tested": 0},
        False,
    ),
    (
        "full-ci frontend pr 0 of 8",
        {
            "paths": ["frontend/x.tsx"],
            "full_live": True,
            "shards": "8",
            "partial": False,
            "tested": 0,
        },
        True,
    ),
]


@pytest.mark.parametrize(
    ("changes", "passes"),
    [c[1:] for c in SHARD_TESTED_CASES],
    ids=[c[0] for c in SHARD_TESTED_CASES],
)
def test_a_successful_shard_job_must_prove_it_tested(
    changes: dict[str, object], passes: bool
) -> None:
    assert (_backend(**changes, tests="success") == []) is passes


def test_a_full_ci_pr_must_run_all_eight_shards_unselected() -> None:
    assert _backend(full_live=True, shards="3", partial=True) != []
    assert _backend(full_live=True, shards="8", partial=False, tested=8) == []


def test_backend_checks_and_pdf_must_pass() -> None:
    assert _backend(checks="failure") != []
    assert _backend(checks="skipped", draft_live=True) != []
    assert _backend(pdf="failure") != []
    assert _backend(pdf="success") == []


# --- the security summary ------------------------------------------------------------------

SCANS = ("dependency audit", "semgrep", "trivy")


def _security(
    *,
    event: str = "pull_request",
    draft_live: bool = False,
    paths: list[str] | None = BACKEND_PR,
    result: str = "success",
    scanned: bool = True,
) -> list[str]:
    return security_gate(
        event=event,
        draft_live=draft_live,
        paths=paths,
        results=dict.fromkeys(SCANS, result),
        scanned=dict.fromkeys(SCANS, scanned),
    )


def test_a_ready_pr_whose_scans_ran_passes() -> None:
    assert _security() == []


def test_a_ready_pr_whose_scans_were_skipped_fails() -> None:
    """The #673/#687-#689 Security runs: every scan step skipped on a stale payload draft."""
    errors = _security(scanned=False)
    assert len(errors) == len(SCANS)


@pytest.mark.parametrize(
    "paths",
    [
        ["backend/app/modules/identity_access/bff/x.py"],
        ["deploy/helm/supportx/values.yaml"],
        [".github/workflows/security.yml"],
        ["frontend/pnpm-lock.yaml"],
        ["mobile/package.json"],
        ["docs/a.md", "backend/migrations/versions/0215_x.py"],
    ],
)
def test_security_paths_need_the_scans(paths: list[str]) -> None:
    assert _security(paths=paths, scanned=False) != []


@pytest.mark.parametrize(
    "paths",
    [["frontend/apps/console/src/x.tsx"], ["mobile/x.md", "a.ts"], ["mobile/src/App.tsx"]],
)
def test_frontend_source_needs_the_scans_but_not_the_shards(paths: list[str]) -> None:
    """.semgrep.yml has TS/JS rules (lane C's #693 review)."""
    assert _security(paths=paths, scanned=False) != []
    assert _backend(paths=paths, tests="skipped", shards="8", partial=False, tested=0) == []


@pytest.mark.parametrize("paths", [["docs/a.md"], ["backend/README.md"]])
def test_other_paths_do_not_need_the_scans(paths: list[str]) -> None:
    assert _security(paths=paths, scanned=False) == []


def test_a_draft_now_may_skip_the_scans_but_not_fail_them() -> None:
    assert _security(draft_live=True, scanned=False) == []
    assert _security(draft_live=True, scanned=False, result="failure") != []


def test_the_merge_queue_needs_the_scans_for_backend_and_security_paths() -> None:
    assert _security(event="merge_group", paths=None, scanned=False) != []
    assert _security(event="merge_group", paths=BACKEND_PR, scanned=False) != []
    assert _security(event="merge_group", paths=["deploy/k3d/x.yaml"], scanned=False) != []
    assert _security(event="merge_group", paths=None) == []
    assert _security(event="merge_group", paths=["docs/a.md"], scanned=False) == []


def test_a_scan_job_that_succeeded_with_every_step_skipped_fails() -> None:
    """`success` with `scanned` false: the job's scan steps never ran (seen on drafts)."""
    assert _security(result="success", scanned=False) != []


def test_a_failed_or_cancelled_scan_always_fails() -> None:
    assert _security(result="failure") != []
    assert _security(result="cancelled", paths=["docs/a.md"]) != []


# --- the command line the workflows call ---------------------------------------------------


def test_the_cli_paths_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    changed = tmp_path / "changed.txt"
    changed.write_text("docs/a.md\nfrontend/pnpm-lock.yaml\n", encoding="utf-8")
    assert main(["paths", "--changed", str(changed)]) == 0
    assert capsys.readouterr().out == (
        "backend_tests=false\nsecurity_scan=true\n"
        "deployment=true\nvalkey=true\nsign_in=false\nui=true\n"  # a lockfile: image + journeys
    )


# --- docs checks (after #707): the shards skip docs-only changes, so `backend paths` runs the
# tests that validate committed docs, on a PR the ones its changes reach, elsewhere all of them.
ENTRIES = "tests/test_docs_entries.py"
ALL_DOCS = sorted({test for _, test in DOCS_TESTS})
DOCS_CASES: list[tuple[str, list[str] | None, list[str]]] = [
    ("a session-log entry (#707)", ["docs/progress-log/2026-12-03-x.md"], [ENTRIES]),
    (
        "decisions, lanes and the shared pages",
        ["docs/PROGRESS.md", "docs/decisions/D-201.md", "docs/lanes/c.md", "docs/LANES.md"],
        [ENTRIES, "tests/test_nuitka_pin.py"],  # a decision may move the Nuitka pin (D-215)
    ),
    (
        "generated and checked docs",
        ["docs/architecture/event-schemas.json", "docs/brand/preview.png", "docs/dev-setup.md"],
        ["tests/test_brand_assets.py", "tests/test_event_schemas.py", "tests/test_qa_wp035.py"],
    ),
    (
        "lists the tests hold to their rules",
        ["docs/architecture/openapi-accepted-breaks.json", "docs/security/route-permissions.md"],
        ["tests/test_openapi_diff.py", "tests/test_route_permission_map.py"],
    ),
    ("docs no test reads", ["docs/specs/architecture.md", "README.md", "docs/adr/x.md"], []),
    ("no docs at all", ["backend/app/main.py", "frontend/apps/console/src/main.tsx"], []),
    ("an unknown list", None, ALL_DOCS),
    ("too many files to list", [f"docs/specs/{n}.md" for n in range(MAX_FILES)], ALL_DOCS),
]


@pytest.mark.parametrize(
    ("paths", "tests"), [c[1:] for c in DOCS_CASES], ids=[c[0] for c in DOCS_CASES]
)
def test_docs_changes_run_the_tests_that_validate_them(
    paths: list[str] | None, tests: list[str]
) -> None:
    assert docs_tests(paths) == tests


# What reads a committed file under docs/: a "docs..." string used to build a path (an operand of
# `/`, or an argument of Path(), open() or joinpath()). Never a mere mention in a docstring or an
# assertion message (#692 was dropped from the queue when this matched test_read_only_guard's).
DOCS_PATH = re.compile(r"^docs(/|$)")
PATH_CALLS = frozenset({"Path", "open", "joinpath"})


def _docs_paths(source: Path) -> set[str]:
    """The docs/ paths `source` builds to read (see DOCS_PATH)."""
    found: set[str] = set()

    def docs(node: ast.AST) -> str | None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value if DOCS_PATH.match(node.value) else None
        return None

    for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            found |= {d for side in (node.left, node.right) if (d := docs(side))}
        elif isinstance(node, ast.Call):
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", "")
            if name in PATH_CALLS:
                found |= {d for arg in node.args if (d := docs(arg))}
    return found


# A tooling module that reads docs/ -> the top-level test that validates what it reads (tests
# usually read docs through these). None: it writes only generated, uncommitted docs/_build/.
TOOLING_READERS: dict[str, str | None] = {
    "tooling/api_errors.py": None,  # renders docs/_build/api/errors.md (D-127, not committed)
    "tooling/brand_assets.py": "tests/test_brand_assets.py",
    "tooling/docs_entries.py": "tests/test_docs_entries.py",
    "tooling/openapi_diff.py": "tests/test_openapi_diff.py",
    "tooling/route_permissions.py": "tests/test_route_permission_map.py",
}


def test_the_docs_read_detector_ignores_mentions_and_finds_reads(tmp_path: Path) -> None:
    source = tmp_path / "test_x.py"
    source.write_text(
        '"""Reads docs/api/keys.md."""\n'
        "from pathlib import Path\n"
        "ROOT = Path(__file__)\n"
        "def test_a() -> None:\n"
        '    assert True, "add docs/decisions/D-NNN.md"\n'
        '    x = "docs/lanes/"\n'
        '    (ROOT / "docs" / "dev-setup.md").read_text()\n'
        '    Path("docs/brand/x.png")\n',
        encoding="utf-8",
    )
    assert _docs_paths(source) == {"docs", "docs/brand/x.png"}


def test_every_test_that_reads_docs_is_in_the_docs_checks() -> None:
    """A new test reading a committed file under docs/, directly or through a tooling module,
    must be in DOCS_TESTS, or a docs-only change that breaks it reaches main untested (#707)."""
    backend = ROOT / "backend"
    direct = {
        f"tests/{path.name}"
        for path in sorted((backend / "tests").glob("test_*.py"))
        if _docs_paths(path)
    }
    tooling = {
        f"tooling/{path.name}"
        for path in sorted((backend / "tooling").glob("*.py"))
        if _docs_paths(path)
    }
    assert tooling == set(TOOLING_READERS), "name the test that validates what it reads"
    through = {test for test in TOOLING_READERS.values() if test is not None}
    assert direct | through == set(ALL_DOCS)
    assert all((backend / test).is_file() for test in ALL_DOCS)


def test_the_cli_docs_tests_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    changed = tmp_path / "changed.txt"
    changed.write_text("docs/progress-log/2026-12-03-x.md\nfrontend/x.ts\n", encoding="utf-8")
    assert main(["docs-tests", "--changed", str(changed)]) == 0
    assert capsys.readouterr().out == f"{ENTRIES}\n"
    assert main(["docs-tests"]) == 0  # the queue, nightly and manual runs: all of them
    assert capsys.readouterr().out == " ".join(ALL_DOCS) + "\n"
    assert main(["docs-tests", "--changed", str(changed.with_name("missing.txt"))]) == 0
    assert capsys.readouterr().out == " ".join(ALL_DOCS) + "\n"  # unreadable: all (fail-safe)
    changed.write_text("docs/specs/architecture.md\n", encoding="utf-8")
    assert main(["docs-tests", "--changed", str(changed)]) == 0
    assert capsys.readouterr().out == "\n"  # nothing to run: the step skips


def test_the_decide_step_runs_everything_when_it_cannot_read_the_files(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Fail-safe (lane B's review): no file list is an unknown list, which needs everything."""
    assert main(["paths", "--changed", str(tmp_path / "never-written.txt")]) == 0
    out = capsys.readouterr().out
    for key in ("backend_tests", "security_scan", "deployment", "valkey", "sign_in", "ui"):
        assert f"{key}=true\n" in out, key


def test_the_cli_backend_gate_fails_a_stale_draft_run(tmp_path: Path) -> None:
    changed = tmp_path / "changed.txt"
    changed.write_text("backend/app/core/config.py\n", encoding="utf-8")
    args = ["backend-gate", "--event", "pull_request", "--full-live", "true", "--changed"]
    args += [str(changed), "--paths-job", "success", "--checks", "success", "--pdf", "success"]
    args += ["--shards", "8", "--partial", "false"]
    skipped = [*args, "--tests", "skipped"]
    assert main([*skipped, "--draft-live", "false"]) == 1
    assert main([*skipped, "--draft-live", "true"]) == 0
    # Every shard job `success`, but only 5 proved they tested.
    ran = [*args, "--tests", "success", "--draft-live", "false"]
    assert main([*ran, "--tested", "5"]) == 1
    assert main([*ran, "--tested", "8"]) == 0


def test_the_cli_security_gate(tmp_path: Path) -> None:
    changed = tmp_path / "changed.txt"
    changed.write_text("deploy/helm/supportx/values.yaml\n", encoding="utf-8")
    base = ["security-gate", "--event", "pull_request", "--changed", str(changed)]
    skipped = ["--job", "dependency audit=success=false", "--job", "semgrep=success=false"]
    assert main([*base, "--draft-live", "false", *skipped]) == 1
    assert main([*base, "--draft-live", "true", *skipped]) == 0
    ran = ["--job", "dependency audit=success=true", "--job", "semgrep=success=true"]
    assert main([*base, "--draft-live", "false", *ran]) == 0
    # A missing changed-files file means "unknown": everything is needed.
    gone = ["security-gate", "--event", "pull_request", "--changed", str(tmp_path / "none")]
    assert main([*gone, "--draft-live", "false", *skipped]) == 1


# --- the workflows use it ------------------------------------------------------------------


def _job(workflow: str, key: str) -> str:
    text = (WORKFLOWS / workflow).read_text(encoding="utf-8")
    match = re.search(
        rf"^  {re.escape(key)}:\n(.*?)(?=^  [a-z0-9_-]+:\n|\Z)", text, re.DOTALL | re.MULTILINE
    )
    assert match is not None, key
    return match.group(1)


def test_the_security_summary_always_runs_and_carries_every_scan() -> None:
    """`security scans` is the check to add as required (a ruleset change, Haider's)."""
    job = _job("security.yml", "security-scans")
    assert "    name: security scans\n" in job
    assert "    needs: [dependency-audit, semgrep, trivy]\n" in job
    assert "    if: ${{ always() }}\n" in job
    assert "uses: ./.github/actions/pr-state" in job
    assert "python3 backend/tooling/ci_required.py security-gate" in job
    for need in ("dependency-audit", "semgrep", "trivy"):
        assert f"needs.{need}.result" in job, need
        assert f"needs.{need}.outputs.scanned" in job, need
    assert "pull-requests: read" in job


def test_the_live_state_action_reads_the_api_not_the_payload() -> None:
    action = (ROOT / ".github" / "actions" / "pr-state" / "action.yml").read_text(encoding="utf-8")
    assert 'gh api "repos/$REPO/pulls/$PR"' in action
    assert "pull_request.draft" not in action
    assert "pull_request.labels" not in action
    assert "set -euo pipefail" in action  # an API error fails the step, never a guess


def test_each_shard_leaves_a_marker_only_after_its_tests_passed() -> None:
    ci = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
    mark = ci.split("- name: Mark this shard tested", 1)[1].split("- name: Keep this shard", 1)[0]
    assert mark.count("if: ${{ steps.test.outcome == 'success' }}") == 2  # marker + upload
    assert "name: backend-tested-${{ matrix.shard }}" in mark
    assert "overwrite: true" in mark
    assert "id: test\n" in ci.split("- name: Test this shard", 1)[1].split("run: ", 1)[0]
    backend = _job("ci.yml", "backend")
    assert "pattern: backend-tested-*" in backend
    assert '--tested "$tested"' in backend


def test_scan_jobs_report_scanned_only_from_a_step_after_the_scans() -> None:
    for key in ("dependency-audit", "semgrep", "trivy"):
        job = _job("security.yml", key)
        assert "scanned: ${{ steps.scanned.outputs.scanned == 'true' }}" in job, key
        last = job.rstrip().split("\n      - ")[-1]
        assert last.startswith("name: Every scan ran\n        id: scanned"), key


# --- the CI-load fix (Haider, 2026-12-03): the table of expected work ------------------------
#
# Haider's condition: the merge queue still runs every required check, so nothing reaches main
# untested; #693's gate keeps working on PRs (its smaller expected set) and in the queue (full).
# Lane B's: a PR's subset is never the only test before a merge (every merge goes through the
# queue), and an unknown file list means everything.

DOCS = ["docs/PROGRESS.md"]
BACKEND_CHANGE = ["backend/app/modules/knowledge/service/articles.py"]
FRONTEND_CHANGE = ["frontend/apps/console/src/pages/reports/ReportPage.tsx"]
DEPLOY_CHANGE = ["deploy/helm/supportx/values.yaml"]
IMAGE_DEPENDENCY = ["backend/uv.lock"]
IDENTITY_CHANGE = ["backend/app/modules/identity_access/service/auth.py"]
SESSION_FRONT_END = ["frontend/packages/api-client/src/session.ts"]
VALKEY_CODE = ["backend/app/core/valkey.py"]


def _ex(shards: str, *jobs: str) -> Expected:
    """The expected work: the shards, and the names of the other work that must run."""
    return Expected(
        shards,
        security_scan="scan" in jobs,
        deployment="deployment" in jobs,
        valkey="valkey" in jobs,
        sign_in="sign_in" in jobs,
        ui="ui" in jobs,
    )


FULL = _ex("all", "scan", "deployment", "valkey", "sign_in", "ui")

# (event, paths, full-ci label) -> what the run must do.
WORK: list[tuple[str, str, list[str] | None, bool, Expected]] = [
    # The queue (and nightly, manual): always everything, whatever changed.
    ("queue, docs", "merge_group", DOCS, False, FULL),
    ("queue, frontend", "merge_group", FRONTEND_CHANGE, False, FULL),
    ("queue, unknown files", "merge_group", None, False, FULL),
    ("nightly", "schedule", None, False, FULL),
    ("manual", "workflow_dispatch", DOCS, False, FULL),
    # PRs: the selection, and the optional jobs only where the paths need them.
    ("pr, docs", "pull_request", DOCS, False, _ex("none")),
    (
        "pr, backend",
        "pull_request",
        BACKEND_CHANGE,
        False,
        _ex("selection", "scan"),
    ),
    (
        "pr, frontend",
        "pull_request",
        FRONTEND_CHANGE,
        False,
        _ex("none", "scan", "ui"),  # the console's journeys (D-206)
    ),
    (
        "pr, a front end's unit test only",
        "pull_request",
        ["frontend/apps/console/src/pages/reports/report.test.tsx"],
        False,
        _ex("none", "scan"),
    ),
    (
        "pr, an e2e journey",
        "pull_request",
        ["frontend/e2e/tests/incidents.spec.ts"],
        False,
        _ex("none", "scan", "ui"),
    ),
    (
        "pr, a shared UI package",
        "pull_request",
        ["frontend/packages/ui/src/files/Attachments.tsx"],
        False,
        _ex("none", "scan", "ui"),
    ),
    (
        "pr, the realtime package",
        "pull_request",
        ["frontend/packages/realtime/src/useRecordChannel.ts"],
        False,
        _ex("none", "scan", "ui"),
    ),
    (
        "pr, the labels only",
        "pull_request",
        ["frontend/packages/labels/src/resources/work_items/en.ts"],
        False,
        _ex("none", "scan"),
    ),
    # A front end's or a package's own package.json changes what is bundled (#1031's
    # sideEffects skipped the journeys): the journeys run, besides the image work it already had.
    (
        "pr, a front end's package.json",
        "pull_request",
        ["frontend/apps/portal/package.json"],
        False,
        _ex("none", "scan", "deployment", "valkey", "ui"),
    ),
    (
        "pr, a package's package.json (even labels)",
        "pull_request",
        ["frontend/packages/labels/package.json"],
        False,
        _ex("none", "scan", "deployment", "valkey", "ui"),
    ),
    # The workspace's own files decide bundled versions too (overrides, the lockfile), and the
    # queue runs no journeys (D-225): the coordinator, 12-22.
    (
        "pr, the workspace root's package.json",
        "pull_request",
        ["frontend/package.json"],
        False,
        _ex("none", "scan", "deployment", "valkey", "ui"),
    ),
    (
        "pr, pnpm-workspace.yaml (its overrides)",
        "pull_request",
        ["frontend/pnpm-workspace.yaml"],
        False,
        _ex("none", "scan", "deployment", "valkey", "ui"),
    ),
    (
        "pr, the lockfile alone",
        "pull_request",
        ["frontend/pnpm-lock.yaml"],
        False,
        _ex("none", "scan", "deployment", "valkey", "ui"),
    ),
    # Build-shaping files of a front end or package (the coordinator, 12-22).
    (
        "pr, a front end's vite config",
        "pull_request",
        ["frontend/apps/console/vite.config.ts"],
        False,
        _ex("none", "scan", "ui"),
    ),
    (
        "pr, a package's tsconfig",
        "pull_request",
        ["frontend/packages/ui/tsconfig.build.json"],
        False,
        _ex("none", "scan", "ui"),
    ),
    (
        "pr, a front end's index.html",
        "pull_request",
        ["frontend/apps/portal/index.html"],
        False,
        _ex("none", "scan", "ui"),
    ),
    (
        "pr, the lint config (bundles nothing): no journeys",
        "pull_request",
        ["frontend/eslint.config.js"],
        False,
        _ex("none", "scan"),
    ),
    (
        "pr, the mobile app",
        "pull_request",
        ["mobile/src/screens/HomeScreen.tsx"],
        False,
        _ex("none", "scan"),
    ),
    (
        "pr, chart",
        "pull_request",
        DEPLOY_CHANGE,
        False,
        _ex("none", "scan", "deployment", "valkey"),
    ),
    (
        "pr, a new backend dependency",
        "pull_request",
        IMAGE_DEPENDENCY,
        False,
        _ex("selection", "scan", "deployment", "valkey"),
    ),
    (
        "pr, identity",
        "pull_request",
        IDENTITY_CHANGE,
        False,
        _ex("selection", "scan", "sign_in"),
    ),
    (
        "pr, the front end's session",
        "pull_request",
        SESSION_FRONT_END,
        False,
        _ex("none", "scan", "sign_in", "ui"),
    ),
    (
        "pr, valkey code",
        "pull_request",
        VALKEY_CODE,
        False,
        _ex("selection", "scan", "valkey"),
    ),
    (
        "pr, unknown files",
        "pull_request",
        None,
        False,
        _ex("selection", "scan", "deployment", "valkey", "sign_in", "ui"),
    ),
    # full-ci on a PR: everything (mandatory for migration-turn and CI PRs, lane B's review).
    (
        "pr, full-ci, docs",
        "pull_request",
        DOCS,
        True,
        _ex("all", "deployment", "valkey", "sign_in", "ui"),
    ),
    (
        "pr, full-ci, backend",
        "pull_request",
        BACKEND_CHANGE,
        True,
        _ex("all", "scan", "deployment", "valkey", "sign_in", "ui"),
    ),
]


@pytest.mark.parametrize(
    ("event", "paths", "label", "expected"), [w[1:] for w in WORK], ids=[w[0] for w in WORK]
)
def test_the_expected_work_by_event_and_change(
    event: str, paths: list[str] | None, label: bool, expected: Expected
) -> None:
    assert expected_work(event, paths, full_label=label) == expected


def test_the_queue_is_always_the_full_gate_and_a_pr_subset_is_never_the_last_test() -> None:
    """Whatever a PR ran, its merge needs the queue, and the queue expects everything."""
    for _name, event, paths, _label, _expected in WORK:
        if event == "pull_request":
            assert expected_work("merge_group", paths, full_label=False) == FULL
    # #693's gate still fails a queue run with fewer than all 8 tested shards.
    short = BackendRun(
        event="merge_group", draft_live=False, full_live=False, paths=BACKEND_CHANGE,
        paths_job="success", checks="success", tests="success", pdf="skipped",
        shards="8", partial=False, tested=7,
    )  # fmt: skip
    assert backend_gate(short)


def test_the_optional_job_paths_live_in_one_place() -> None:
    """The decide jobs and these tests read ci_required.py's lists; no workflow repeats them."""
    for name in ("cluster.yml", "stack-smoke.yml"):
        text = (WORKFLOWS / name).read_text(encoding="utf-8")
        assert "python3 backend/tooling/ci_required.py paths" in text, name
        assert "needs: '^(deploy/" not in text, name  # the old per-job path patterns are gone
