"""The required checks report on every pull request and in the merge queue.

A required check that never reports blocks a merge forever: a path-filtered workflow did that to
docs-only PRs (#112), and a workflow without the `merge_group` trigger would do it to every PR in
the merge queue. Heavy jobs decide inside, with their first step (`.github/actions/changes`).
The names are the required status checks on `main` (the ruleset); keep both lists equal. Speed
mode (D-122) took "core profile, integration and e2e" out of them until the pilot (WP-043).

Read line by line (no YAML library is a declared dependency): the workflows keep the layout this
relies on, two-space indents with `on:` and `jobs:` at the top level.
"""

import re
from pathlib import Path

from tooling import ci_required

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
REQUIRED = {
    "backend",
    "frontend",
    "pre-commit",
    "chart",
    "dependency audit (pip-audit, pnpm audit)",
    "filesystem scan (Trivy)",
    "secret scan (gitleaks)",
}
FILTERS = ("paths:", "paths-ignore:", "branches:", "branches-ignore:")


def _block(lines: list[str], key: str) -> list[str]:
    """The lines of a top-level mapping (`on:`, `jobs:`), without comments."""
    start = lines.index(f"{key}:") + 1
    found = []
    for line in lines[start:]:
        if line and not line.startswith((" ", "#")):
            break
        if line.strip() and not line.lstrip().startswith("#"):
            found.append(line)
    return found


def _triggers(lines: list[str]) -> dict[str, list[str]]:
    """Each trigger with its settings lines."""
    triggers: dict[str, list[str]] = {}
    current = ""
    for line in _block(lines, "on"):
        if re.match(r"^  [a-z_]+:", line):
            current = line.strip().split(":")[0]
            triggers[current] = []
        elif current:
            triggers[current].append(line.strip())
    return triggers


def _job_names(lines: list[str]) -> set[str]:
    return {
        line.split("name:", 1)[1].strip().strip('"')
        for line in _block(lines, "jobs")
        if re.match(r"^    name: ", line)
    }


def _required() -> dict[str, tuple[str, dict[str, list[str]]]]:
    found: dict[str, tuple[str, dict[str, list[str]]]] = {}
    for path in sorted(WORKFLOWS.glob("*.yml")):
        lines = path.read_text(encoding="utf-8").splitlines()
        for name in _job_names(lines) & REQUIRED:
            found[name] = (path.name, _triggers(lines))
    return found


def test_every_required_check_has_a_job() -> None:
    assert set(_required()) == REQUIRED


def test_required_checks_run_on_every_pr_and_in_the_merge_queue() -> None:
    for name, (workflow, triggers) in _required().items():
        for event in ("pull_request", "merge_group"):
            assert event in triggers, f"{workflow} ({name}) must trigger on {event}"
            filtered = [s for s in triggers[event] if s.startswith(FILTERS)]
            assert not filtered, f"{workflow} ({name}): no {filtered} on {event}"


# --- Speed mode (D-122): heavy jobs run nightly and on demand, never as a merge gate ----------

# Too slow to gate every merge until the pilot (WP-043 brings them back as required). They run
# nightly on main, on a manual run and on a PR labelled `full-ci`; a job-level `if:` skips them
# everywhere else, so they take no runner. None may be a required check.
# Heavy optional jobs pulled in by the full-ci label only (and nightly, manual).
LABELLED = {
    "ldap federation",  # WP-040, D-130
    "worker resilience",
}
# The CI-load fix (Haider, 2026-12-03): heavy optional jobs a decide step turns on from the PR's
# paths (backend/tooling/ci_required.py), plus the label, nightly and manual. Job -> the output.
BY_DECISION = {
    "images (build, Trivy, SBOM)": "deployment",
    "k3d install and smoke test": "deployment",
    "pdf (worker image)": "deployment",
    "core profile, integration and e2e ${{ matrix.shard }}/3": "sign_in",  # three shards, by time
}
# The HA jobs follow deployment and Valkey changes, never the label (the coordinator,
# 2026-11-05: a migration PR needs the core profile and e2e, not the HA cluster).
BY_PATH = {
    "k3d HA smoke (Valkey failover)",  # WP-014b, ADR-038: failover, node loss, restore drill
    "valkey failover",  # WP-014b, ADR-038
}
# Paths each of them must react to (ci_required.py's VALKEY list, through `valkey`).
BY_PATH_NEEDS = (
    "deploy/helm/supportx/values.yaml",
    "backend/app/core/valkey.py",
    "backend/tests/ha/test_failover.py",
)
HEAVY = LABELLED | set(BY_DECISION) | BY_PATH
FULL_CI = "contains(github.event.pull_request.labels.*.name, 'full-ci')"
# The backend shard job's display name: eight shards, or fewer on a PR run that selects tests.
SHARD_JOB = "backend tests ${{ matrix.shard }}/${{ needs.backend-paths.outputs.count }}"
# Workflows with required checks: the queue tested the merge commit, so no push run on main.
GATING = ("ci.yml", "security.yml")
NIGHTLY_ONLY = ("stack-smoke.yml", "cluster.yml")


def _jobs(lines: list[str]) -> dict[str, list[str]]:
    """Each job's lines by its display name (the status check's name)."""
    jobs: dict[str, list[str]] = {}
    current: list[str] = []
    for line in _block(lines, "jobs"):
        if re.match(r"^  [a-z0-9_-]+:$", line):
            current = []
        current.append(line)
        if re.match(r"^    name: ", line):
            jobs[line.split("name:", 1)[1].strip().strip('"')] = current
    return jobs


def _all_jobs() -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for path in sorted(WORKFLOWS.glob("*.yml")):
        found |= _jobs(path.read_text(encoding="utf-8").splitlines())
    return found


def _job_if(job: list[str]) -> str:
    return " ".join(x for x in job if re.match(r"^    if: ", x))


def test_heavy_jobs_run_nightly_and_with_the_label_only() -> None:
    jobs = _all_jobs()
    assert set(jobs) >= HEAVY, sorted(HEAVY - set(jobs))
    for name in LABELLED:
        condition = _job_if(jobs[name])
        for needed in ("'schedule'", "'workflow_dispatch'", FULL_CI):
            assert needed in condition, f"{name}: runs on {needed}"
        assert "merge_group" not in condition, f"{name}: never gates the queue"


def _decider(condition: str) -> str:
    """The job whose outputs decide (`needs.<job>.`)."""
    found = re.search(r"needs\.([a-z-]+)\.outputs\.", condition)
    assert found, condition
    return found.group(1)


def test_heavy_jobs_follow_the_decide_step_fail_safe() -> None:
    """The CI-load fix: a PR runs these only when its paths need them or it is labelled full-ci;
    a decide step that did not succeed runs them (lane B: never a skip on an unreadable diff)."""
    jobs = _all_jobs()
    for name, output in BY_DECISION.items():
        condition = _job_if(jobs[name])
        who = _decider(condition)
        for needed in (
            "!cancelled()",
            "'schedule'",
            "'workflow_dispatch'",
            "'pull_request'",
            f"needs.{who}.result != 'success'",
            f"needs.{who}.outputs.full == 'true'",
            f"needs.{who}.outputs.{output} == 'true'",
            f"needs.{who}.outputs.draft != 'true'",
        ):
            assert needed in condition, f"{name}: {needed}"
        assert FULL_CI not in condition, f"{name}: the live label, never the payload's"
        assert "merge_group" not in condition, f"{name}: never gates the queue"


def test_ha_jobs_follow_deployment_changes_not_the_label() -> None:
    jobs = _all_jobs()
    for name in BY_PATH:
        condition = _job_if(jobs[name])
        who = _decider(condition)
        for needed in (
            "!cancelled()",
            "'schedule'",
            "'workflow_dispatch'",
            "'pull_request'",
            f"needs.{who}.result != 'success'",  # fail-safe
            f"needs.{who}.outputs.valkey == 'true'",
        ):
            assert needed in condition, f"{name}: {needed}"
        assert "full" not in condition, f"{name}: not pulled in by the label"
        assert "merge_group" not in condition, f"{name}: never gates the queue"
    for path in BY_PATH_NEEDS:
        assert ci_required.required_jobs([path]).valkey, f"the HA jobs react to {path}"


def test_the_decide_jobs_read_the_shared_rules_and_fail_safe() -> None:
    """Each decide job reads the PR's live state and files, then ci_required.py; when it cannot,
    it fails, and the jobs above run (their `result != 'success'` branch)."""
    for name in ("cluster.yml", "stack-smoke.yml"):
        jobs = _jobs((WORKFLOWS / name).read_text(encoding="utf-8").splitlines())
        decide = "\n".join(jobs["decide (what this PR changed)"])
        assert "if: ${{ github.event_name == 'pull_request' }}" in decide, name
        assert "uses: ./.github/actions/pr-state" in decide, name
        assert (
            'python3 backend/tooling/ci_required.py paths --changed "$RUNNER_TEMP/changed.txt"'
            in decide
        ), name
        assert "continue-on-error" not in decide, f"{name}: a failure must show, so the jobs run"


def _steps(job: list[str]) -> list[list[str]]:
    """The job's steps, each as its lines (a step starts at `      - `)."""
    found: list[list[str]] = []
    for line in job:
        if line.startswith("      - "):
            found.append([line])
        elif found and line.startswith("        "):
            found[-1].append(line)
    return found


def _guarded_alias(first: str) -> bool:
    """Whether a `- *anchor` step's anchor, wherever it is defined, has the changes guard."""
    alias = re.match(r"^      - \*([a-z0-9-]+)$", first)
    if alias is None:
        return False
    for path in sorted(WORKFLOWS.glob("*.yml")):
        lines = path.read_text(encoding="utf-8").splitlines()
        for index, line in enumerate(lines):
            if line.strip() == f"- &{alias.group(1)}":
                body = lines[index + 1 : index + 4]
                return any("steps.changes.outputs.run" in x for x in body)
    return False


def test_no_heavy_job_is_a_required_check() -> None:
    assert not HEAVY & REQUIRED


def test_a_required_check_is_never_skipped_as_a_whole() -> None:
    """A job-level `if:` that skips would never report; only `always()` is allowed there."""
    jobs = _all_jobs()
    for name in REQUIRED:
        condition = _job_if(jobs[name])
        assert condition == "" or "always()" in condition, f"{name}: job-level {condition}"


def test_adding_the_label_starts_the_heavy_jobs() -> None:
    for workflow in ("ci.yml", *NIGHTLY_ONLY):
        lines = (WORKFLOWS / workflow).read_text(encoding="utf-8").splitlines()
        types = " ".join(_triggers(lines)["pull_request"])
        assert "labeled" in types, f"{workflow}: {types}"
        assert "synchronize" in types, f"{workflow}: {types}"


def test_no_workflow_runs_again_on_push_to_main() -> None:
    for workflow in (*GATING, *NIGHTLY_ONLY):
        triggers = _triggers((WORKFLOWS / workflow).read_text(encoding="utf-8").splitlines())
        assert "push" not in triggers, f"{workflow}: the queue already tested the merge commit"
        assert "schedule" in triggers, f"{workflow}: runs nightly"
    for workflow in NIGHTLY_ONLY:  # no required check there: the queue need not wait for it
        triggers = _triggers((WORKFLOWS / workflow).read_text(encoding="utf-8").splitlines())
        assert "merge_group" not in triggers, workflow


TESTS_JOB = "frontend tests (${{ matrix.part }})"  # the Vitest parts (console, others)


def test_the_mobile_job_is_gated_through_the_required_frontend_check() -> None:
    """#236: mobile/** runs only the mobile job; the required `frontend` check carries it."""
    jobs = _all_jobs()
    mobile = "\n".join(jobs["mobile"])
    assert "mobile" not in REQUIRED  # no ruleset change (a GitHub setting, Haider's)
    assert "uses: ./.github/actions/changes" in mobile
    assert "needs: '^(mobile/|frontend/packages/" in mobile
    frontend = "\n".join(jobs["frontend"])
    assert "needs: [mobile, frontend-checks, frontend-tests, frontend-builds]" in frontend
    assert "always()" in _job_if(jobs["frontend"])
    assert "success|skipped" in frontend  # anything else fails the required check
    for carried in (
        "needs.mobile.result",
        "needs.frontend-checks.result",
        "needs.frontend-tests.result",
        "needs.frontend-builds.result",
    ):
        assert carried in frontend, carried


def test_the_frontend_builds_run_beside_the_checks_with_room_to_spare() -> None:
    """Merge-group run 45258067785: a 4x slower runner cut the builds off at the one job's 25 min.
    #1031's queue group: the checks job (lint, types and Vitest) hit its 35 min on a slow runner,
    the console's Vitest alone taking 19 min.

    Checks, tests and builds are their own jobs, in parallel; none waits for another. The tests
    run in two parts side by side (the console's suite, every other package's), each with its own
    35 min, so no slow runner sums lint, types and every suite in one job again.
    """
    jobs = _all_jobs()
    checks, builds = "\n".join(jobs["frontend checks"]), "\n".join(jobs["frontend builds"])
    tests = "\n".join(jobs[TESTS_JOB])
    assert "make build" in builds
    assert "make build" not in checks
    assert "make build" not in tests
    assert "make frontend-lint" in checks
    assert "make frontend-typecheck" in checks
    assert "make frontend-test" not in checks  # Vitest left the checks job
    assert "make frontend-test" not in builds
    assert "run: make frontend-test-${{ matrix.part }}" in tests
    assert "part: [console, others]" in tests
    assert "fail-fast: false" in tests  # one part failing still reports the other
    for job in (checks, tests, builds):
        assert "needs:" not in job  # all in parallel
    assert "timeout-minutes: 25" in checks
    assert "timeout-minutes: 35" in tests
    assert "timeout-minutes: 15" in builds


def test_the_two_vitest_parts_cover_every_package_once() -> None:
    """The console's part and the others' part together are `make frontend-test`, no more."""
    makefile = (WORKFLOWS.parents[1] / "Makefile").read_text(encoding="utf-8")
    assert "\t$(FRONTEND) pnpm --filter @supportx/console test" in makefile
    assert (
        "\t$(FRONTEND) pnpm -r --filter '!@supportx/console' --workspace-concurrency=1 test"
        in makefile
    )


def test_a_mobile_only_change_skips_the_backend_and_frontend_jobs() -> None:
    jobs = _all_jobs()
    for name in (
        "backend checks",
        SHARD_JOB,
        "backend",
        "frontend checks",
        TESTS_JOB,
        "frontend builds",
    ):
        text = "\n".join(jobs[name])
        assert "light: '^(docs/|mobile/|" in text, name


# Drafts run the fast set only (coordinator, 2026-11-06: runners were starved). These skip on a
# draft and run again at ready_for_review; the queue always runs them. The gating jobs judge a
# draft by the PR's LIVE state (.github/actions/pr-state, through backend-paths' `draft`
# output), never the event payload: a stale payload skipped the shards and every scan on
# #673 and #687-#689 (tests/test_ci_required_jobs.py).
DRAFT = "github.event.pull_request.draft"
LIVE_DRAFT = "needs.backend-paths.outputs.draft != 'true'"
SKIPPED_ON_DRAFTS = {SHARD_JOB}
# No job reads the payload's draft flag any more (the HA jobs read the decide step's live state).
PAYLOAD_DRAFT_OK: set[str] = set()
# Report on drafts (never skipped as a whole) but skip every scan step while the PR is a draft.
STEPS_SKIPPED_ON_DRAFTS = {
    "dependency audit (pip-audit, pnpm audit)",
    "filesystem scan (Trivy)",
    "static analysis (Semgrep)",
}


def test_drafts_skip_the_heavy_jobs() -> None:
    jobs = _all_jobs()
    for name in SKIPPED_ON_DRAFTS:
        assert LIVE_DRAFT in _job_if(jobs[name]), name
    for name in BY_PATH | set(BY_DECISION):
        condition = _job_if(jobs[name])
        assert f"needs.{_decider(condition)}.outputs.draft != 'true'" in condition, name
    for name in STEPS_SKIPPED_ON_DRAFTS:
        job = jobs[name]
        assert _job_if(job) == "", f"{name}: never skipped as a whole"
        steps = _steps(job)
        assert "uses: actions/checkout@" in steps[0][0], name
        assert steps[1][0].strip() == "- name: The PR as it is now (draft?)", name
        assert "uses: ./.github/actions/pr-state" in "\n".join(steps[1]), name
        unguarded = [
            step[0].strip()
            for step in steps[2:]
            if not any("steps.pr.outputs.draft == 'false'" in line for line in step)
        ]
        assert unguarded == [], f"{name}: steps run on a draft: {unguarded}"
        assert "scanned: ${{ steps.scanned.outputs.scanned == 'true' }}" in "\n".join(job), name


def test_no_gating_job_decides_on_the_payloads_draft_flag() -> None:
    """Only the non-gating HA jobs may read `github.event.pull_request.draft`."""
    for name, job in _all_jobs().items():
        if name in PAYLOAD_DRAFT_OK:
            continue
        assert not any(DRAFT in line for line in job), name


def test_marking_a_draft_ready_runs_every_pr_workflow_again() -> None:
    for path in sorted(WORKFLOWS.glob("*.yml")):
        triggers = _triggers(path.read_text(encoding="utf-8").splitlines())
        if "pull_request" in triggers:
            types = " ".join(triggers["pull_request"])
            closed_only = types.replace(" ", "") in {"types:[closed]", "[closed]"}
            others = set(triggers) - {"pull_request"}
            if closed_only and others <= {"schedule", "workflow_dispatch"}:
                continue  # runs when a PR closes (the cache cleanup), never on its code
            assert "ready_for_review" in types, f"{path.name}: {types}"


def test_every_job_with_helm_reuses_the_chart_dependencies() -> None:
    """A 504 on one chart download turned five nightly jobs red (2026-11-08): cache by the lock."""
    for workflow in ("ci.yml", "cluster.yml"):
        lines = (WORKFLOWS / workflow).read_text().splitlines()
        helm = [i for i, x in enumerate(lines) if "- uses: azure/setup-helm@" in x]
        assert helm, f"{workflow}: installs Helm"
        for at in helm:
            after = next(i for i in range(at + 1, len(lines)) if lines[i].startswith("      - "))
            step = "\n".join(lines[after : after + 6])
            assert "Helm chart dependencies (cached by Chart.lock)" in step, f"{workflow}:{at + 1}"
            assert "hashFiles('deploy/helm/supportx/Chart.lock')" in step, f"{workflow}:{at + 1}"
    makefile = (WORKFLOWS.parents[1] / "Makefile").read_text()
    assert "@bash deploy/scripts/chart-deps.sh" in makefile  # reuses and retries, never one try


def test_a_draft_is_not_red_for_missing_coverage() -> None:
    """A draft runs no shard (#262): coverage is combined only after the shards passed, and a
    draft says so instead of failing on missing files (coordinator, 2026-11-10)."""
    text = (WORKFLOWS / "ci.yml").read_text()
    coverage = text.split("- name: Coverage of all shards together", 1)[1].split("\n", 2)[1]
    assert "needs.backend-tests.result == 'success'" in coverage
    assert "skipped: draft (fast set only)" in text


# --- option A (coordinator, 2026-11-11): PRs with no backend change skip the 8 shards ----------


def test_the_merge_queue_and_nightly_never_skip_the_shards() -> None:
    """Only a pull_request run may skip them by path: anything else (the merge queue, nightly,
    manual) and the full-ci label always run all eight, so every merge is tested in full."""
    paths = "\n".join(_all_jobs()["backend paths"])
    tests = next(x for x in paths.splitlines() if x.strip().startswith("tests: "))
    assert tests.split("tests: ", 1)[1] == (
        "${{ github.event_name != 'pull_request' && 'true' || "
        "steps.pr.outputs.full == 'true' && 'true' || steps.paths.outputs.backend_tests }}"
    ), tests
    # The path decision itself only runs on pull requests.
    assert "if: ${{ github.event_name == 'pull_request' }}" in paths
    assert "python3 backend/tooling/ci_required.py paths" in paths
    assert "needs.backend-paths.outputs.tests == 'true'" in _job_if(_all_jobs()[SHARD_JOB])


def test_the_backend_check_decides_through_the_shared_rules() -> None:
    """Skipped shards pass only on a PR that is a draft now or whose paths need no backend test,
    and a failed paths job never does (tooling/ci_required.py, tests/test_ci_required_jobs.py)."""
    backend = "\n".join(_all_jobs()["backend"])
    assert "uses: ./.github/actions/pr-state" in backend
    assert "python3 backend/tooling/ci_required.py backend-gate" in backend
    for passed in (
        "DRAFT_LIVE: ${{ steps.pr.outputs.draft }}",
        "FULL_LIVE: ${{ steps.pr.outputs.full }}",
        "PATHS_JOB: ${{ needs.backend-paths.result }}",
        "TESTS: ${{ needs.backend-tests.result }}",
    ):
        assert passed in backend, passed
    assert "pull-requests: read" in backend


def test_the_docs_checks_run_in_backend_paths_on_every_event() -> None:
    """Docs-only changes skip the shards and `backend checks` (their changes steps treat docs as
    light), on a PR and in the queue, so #707's malformed log entry reached main. `backend paths`
    runs in every run and the required `backend` check fails when it fails: its docs step decides
    on every event, from the shared rules, and the test step runs whatever that step chose."""
    steps = _steps(_all_jobs()["backend paths"])

    def step(name: str) -> str:
        return "\n".join(next(s for s in steps if name in s[0]))

    which = step("Which docs checks this run needs")
    assert "\n        if: " not in which  # every event, drafts too: it is cheap
    assert "ci_required.py docs-tests --changed" in which  # a PR: what its changes reach
    assert "tests=$(python3 backend/tooling/ci_required.py docs-tests)" in which  # else: all
    run = step("Docs checks (the tests that validate committed files under docs/)")
    assert "if: ${{ steps.docs.outputs.tests != '' }}" in run
    assert "uv run pytest" in run
    setup = next("\n".join(s) for s in steps if "uses: ./.github/actions/setup-backend" in s[0])
    assert "steps.docs.outputs.tests != ''" in setup
    generated = next("\n".join(s) for s in steps if "uses: ./.github/actions/generated" in s[0])
    assert "if: ${{ steps.docs.outputs.tests != '' }}" in generated
    backend = "\n".join(_all_jobs()["backend"])
    assert "PATHS_JOB: ${{ needs.backend-paths.result }}" in backend


def test_the_label_tests_run_whenever_the_shards_do_not() -> None:
    """tests/test_*.py (labels, CI guards) run inside the shards; on a draft or a PR with no
    backend change, backend checks runs them instead, so a label slip shows before ready."""
    checks = "\n".join(_all_jobs()["backend checks"])
    step = checks.split("- name: Label and CI guard tests", 1)[1].split("\n      - ", 1)[0]
    assert "needs.backend-paths.outputs.draft == 'true'" in step
    assert "needs.backend-paths.outputs.tests != 'true'" in step
    assert "uv run pytest tests/test_*.py" in step


# --- test selection (product owner, 2026-11-12): PR runs run only the tests a change reaches ---

SELECTING = "github.event_name == 'pull_request' && steps.pr.outputs.full != 'true' && "


def _output(job: list[str], key: str) -> str:
    line = next(x for x in job if x.strip().startswith(f"{key}: "))
    return line.split(f"{key}: ", 1)[1]


def test_only_an_unlabelled_pr_run_may_select_tests_or_run_fewer_shards() -> None:
    """The merge queue, nightly, manual runs and full-ci get all 8 shards and no selection."""
    paths = _all_jobs()["backend paths"]
    everything = {"shards": "'[1, 2, 3, 4, 5, 6, 7, 8]'", "count": "'8'", "partial": "'false'"}
    for key, default in everything.items():
        value = _output(paths, key)
        assert value.startswith("${{ " + SELECTING + f"steps.select.outputs.{key} || "), value
        assert value.endswith(f" || {default} }}}}"), value
    # The selection itself only runs on such a PR run.
    text = "\n".join(paths)
    step = text.split("- name: Select the tests this PR's changes can affect", 1)[1]
    condition = next(x for x in step.splitlines() if x.strip().startswith("if: "))
    assert SELECTING in condition, condition
    assert "uv run python -m tooling.test_select" in step


def test_the_shards_take_their_count_and_selection_from_backend_paths() -> None:
    tests = "\n".join(_all_jobs()[SHARD_JOB])
    assert "shard: ${{ fromJSON(needs.backend-paths.outputs.shards) }}" in tests
    assert "SUPPORTX_TEST_SHARD: ${{ matrix.shard }}/${{ needs.backend-paths.outputs.count }}" in (
        tests
    )
    select = next(x for x in tests.splitlines() if "SUPPORTX_TEST_SELECT:" in x)
    assert (
        "${{ github.event_name == 'pull_request' && needs.backend-paths.outputs.partial == 'true' "
        "&& " in select
    ), select
    assert select.endswith("|| '' }}"), select


def test_a_shard_that_cannot_get_its_selection_fails_at_once() -> None:
    """Lane C's #437 review: a run sized for its selection must not fall back to a share of
    everything on its 1-2 shards (that only times out 20 minutes later)."""
    steps = _steps(_all_jobs()[SHARD_JOB])
    (download,) = [s for s in steps if any("name: test-selection" in line for line in s)]
    assert not any("continue-on-error" in line for line in download), download


def test_the_backend_check_requires_all_eight_shards_on_a_full_run() -> None:
    """A failed or cancelled shard still fails `backend`, and a queue or nightly run that ran
    fewer than 8 shards, or a selection, fails it too."""
    backend = "\n".join(_all_jobs()["backend"])
    assert "needs: [backend-checks, backend-tests, pdf, backend-paths]" in backend
    assert "SHARDS: ${{ needs.backend-paths.outputs.count }}" in backend
    assert '--shards "$SHARDS" --partial "$PARTIAL"' in backend
    assert (
        "PARTIAL: ${{ github.event_name == 'pull_request' && "
        "needs.backend-paths.outputs.partial == 'true' }}"
    ) in backend
    # The rule itself (all 8, no selection on a full run; a failed or cancelled shard fails) is
    # tested on the decision function in tests/test_ci_required_jobs.py.


def test_a_full_run_keeps_the_combined_coverage_threshold() -> None:
    text = (WORKFLOWS / "ci.yml").read_text()
    combined = text.split("- name: Coverage of all shards together", 1)[1].split("\n", 2)[1]
    assert "env.PARTIAL != 'true'" in combined
    assert "uv run coverage report --skip-covered --sort=cover" in text
    changed = text.split("- name: Coverage of the changed files against the nightly", 1)[1]
    assert "env.PARTIAL == 'true'" in changed.split("\n", 2)[1]
    assert "uv run python -m tooling.coverage_compare" in changed
    assert "name: backend-coverage-baseline" in text  # the nightly writes the baseline


def test_deployment_files_alone_never_start_the_backend_shards() -> None:
    """The Helm chart, k3s and k3d files and other workflows have their own jobs; the dev
    compose stack, the Makefile, the composite actions, ci.yml and pre-commit still count."""
    needs = ci_required.BACKEND
    for path in (
        "backend/app/main.py",
        "deploy/compose/docker-compose.yml",
        "Makefile",
        ".github/actions/changes/action.yml",
        ".github/workflows/ci.yml",
        ".pre-commit-config.yaml",
    ):
        assert needs.match(path), path
    for path in (
        "deploy/helm/supportx/values.yaml",
        "deploy/k3s/config-ha.yaml",
        "deploy/k3d/cluster.yaml",
        ".github/workflows/cluster.yml",
        "frontend/apps/console/src/main.tsx",
    ):
        assert not needs.match(path), path


def test_semgrep_runs_the_repos_own_rules_from_a_pinned_image() -> None:
    """Audit row 27: committed rules (works air-gapped), a pinned image, not yet required."""
    root = WORKFLOWS.parents[1]
    makefile = (root / "Makefile").read_text(encoding="utf-8")
    image = re.search(r"^SEMGREP_IMAGE := (\S+)$", makefile, re.MULTILINE)
    assert image is not None
    assert re.fullmatch(r"semgrep/semgrep:\d+\.\d+\.\d+@sha256:[0-9a-f]{64}", image.group(1))
    assert "--config .semgrep.yml" in makefile
    assert "--metrics=off" in makefile
    assert (root / ".semgrep.yml").is_file()
    security = (WORKFLOWS / "security.yml").read_text(encoding="utf-8")
    assert "run: make semgrep" in security
    assert "static analysis (Semgrep)" not in REQUIRED


# --- the e2e smoke suite (coordinator, 2026-11-13): one journey per critical area ------------

SMOKE = "e2e smoke (@smoke journeys)"
E2E_TESTS = WORKFLOWS.parents[1] / "frontend" / "e2e" / "tests"
# A test is in the suite by a Playwright tag: `@smoke` at the end of its title, or a
# `{ tag: '@smoke' }` (or a tag list holding it) in its details.
TITLE_TAG = re.compile(r"""\btest\(\s*(['"`])(?:(?!\1).)*?\s@smoke\1""")
DETAILS_TAG = re.compile(r"""\btag:\s*(?:\[[^\]]*)?['"]@smoke['"]""")
# The journeys the suite must keep (each file holds at least one tagged test).
SMOKE_SPECS = (
    "login",
    "sign-in-security",
    "incidents",
    "closing",  # the incident journey's resolve step
    "service-requests",
    "realtime",
    "realtime-security",
    "files",
    "api-keys",
    "roles",  # a role change taking effect
    "audit",
    "read-only",
    "knowledge-search",
)


def _smoke_count(text: str) -> int:
    return len(TITLE_TAG.findall(text)) + len(DETAILS_TAG.findall(text))


def test_the_smoke_job_runs_nightly_and_on_demand_only() -> None:
    """Never on a PR or in the merge queue: it is not a required check (no ruleset change)."""
    job = _all_jobs()[SMOKE]
    condition = _job_if(job)
    for needed in ("'schedule'", "'workflow_dispatch'"):
        assert needed in condition, f"{SMOKE}: runs on {needed}"
    for never in ("pull_request", "merge_group", "full-ci"):
        assert never not in condition, f"{SMOKE}: never on {never}"
    triggers = _triggers((WORKFLOWS / "stack-smoke.yml").read_text(encoding="utf-8").splitlines())
    assert {"schedule", "workflow_dispatch"} <= set(triggers)
    assert "merge_group" not in triggers
    text = "\n".join(job)
    assert "timeout-minutes: 30" in text
    assert "uses: ./.github/actions/playwright-in-image" in text
    run = text.split("args: |", 1)[1].split("env: |", 1)[0].split()
    assert run[:3] == ["test", "--grep", "@smoke"], run


def test_the_smoke_job_is_not_a_required_check() -> None:
    assert SMOKE not in REQUIRED
    assert SMOKE not in set(_required())


def test_the_smoke_suite_covers_every_journey_and_stays_small() -> None:
    """At least the 13 journeys, at most 16 tests: the suite cannot silently balloon."""
    counts = {
        path.name: _smoke_count(path.read_text(encoding="utf-8"))
        for path in sorted(E2E_TESTS.glob("*.spec.ts"))
    }
    missing = [name for name in SMOKE_SPECS if counts.get(f"{name}.spec.ts", 0) == 0]
    assert missing == [], f"journeys without a @smoke test: {missing}"
    total = sum(counts.values())
    assert 12 <= total <= 16, {name: n for name, n in counts.items() if n}


def test_the_frontend_jobs_can_never_pass_the_required_check_by_being_skipped() -> None:
    """The coordinator's condition on #591: only `mobile` may be skipped.

    `frontend checks` and `frontend builds` have no job-level `if:` and no `needs:`, so GitHub
    always runs them (a docs-only or mobile-only PR skips their steps, and they end `success`).
    The required `frontend` check accepts nothing but `success` from them, in the queue too.
    """
    jobs = _all_jobs()
    for name in ("frontend checks", TESTS_JOB, "frontend builds"):
        assert _job_if(jobs[name]) == "", name  # never skipped as a whole
        assert "needs:" not in "\n".join(jobs[name]), name
    frontend = "\n".join(jobs["frontend"])
    assert 'case "$MOBILE" in' in frontend
    assert "success|skipped" in frontend  # mobile's own path filter only
    assert '[ "${pair#*=}" != success ]' in frontend  # checks and builds: success or fail
    assert "frontend checks=$CHECKS" in frontend
    assert "frontend tests=$TESTS" in frontend
    assert "frontend builds=$BUILDS" in frontend


def test_a_manual_stack_smoke_run_can_name_one_spec_and_only_a_spec() -> None:
    """One spec alone on a fresh stack (the coordinator, field-access.spec), never a free argument.

    The input is a name checked against tests/<name>.spec.ts and an existing file before it
    reaches Playwright, so a flag or a path can't ride in. With it, one shard runs; without it
    (PRs, the nightly), the three shards as before.
    """
    text = (WORKFLOWS / "stack-smoke.yml").read_text(encoding="utf-8")
    dispatch = text.split("workflow_dispatch:", 1)[1].split("permissions:", 1)[0]
    assert "spec:" in dispatch
    assert "type: string" in dispatch
    assert "shard: ${{ fromJSON(inputs.spec != '' && '[1]' || '[1, 2, 3]') }}" in text
    step = text.split("name: This shard's spec files", 1)[1].split("- name:", 1)[0]
    assert "ONE_SPEC: ${{ inputs.spec }}" in step  # through the environment, never inlined
    assert "${{ inputs.spec }}" not in step.split("run: |", 1)[1]
    assert r'[[ "$ONE_SPEC" =~ ^tests/[a-z0-9-]+\.spec\.ts$ ]] && [ -f "e2e/$ONE_SPEC" ]' in step


SIGNIN = "sign-in journeys (@signin)"


def test_the_signin_journeys_run_on_every_pr_and_in_the_queue_never_skipped() -> None:
    """Haider's item 37: short enough to become a required check, so it must always report."""
    text = (WORKFLOWS / "signin.yml").read_text(encoding="utf-8")
    on = text.split("\non:\n", 1)[1].split("\n\n", 1)[0]
    assert "pull_request:" in on
    assert "merge_group:" in on
    job = _all_jobs()[SIGNIN]
    assert _job_if(job) == ""  # never skipped as a whole: a docs-only PR skips its steps
    body = "\n".join(job)
    assert "@signin" in body
    assert "timeout-minutes: 8" in body  # the journeys' own limit, inside the 10-minute target


def test_the_signin_suite_tags_the_sign_in_journeys() -> None:
    """Each sign-in journey keeps its @signin tag; the suite stays short."""
    tagged = {
        path.name: len(re.findall(r"""\btest\(\s*(['"`])(?:(?!\1).)*?@signin""", path.read_text()))
        for path in sorted(E2E_TESTS.glob("*.spec.ts"))
    }
    for spec in ("login", "sign-in-security", "confirm-identity", "sso"):
        assert tagged.get(f"{spec}.spec.ts", 0) >= 1, spec
    assert sum(tagged.values()) <= 8, {n: c for n, c in tagged.items() if c}


def test_the_changes_action_runs_everything_when_it_cannot_list_the_files() -> None:
    """#655 was dropped from the queue by a failed compare call (2026-12-02). Fail-safe: any error
    listing the files (a 404 included) runs the work; never a skip and never a failed step."""
    text = (WORKFLOWS.parent / "actions" / "changes" / "action.yml").read_text(encoding="utf-8")
    listing = [line for line in text.splitlines() if "files=$(gh api" in line]
    assert len(listing) == 2, listing  # the pull request's files and the merge group's compare
    for line in listing:
        assert line.strip().startswith("if ! files=$(gh api"), line
    body = text.split("unreadable() {", 1)[1]
    unreadable = re.split(r"\n\s*}\n", body, maxsplit=1)[0]  # up to the function's closing line
    assert 'echo "run=true"' in unreadable
    assert "exit 0" in unreadable
    assert "run=false" not in unreadable
    # The error is flattened to one line before it reaches ::warning (lane C's #702 note).
    flattened = "unreadable \"$(head -c 300 \"$errors\" | tr '\\n\\r' '  ')\""
    assert text.count(flattened) == 2


def _named_step(job: list[str], name: str) -> list[str]:
    found = [s for s in _steps(job) if any(x.strip() == f"- name: {name}" for x in s)]
    assert len(found) == 1, name
    return found[0]


def test_the_schema_checks_compare_with_the_merge_base_on_prs_and_the_group_base_in_the_queue() -> (
    None
):
    """Event schemas and the OpenAPI contract compare with the commit the code was built on.

    On a PR, `git merge-base HEAD origin/main`: an event or API field main added after the PR
    branched is never read as "removed" by a PR that did not touch it (#697, #700 and #701 failed
    on #684's event). In the merge queue, the group's own base: the real gate still catches a
    removal, or a clash with what main added. No silent fallback to main's tip (lane B, #704).
    """
    text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
    job = next(
        j for j in _jobs(text.splitlines()).values() if any("make events-check" in x for x in j)
    )
    checkout = "\n".join(_steps(job)[0])
    assert "fetch-depth: 0" in checkout  # the merge base needs the history
    base = "\n".join(
        _named_step(
            job, "Schema comparison base (merge base on PRs, the group's base in the queue)"
        )
    )
    assert 'if [ "$GITHUB_EVENT_NAME" = "merge_group" ]; then' in base
    assert 'base="$QUEUE_BASE"' in base
    assert "QUEUE_BASE: ${{ github.event.merge_group.base_sha }}" in base
    assert 'base=$(git merge-base HEAD "origin/${GITHUB_BASE_REF:-main}")' in base
    assert 'git cat-file -e "${base}^{commit}"' in base  # a missing base fails, never falls back
    assert "|| true" not in base
    for name, use in (
        ("Event schemas have no breaking change against the comparison base", "make events-check"),
        ("OpenAPI has no breaking change against the comparison base", "make openapi-diff"),
    ):
        step = "\n".join(_named_step(job, name))
        assert "BASE_SHA: ${{ steps.schema_base.outputs.sha }}" in step, name
        assert use in step, name
        assert "origin/${base_ref}" not in step, name
        assert "base_ref=" not in step, name
