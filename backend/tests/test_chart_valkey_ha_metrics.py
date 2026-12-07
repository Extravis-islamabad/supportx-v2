"""HA Valkey exports metrics (WP-014b): redis_exporter beside each server, like single-node.

Each valkeyHa pod runs a `metrics` container on 9121, which the app chart's metrics-ingress policy
already opens and the monitoring chart's `valkey` job scrapes. Its password comes from the Secret
(never an argument or a literal), it speaks TLS to the pod's own server when TLS is on, and it
has no readiness probe, so the pod's readiness stays the server's and the sentinel's (ready.sh).
"""

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

CHART = Path(__file__).resolve().parents[2] / "deploy" / "helm" / "supportx"
HA = ("-f", str(CHART / "values-ha.yaml"), "--set", "publicUrl=https://x.example.com",
      "--set", "routing.tls.secretName=t")  # fmt: skip

pytestmark = pytest.mark.skipif(
    shutil.which("helm") is None or not list((CHART / "charts").glob("nats-*.tgz")),
    reason="needs Helm and the chart's dependencies (make chart-deps); run by the chart job",
)


def _valkey_pod(*values: str) -> dict[str, Any]:
    out = subprocess.run(  # noqa: S603 - the test's own helm call
        ["helm", "template", "supportx", str(CHART), "-n", "supportx", *HA, *values],  # noqa: S607
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    for doc in yaml.safe_load_all(out):
        if doc and doc["kind"] == "StatefulSet" and doc["metadata"]["name"] == "supportx-valkey":
            spec: dict[str, Any] = doc["spec"]["template"]["spec"]
            return spec
    pytest.fail("no HA Valkey StatefulSet rendered")


def _container(spec: dict[str, Any], name: str) -> dict[str, Any]:
    found: dict[str, Any] = next(c for c in spec["containers"] if c["name"] == name)
    return found


def test_each_ha_valkey_pod_exports_metrics_with_the_secret_password() -> None:
    spec = _valkey_pod()
    exporter = _container(spec, "metrics")
    assert exporter["ports"] == [{"name": "metrics", "containerPort": 9121}]
    env = {e["name"]: e for e in exporter["env"]}
    assert env["REDIS_PASSWORD"]["valueFrom"]["secretKeyRef"]["key"] == "valkey-password"
    assert "value" not in env["REDIS_PASSWORD"]
    assert not exporter.get("args")
    assert not exporter.get("command")
    # values-ha.yaml has TLS on: the exporter verifies its own server with the internal CA.
    assert env["REDIS_ADDR"]["value"] == "rediss://localhost:6379"
    assert env["REDIS_EXPORTER_TLS_CA_CERT_FILE"]["value"] == "/tls-ca/ca.crt"
    assert "readinessProbe" not in exporter
    assert exporter["securityContext"]["readOnlyRootFilesystem"] is True
    assert exporter["securityContext"]["capabilities"]["drop"] == ["ALL"]
    # The server's and the sentinel's ports and readiness are unchanged.
    valkey, sentinel = _container(spec, "valkey"), _container(spec, "sentinel")
    assert valkey["readinessProbe"]["exec"]["command"] == ["/bin/sh", "/scripts/ready.sh"]
    assert sentinel["ports"] == [{"name": "sentinel", "containerPort": 26379}]


def test_without_tls_the_exporter_speaks_plain_and_can_be_turned_off() -> None:
    plain = _container(_valkey_pod("--set", "valkeyHa.tls.enabled=false"), "metrics")
    env = {e["name"]: e for e in plain["env"]}
    assert env["REDIS_ADDR"]["value"] == "redis://localhost:6379"
    assert "REDIS_EXPORTER_TLS_CA_CERT_FILE" not in env
    off = _valkey_pod("--set", "valkeyHa.exporter.enabled=false")
    assert [c["name"] for c in off["containers"]] == ["valkey", "sentinel"]
