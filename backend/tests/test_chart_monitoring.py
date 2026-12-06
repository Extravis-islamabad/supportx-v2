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


def _secret_env() -> ModuleType:
    path = ROOT / "deploy" / "scripts" / "check-secret-env.py"
    spec = importlib.util.spec_from_file_location("check_secret_env", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


POD = """\
apiVersion: apps/v1
kind: Deployment
metadata: {{name: x}}
spec:
  template:
    spec:
      initContainers:
        - name: init
          env: [{{name: {init_name}, value: {init_value}}}]
      containers:
        - name: app
          env:
            - name: {name}
              value: {value}
"""


def test_a_literal_password_in_a_pod_is_refused() -> None:
    check = _secret_env()
    render = POD.format(
        init_name="LOG_LEVEL", init_value="info", name="DB_PASSWORD", value="hunter2"
    )
    expected = (
        "<render>: Deployment/x container app env DB_PASSWORD: "
        "a secret-like name with a literal value (use valueFrom)"
    )
    assert check.findings(render) == [expected]


def test_literal_secrets_are_found_in_init_containers_and_urls() -> None:
    check = _secret_env()
    render = POD.format(
        init_name="API_TOKEN", init_value="abc", name="DATABASE_URL", value="postgres://u:pw@db/x"
    )
    found = "\n".join(check.findings(render))
    assert "container init env API_TOKEN: a secret-like name" in found
    assert "container app env DATABASE_URL: a URL with a literal password" in found


def test_references_files_and_lookalike_names_pass() -> None:
    check = _secret_env()
    ok = [
        ("SUPPORTX_KEYCLOAK_URL", "http://keycloak:8080"),  # KEYCLOAK is not the word KEY
        ("SUPPORTX_SIGN_IN_ADDRESSES_KEY_FILE", "/keys/private-key.pem"),  # a mounted file
        ("NATS_URL", "nats://supportx:$(SUPPORTX_SECRET_NATS_PASSWORD)@nats:4222"),  # a reference
    ]
    for name, value in ok:
        render = POD.format(init_name="LOG_LEVEL", init_value="info", name=name, value=value)
        assert check.findings(render) == [], name
