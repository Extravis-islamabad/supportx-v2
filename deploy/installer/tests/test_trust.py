"""`trust add --file` and `trust apply` (D-250): the operator puts the organisation's CAs in.

The certificate file is read by its path on the host (never pasted), 64 KB at most, and goes on
stdin to SupportX's own command in the API's pod; `apply` writes the trust-store Secret the sign-in
server mounts and restarts it, waiting for it to be ready. A fake runner records every command.
"""

import argparse
import base64
import json
import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import install_steps as st
import install_trust as it

PEM = "-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n"
ADDED = json.dumps(
    {
        "added": [
            {
                "subject": "Bank Root CA",
                "not_after": "2030-01-01T00:00:00+00:00",
                "fingerprint": "AB:CD",
            }
        ]
    }
)


class Fake:
    """Answers by a substring of the command; records commands and stdin."""

    def __init__(self, answers: dict[str, tuple[int, str]]) -> None:
        self.answers = answers
        self.commands: list[list[str]] = []
        self.stdin: list[bytes | None] = []

    def __call__(self, command: Sequence[str], *, stdin: bytes | None = None) -> tuple[int, str]:
        self.commands.append(list(command))
        self.stdin.append(stdin)
        text = " ".join(command)
        for prefix, answer in self.answers.items():
            if prefix in text:
                return answer
        return 0, ""


def _add(path: Path, *, no_apply: bool = False) -> argparse.Namespace:
    return argparse.Namespace(file=str(path), no_apply=no_apply, json=False)


def test_add_sends_the_file_on_stdin_then_applies_and_restarts(tmp_path: Path) -> None:
    cert = tmp_path / "bank-root.pem"
    cert.write_text(PEM)
    run = Fake({
        "trusted_certificates add": (0, ADDED + "\n"),
        "trusted_certificates bundle": (0, json.dumps({"pem": PEM}) + "\n"),
    })  # fmt: skip
    answer = it.trust_add(_add(cert), run)
    assert answer.ok, answer.steps
    exec_add = run.commands[0]
    assert exec_add[:4] == ["kubectl", "-n", st.NAMESPACE, "exec"]
    assert "-i" in exec_add
    assert exec_add[-2:] == ["workers.trusted_certificates", "add"]
    assert run.stdin[0] == PEM.encode()
    # Then: the bundle, the Secret through `kubectl apply -f -`, a restart, and its rollout.
    applied = next(i for i, c in enumerate(run.commands) if c[-3:] == ["apply", "-f", "-"])
    manifest = json.loads(run.stdin[applied] or b"{}")
    assert manifest["metadata"]["name"] == it.TRUST_SECRET
    assert base64.b64decode(manifest["data"][it.TRUST_FILE]).decode() == PEM
    rest = [" ".join(c) for c in run.commands[applied + 1 :]]
    assert any("rollout restart" in c and it.KEYCLOAK in c for c in rest)
    assert any("rollout status" in c and it.KEYCLOAK in c for c in rest)


def test_a_missing_or_oversized_file_is_refused_before_anything_runs(tmp_path: Path) -> None:
    run = Fake({})
    assert it.trust_add(_add(tmp_path / "missing.pem"), run).refused
    big = tmp_path / "big.pem"
    big.write_bytes(b"x" * (it.MAX_CERTIFICATE_FILE + 1))
    assert it.trust_add(_add(big), run).refused
    assert run.commands == []


def test_a_certificate_the_app_refuses_is_said_and_nothing_is_applied(tmp_path: Path) -> None:
    cert = tmp_path / "leaf.pem"
    cert.write_text(PEM)
    run = Fake(
        {"trusted_certificates add": (1, json.dumps({"error": "trusted_certificate_not_ca"}))}
    )
    answer = it.trust_add(_add(cert), run)
    assert not answer.ok
    assert "trusted_certificate_not_ca" in answer.steps[-1].detail
    assert not any("rollout" in " ".join(c) for c in run.commands)


def test_no_apply_leaves_the_restart_for_a_quiet_window(tmp_path: Path) -> None:
    cert = tmp_path / "bank-root.pem"
    cert.write_text(PEM)
    run = Fake({"trusted_certificates add": (0, ADDED + "\n")})
    answer = it.trust_add(_add(cert, no_apply=True), run)
    assert answer.ok
    assert not any("rollout" in " ".join(c) for c in run.commands)
    assert "trust apply" in answer.next[0]
    assert "no new sign-ins" in answer.next[0]


def test_apply_with_an_empty_list_writes_an_empty_trust_store() -> None:
    run = Fake({"trusted_certificates bundle": (0, json.dumps({"pem": ""}) + "\n")})
    answer = it.trust_apply(argparse.Namespace(json=False), run)
    assert answer.ok
    applied = next(i for i, c in enumerate(run.commands) if c[-3:] == ["apply", "-f", "-"])
    assert json.loads(run.stdin[applied] or b"{}")["data"] == {}


def test_the_secret_and_file_are_the_ones_the_chart_mounts() -> None:
    """Lane A's #1103 review: `trust apply` writes the Secret the chart's Keycloak mounts."""
    chart = Path(__file__).resolve().parents[2] / "helm" / "supportx" / "templates"
    template = (chart / "keycloak.yaml").read_text(encoding="utf-8")
    # The chart names it after the keycloak component: <release>-keycloak-trusted-cas.
    assert '{{- $c := dict "root" . "component" "keycloak" -}}' in template
    assert 'secretName: {{ include "supportx.name" $c }}-trusted-cas' in template
    assert f"{st.RELEASE}-keycloak-trusted-cas" == it.TRUST_SECRET
    assert "KC_TRUSTSTORE_PATHS" in template
    assert it.TRUST_FILE.endswith(".pem")  # Keycloak reads .pem files from the folder
