"""No metric carries a tenant, a person or a record ID as a label (WP-014b, the coordinator).

A label like `tenant_id` or `connection_id` puts tenant-owned identifiers on /metrics, which every
operator reads, and makes one series per record, so the number of series grows without bound.
Per-record detail belongs on the record's own screen and in the logs. This walks every metric
call in the backend's source: OpenTelemetry instruments' `add`, `record` and `set` with a literal
attribute dict, and prometheus_client metrics' `labelnames`, and refuses such keys. Label values
come from code (a probe's name, a purpose, an outcome), never from a row.
"""

import ast
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOTS = [BACKEND / "app", BACKEND / "workers"]
# An ID of anything, a tenant, a person or an address: never a label key.
REFUSED = re.compile(r"(^|_)(id|ids|uuid|tenant|tenants|user|users|email|person|host|ip|url)$")
INSTRUMENT_CALLS = {"add", "record", "set"}
PROMETHEUS_TYPES = {"Counter", "Gauge", "Histogram", "Summary", "Info", "Enum"}


def _sources() -> list[Path]:
    return [p for root in ROOTS for p in root.rglob("*.py") if "/tests/" not in str(p)]


def _keys(node: ast.expr) -> list[str]:
    if isinstance(node, ast.Dict):
        return [
            k.value for k in node.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)
        ]
    return []


def _labelnames(call: ast.Call) -> list[str]:
    for keyword in call.keywords:
        if keyword.arg == "labelnames" and isinstance(keyword.value, ast.List | ast.Tuple):
            return [str(e.value) for e in keyword.value.elts if isinstance(e, ast.Constant)]
    if len(call.args) >= 3 and isinstance(call.args[2], ast.List | ast.Tuple):
        return [str(e.value) for e in call.args[2].elts if isinstance(e, ast.Constant)]
    return []


def _found() -> list[tuple[str, int, str]]:
    found: list[tuple[str, int, str]] = []
    for path in _sources():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            keys: list[str] = []
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr in INSTRUMENT_CALLS:
                named = [k.value for k in node.keywords if k.arg == "attributes"]
                for arg in [*node.args[1:2], *named]:
                    keys += _keys(arg)
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if name in PROMETHEUS_TYPES:
                keys += _labelnames(node)
            rel = str(path.relative_to(BACKEND))
            found += [(rel, node.lineno, key) for key in keys]
    return found


def test_the_walk_sees_the_known_labels() -> None:
    """The walk is not vacuous: it finds labels we know exist (the cipher's purpose, a consumer)."""
    keys = {key for _, _, key in _found()}
    assert {"purpose", "consumer"} <= keys, sorted(keys)


def test_no_metric_label_is_an_id_a_tenant_or_a_person() -> None:
    refused = [f"{path}:{line} {key}" for path, line, key in _found() if REFUSED.search(key)]
    assert refused == [], "labels that name a record, a tenant or a person:\n" + "\n".join(refused)


def test_the_rule_refuses_what_it_should() -> None:
    for bad in ["connection_id", "tenant_id", "tenant", "user", "ci_ids", "email", "host"]:
        assert REFUSED.search(bad), bad
    for fine in ["dependency", "outcome", "purpose", "kind", "status", "reason", "stream"]:
        assert not REFUSED.search(fine), fine
