"""Folder pickup's volume in the chart (D-248; ADR-059 "Folder pickup"; the coordinator's review).

The folders reach the consumers worker only (the API and every other pod never mount them),
read-only unless the operator turns the archive on; nothing is mounted or set while no folder is
listed; a folder list without a volume, or with two, is refused at render.
"""

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

CHART = Path(__file__).resolve().parents[2] / "deploy" / "helm" / "supportx"
BASE = (
    "--set", "publicUrl=https://x.example.com", "--set", "routing.tls.secretName=t",
    "-f", str(CHART / "values-single-node.yaml"),
)  # fmt: skip
TENANT = "01900000-0000-7000-8000-000000000001"
FOLDERS = (
    "--set-json",
    "importPickup.folders="
    + json.dumps([{"name": "EPM exports", "tenant": TENANT, "path": "bank/epm"}]),
)
ROOT = "/var/lib/supportx/pickup"

pytestmark = pytest.mark.skipif(
    shutil.which("helm") is None or not list((CHART / "charts").glob("nats-*.tgz")),
    reason="needs Helm and the chart's dependencies (make chart-deps); run by the chart job",
)


def _render(*extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - the test's own helm call
        ["helm", "template", "supportx", str(CHART), "-n", "supportx", *BASE, *extra],  # noqa: S607
        capture_output=True, text=True, check=False,
    )  # fmt: skip


def _docs(out: str) -> list[dict[str, Any]]:
    return [d for d in yaml.safe_load_all(out) if isinstance(d, dict)]


def _pod_specs(docs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Every workload's pod spec by its name."""
    found: dict[str, dict[str, Any]] = {}
    for doc in docs:
        spec = doc.get("spec", {})
        template = spec.get("template") or spec.get("jobTemplate", {}).get("spec", {}).get(
            "template"
        )
        if template:
            found[doc["metadata"]["name"]] = template["spec"]
    return found


def _pickup_mounts(pod: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        mount
        for container in [*pod.get("containers", []), *pod.get("initContainers", [])]
        for mount in container.get("volumeMounts", [])
        if mount["name"] == "import-pickup"
    ]


def _env(docs: list[dict[str, Any]]) -> dict[str, str]:
    env: dict[str, str] = {}
    for doc in docs:
        if doc.get("kind") == "ConfigMap":
            env.update(doc.get("data") or {})
    return env


def test_nothing_is_mounted_or_set_while_no_folder_is_listed() -> None:
    done = _render()
    assert done.returncode == 0, done.stderr
    docs = _docs(done.stdout)
    assert all(not _pickup_mounts(pod) for pod in _pod_specs(docs).values())
    assert not any(key.startswith("SUPPORTX_IMPORT_PICKUP") for key in _env(docs))


def test_only_the_consumers_worker_mounts_the_folders_read_only() -> None:
    done = _render(*FOLDERS, "--set", "importPickup.hostPath=/srv/epm-share")
    assert done.returncode == 0, done.stderr
    docs = _docs(done.stdout)
    mounted = {name: _pickup_mounts(pod) for name, pod in _pod_specs(docs).items()}
    holders = [name for name, mounts in mounted.items() if mounts]
    assert holders == ["supportx-consumers"], holders  # never the API, never another worker
    (mount,) = mounted["supportx-consumers"]
    assert mount == {"name": "import-pickup", "mountPath": ROOT, "readOnly": True}
    pod = _pod_specs(docs)["supportx-consumers"]
    assert pod["securityContext"]["runAsNonRoot"] is True
    container = pod["containers"][0]
    assert container["securityContext"]["readOnlyRootFilesystem"] is True
    (volume,) = [v for v in pod["volumes"] if v["name"] == "import-pickup"]
    assert volume["hostPath"] == {"path": "/srv/epm-share", "type": "Directory"}
    env = _env(docs)
    assert env["SUPPORTX_IMPORT_PICKUP_ROOT"] == ROOT
    assert json.loads(env["SUPPORTX_IMPORT_PICKUP_FOLDERS"]) == [
        {"name": "EPM exports", "tenant": TENANT, "path": "bank/epm"}
    ]
    assert env["SUPPORTX_IMPORT_PICKUP_ARCHIVE"] == "false"


def test_the_archive_makes_the_consumers_mount_writable_and_a_claim_follows() -> None:
    done = _render(
        *FOLDERS,
        "--set", "importPickup.existingClaim=epm-share",
        "--set", "importPickup.archive=true",
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    pod = _pod_specs(_docs(done.stdout))["supportx-consumers"]
    (mount,) = _pickup_mounts(pod)
    assert mount["readOnly"] is False
    (volume,) = [v for v in pod["volumes"] if v["name"] == "import-pickup"]
    assert volume["persistentVolumeClaim"] == {"claimName": "epm-share", "readOnly": False}


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ((), "needs importPickup.hostPath or importPickup.existingClaim"),
        (
            ("--set", "importPickup.hostPath=/a", "--set", "importPickup.existingClaim=b"),
            "not both",
        ),
    ],
)
def test_a_folder_list_without_exactly_one_volume_is_refused(
    extra: tuple[str, ...], message: str
) -> None:
    done = _render(*FOLDERS, *extra)
    assert done.returncode != 0
    assert message in done.stderr
