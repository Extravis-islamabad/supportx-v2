"""The sign-in address job's secret and pod (#579 part 2, D-190; lane C's Q3), in every profile.

- (a) client-jwt: the private key's Secret has exactly one consumer, the job's two pod templates
  (the hook Job and the CronJob); the realm bootstrap Job never references it and reads only the
  public JWKS ConfigMap. Every way a pod can reach a Secret names it (secretKeyRef, envFrom
  secretRef, secret and projected volumes, in containers and initContainers), so a probe name
  found anywhere else fails; and no chart Role or ClusterRole may read secrets;
- in the job the key is a 0400 read-only file, never an environment variable;
- the job's database login is its own role, supportx_addresses, never supportx_app;
- the pod: no service-account token, no service links, non-root with a fixed UID/GID, read-only
  root, no privilege escalation, all capabilities dropped, RuntimeDefault seccomp, no host
  namespaces or paths, limits;
- its NetworkPolicy: no ingress; egress to DNS (53 UDP and TCP), Keycloak and the database only;
  the namespace-wide egress base leaves it out.
Rendered documents are checked as text, as the other chart guard tests do.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

CHART = Path(__file__).resolve().parents[2] / "deploy" / "helm" / "supportx"
PROBE = "sx-addresses-secret-probe"
JWKS_PROBE = "sx-addresses-jwks-probe"
PROFILES = {
    "dev": ("-f", str(CHART / "values-dev.yaml")),
    "single-node": (
        "-f", str(CHART / "values-single-node.yaml"),
        "--set", "publicUrl=https://x.example.com", "--set", "routing.hostnames={x.example.com}",
        "--set", "routing.gateway.tlsSecret=t",
    ),
    "ha-egress": (
        "-f", str(CHART / "values-dev.yaml"), "-f", str(CHART / "values-ha.yaml"),
        "-f", str(CHART / "values-ha-ci.yaml"),
        "--set", "networkPolicies.egress.enabled=true",
        "--set", "networkPolicies.egress.kubeApiCidrs={10.0.0.10/32}",
    ),
    "ldap": (
        "-f", str(CHART / "values-single-node.yaml"),
        "--set", "publicUrl=https://x.example.com", "--set", "routing.hostnames={x.example.com}",
        "--set", "routing.gateway.tlsSecret=t", "--set", "directory.ldap.enabled=true",
    ),
}  # fmt: skip
WORKLOADS = ("Deployment", "StatefulSet", "DaemonSet", "Job", "CronJob", "Pod", "ReplicaSet")
ALLOWED = {
    ("Job", "supportx-sign-in-addresses-deploy"),
    ("CronJob", "supportx-sign-in-addresses"),
}
BOOTSTRAP = ("Job", "supportx-keycloak-identity-1")

pytestmark = pytest.mark.skipif(
    shutil.which("helm") is None
    or not list((CHART / "charts").glob("nats-*.tgz"))
    or not list((CHART / "charts").glob("valkey-*.tgz")),
    reason="needs Helm and the chart's dependencies (make chart-deps); run by the chart job",
)


def _render(*values: str) -> list[str]:
    out = subprocess.run(  # noqa: S603 - the test's own helm call
        ["helm", "template", "supportx", str(CHART), "-n", "supportx",  # noqa: S607
         "--set", f"signInAddresses.secret={PROBE}",
         "--set", f"signInAddresses.jwks={JWKS_PROBE}", *values],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    return [d for d in out.split("\n---") if d.strip()]


def _kind(doc: str) -> str:
    found = re.search(r"^kind: (\S+)", doc, re.MULTILINE)
    return found.group(1) if found else ""


def _name(doc: str) -> str:
    found = re.search(r"^metadata:\n(?:  .*\n)*?  name: (\S+)", doc, re.MULTILINE)
    return found.group(1) if found else ""


def _job_docs(docs: list[str]) -> list[str]:
    return [
        d
        for d in docs
        if _kind(d) in {"Job", "CronJob"} and _name(d).startswith("supportx-sign-in-addresses")
    ]


@pytest.mark.parametrize("profile", sorted(PROFILES))
def test_the_secret_reaches_only_the_job_and_the_realm_bootstrap(profile: str) -> None:
    docs = _render(*PROFILES[profile])
    holders = {(_kind(d), _name(d)) for d in docs if PROBE in d}
    workloads = {h for h in holders if h[0] in WORKLOADS}
    assert workloads <= ALLOWED, f"{profile}: {sorted(workloads - ALLOWED)} reach the secret"
    assert holders == workloads, f"{profile}: {sorted(holders - workloads)} name the secret"
    assert workloads == ALLOWED  # exactly one consumer: the job's two templates, nothing else
    assert BOOTSTRAP not in holders  # the realm Job never sees the private key


@pytest.mark.parametrize("profile", sorted(PROFILES))
def test_the_realm_job_reads_only_the_public_jwks(profile: str) -> None:
    docs = _render(*PROFILES[profile])
    readers = {(_kind(d), _name(d)) for d in docs if JWKS_PROBE in d}
    assert readers == {BOOTSTRAP}, f"{profile}: {sorted(readers)}"
    [bootstrap] = [d for d in docs if (_kind(d), _name(d)) == BOOTSTRAP]
    assert f"configMapKeyRef: {{name: {JWKS_PROBE}, key: jwks.json" in bootstrap


@pytest.mark.parametrize("profile", sorted(PROFILES))
def test_no_chart_role_can_read_secrets(profile: str) -> None:
    for doc in _render(*PROFILES[profile]):
        if _kind(doc) in {"Role", "ClusterRole"}:
            assert not re.search(r"resources:.*\bsecrets\b", doc), f"{profile}: {_name(doc)}"


def test_in_the_job_the_secret_is_a_read_only_file_never_an_environment_variable() -> None:
    for doc in _job_docs(_render(*PROFILES["single-node"])):
        assert f"secretName: {PROBE}" in doc
        assert "defaultMode: 0400" in doc
        assert re.search(r"mountPath: /run/secrets/sign-in-addresses, readOnly: true", doc)
        assert "SUPPORTX_SIGN_IN_ADDRESSES_KEY_FILE" in doc
        assert "key: private-key.pem, path: private-key.pem" in doc
        assert "postgresql://supportx_addresses:" in doc
        assert "postgresql://supportx_app" not in doc
        assert "app-db-password" not in doc
        before_volumes = doc.split("volumes:")[0]
        assert PROBE not in before_volumes  # never in env, envFrom or a secretKeyRef


def test_the_job_pod_is_locked_down() -> None:
    for doc in _job_docs(_render(*PROFILES["single-node"])):
        assert doc.count("automountServiceAccountToken: false") >= 1
        assert "serviceAccountName: supportx-sign-in-addresses" in doc
        assert "enableServiceLinks: false" in doc
        assert "allowPrivilegeEscalation: false" in doc
        assert "readOnlyRootFilesystem: true" in doc
        assert re.search(r'drop: \["ALL"\]', doc)
        assert "type: RuntimeDefault" in doc
        assert re.search(r"runAsUser: \d+", doc)
        assert re.search(r"runAsGroup: \d+", doc)
        assert "hostPath" not in doc
        assert "hostNetwork: false" in doc
        assert "limits:" in doc
        assert '["python", "-m", "workers.sign_in_addresses",' in doc  # a fixed command, no shell
    docs = _render(*PROFILES["single-node"])
    [account] = [
        d for d in docs if _kind(d) == "ServiceAccount" and "sign-in-addresses" in _name(d)
    ]
    assert "automountServiceAccountToken: false" in account


def test_the_job_may_reach_dns_keycloak_and_the_database_only() -> None:
    docs = _render(*PROFILES["ha-egress"])
    [policy] = [
        d for d in docs if _kind(d) == "NetworkPolicy" and _name(d) == "supportx-sign-in-addresses"
    ]
    assert "policyTypes: [Ingress, Egress]" in policy
    assert "\n  ingress:" not in policy  # no ingress rule: nothing reaches it
    assert "{protocol: UDP, port: 53}" in policy
    assert "{protocol: TCP, port: 53}" in policy
    assert "app.kubernetes.io/component: keycloak" in policy
    assert "{protocol: TCP, port: 5432}" in policy
    assert "0.0.0.0/0" not in policy
    assert "podSelector: {}" not in policy
    [base] = [d for d in docs if _kind(d) == "NetworkPolicy" and _name(d).endswith("egress-base")]
    assert "operator: NotIn, values: [sign-in-addresses]" in base


def test_the_job_can_be_switched_off() -> None:
    docs = _render(*PROFILES["single-node"], "--set", "signInAddresses.enabled=false")
    assert not [d for d in docs if PROBE in d]


@pytest.mark.parametrize("profile", sorted(PROFILES))
def test_each_db_role_password_reaches_only_its_pods(profile: str) -> None:
    """The job's role and the realm Job's writer role (ADR-054): each password only where it's
    used, plus the migrate Job that makes the roles."""
    docs = _render(*PROFILES[profile])

    def readers(key: str) -> set[tuple[str, str]]:
        return {(_kind(d), _name(d)) for d in docs if f"key: {key}" in d}

    migrate = {d for d in readers("migrator-db-password") if d[0] == "Job"}
    assert readers("addresses-db-password") == ALLOWED | migrate
    assert readers("platform-audit-writer-db-password") == {BOOTSTRAP} | migrate
