"""The sign-in server reads the installation's trusted CA certificates and can start (D-250).

With KC_TRUSTSTORE_PATHS set, Keycloak writes its combined trust store to
data/keycloak-truststore.p12 at every start. The chart's root filesystem is read-only, so without
a writable data folder Keycloak exits ("Failed to save truststore ... Read-only file system"):
#1103's first k3d install never became ready. The chart keeps KC_TRUSTSTORE_PATHS on the mounted
Secret only, and data is an emptyDir, in every profile.
"""

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

CHART = Path(__file__).resolve().parents[2] / "deploy" / "helm" / "supportx"
BASE = (
    "--set", "publicUrl=https://x.example.com", "--set", "routing.hostnames={x.example.com}",
    "--set", "routing.gateway.tlsSecret=t",
)  # fmt: skip
PROFILES = ("values.yaml", "values-dev.yaml", "values-single-node.yaml", "values-ha.yaml")
TRUST_DIR = "/opt/keycloak/conf/truststores"

# Rendering needs Helm and the chart's fetched dependencies (`make chart-deps`): the chart job.
pytestmark = pytest.mark.skipif(
    shutil.which("helm") is None
    or not list((CHART / "charts").glob("nats-*.tgz"))
    or not list((CHART / "charts").glob("valkey-*.tgz")),
    reason="needs Helm and the chart's dependencies (make chart-deps); run by the chart job",
)


def _keycloak(profile: str) -> dict[str, Any]:  # Any: a rendered manifest
    done = subprocess.run(  # noqa: S603 - the test's own helm call
        ["helm", "template", "supportx", str(CHART), "-n", "supportx", *BASE,  # noqa: S607
         "-f", str(CHART / profile)],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    for doc in yaml.safe_load_all(done.stdout):
        if (
            doc
            and doc.get("kind") == "Deployment"
            and doc["metadata"]["name"].endswith("-keycloak")
        ):
            found: dict[str, Any] = doc
            return found
    msg = "no Keycloak Deployment rendered"
    raise AssertionError(msg)


@pytest.mark.parametrize("profile", PROFILES)
def test_keycloak_trusts_the_mounted_secret_and_may_write_its_trust_store(profile: str) -> None:
    pod = _keycloak(profile)["spec"]["template"]["spec"]
    [server] = [c for c in pod["containers"] if c["name"] == "keycloak"]
    env = {e["name"]: e.get("value") for e in server["env"]}
    assert env["KC_TRUSTSTORE_PATHS"] == TRUST_DIR  # the mounted Secret only
    mounts = {m["mountPath"]: m for m in server["volumeMounts"]}
    assert mounts[TRUST_DIR]["readOnly"] is True
    volumes = {v["name"]: v for v in pod["volumes"]}
    secret = volumes[mounts[TRUST_DIR]["name"]]["secret"]
    assert secret["secretName"].endswith("-keycloak-trusted-cas")
    assert secret["optional"] is True  # none until the operator's first `trust apply`
    # The read-only root needs a writable data folder for the combined trust store.
    assert server["securityContext"]["readOnlyRootFilesystem"] is True
    data = mounts["/opt/keycloak/data"]
    assert not data.get("readOnly", False)
    assert "emptyDir" in volumes[data["name"]]
