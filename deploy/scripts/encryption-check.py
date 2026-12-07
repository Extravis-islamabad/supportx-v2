"""Encryption at rest of an installed SupportX release (REQ-SEC-039 AC3).

Reports, never refuses: exit 0 whatever it finds, unless --strict, which exits 1 on any "NOT
encrypted". Prints a table (item, state, how it was verified) and writes the same rows as JSON
(--json, default $SUPPORTX_RUN_DIR/encryption-check.json) for a future security-overview screen.
The JSON carries stable state codes (encrypted, encrypted_attested, not_encrypted, unknown, note);
the table's wording is for the operator only.

What it checks (docs/deployment.md, "Encryption at rest check"):
  1. Every PersistentVolumeClaim of the namespace (the database, the bundled SeaweedFS, NATS...):
     - k3s local-path volumes, when run on that node: the mount's block device must sit on a
       dm-crypt (LUKS) layer (`findmnt`, then `lsblk -s`);
     - other StorageClasses: the known encryption parameters (EBS, Ceph RBD, Longhorn
       `encrypted: "true"`), or a provisioner whose platform always encrypts (Azure Disk, Google
       Persistent Disk); anything else is unknown unless attested in the release's values
       (security.encryptionAtRest.attestedStorageClasses).
  2. External object storage: GetBucketEncryption on the release's bucket, from a short-lived Job
     with the app's own S3 credentials Secret (deleted after it runs; the keys only ever come
     from the Secret through valueFrom, never into this process, an argument or a log).
  3. Backups (postgresql.cnpg.backup.enabled): the Barman Cloud target bucket the same way, and
     whether the ObjectStore asks for server-side encryption on WAL and base backups.
  Plus a note row: files are also encrypted per tenant by the application (ADR-028).

    bash deploy/scripts/encryption-check.sh [--strict] [--json PATH] [--namespace NS] [--release R]

Standard library only (Python 3.11+), so it runs on an appliance host without the backend's
environment. The pure functions below are unit-tested (backend/tests/test_encryption_check.py).
"""

# A standalone script under deploy/scripts (no package), loaded by path from its test.
# ruff: noqa: INP001
import argparse
import contextlib
import json
import os
import secrets
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ENCRYPTED = "encrypted"
ATTESTED = "encrypted_attested"
NOT_ENCRYPTED = "not_encrypted"
UNKNOWN = "unknown"
NOTE = "note"
LABELS = {
    ENCRYPTED: "encrypted",
    ATTESTED: "encrypted (attested)",
    NOT_ENCRYPTED: "NOT encrypted",
    UNKNOWN: "unknown",
    NOTE: "note",
}
LUKS_STEP = "encrypt the data disk with LUKS before installing k3s (docs/deployment.md)"
ATTEST_HINT = "attest it in security.encryptionAtRest.attestedStorageClasses if it is"

# StorageClass provisioners that encrypt when the class says `encrypted: "true"`.
PARAM_PROVISIONERS = {
    "ebs.csi.aws.com": "Amazon EBS",
    "kubernetes.io/aws-ebs": "Amazon EBS",
    "rbd.csi.ceph.com": "Ceph RBD",
    "kubernetes.io/rbd": "Ceph RBD",
    "driver.longhorn.io": "Longhorn",
}
# Provisioners whose platform always encrypts disks at rest (no setting turns it off).
PLATFORM_PROVISIONERS = {
    "disk.csi.azure.com": "Azure managed disks",
    "kubernetes.io/azure-disk": "Azure managed disks",
    "pd.csi.storage.gke.io": "Google Persistent Disk",
    "kubernetes.io/gce-pd": "Google Persistent Disk",
}
LOCAL_PATH_PROVISIONERS = frozenset({"rancher.io/local-path"})

# The marker the Job prints before its one JSON line; anything else in its log is ignored.
MARKER = "SUPPORTX_ENCRYPTION_CHECK "
# Runs inside the Job (the backend image has botocore). The keys reach botocore from the env
# (valueFrom the Secret); the probe prints only the outcome and an error code, never a message.
PROBE = """
import json, os
import botocore.session
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
endpoint = os.environ.get("S3_ENDPOINT") or None
config = Config(connect_timeout=10, read_timeout=20, retries={"max_attempts": 2},
                s3={"addressing_style": "path" if endpoint else "auto"})
try:
    client = botocore.session.get_session().create_client(
        "s3", endpoint_url=endpoint, region_name=os.environ.get("S3_REGION") or "us-east-1",
        config=config)
    rules = client.get_bucket_encryption(Bucket=os.environ["S3_BUCKET"]).get(
        "ServerSideEncryptionConfiguration", {}).get("Rules", [])
    algorithms = sorted({r.get("ApplyServerSideEncryptionByDefault", {}).get("SSEAlgorithm", "")
                         for r in rules} - {""})
    out = {"result": "encrypted" if algorithms else "none", "algorithms": algorithms}
except ClientError as error:
    code = str(error.response.get("Error", {}).get("Code", ""))
    status = str(error.response.get("ResponseMetadata", {}).get("HTTPStatusCode", ""))
    if code == "ServerSideEncryptionConfigurationNotFoundError":
        out = {"result": "none"}
    elif code in ("AccessDenied", "Forbidden", "AllAccessDisabled") or status == "403":
        out = {"result": "denied"}
    elif code in ("NoSuchBucket",) or status == "404":
        out = {"result": "no_bucket"}
    elif code in ("NotImplemented", "MethodNotAllowed") or status in ("501", "405"):
        out = {"result": "not_supported"}
    else:
        out = {"result": "error", "code": code or status}
except BotoCoreError as error:
    out = {"result": "error", "code": type(error).__name__}
print("SUPPORTX_ENCRYPTION_CHECK " + json.dumps(out))
"""


@dataclass(frozen=True)
class Row:
    """One line of the report."""

    item: str
    state: str
    how: str
    reason: str = ""

    def label(self) -> str:
        """The state in plain words, with the reason for an unknown."""
        base = LABELS[self.state]
        return f"{base} ({self.reason})" if self.reason else base


# --- pure parts -----------------------------------------------------------------------------------


def _walk(nodes: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    for node in nodes:
        yield node
        yield from _walk(node.get("children") or [])


def crypt_layer(lsblk: dict[str, Any]) -> str | None:
    """The dm-crypt device under a mount, from `lsblk -s -J -o NAME,TYPE <device>`.

    `-s` inverts the tree: the mounted device is the root and its children are the devices it
    sits on (LVM, a crypt mapping, the partition, the disk), so a crypt layer anywhere below the
    root means every byte written through the mount is encrypted.
    """
    for node in _walk(lsblk.get("blockdevices") or []):
        if node.get("type") == "crypt":
            return str(node.get("name"))
    return None


def mount_source(findmnt_output: str) -> str:
    """`findmnt -n -o SOURCE` prints `/dev/x[/subdir]` for a bind mount: the device only."""
    return findmnt_output.strip().split("[", 1)[0]


def local_volume_row(item: str, path: str, source: str, lsblk: dict[str, Any] | None) -> Row:
    """A local-path volume on this host, by the block device under its directory."""
    if not source.startswith("/dev/") or lsblk is None:
        return Row(item, UNKNOWN, f"{path} is on {source or 'no device'}", "not a block device")
    layer = crypt_layer(lsblk)
    if layer:
        return Row(item, ENCRYPTED, f"{path} on {source}, dm-crypt layer {layer} (lsblk -s)")
    return Row(
        item, NOT_ENCRYPTED, f"{path} on {source}: no dm-crypt layer (lsblk -s); {LUKS_STEP}"
    )


def storage_class_row(item: str, sc_name: str, sc: dict[str, Any] | None) -> Row:
    """A volume on a customer-managed cluster, by its StorageClass (not local-path)."""
    if sc is None:
        return Row(item, UNKNOWN, f"StorageClass {sc_name or '(none)'}", "StorageClass not found")
    provisioner = str(sc.get("provisioner", ""))
    params = {str(k).lower(): str(v).lower() for k, v in (sc.get("parameters") or {}).items()}
    if provisioner in PLATFORM_PROVISIONERS:
        return Row(
            item,
            ENCRYPTED,
            f"StorageClass {sc_name}: {provisioner}, {PLATFORM_PROVISIONERS[provisioner]} are "
            "always encrypted at rest by the platform",
        )
    if provisioner in PARAM_PROVISIONERS:
        kind = PARAM_PROVISIONERS[provisioner]
        value = params.get("encrypted")
        if value == "true":
            return Row(item, ENCRYPTED, f'StorageClass {sc_name}: {kind}, encrypted: "true"')
        if value == "false":
            return Row(item, NOT_ENCRYPTED, f'StorageClass {sc_name}: {kind}, encrypted: "false"')
        return Row(
            item,
            UNKNOWN,
            f"StorageClass {sc_name}: {kind} without the encrypted parameter; {ATTEST_HINT}",
            "encryption not visible from the cluster",
        )
    return Row(
        item,
        UNKNOWN,
        f"StorageClass {sc_name}: provisioner {provisioner}; {ATTEST_HINT}",
        "provisioner not recognised",
    )


def attested_classes(values: dict[str, Any]) -> dict[str, str]:
    """security.encryptionAtRest.attestedStorageClasses as {name: reason}."""
    at_rest = ((values.get("security") or {}).get("encryptionAtRest")) or {}
    out: dict[str, str] = {}
    for entry in at_rest.get("attestedStorageClasses") or []:
        if isinstance(entry, dict) and entry.get("name"):
            out[str(entry["name"])] = str(entry.get("reason") or "no reason given")
    return out


def apply_attestation(row: Row, sc_name: str, attested: dict[str, str]) -> Row:
    """An attestation turns only an "unknown" into "encrypted (attested)", never a verified NOT."""
    if row.state != UNKNOWN or sc_name not in attested:
        return row
    return Row(
        row.item,
        ATTESTED,
        f"StorageClass {sc_name} attested in values (not verified): {attested[sc_name]}",
    )


def bucket_row(item: str, bucket: str, result: dict[str, Any]) -> Row:
    """GetBucketEncryption's outcome, as the Job reported it."""
    how = f"GetBucketEncryption on {bucket}"
    outcome = result.get("result")
    if outcome == "encrypted":
        algorithms = ", ".join(result.get("algorithms") or [])
        return Row(item, ENCRYPTED, f"{how}: default encryption {algorithms}")
    if outcome == "none":
        return Row(item, NOT_ENCRYPTED, f"{how}: no default encryption on the bucket")
    reasons = {
        "denied": "no permission",
        "no_bucket": "bucket not found",
        "not_supported": "the store does not answer GetBucketEncryption",
        "skipped": "skipped (--no-job)",
        "job_failed": "the check Job did not finish",
    }
    reason = reasons.get(str(outcome), f"check failed: {result.get('code') or outcome}")
    return Row(item, UNKNOWN, how, reason)


def parse_job_log(log: str) -> dict[str, Any]:
    """The Job's one marked JSON line; anything else is ignored."""
    for line in reversed(log.splitlines()):
        if line.startswith(MARKER):
            try:
                parsed = json.loads(line[len(MARKER) :])
            except json.JSONDecodeError:
                break
            if isinstance(parsed, dict):
                return parsed
    return {"result": "job_failed"}


def split_s3_path(destination: str) -> tuple[str, str]:
    """s3://bucket/prefix -> (bucket, prefix)."""
    rest = destination.removeprefix("s3://")
    bucket, _, prefix = rest.partition("/")
    return bucket, prefix


def backup_request_row(
    object_store: dict[str, Any], values: dict[str, Any], *, in_cluster: bool
) -> Row:
    """Whether the Barman Cloud ObjectStore asks the target to encrypt WAL and base backups."""
    config = (object_store.get("spec") or {}).get("configuration") or {}
    wal = str((config.get("wal") or {}).get("encryption") or "")
    data = str((config.get("data") or {}).get("encryption") or "")
    item = "backups: server-side encryption requested"
    if wal and data:
        return Row(item, ENCRYPTED, f"ObjectStore: wal.encryption {wal}, data.encryption {data}")
    backup = ((values.get("postgresql") or {}).get("cnpg") or {}).get("backup") or {}
    if backup.get("encryptionByBucketPolicy"):
        return Row(
            item,
            ATTESTED,
            "postgresql.cnpg.backup.encryptionByBucketPolicy: the bucket's policy is stated to "
            "encrypt every object (not verified; see the bucket row)",
        )
    where = "on this release's SeaweedFS volumes" if in_cluster else "see the bucket row"
    missing = " and ".join(n for n, v in (("wal", wal), ("data", data)) if not v)
    return Row(
        item,
        UNKNOWN,
        f"ObjectStore requests none for {missing}; {where}",
        "not requested",
    )


def files_note_row() -> Row:
    """Files are encrypted per tenant by the application, whatever the store does."""
    return Row(
        "files: per-tenant encryption",
        NOTE,
        "every uploaded file is also encrypted by the application with its tenant's AES-256-GCM "
        "data key before it reaches object storage (ADR-028)",
    )


def worst(rows: list[Row]) -> str:
    """The weakest state among rows (NOT encrypted < unknown < attested < encrypted)."""
    order = [NOT_ENCRYPTED, UNKNOWN, ATTESTED, ENCRYPTED]
    states = [r.state for r in rows if r.state in order]
    return min(states, key=order.index) if states else UNKNOWN


def volume_kind(pvc: dict[str, Any]) -> str:
    """What a claim holds, for the report's item name."""
    meta = pvc.get("metadata") or {}
    labels = meta.get("labels") or {}
    name = str(meta.get("name", ""))
    if "cnpg.io/cluster" in labels:
        return "database"
    if "seaweedfs" in name:
        return "object storage (SeaweedFS)"
    return "other"


def job_manifest(  # noqa: PLR0913 - every field is a separate input of the Job
    *,
    name: str,
    namespace: str,
    release: str,
    image: str,
    bucket: str,
    endpoint: str,
    region: str,
    secret: str,
    access_key_key: str,
    secret_key_key: str,
    run_as: int = 10001,
    pull_secrets: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """The short-lived Job that asks the store for the bucket's encryption.

    Credentials come from the Secret through valueFrom only: no secret in an argument or an env
    literal (deploy/scripts/check-secret-env.py's rule). It deletes itself (ttl) if the
    explicit delete never runs, and gets no service account token.
    """
    labels = {
        "app.kubernetes.io/name": "supportx",
        "app.kubernetes.io/instance": release,
        "app.kubernetes.io/component": "encryption-check",
        "app.kubernetes.io/part-of": "supportx",
    }
    secret_ref = {"name": secret}
    return {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {"name": name, "namespace": namespace, "labels": labels},
        "spec": {
            "ttlSecondsAfterFinished": 300,
            "backoffLimit": 0,
            "activeDeadlineSeconds": 120,
            "template": {
                "metadata": {"labels": labels},
                "spec": {
                    "restartPolicy": "Never",
                    "automountServiceAccountToken": False,
                    "imagePullSecrets": pull_secrets or [],
                    "securityContext": {
                        "runAsNonRoot": True,
                        "runAsUser": run_as,
                        "runAsGroup": run_as,
                        "seccompProfile": {"type": "RuntimeDefault"},
                    },
                    "containers": [
                        {
                            "name": "check",
                            "image": image,
                            "imagePullPolicy": "IfNotPresent",
                            "command": ["python", "-c"],
                            "args": [PROBE],
                            "env": [
                                {"name": "S3_BUCKET", "value": bucket},
                                {"name": "S3_ENDPOINT", "value": endpoint},
                                {"name": "S3_REGION", "value": region},
                                {
                                    "name": "AWS_ACCESS_KEY_ID",
                                    "valueFrom": {
                                        "secretKeyRef": {**secret_ref, "key": access_key_key}
                                    },
                                },
                                {
                                    "name": "AWS_SECRET_ACCESS_KEY",
                                    "valueFrom": {
                                        "secretKeyRef": {**secret_ref, "key": secret_key_key}
                                    },
                                },
                                {"name": "HOME", "value": "/tmp"},  # noqa: S108 - the pod's own emptyDir
                            ],
                            "securityContext": {
                                "allowPrivilegeEscalation": False,
                                "readOnlyRootFilesystem": True,
                                "capabilities": {"drop": ["ALL"]},
                            },
                            "resources": {
                                "requests": {"cpu": "10m", "memory": "64Mi"},
                                "limits": {"cpu": "500m", "memory": "256Mi"},
                            },
                            "volumeMounts": [{"name": "tmp", "mountPath": "/tmp"}],  # noqa: S108 - an emptyDir
                        }
                    ],
                    "volumes": [{"name": "tmp", "emptyDir": {}}],
                },
            },
        },
    }


def render_table(rows: list[Row]) -> str:
    """The operator's table: item, state, how it was verified."""
    headers = ("Item", "State", "How verified")
    cells = [(r.item, r.label(), r.how) for r in rows]
    widths = [max(len(h), *(len(c[i]) for c in cells)) for i, h in enumerate(headers[:2])]
    lines = [f"{headers[0]:<{widths[0]}}  {headers[1]:<{widths[1]}}  {headers[2]}"]
    lines.append(f"{'-' * widths[0]}  {'-' * widths[1]}  {'-' * 12}")
    lines += [f"{a:<{widths[0]}}  {b:<{widths[1]}}  {c}" for a, b, c in cells]
    return "\n".join(lines)


def report(rows: list[Row], *, namespace: str, release: str, strict: bool) -> dict[str, Any]:
    """The JSON for a future security-overview screen: stable state codes, no wording."""
    return {
        "check": "encryption_at_rest",
        "requirement": "REQ-SEC-039",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "namespace": namespace,
        "release": release,
        "strict": strict,
        "rows": [asdict(r) for r in rows],
    }


def exit_code(rows: list[Row], *, strict: bool) -> int:
    """Report mode never fails an install; --strict fails on any NOT encrypted."""
    return 1 if strict and any(r.state == NOT_ENCRYPTED for r in rows) else 0


# --- cluster and host I/O -------------------------------------------------------------------------


class Cluster:
    """kubectl, helm and the host's block-device tools; every failure becomes a row's reason."""

    def __init__(self, namespace: str, release: str) -> None:
        self.namespace = namespace
        self.release = release

    @staticmethod
    def run(args: list[str], stdin: str | None = None, timeout: int = 60) -> str:
        """Run a tool; a failure raises RuntimeError with its last stderr line."""
        done = subprocess.run(  # noqa: S603 - fixed tools, arguments built here
            args, input=stdin, capture_output=True, text=True, timeout=timeout, check=False
        )
        if done.returncode != 0:
            # stderr of kubectl/helm/lsblk names objects, never Secret data (none is read here).
            raise RuntimeError(
                done.stderr.strip().splitlines()[-1] if done.stderr.strip() else args[0]
            )
        return done.stdout

    def kubectl_json(self, *args: str) -> Any:  # noqa: ANN401 - parsed JSON
        """`kubectl -n <namespace> <args> -o json`, parsed."""
        return json.loads(self.run(["kubectl", "-n", self.namespace, *args, "-o", "json"]))

    def values(self) -> dict[str, Any]:
        """The release's computed values (`helm get values -a`)."""
        out = self.run(
            ["helm", "get", "values", self.release, "-n", self.namespace, "-a", "-o", "json"]
        )
        parsed = json.loads(out)
        return parsed if isinstance(parsed, dict) else {}


def _local_row(cluster: Cluster, item: str, path: str) -> Row:
    try:
        Path(path).stat()
    except FileNotFoundError:
        return Row(
            item, UNKNOWN, f"local volume {path}", "not on this host: run the check on its node"
        )
    except PermissionError:
        return Row(item, UNKNOWN, f"local volume {path}", "not readable: run the check as root")
    try:
        source = mount_source(cluster.run(["findmnt", "-n", "-o", "SOURCE", "--target", path]))
        if not source.startswith("/dev/"):
            return local_volume_row(item, path, source, None)
        lsblk = json.loads(cluster.run(["lsblk", "-s", "-J", "-o", "NAME,TYPE", source]))
    except (OSError, RuntimeError, json.JSONDecodeError) as error:
        return Row(item, UNKNOWN, f"local volume {path}", f"findmnt/lsblk failed: {error}")
    return local_volume_row(item, path, source, lsblk)


def volume_rows(cluster: Cluster, attested: dict[str, str]) -> list[Row]:
    """One row per claim in the namespace."""
    pvcs = cluster.kubectl_json("get", "pvc").get("items") or []
    classes: dict[str, dict[str, Any] | None] = {}
    rows: list[Row] = []
    for pvc in pvcs:
        name = str(pvc["metadata"]["name"])
        item = f"volume {name} ({volume_kind(pvc)})"
        sc_name = str((pvc.get("spec") or {}).get("storageClassName") or "")
        pv_name = (pvc.get("spec") or {}).get("volumeName")
        if sc_name not in classes:
            try:
                classes[sc_name] = json.loads(
                    cluster.run(["kubectl", "get", "storageclass", sc_name, "-o", "json"])
                )
            except (RuntimeError, json.JSONDecodeError):
                classes[sc_name] = None
        sc = classes[sc_name]
        if sc is not None and sc.get("provisioner") in LOCAL_PATH_PROVISIONERS:
            path = ""
            if pv_name:
                try:
                    pv = json.loads(
                        cluster.run(["kubectl", "get", "pv", str(pv_name), "-o", "json"])
                    )
                    spec = pv.get("spec") or {}
                    path = str((spec.get("local") or spec.get("hostPath") or {}).get("path") or "")
                except (RuntimeError, json.JSONDecodeError):
                    path = ""
            row = (
                _local_row(cluster, item, path)
                if path
                else Row(item, UNKNOWN, f"StorageClass {sc_name}", "volume not bound yet")
            )
        else:
            row = storage_class_row(item, sc_name, sc)
        rows.append(apply_attestation(row, sc_name, attested))
    if not rows:
        rows.append(Row("volumes", UNKNOWN, f"namespace {cluster.namespace}", "no volume claims"))
    return rows


def run_bucket_job(  # noqa: PLR0913 - the Job's inputs
    cluster: Cluster,
    *,
    bucket: str,
    endpoint: str,
    region: str,
    secret: str,
    access_key_key: str,
    secret_key_key: str,
    timeout: int,
) -> dict[str, Any]:
    """Run the probe Job, read its one line, delete it whatever happened."""
    api = cluster.kubectl_json("get", "deploy", f"{cluster.release}-api")
    pod = api["spec"]["template"]["spec"]
    container = next(c for c in pod["containers"] if c.get("name") == "api")
    run_as = int((pod.get("securityContext") or {}).get("runAsUser") or 10001)
    name = f"{cluster.release}-encryption-check-{secrets.token_hex(3)}"
    manifest = job_manifest(
        name=name,
        namespace=cluster.namespace,
        release=cluster.release,
        image=str(container["image"]),
        bucket=bucket,
        endpoint=endpoint,
        region=region,
        secret=secret,
        access_key_key=access_key_key,
        secret_key_key=secret_key_key,
        run_as=run_as,
        pull_secrets=pod.get("imagePullSecrets") or [],
    )
    try:
        cluster.run(["kubectl", "apply", "-f", "-"], stdin=json.dumps(manifest))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            status = cluster.kubectl_json("get", "job", name).get("status") or {}
            if status.get("succeeded") or status.get("failed"):
                break
            time.sleep(2)
        try:
            log = cluster.run(["kubectl", "-n", cluster.namespace, "logs", f"job/{name}"])
        except RuntimeError:
            log = ""
        return parse_job_log(log)
    except (RuntimeError, KeyError, json.JSONDecodeError):
        return {"result": "job_failed"}
    finally:
        # ttlSecondsAfterFinished cleans up too, if this delete never runs.
        with contextlib.suppress(RuntimeError):
            cluster.run(
                ["kubectl", "-n", cluster.namespace, "delete", "job", name,
                 "--ignore-not-found", "--wait=false"]
            )  # fmt: skip


def collect(cluster: Cluster, *, use_jobs: bool, job_timeout: int) -> list[Row]:
    """Every row, in report order: volumes, object storage, the files note, backups."""
    try:
        values = cluster.values()
    except (OSError, RuntimeError, json.JSONDecodeError) as error:
        return [
            Row("release", UNKNOWN, f"helm get values {cluster.release}", f"no access: {error}")
        ]
    attested = attested_classes(values)
    try:
        rows = volume_rows(cluster, attested)
    except (OSError, RuntimeError, json.JSONDecodeError, KeyError) as error:
        rows = [Row("volumes", UNKNOWN, "kubectl get pvc", f"no access: {error}")]
    seaweed_rows = [r for r in rows if "SeaweedFS" in r.item]
    seaweed_state = worst(seaweed_rows)
    storage = values.get("objectStorage") or {}
    app_secret = str((values.get("secrets") or {}).get("app") or "supportx-app")
    in_cluster_endpoint = f"http://{cluster.release}-seaweedfs:8333"

    def bucket(item: str, **kwargs: str) -> Row:
        if not use_jobs:
            return bucket_row(item, kwargs["bucket"], {"result": "skipped"})
        try:
            result = run_bucket_job(cluster, timeout=job_timeout, **kwargs)
        except (OSError, RuntimeError, KeyError, StopIteration, json.JSONDecodeError):
            result = {"result": "job_failed"}
        return bucket_row(item, kwargs["bucket"], result)

    if storage.get("mode") == "seaweedfs":
        rows.append(
            Row(
                "object storage",
                seaweed_state,
                "this release's SeaweedFS: on its volumes (rows above)",
            )
        )
    else:
        rows.append(
            bucket(
                "object storage: bucket",
                bucket=str(storage.get("bucket") or ""),
                endpoint=str((storage.get("external") or {}).get("endpoint") or ""),
                region=str(storage.get("region") or ""),
                secret=app_secret,
                access_key_key="s3-access-key",
                secret_key_key="s3-secret-key",  # noqa: S106 - a key name in the Secret, not a value
            )
        )
    rows.append(files_note_row())

    backup = ((values.get("postgresql") or {}).get("cnpg") or {}).get("backup") or {}
    if backup.get("enabled"):
        try:
            store = cluster.kubectl_json(
                "get", "objectstores.barmancloud.cnpg.io", f"{cluster.release}-pg-backups"
            )
        except (RuntimeError, json.JSONDecodeError) as error:
            rows.append(
                Row("backups", UNKNOWN, "the Barman Cloud ObjectStore", f"not readable: {error}")
            )
            return rows
        config = (store.get("spec") or {}).get("configuration") or {}
        endpoint = str(config.get("endpointURL") or "")
        in_cluster = endpoint == in_cluster_endpoint
        target, _ = split_s3_path(str(config.get("destinationPath") or ""))
        if in_cluster:
            rows.append(
                Row("backups: target bucket", seaweed_state,
                    f"{target} in this release's SeaweedFS: on its volumes (rows above)")
            )  # fmt: skip
        else:
            creds = config.get("s3Credentials") or {}
            key_id = creds.get("accessKeyId") or {}
            key = creds.get("secretAccessKey") or {}
            rows.append(
                bucket(
                    "backups: target bucket",
                    bucket=target,
                    endpoint=endpoint,
                    region=str(storage.get("region") or ""),
                    secret=str(key_id.get("name") or app_secret),
                    access_key_key=str(key_id.get("key") or "s3-access-key"),
                    secret_key_key=str(key.get("key") or "s3-secret-key"),
                )
            )
        rows.append(backup_request_row(store, values, in_cluster=in_cluster))
    return rows


def default_json_path() -> Path:
    """$SUPPORTX_RUN_DIR/encryption-check.json, else under ~/.local/state/supportx."""
    base = os.environ.get("SUPPORTX_RUN_DIR") or str(Path.home() / ".local/state/supportx")
    return Path(base) / "encryption-check.json"


def main(argv: list[str]) -> int:
    """Check, print the table, write the JSON; the exit code follows --strict."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--namespace", default=os.environ.get("SUPPORTX_NAMESPACE", "supportx"))
    parser.add_argument("--release", default=os.environ.get("SUPPORTX_RELEASE", "supportx"))
    parser.add_argument("--strict", action="store_true", help="exit 1 on any NOT encrypted")
    parser.add_argument("--json", type=Path, default=None, help="where to write the rows as JSON")
    parser.add_argument("--no-job", action="store_true", help="skip the S3 bucket Jobs")
    parser.add_argument("--job-timeout", type=int, default=120)
    args = parser.parse_args(argv)

    cluster = Cluster(args.namespace, args.release)
    rows = collect(cluster, use_jobs=not args.no_job, job_timeout=args.job_timeout)
    sys.stdout.write(render_table(rows) + "\n")
    path: Path = args.json or default_json_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(report(rows, namespace=args.namespace, release=args.release,
                              strict=args.strict), indent=2) + "\n",
            encoding="utf-8",
        )  # fmt: skip
        sys.stdout.write(f"\nrows written to {path}\n")
    except OSError as error:
        sys.stderr.write(f"encryption check: could not write {path}: {error}\n")
    code = exit_code(rows, strict=args.strict)
    if code:
        sys.stderr.write("encryption check (--strict): something is NOT encrypted\n")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
