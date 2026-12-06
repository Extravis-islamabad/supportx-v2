"""Check the monitoring chart's alert rules against the alert runbook (WP-014b).

Every rule in deploy/helm/supportx-monitoring/files/rules/*.yaml must have a `severity` label
(critical or warning), a `summary`, and a `runbook_url` of docs/runbooks/alerts.md#<alert name in
lower case> whose section exists; every runbook section must belong to a rule. Run by
deploy/scripts/chart-lint.sh and by backend/tests/test_chart_monitoring.py (CI's chart job):

    uv run --project backend python deploy/scripts/check-alert-rules.py

Needs PyYAML (in the backend's locked dev environment). Exits 1 with one line per problem.
"""

# A standalone script under deploy/scripts (no package), loaded by path from the chart test.
# ruff: noqa: INP001
import re
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
RULES = ROOT / "deploy/helm/supportx-monitoring/files/rules"
RUNBOOK = ROOT / "docs/runbooks/alerts.md"
RUNBOOK_PATH = "docs/runbooks/alerts.md"
SEVERITIES = {"critical", "warning"}


def anchors(markdown: str) -> set[str]:
    """GitHub's heading anchors: lower case, punctuation dropped, spaces to hyphens."""
    found = set()
    for line in markdown.splitlines():
        match = re.match(r"^#{1,6}\s+(.*?)\s*$", line)
        if match:
            text = re.sub(r"[^\w\- ]", "", match.group(1).lower())
            found.add(text.replace(" ", "-"))
    return found


def _rule_problems(rule: dict[str, Any], where: str, sections: set[str]) -> list[str]:
    """What is wrong with one alerting rule (Any: a parsed YAML mapping, checked here)."""
    out: list[str] = []
    name = str(rule["alert"])
    if not str(rule.get("expr") or "").strip():
        out.append(f"{where}: no expr")
    severity = (rule.get("labels") or {}).get("severity")
    if severity not in SEVERITIES:
        out.append(f"{where}: severity must be one of {sorted(SEVERITIES)}, not {severity!r}")
    notes = rule.get("annotations") or {}
    if not str(notes.get("summary") or "").strip():
        out.append(f"{where}: no summary")
    expected = f"{RUNBOOK_PATH}#{name.lower()}"
    if notes.get("runbook_url") != expected:
        out.append(f"{where}: runbook_url must be {expected!r}, not {notes.get('runbook_url')!r}")
    if name.lower() not in sections:
        out.append(f"{where}: no section `## {name}` in {RUNBOOK_PATH}")
    return out


def problems(rules_dir: Path = RULES, runbook: Path = RUNBOOK) -> list[str]:
    """Everything wrong with the rules, as human-readable lines (empty when all is well)."""
    text = runbook.read_text(encoding="utf-8")
    sections = anchors(text)
    files = sorted(rules_dir.glob("*.yaml"))
    if not files:
        return [f"{rules_dir}: no rule files"]
    out: list[str] = []
    alerts: dict[str, str] = {}
    for path in files:
        groups = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("groups")
        if not isinstance(groups, list) or not groups:
            out.append(f"{path.name}: no `groups`")
            continue
        for rule in (r for group in groups for r in group.get("rules") or []):
            name = rule.get("alert")
            if not name:
                out.append(f"{path.name}: only alerting rules belong here")
                continue
            where = f"{path.name}: {name}"
            if name in alerts:
                out.append(f"{where}: also defined in {alerts[name]}")
            alerts[name] = path.name
            out.extend(_rule_problems(rule, where, sections))
    known = {name.lower() for name in alerts}
    for line in text.splitlines():
        match = re.match(r"^##\s+(\S+)\s*$", line)
        if match and match.group(1).lower() not in known:
            out.append(f"{RUNBOOK_PATH}: section `## {match.group(1)}` has no alert rule")
    return out


def main() -> int:
    """Report the problems; exit 1 if there are any."""
    found = problems()
    for line in found:
        sys.stderr.write(f"alert rules: {line}\n")
    if found:
        return 1
    sys.stdout.write("alert rules: every rule has a severity, a summary and a runbook section\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
