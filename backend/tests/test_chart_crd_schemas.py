"""The chart's CRD schemas are vendored, pinned and read locally by kubeconform (12-25).

A download of two CRD schemas that gave up dropped queue run 51748847710 (#1079); the coordinator
chose vendoring: deploy/helm/schemas holds every CRD schema the chart renders, each checked
against the sha256 in its README, and chart-lint.sh reads them before anything remote.
"""

import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "deploy" / "helm" / "schemas"
TEMPLATES = ROOT / "deploy" / "helm" / "supportx" / "templates"
LINT = ROOT / "deploy" / "scripts" / "chart-lint.sh"
ROW = re.compile(r"^\| `([^`]+\.json)` \| `([0-9a-f]{64})` \|$")
# Built into Kubernetes (kubeconform's default schemas): never vendored.
BUILT_IN = re.compile(r"^(v1|apps|batch|policy|autoscaling|[a-z.]*k8s\.io)$")
GATEWAY_GROUP = "gateway.networking.k8s.io"  # a CRD, though its group ends in k8s.io


def _pinned() -> dict[str, str]:
    rows = (ROW.match(line) for line in (SCHEMAS / "README.md").read_text().splitlines())
    return {m.group(1): m.group(2) for m in rows if m}


def test_every_vendored_schema_matches_its_pinned_sha256() -> None:
    pinned = _pinned()
    files = {str(p.relative_to(SCHEMAS)) for p in SCHEMAS.rglob("*.json")}
    assert files, "no vendored schemas"
    assert set(pinned) == files, "every file listed in the README, and nothing else"
    for name, digest in pinned.items():
        assert hashlib.sha256((SCHEMAS / name).read_bytes()).hexdigest() == digest, name


def test_kubeconform_reads_the_vendored_schemas_first_and_nothing_remote_for_crds() -> None:
    text = LINT.read_text()
    local = text.index('-schema-location "$CRD_SCHEMAS/')
    default = text.index("-schema-location default \\")
    assert local < default, "the vendored location comes before the default one"
    assert "CRDs-catalog" not in text.split("CRD_SCHEMAS=", 1)[1], "no remote CRD catalog"


def test_every_crd_the_templates_render_has_a_vendored_schema() -> None:
    wanted: set[str] = set()
    pair = re.compile(r"^apiVersion:\s*([a-z0-9.\-]+)/(v[0-9a-z]+)\s*\nkind:\s*(\w+)", re.MULTILINE)
    for path in TEMPLATES.rglob("*.yaml"):
        for group, version, kind in pair.findall(path.read_text()):
            if group == GATEWAY_GROUP or not BUILT_IN.match(group):
                wanted.add(f"{group}/{kind.lower()}_{version}.json")
    assert wanted, "the pattern found no CRD: it no longer matches the templates"
    missing = sorted(w for w in wanted if not (SCHEMAS / w).is_file())
    assert missing == [], f"add these schemas (deploy/helm/schemas/README.md): {missing}"
