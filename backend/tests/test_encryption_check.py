"""The encryption-at-rest check's pure parts (REQ-SEC-039 AC3; deploy/scripts/encryption-check.py).

Fixtures are real tool output shapes: `lsblk -s -J -o NAME,TYPE <device>` (inverse tree: the
mounted device first, then what it sits on) and `kubectl get storageclass -o json`. One case per
state, and the probe Job's manifest: a TTL, and no secret in an argument or an env literal.
"""

import importlib.util
import json
import re
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "deploy" / "scripts"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), SCRIPTS / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ec = _load("encryption-check")

# Ubuntu's "LVM with encryption": the root LV on a LUKS mapping on a partition.
LSBLK_LUKS = {
    "blockdevices": [
        {
            "name": "ubuntu--vg-ubuntu--lv",
            "type": "lvm",
            "children": [
                {
                    "name": "dm_crypt-0",
                    "type": "crypt",
                    "children": [
                        {
                            "name": "nvme0n1p3",
                            "type": "part",
                            "children": [{"name": "nvme0n1", "type": "disk"}],
                        }
                    ],
                }
            ],
        }
    ]
}
# The installer's default: LVM straight on the partition.
LSBLK_PLAIN = {
    "blockdevices": [
        {
            "name": "ubuntu--vg-ubuntu--lv",
            "type": "lvm",
            "children": [
                {"name": "sda3", "type": "part", "children": [{"name": "sda", "type": "disk"}]}
            ],
        }
    ]
}


def _sc(provisioner: str, **parameters: str) -> dict[str, Any]:
    return {
        "apiVersion": "storage.k8s.io/v1",
        "kind": "StorageClass",
        "metadata": {"name": "fast"},
        "provisioner": provisioner,
        "parameters": parameters,
    }


# --- volumes on the appliance (lsblk) -------------------------------------------------------------


def test_a_luks_layer_under_the_mount_is_encrypted() -> None:
    assert ec.crypt_layer(LSBLK_LUKS) == "dm_crypt-0"
    row = ec.local_volume_row(
        "v", "/var/lib/rancher/k3s/storage/pvc-1", "/dev/mapper/x", LSBLK_LUKS
    )
    assert row.state == ec.ENCRYPTED
    assert "dm_crypt-0" in row.how


def test_no_crypt_layer_is_not_encrypted_and_points_to_the_luks_step() -> None:
    assert ec.crypt_layer(LSBLK_PLAIN) is None
    row = ec.local_volume_row("v", "/var/lib/rancher/k3s/storage/pvc-1", "/dev/sda3", LSBLK_PLAIN)
    assert row.state == ec.NOT_ENCRYPTED
    assert "LUKS" in row.how


def test_a_mount_that_is_not_a_block_device_is_unknown() -> None:
    row = ec.local_volume_row("v", "/data", "overlay", None)
    assert row.state == ec.UNKNOWN
    assert row.reason == "not a block device"


def test_a_bind_mount_source_is_the_device_only() -> None:
    assert ec.mount_source("/dev/mapper/vg-data[/k3s/storage]\n") == "/dev/mapper/vg-data"


# --- volumes on a customer-managed cluster (StorageClass) -----------------------------------------


@pytest.mark.parametrize(
    "provisioner", ["ebs.csi.aws.com", "rbd.csi.ceph.com", "driver.longhorn.io"]
)
def test_the_encrypted_parameter_true_is_encrypted(provisioner: str) -> None:
    row = ec.storage_class_row("v", "fast", _sc(provisioner, encrypted="true"))
    assert row.state == ec.ENCRYPTED


def test_the_encrypted_parameter_false_is_not_encrypted() -> None:
    row = ec.storage_class_row("v", "fast", _sc("ebs.csi.aws.com", encrypted="false"))
    assert row.state == ec.NOT_ENCRYPTED


def test_no_encrypted_parameter_is_unknown() -> None:
    row = ec.storage_class_row("v", "fast", _sc("ebs.csi.aws.com", type="gp3"))
    assert row.state == ec.UNKNOWN
    assert "attestedStorageClasses" in row.how


@pytest.mark.parametrize("provisioner", ["disk.csi.azure.com", "pd.csi.storage.gke.io"])
def test_platform_encrypted_disks_name_the_provisioner(provisioner: str) -> None:
    row = ec.storage_class_row("v", "fast", _sc(provisioner))
    assert row.state == ec.ENCRYPTED
    assert provisioner in row.how


def test_an_unknown_provisioner_or_missing_class_is_unknown() -> None:
    assert ec.storage_class_row("v", "nfs", _sc("nfs.csi.k8s.io")).state == ec.UNKNOWN
    assert ec.storage_class_row("v", "gone", None).reason == "StorageClass not found"


def test_an_attestation_only_resolves_unknown() -> None:
    attested = ec.attested_classes(
        {"security": {"encryptionAtRest": {"attestedStorageClasses": [
            {"name": "fast", "reason": "SAN encrypts every disk (ticket 42)"}]}}}
    )  # fmt: skip
    unknown = ec.storage_class_row("v", "fast", _sc("nfs.csi.k8s.io"))
    row = ec.apply_attestation(unknown, "fast", attested)
    assert row.state == ec.ATTESTED
    assert row.label() == "encrypted (attested)"
    assert "not verified" in row.how
    # A verified "NOT encrypted" is never overridden by values.
    plain = ec.storage_class_row("v", "fast", _sc("ebs.csi.aws.com", encrypted="false"))
    assert ec.apply_attestation(plain, "fast", attested).state == ec.NOT_ENCRYPTED
    assert ec.apply_attestation(unknown, "other", attested).state == ec.UNKNOWN


# --- object storage and backups -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("result", "state", "reason"),
    [
        ({"result": "encrypted", "algorithms": ["AES256"]}, "encrypted", ""),
        ({"result": "none"}, "not_encrypted", ""),
        ({"result": "denied"}, "unknown", "no permission"),
        ({"result": "no_bucket"}, "unknown", "bucket not found"),
        ({"result": "not_supported"}, "unknown", "the store does not answer GetBucketEncryption"),
        ({"result": "job_failed"}, "unknown", "the check Job did not finish"),
        ({"result": "error", "code": "SlowDown"}, "unknown", "check failed: SlowDown"),
    ],
)
def test_bucket_outcomes(result: dict[str, Any], state: str, reason: str) -> None:
    row = ec.bucket_row("object storage: bucket", "supportx", result)
    assert (row.state, row.reason) == (state, reason)


def test_only_the_marked_line_of_the_job_log_counts() -> None:
    log = 'noise\nSUPPORTX_ENCRYPTION_CHECK {"result": "none"}\n'
    assert ec.parse_job_log(log) == {"result": "none"}
    assert (
        ec.parse_job_log("Traceback ...\nSUPPORTX_ENCRYPTION_CHECK {oops")["result"] == "job_failed"
    )
    assert ec.parse_job_log("")["result"] == "job_failed"


def test_backup_sse_request() -> None:
    store = {"spec": {"configuration": {"wal": {"encryption": "AES256"},
                                        "data": {"encryption": "AES256"}}}}  # fmt: skip
    assert ec.backup_request_row(store, {}, in_cluster=False).state == ec.ENCRYPTED
    bare: dict[str, Any] = {"spec": {"configuration": {}}}
    policy = {"postgresql": {"cnpg": {"backup": {"encryptionByBucketPolicy": True}}}}
    assert ec.backup_request_row(bare, policy, in_cluster=False).state == ec.ATTESTED
    row = ec.backup_request_row(bare, {}, in_cluster=True)
    assert (row.state, row.reason) == (ec.UNKNOWN, "not requested")
    assert ec.split_s3_path("s3://backups/pg/x") == ("backups", "pg/x")


def test_the_files_note_names_the_files_adr() -> None:
    row = ec.files_note_row()
    assert row.state == ec.NOTE
    assert "ADR-028" in row.how


# --- report and exit ------------------------------------------------------------------------------


def test_report_mode_never_fails_and_strict_fails_only_on_not_encrypted() -> None:
    plain = ec.Row("v", ec.NOT_ENCRYPTED, "lsblk")
    unknown = ec.Row("w", ec.UNKNOWN, "sc", "provisioner not recognised")
    assert ec.exit_code([plain, unknown], strict=False) == 0
    assert ec.exit_code([plain, unknown], strict=True) == 1
    assert ec.exit_code([unknown, ec.files_note_row()], strict=True) == 0


def test_the_json_carries_stable_codes_and_the_table_plain_words() -> None:
    rows = [ec.Row("v", ec.NOT_ENCRYPTED, "lsblk"), ec.Row("w", ec.UNKNOWN, "sc", "no permission")]
    data = json.loads(json.dumps(ec.report(rows, namespace="supportx", release="supportx",
                                           strict=False)))  # fmt: skip
    assert [r["state"] for r in data["rows"]] == ["not_encrypted", "unknown"]
    assert data["rows"][1]["reason"] == "no permission"
    table = ec.render_table(rows)
    assert "NOT encrypted" in table
    assert "unknown (no permission)" in table
    assert ec.worst(rows) == ec.NOT_ENCRYPTED


# --- the probe Job --------------------------------------------------------------------------------

SECRET_WORDS = frozenset(
    {"PASSWORD", "PASSWD", "PWD", "SECRET", "SECRETS", "TOKEN", "TOKENS", "KEY", "KEYS", "APIKEY",
     "CREDENTIAL", "CREDENTIALS", "PRIVATE", "DSN"}
)  # fmt: skip


def _secret_env_findings(manifest: dict[str, Any]) -> list[str]:
    """deploy/scripts/check-secret-env.py's rule when it is in this checkout, else the same rule."""
    if (SCRIPTS / "check-secret-env.py").exists():
        found: list[str] = _load("check-secret-env").findings(json.dumps(manifest), "job")
        return found
    out = []
    for container in manifest["spec"]["template"]["spec"]["containers"]:
        for entry in container.get("env") or []:
            if "value" in entry and SECRET_WORDS.intersection(entry["name"].upper().split("_")):
                out.append(f"{entry['name']}: a secret-like name with a literal value")
            if re.search(r"://[^/@\s:]*:[^/@\s]+@", str(entry.get("value", ""))):
                out.append(f"{entry['name']}: a URL with a literal password")
    return out


def _job() -> dict[str, Any]:
    result: dict[str, Any] = ec.job_manifest(
        name="supportx-encryption-check-abc123", namespace="supportx", release="supportx",
        image="supportx-backend:dev", bucket="supportx", endpoint="https://s3.example.com",
        region="eu-central-1", secret="supportx-app", access_key_key="s3-access-key",
        secret_key_key="s3-secret-key",
    )  # fmt: skip
    return result


def test_the_job_cleans_itself_up_and_gets_no_token() -> None:
    job = _job()
    assert job["spec"]["ttlSecondsAfterFinished"] > 0
    assert job["spec"]["backoffLimit"] == 0
    assert job["spec"]["activeDeadlineSeconds"] > 0
    pod = job["spec"]["template"]["spec"]
    assert pod["automountServiceAccountToken"] is False
    assert pod["securityContext"]["runAsNonRoot"] is True


def test_the_job_puts_no_secret_in_args_or_env_literals() -> None:
    job = _job()
    assert _secret_env_findings(job) == []
    container = job["spec"]["template"]["spec"]["containers"][0]
    refs = {e["name"]: e["valueFrom"]["secretKeyRef"] for e in container["env"] if "valueFrom" in e}
    assert refs == {
        "AWS_ACCESS_KEY_ID": {"name": "supportx-app", "key": "s3-access-key"},
        "AWS_SECRET_ACCESS_KEY": {"name": "supportx-app", "key": "s3-secret-key"},
    }
    args = " ".join(container["command"] + container["args"])
    assert "AWS_SECRET_ACCESS_KEY" not in args
    assert "s3-secret-key" not in args
    # The probe prints only its outcome: never the environment or an error's message.
    assert "os.environ)" not in ec.PROBE
    assert "str(error)" not in ec.PROBE
    compile(ec.PROBE, "probe", "exec")


def test_the_secret_env_rule_catches_a_literal_key() -> None:
    """The negative case: the same rule refuses a credential written into the Job."""
    job = _job()
    container = job["spec"]["template"]["spec"]["containers"][0]
    container["env"].append({"name": "AWS_SECRET_ACCESS_KEY", "value": "hunter2"})
    assert _secret_env_findings(job)


# --- the whole pass, with the tools faked --------------------------------------------------------


class _FakeCluster(ec.Cluster):  # type: ignore[name-defined,misc]  # loaded by path: no static type
    """Answers each tool call from a table, as the appliance would (local-path on a LUKS disk)."""

    def __init__(self, volume_dir: Path, lsblk: dict[str, Any]) -> None:
        super().__init__("supportx", "supportx")
        self.answers: dict[tuple[str, ...], Any] = {
            ("helm", "get", "values"): {
                "objectStorage": {"mode": "seaweedfs", "bucket": "supportx"},
                "postgresql": {"cnpg": {"backup": {"enabled": True}}},
            },
            ("get", "pvc"): {"items": [
                {"metadata": {"name": "supportx-pg-1",
                              "labels": {"cnpg.io/cluster": "supportx-pg"}},
                 "spec": {"storageClassName": "local-path", "volumeName": "pv-1"}},
                {"metadata": {"name": "data-supportx-seaweedfs-0"},
                 "spec": {"storageClassName": "local-path", "volumeName": "pv-2"}},
            ]},
            ("storageclass",): {"provisioner": "rancher.io/local-path"},
            ("pv",): {"spec": {"hostPath": {"path": str(volume_dir)}}},
            ("findmnt",): "/dev/mapper/ubuntu--vg-ubuntu--lv\n",
            ("lsblk",): lsblk,
            ("objectstores.barmancloud.cnpg.io",): {"spec": {"configuration": {
                "destinationPath": "s3://supportx/backups/postgres",
                "endpointURL": "http://supportx-seaweedfs:8333"}}},
        }  # fmt: skip
        self.calls: list[list[str]] = []

    def run(self, args: list[str], stdin: str | None = None, timeout: int = 60) -> str:
        del stdin, timeout  # the fake answers at once
        self.calls.append(args)
        for key, answer in self.answers.items():
            if all(part in args for part in key):
                return answer if isinstance(answer, str) else json.dumps(answer)
        msg = f"unexpected call {args}"
        raise RuntimeError(msg)


def test_the_appliance_pass_reports_every_volume_and_never_starts_a_job(tmp_path: Path) -> None:
    cluster = _FakeCluster(tmp_path, LSBLK_LUKS)
    rows = ec.collect(cluster, use_jobs=True, job_timeout=5)
    states = {r.item: r.state for r in rows}
    assert states["volume supportx-pg-1 (database)"] == ec.ENCRYPTED
    assert states["volume data-supportx-seaweedfs-0 (object storage (SeaweedFS))"] == ec.ENCRYPTED
    assert states["object storage"] == ec.ENCRYPTED  # the bundled SeaweedFS: its volumes
    assert states["backups: target bucket"] == ec.ENCRYPTED  # in this release's SeaweedFS
    assert states["files: per-tenant encryption"] == ec.NOTE
    assert states["backups: server-side encryption requested"] == ec.UNKNOWN
    # Everything in-cluster: no S3 Job was created.
    assert not any("apply" in call for call in cluster.calls)


def test_a_plain_disk_on_the_appliance_is_reported_and_fails_only_strict(tmp_path: Path) -> None:
    rows = ec.collect(_FakeCluster(tmp_path, LSBLK_PLAIN), use_jobs=False, job_timeout=5)
    assert {r.state for r in rows if r.item.startswith("volume ")} == {ec.NOT_ENCRYPTED}
    assert ec.exit_code(rows, strict=False) == 0
    assert ec.exit_code(rows, strict=True) == 1
