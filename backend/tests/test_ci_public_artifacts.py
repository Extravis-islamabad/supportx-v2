"""Public artifacts (the repository is public; Haider 12-25).

Reports from failed sign-in runs held Playwright traces: the test passwords typed into the form,
Keycloak and SupportX session cookies, the CSRF token, OAuth codes. Anyone signed in to GitHub
can download an artifact. So CI never records a trace or video, every upload of a browser test's
output excludes them anyway, and a Playwright report goes up only on failure, for 3 days.
"""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
CONFIG = (ROOT / "frontend" / "e2e" / "playwright.config.ts").read_text(encoding="utf-8")
EXCLUDED = ("!**/*.zip", "!**/*.webm", "!**/*.har", "!**/trace*")


def _uploads() -> list[tuple[str, dict[str, object], dict[str, object]]]:
    """Every upload-artifact step: (workflow, step, its `with`)."""
    workflows = [(p.name, yaml.safe_load(p.read_text(encoding="utf-8"))) for p in WORKFLOWS]
    return [
        (name, step, step.get("with") or {})
        for name, workflow in workflows
        for job in (workflow.get("jobs") or {}).values()
        for step in job.get("steps") or []
        if "actions/upload-artifact" in str(step.get("uses", ""))
    ]


def _browser_output(given: dict[str, object]) -> bool:
    """An upload of what a browser test wrote: a report, screenshots, the visual matrix."""
    return any(
        "e2e" in line or line.startswith("visual-matrix")
        for line in str(given.get("path", "")).splitlines()
    )


def test_ci_never_records_a_trace_or_a_video() -> None:
    assert "trace: process.env.CI ? 'off' :" in CONFIG
    assert "video: 'off'" in CONFIG
    assert not re.search(r"video:\s*'(on|retain-on-failure|on-first-retry)'", CONFIG)


def test_every_browser_upload_excludes_traces_videos_and_network_logs() -> None:
    browser = [(name, given) for name, _step, given in _uploads() if _browser_output(given)]
    assert len(browser) >= 6  # the four reports, the UI screens, the visual matrix
    for name, given in browser:
        lines = str(given["path"]).splitlines()
        for pattern in EXCLUDED:
            assert pattern in lines, f"{name}: {given['name']} lacks {pattern}"


def test_a_playwright_report_goes_up_only_on_failure_for_three_days() -> None:
    reports = [
        (name, step, given)
        for name, step, given in _uploads()
        if str(given.get("name", "")).startswith("playwright-report")
    ]
    assert len(reports) == 4  # signin, stack smoke core and smoke, k3d
    for name, step, given in reports:
        assert "failure()" in str(step.get("if", "")), f"{name}: {given['name']}"
        assert "always()" not in str(step.get("if", "")), f"{name}: {given['name']}"
        assert given.get("retention-days") == 3, f"{name}: {given['name']}"
