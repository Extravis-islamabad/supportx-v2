"""The API knows AD/LDAP federation is on, and never holds its secret (BID-061, VMQA-70).

Adding or changing a directory runs in the API, which checks `federation_installed`. The chart
gives the manage-realm federation secret to the consumers worker alone, so before this fix a chart
install refused every new directory (503 ldap_federation_not_installed). The API now gets
`SUPPORTX_DIRECTORY_LDAP_ENABLED` from `directory.ldap.enabled`, and still never the secret.
"""

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from app.core.config import Settings
from app.modules.identity_access.service.federation import federation_installed

CHART = Path(__file__).resolve().parents[2] / "deploy" / "helm" / "supportx"
BASE = (
    "--set", "publicUrl=https://x.example.com", "--set", "routing.hostnames={x.example.com}",
    "--set", "routing.gateway.tlsSecret=t",
)  # fmt: skip
FLAG = "SUPPORTX_DIRECTORY_LDAP_ENABLED"
SECRET = "SUPPORTX_KEYCLOAK_FEDERATION_CLIENT_SECRET"

_needs_chart = pytest.mark.skipif(
    shutil.which("helm") is None
    or not list((CHART / "charts").glob("nats-*.tgz"))
    or not list((CHART / "charts").glob("valkey-*.tgz")),
    reason="needs Helm and the chart's dependencies (make chart-deps); run by the chart job",
)


def _env(ldap: bool) -> dict[str, set[str]]:  # deployment name -> its env names
    done = subprocess.run(  # noqa: S603 - the test's own helm call
        ["helm", "template", "supportx", str(CHART), "-n", "supportx", *BASE,  # noqa: S607
         "-f", str(CHART / "values-single-node.yaml"),
         "--set", f"directory.ldap.enabled={str(ldap).lower()}"],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    found: dict[str, set[str]] = {}
    for doc in yaml.safe_load_all(done.stdout):
        if not doc or doc.get("kind") != "Deployment":
            continue
        containers: list[dict[str, Any]] = doc["spec"]["template"]["spec"]["containers"]
        found[doc["metadata"]["name"]] = {e["name"] for c in containers for e in c.get("env", [])}
    return found


def _one(found: dict[str, set[str]], suffix: str) -> set[str]:
    (names,) = [env for name, env in found.items() if name.endswith(suffix)]
    return names


@_needs_chart
def test_with_ldap_on_the_api_has_the_flag_and_never_the_secret() -> None:
    found = _env(ldap=True)
    api = _one(found, "-api")
    assert FLAG in api
    assert SECRET not in api
    # The worker that writes the connection to Keycloak is the one holder of the secret.
    holders = [name for name, env in found.items() if SECRET in env]
    assert holders, "no Deployment holds the federation secret"
    assert not any(name.endswith("-api") for name in holders)


@_needs_chart
def test_with_ldap_off_nothing_says_it_is_on() -> None:
    found = _env(ldap=False)
    assert all(FLAG not in env and SECRET not in env for env in found.values())


def test_the_flag_alone_or_the_secret_means_federation_is_installed() -> None:
    assert federation_installed(Settings(directory_ldap_enabled=True)) is True
    assert federation_installed(Settings(keycloak_federation_client_secret="s")) is True  # type: ignore[arg-type]  # pydantic coerces str to SecretStr
    assert federation_installed(Settings()) is False
