"""How Deployments roll on an upgrade, per profile (#916; the coordinator, 12-13).

Every helm revision rolls every SupportX Deployment at once: their pods wait on that revision's
migrate Job. With a surge pod each, a re-run of `supportx-install up` asked a 4 vCPU node for
about 1.7 vCPU more than the running install, and the rollouts missed their progress deadline.
So a single server stops each old pod before its new one starts (values-single-node `rollout`),
and no Deployment there is left on Kubernetes' default 25 % surge. HA keeps surging: it has the
room, and its services stay up through a rollout.
"""

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

CHART = Path(__file__).resolve().parents[2] / "deploy" / "helm" / "supportx"
HOST = (
    "--set", "publicUrl=https://supportx.example.com",
    "--set", "routing.hostnames={supportx.example.com}",
    "--set", "routing.gateway.tlsSecret=supportx-tls",
)  # fmt: skip
SINGLE = ("-f", str(CHART / "values-single-node.yaml"), *HOST)
POC = (*SINGLE, "-f", str(CHART / "values-poc.yaml"))
# The licence worker renders only with the signed licence file (the POC's on-prem mode).
LICENCE = (*POC, "--set", "app.entitlementProvider=licence_file")
HA = ("-f", str(CHART / "values-ha.yaml"), *HOST)

pytestmark = pytest.mark.skipif(
    shutil.which("helm") is None or not list((CHART / "charts").glob("nats-*.tgz")),
    reason="needs Helm and the chart's dependencies (make chart-deps); run by the chart job",
)


def _deployments(*args: str) -> dict[str, dict]:  # type: ignore[type-arg]  # manifests, YAML
    rendered = subprocess.run(  # noqa: S603 - the test's own helm call
        ["helm", "template", "supportx", str(CHART), "-n", "supportx", "--skip-tests", *args],  # noqa: S607
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    return {
        doc["metadata"]["name"]: doc
        for doc in yaml.safe_load_all(rendered)
        if doc and doc.get("kind") == "Deployment"
    }


@pytest.mark.parametrize("args", [SINGLE, POC, LICENCE], ids=["single-node", "poc", "licence"])
def test_a_single_server_never_surges(args: tuple[str, ...]) -> None:
    deployments = _deployments(*args)
    assert "supportx-api" in deployments
    for name, doc in deployments.items():
        strategy = doc["spec"].get("strategy")
        assert strategy, f"{name} has no strategy: Kubernetes would surge 25 %"
        if strategy["type"] == "Recreate":
            continue
        assert strategy["rollingUpdate"] == {"maxSurge": 0, "maxUnavailable": 1}, name


def test_the_licence_worker_is_covered() -> None:
    assert "supportx-licence-worker" in _deployments(*LICENCE)


def test_ha_keeps_its_surge() -> None:
    deployments = _deployments(*HA)
    ours = [n for n in deployments if not n.startswith("supportx-seaweedfs")]
    assert "supportx-api" in ours
    for name in ours:
        rolling = deployments[name]["spec"]["strategy"]["rollingUpdate"]
        assert rolling == {"maxSurge": 1, "maxUnavailable": 0}, name
