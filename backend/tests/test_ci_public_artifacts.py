"""Public artifacts (the repository is public; Haider 12-25, option A).

Reports from failed sign-in runs held Playwright traces: the test passwords typed into the form,
Keycloak and SupportX session cookies, the CSRF token, OAuth codes. A Playwright HTML report holds
them even with traces off: its step titles read `Fill "<the value>"` and its error-context page
snapshot lists every text box's value (checked locally on 1.65.2). Anyone signed in to GitHub can
download an artifact. So CI records no trace or video, a Playwright job uploads only its failure
screenshots, for 3 days, and every other upload of a browser test's output excludes traces,
videos and network logs. For a full report, run the suite locally.
"""

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
CONFIG = (ROOT / "frontend" / "e2e" / "playwright.config.ts").read_text(encoding="utf-8")
SCREENSHOTS = "frontend/e2e/test-results/**/*.png"
EXCLUDED = ("!**/*.zip", "!**/*.webm", "!**/*.har", "!**/trace*")


def _uploads() -> list[tuple[str, dict[str, Any], dict[str, Any]]]:
    """Every upload-artifact step: (workflow, step, its `with`)."""
    workflows = [(p.name, yaml.safe_load(p.read_text(encoding="utf-8"))) for p in WORKFLOWS]
    return [
        (name, step, step.get("with") or {})
        for name, workflow in workflows
        for job in (workflow.get("jobs") or {}).values()
        for step in job.get("steps") or []
        if "actions/upload-artifact" in str(step.get("uses", ""))
    ]


def _paths(given: dict[str, Any]) -> list[str]:
    return [line.strip() for line in str(given.get("path", "")).splitlines() if line.strip()]


def test_ci_never_records_a_trace_or_a_video() -> None:
    assert "trace: process.env.CI ? 'off' :" in CONFIG
    assert "video: 'off'" in CONFIG


def test_no_upload_carries_a_playwright_report_or_its_error_context() -> None:
    for name, _step, given in _uploads():
        for line in _paths(given):
            assert "playwright-report" not in line, f"{name}: {given['name']}"
            assert "error-context" not in line, f"{name}: {given['name']}"
            assert not line.endswith(("results.json", "test-results")), f"{name}: {line}"


def test_a_playwright_job_uploads_only_its_failure_screenshots_for_three_days() -> None:
    screens = [
        (name, step, given)
        for name, step, given in _uploads()
        if any("test-results" in line for line in _paths(given))
    ]
    assert len(screens) == 4  # signin, stack smoke core and smoke, k3d
    for name, step, given in screens:
        assert _paths(given) == [SCREENSHOTS], f"{name}: {given['name']}"
        assert "failure()" in str(step.get("if", "")), f"{name}: {given['name']}"
        assert "always()" not in str(step.get("if", "")), f"{name}: {given['name']}"
        assert given.get("retention-days") == 3, f"{name}: {given['name']}"


def test_every_other_browser_upload_excludes_traces_videos_and_network_logs() -> None:
    browser = [
        (name, given)
        for name, _step, given in _uploads()
        if any("ui-screens" in line or "visual-matrix" in line for line in _paths(given))
    ]
    assert len(browser) == 3  # the UI screens, the visual matrix's shards and its whole
    for name, given in browser:
        for pattern in EXCLUDED:
            assert pattern in _paths(given), f"{name}: {given['name']} lacks {pattern}"
