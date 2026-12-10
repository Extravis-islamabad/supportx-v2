"""The Sign-in journeys' recovery-code watch and its artifact (#798, #872; the repo is public).

The coordinator's conditions: the refusal lines print on every run; the artifact is the API's
sign-in lines only, on failure only, kept 3 days, uploaded only when gitleaks found nothing; the
Keycloak server log never goes into an artifact.
"""

from pathlib import Path
from typing import Any

import yaml

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "signin.yml"


def _steps() -> dict[str, dict[str, Any]]:
    data: dict[str, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    job = next(iter(data["jobs"].values()))
    return {step["name"]: step for step in job["steps"] if "name" in step}


def test_the_watch_prints_on_every_run() -> None:
    watch = _steps()["Recovery-code watch (mfa_not_used refusals)"]
    assert watch["if"].startswith("${{ always()")  # a flake that passed on retry too
    assert "mfa_not_used_refusal" in watch["run"]
    assert "ci-log-lines.sh --redact" in watch["run"]


def test_the_artifact_is_filtered_scanned_short_lived_and_failure_only() -> None:
    steps = _steps()
    lines = steps["Sign-in lines for the artifact (failure only), checked by gitleaks"]
    assert lines["if"].startswith("${{ failure()")
    assert lines["continue-on-error"] is True  # a refused bundle never fails the job itself
    assert "gitleaks" in lines["env"]["GITLEAKS_IMAGE"]
    assert "--exit-code 1" in lines["run"]
    assert "grep -E" in lines["run"]  # filtered, never the whole log
    assert "ci-log-lines.sh --redact" in lines["run"]  # the callback's code and state redacted
    assert "chmod 777" not in lines["run"]
    upload = steps["Upload the sign-in lines (failure only, 3 days)"]
    assert upload["if"] == "${{ failure() && steps.signin-lines.outputs.clean == 'true' }}"
    assert upload["with"]["retention-days"] == 3
    assert upload["with"]["path"].endswith("api-sign-in.log")


def test_no_artifact_carries_the_keycloak_log() -> None:
    for step in _steps().values():
        if str(step.get("uses", "")).startswith("actions/upload-artifact"):
            assert "keycloak" not in str(step.get("with", {}).get("path", "")).lower()


def test_stack_smoke_watches_too_on_every_run() -> None:
    """#888's run 48531157243: the refusal recurred in a Stack smoke shard, passed on retry, and
    the failure-only diagnostics never printed it. Every job that runs the sign-in journeys
    watches on every run."""
    workflow = WORKFLOW.with_name("stack-smoke.yml")
    data: dict[str, Any] = yaml.safe_load(workflow.read_text(encoding="utf-8"))
    for name, job in data["jobs"].items():
        if not any("Playwright" in str(step.get("name", "")) for step in job.get("steps", [])):
            continue
        watch = [
            s
            for s in job["steps"]
            if s.get("name") == "Recovery-code watch (mfa_not_used refusals)"
        ]
        assert len(watch) == 1, name
        assert watch[0]["if"].startswith("${{ always()"), name
        assert "ci-log-lines.sh --redact" in watch[0]["run"], name
