"""The on-prem licence's chart objects (WP-013 S2b-4; D-213; lane C's option A and condition 3).

- The two keystore Secrets are made EMPTY and kept: Helm never owns their data, so an upgrade
  can't wipe the installation key and an uninstall leaves it.
- Only the licence worker's ServiceAccount may `get` the key (and `get` + `patch` the seal), by
  name; only the activation hook's may `patch` the key; no Role lists or watches Secrets; API pods
  hold neither name nor right.
- Reading the cluster's identity is `get` on the kube-system Namespace alone (pinned here).
- Activation runs at first install only, or on one upgrade asked for (rebind); never otherwise.
- SaaS (subscription) renders none of it.
"""

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

CHART = Path(__file__).resolve().parents[2] / "deploy" / "helm" / "supportx"

pytestmark = pytest.mark.skipif(
    shutil.which("helm") is None
    or not list((CHART / "charts").glob("nats-*.tgz"))
    or not list((CHART / "charts").glob("valkey-*.tgz")),
    reason="needs Helm and the chart's dependencies (make chart-deps); run by the chart job",
)

SINGLE_NODE = (
    "-f", str(CHART / "values-single-node.yaml"), "--set", "publicUrl=https://x.example.com",
    "--set", "routing.hostnames={x.example.com}", "--set", "routing.gateway.tlsSecret=t",
)  # fmt: skip
LICENCE = ("--set", "app.entitlementProvider=licence_file", "--set", "app.licenceSecret=lic")
KEY, SEAL = "supportx-licence-key", "supportx-licence-seal"
WORKER_SA, ACTIVATE_SA = "supportx-licence-worker", "supportx-licence-activate"
HOOK_DELETE = "before-hook-creation,hook-succeeded"


def _rule(resource: str, name: str, *verbs: str) -> dict[str, Any]:
    return {"apiGroups": [""], "resources": [resource], "resourceNames": [name], "verbs": [*verbs]}


def _render(*extra: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - the test's own helm call
        ["helm", "template", "supportx", str(CHART), "-n", "supportx", *SINGLE_NODE, *extra],  # noqa: S607
        capture_output=True, text=True, check=check,
    )  # fmt: skip


def _objects(*extra: str) -> list[dict[str, Any]]:
    return [doc for doc in yaml.safe_load_all(_render(*extra).stdout) if doc]


def _named(objects: list[dict[str, Any]], kind: str, name: str) -> dict[str, Any]:
    found = [o for o in objects if o["kind"] == kind and o["metadata"]["name"] == name]
    assert len(found) == 1, f"{kind}/{name}: {len(found)}"
    return found[0]


def _secret_rules(objects: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Every Role/ClusterRole rule touching Secrets, by role name."""
    found: dict[str, list[dict[str, Any]]] = {}
    for o in objects:
        if o["kind"] not in {"Role", "ClusterRole"}:
            continue
        for rule in o.get("rules", []):
            if "secrets" in rule.get("resources", []) or "*" in rule.get("resources", []):
                found.setdefault(o["metadata"]["name"], []).append(rule)
    return found


def _subjects(objects: list[dict[str, Any]], role: str) -> set[str]:
    return {
        s["name"]
        for o in objects
        if o["kind"] in {"RoleBinding", "ClusterRoleBinding"} and o["roleRef"]["name"] == role
        for s in o["subjects"]
    }


def test_saas_renders_no_licence_objects() -> None:
    text = _render().stdout
    for name in ("licence-key", "licence-seal", "licence-worker", "licence-activate"):
        assert name not in text


def test_the_keystore_secrets_are_empty_and_kept() -> None:
    objects = _objects(*LICENCE)
    for name in (KEY, SEAL):
        secret = _named(objects, "Secret", name)
        assert "data" not in secret, name
        assert "stringData" not in secret, name
        assert secret["metadata"]["annotations"] == {"helm.sh/resource-policy": "keep"}
        assert "helm.sh/hook" not in secret["metadata"]["annotations"]


def test_only_the_worker_reads_the_key_and_only_activation_writes_it() -> None:
    objects = _objects(*LICENCE)
    rules = _secret_rules(objects)
    assert set(rules) == {WORKER_SA, ACTIVATE_SA}, rules
    assert rules[WORKER_SA] == [
        _rule("secrets", KEY, "get"),
        _rule("secrets", SEAL, "get", "patch"),
    ]
    assert rules[ACTIVATE_SA] == [_rule("secrets", KEY, "get", "patch")]
    assert _subjects(objects, WORKER_SA) == {WORKER_SA}
    assert _subjects(objects, ACTIVATE_SA) == {ACTIVATE_SA}


def test_the_cluster_identity_is_a_get_on_kube_system_alone() -> None:
    """Lane C's condition 3: nothing wider than the kube-system Namespace's UID."""
    objects = _objects(*LICENCE)
    role = _named(objects, "ClusterRole", "supportx-supportx-licence-cluster-id")
    assert role["rules"] == [_rule("namespaces", "kube-system", "get")]
    assert _subjects(objects, "supportx-supportx-licence-cluster-id") == {WORKER_SA, ACTIVATE_SA}
    ours = [o for o in objects if o["kind"] == "ClusterRole"]
    assert [o["metadata"]["name"] for o in ours] == ["supportx-supportx-licence-cluster-id"]


def test_api_pods_hold_neither_the_names_nor_a_right() -> None:
    objects = _objects(*LICENCE)
    api = _named(objects, "Deployment", "supportx-api")
    spec = api["spec"]["template"]["spec"]
    assert spec["serviceAccountName"] == "supportx-workload"
    env = {e["name"] for c in spec["containers"] for e in c.get("env", [])}
    assert "SUPPORTX_LICENCE_KEY_SECRET" not in env
    assert "SUPPORTX_LICENCE_SEAL_SECRET" not in env


def test_the_worker_runs_the_check_under_its_own_account() -> None:
    objects = _objects(*LICENCE)
    worker = _named(objects, "Deployment", "supportx-licence-worker")
    spec = worker["spec"]["template"]["spec"]
    assert spec["serviceAccountName"] == WORKER_SA
    (container,) = spec["containers"]
    assert container["command"] == ["python", "-m", "workers.licence_check"]
    env = {e["name"]: e.get("value") for e in container["env"]}
    assert env["SUPPORTX_LICENCE_KEY_SECRET"] == KEY
    assert env["SUPPORTX_LICENCE_SEAL_SECRET"] == SEAL
    mounts = {m["name"] for m in container["volumeMounts"]}
    assert "licence" in mounts  # the bootstrap licence file, as the API reads it


def test_activation_is_a_hook_with_hook_only_rights_at_first_install() -> None:
    objects = _objects(*LICENCE)
    hooked = [o for o in objects if o["metadata"]["name"].endswith("licence-activate")
              or o["metadata"]["name"].endswith("licence-cluster-id-activate")
              or o["metadata"]["name"].endswith("licence-activate-read-jobs")]  # fmt: skip
    assert {o["kind"] for o in hooked} == {
        "ServiceAccount", "Role", "RoleBinding", "ClusterRoleBinding", "Job"
    }  # fmt: skip
    for o in hooked:
        notes = o["metadata"]["annotations"]
        assert notes["helm.sh/hook"] == "post-install,post-upgrade", o["metadata"]["name"]
        # The Job is kept on failure for its log; its rights never are (lane A's pre-review).
        wanted = HOOK_DELETE if o["kind"] == "Job" else f"{HOOK_DELETE},hook-failed"
        assert notes["helm.sh/hook-delete-policy"] == wanted, o["metadata"]["name"]
        weight = int(notes["helm.sh/hook-weight"])
        assert weight == (0 if o["kind"] == "Job" else -5), o["metadata"]["name"]
    job = _named(objects, "Job", "supportx-licence-activate")
    pod = job["spec"]["template"]["spec"]
    # Its own account, and its token mounted (the SA itself mounts none; the k3d proof).
    assert pod["serviceAccountName"] == ACTIVATE_SA
    assert pod["automountServiceAccountToken"] is True
    (container,) = pod["containers"]
    assert container["command"] == ["python", "-m", "workers.licence_activation", "init"]
    env = {e["name"]: e.get("value") for e in container["env"]}
    assert (env["SUPPORTX_LICENCE_KEY_SECRET"], env["SUPPORTX_LICENCE_SEAL_SECRET"]) == (KEY, SEAL)


def test_an_ordinary_upgrade_runs_no_activation() -> None:
    assert "licence-activate" not in _render(*LICENCE, "--is-upgrade").stdout


def test_a_rebind_is_one_upgrade_asked_for() -> None:
    objects = _objects(*LICENCE, "--is-upgrade", "--set", "licence.activation.onUpgrade=rebind")
    job = _named(objects, "Job", "supportx-licence-activate")
    (container,) = job["spec"]["template"]["spec"]["containers"]
    assert container["command"] == ["python", "-m", "workers.licence_activation", "rebind"]


def test_an_unknown_activation_command_is_refused() -> None:
    done = _render(
        *LICENCE, "--is-upgrade", "--set", "licence.activation.onUpgrade=request", check=False
    )
    assert done.returncode != 0
    assert "licence.activation.onUpgrade must be empty, init or rebind" in done.stderr
