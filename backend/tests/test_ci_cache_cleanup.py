"""The CI cache cleanup workflow (Haider 12-25; lane B's security review): safe by construction.

It runs on a closed PR and nightly, deletes only caches nobody restores again, and never main's
(queue runs restore main's, which only the nightly writes). It must never run with a fork's code
or more rights than deleting caches: no pull_request_target, no checkout, `permissions: {}` at
the top and `actions: write` only on its jobs, the ref only through an env var.
"""

from pathlib import Path

WORKFLOW = (
    Path(__file__).resolve().parents[2] / ".github" / "workflows" / "ci-cache-cleanup.yml"
).read_text(encoding="utf-8")


def test_it_never_runs_a_forks_code_or_with_more_than_cache_rights() -> None:
    assert "pull_request_target" not in WORKFLOW
    assert "actions/checkout" not in WORKFLOW
    assert "\npermissions: {}\n" in WORKFLOW  # nothing by default, at the top
    jobs = WORKFLOW.split("\njobs:\n", 1)[1]
    assert jobs.count("permissions:\n      actions: write\n") == 2  # each job, that alone
    assert "contents:" not in jobs
    assert "uses:" not in WORKFLOW  # the runner's gh only: no third-party action
    assert "github.event.pull_request.head.repo.full_name == github.repository" in WORKFLOW


def test_the_ref_reaches_the_script_through_the_environment_only() -> None:
    run_blocks = [part.split("\n\n", 1)[0] for part in WORKFLOW.split("run: |")[1:]]
    for block in run_blocks:
        assert "${{" not in block  # no expression interpolated into a shell script
    assert "REF: refs/pull/${{ github.event.pull_request.number }}/merge" in WORKFLOW


def test_main_is_never_swept_and_a_manual_run_is_a_dry_run() -> None:
    assert 'startswith("refs/heads/gh-readonly-queue/")' in WORKFLOW
    assert '"$ref" = "refs/heads/main"' in WORKFLOW  # the hard guard
    assert "default: true" in WORKFLOW.split("dry_run:", 1)[1].split("\n\n", 1)[0]
