"""The monitoring chart's alert rules and their runbook stay in step (WP-014b).

deploy/scripts/check-alert-rules.py holds the check; this runs it in CI's chart job (the
"Chart guard tests" step, which has the backend's environment and so PyYAML) and proves it
catches what it should.
"""

import importlib.util
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "deploy" / "scripts" / "check-alert-rules.py"


def _checker() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_alert_rules", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_rule_has_a_severity_summary_and_runbook_section() -> None:
    assert _checker().problems() == []


def test_the_check_catches_a_bad_rule(tmp_path: Path) -> None:
    rules = tmp_path / "rules"
    rules.mkdir()
    (rules / "x.yaml").write_text(
        "groups:\n"
        "  - name: x\n"
        "    rules:\n"
        "      - alert: NoSeverity\n"
        "        expr: vector(1)\n"
        "        annotations: {summary: s, runbook_url: docs/runbooks/alerts.md#noseverity}\n"
        "      - alert: WrongAnchor\n"
        "        expr: vector(1)\n"
        "        labels: {severity: critical}\n"
        "        annotations: {summary: s, runbook_url: docs/runbooks/alerts.md#other}\n",
        encoding="utf-8",
    )
    runbook = tmp_path / "alerts.md"
    runbook.write_text("# Alerts\n\n## NoSeverity\n\n## Orphan\n", encoding="utf-8")

    found = "\n".join(_checker().problems(rules, runbook))

    assert "NoSeverity: severity must be one of" in found
    assert "WrongAnchor: runbook_url must be 'docs/runbooks/alerts.md#wronganchor'" in found
    assert "WrongAnchor: no section `## WrongAnchor`" in found
    assert "section `## Orphan` has no alert rule" in found
