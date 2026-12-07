"""The sign-in clients' fixed Keycloak internal IDs (#655): one value everywhere.

The address job's account may not search clients (FGAP v2), so it reads and writes the console and
portal clients by internal ID. The realm files create the clients with those IDs, the realm Job
checks them, the chart passes them to Keycloak, the realm Job and the job. The defaults must agree:
app settings, values.yaml and both realm files' placeholders.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app.core.config import CONSOLE_CLIENT_UUID, PORTAL_CLIENT_UUID, Settings

CHART = Path(__file__).resolve().parents[2] / "deploy" / "helm" / "supportx"
DEFAULTS = {
    "supportx-console": ("console", "SUPPORTX_KC_CONSOLE_ID", str(CONSOLE_CLIENT_UUID)),
    "supportx-portal": ("portal", "SUPPORTX_KC_PORTAL_ID", str(PORTAL_CLIENT_UUID)),
}


def test_the_settings_defaults_are_the_fixed_ids() -> None:
    fields = Settings.model_fields
    assert fields["oidc_console_client_uuid"].default == CONSOLE_CLIENT_UUID
    assert fields["oidc_portal_client_uuid"].default == PORTAL_CLIENT_UUID
    assert CONSOLE_CLIENT_UUID != PORTAL_CLIENT_UUID


def test_values_yaml_defaults_match() -> None:
    text = (CHART / "values.yaml").read_text()
    block = re.search(r"^  clientIds:\n((?:    .*\n)+)", text, re.MULTILINE)
    assert block is not None
    found = dict(re.findall(r"^    (\w+): (\S+)$", block.group(1), re.MULTILINE))
    assert found == {key: value for key, _env, value in DEFAULTS.values()}


@pytest.mark.parametrize("kind", ["base", "dev"])
def test_both_realm_files_create_the_clients_with_the_fixed_ids(kind: str) -> None:
    realm = json.loads((CHART / "files/keycloak" / kind / "supportx-realm.json").read_text())
    clients = {c["clientId"]: c for c in realm["clients"]}
    for client_id, (_key, env, value) in DEFAULTS.items():
        # The chart's value at import, this default anywhere else (Compose, the test Keycloak).
        assert clients[client_id]["id"] == f"${{{env}:{value}}}"


@pytest.mark.skipif(
    shutil.which("helm") is None or not list((CHART / "charts").glob("nats-*.tgz")),
    reason="needs Helm and the chart's dependencies (make chart-deps); run by the chart job",
)
def test_the_chart_passes_the_ids_and_refuses_a_non_uuid() -> None:
    def render(*extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603 - the test's own helm call
            ["helm", "template", "supportx", str(CHART), "-n", "supportx",  # noqa: S607
             "-f", str(CHART / "values-dev.yaml"), *extra],
            capture_output=True, text=True, check=False,
        )  # fmt: skip

    custom = "0b6f3c1e-0000-4000-8000-00000000c0de"
    out = render("--set", f"keycloak.clientIds.console={custom}")
    assert out.returncode == 0, out.stderr
    for env in ("SUPPORTX_KC_CONSOLE_ID", "SUPPORTX_KEYCLOAK_CONSOLE_CLIENT_UUID"):
        assert f'{{name: {env}, value: "{custom}"}}' in out.stdout
    job = re.findall(r"name: SUPPORTX_OIDC_CONSOLE_CLIENT_UUID\n\s+value: \"([^\"]+)\"", out.stdout)
    assert job == [custom, custom]  # the deploy Job and the CronJob
    assert f'value: "{PORTAL_CLIENT_UUID}"' in out.stdout
    bad = render("--set", "keycloak.clientIds.portal=../../users")
    assert bad.returncode != 0
    assert "keycloak.clientIds.portal must be a UUID" in bad.stderr
