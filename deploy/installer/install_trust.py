# The installer's modules sit beside supportx_install.py (no package); a step's ok is a plain
# positional flag (answer.add(name, ok, detail)).
# ruff: noqa: INP001, FBT003
"""`trust add --file PATH` and `trust apply`: the installation's trusted CA certificates (D-250).

Haider 12-25: an operator command on the server puts the organisation's internal CA certificates
where every outbound connection, and the sign-in server's LDAPS to their AD, trusts them. Also for
an install whose console can't be reached yet.

- `trust add --file PATH`: the certificate file, read here by its path on this host (never pasted
  text, 64 KB at most), goes on stdin to SupportX's own command in the API's pod
  (`workers.trusted_certificates add`), which checks it by the console's rules and adds it to the
  installation's list, audited as the operator. Then it applies (below).
- `trust apply`: reads the installation's list (`workers.trusted_certificates bundle`), writes it
  into the Secret the sign-in server mounts as its trust store, and restarts the sign-in server.
  **The restart means about a minute with no new sign-ins**: run it in a quiet window. Outbound
  connections from the app don't need it; they trust the list within a minute on their own.

Every step's output comes back here only, never into a pod log (an exec's output is not the
container's). Certificates are public: nothing secret is read or printed.
"""

from __future__ import annotations  # runs on the host's python3, 3.9 too

import base64
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import install_licence as lic
import install_steps as st

if TYPE_CHECKING:
    import argparse

MAX_CERTIFICATE_FILE = 64 * 1024
TRUST_SECRET = f"{st.RELEASE}-keycloak-trusted-cas"
TRUST_FILE = "trusted-cas.pem"
KEYCLOAK = f"deploy/{st.RELEASE}-keycloak"
QUIET_WINDOW = "about a minute with no new sign-ins while the sign-in server restarts"


def _secret_manifest(pem: str) -> bytes:
    """The trust-store Secret: one PEM file (empty when the list is empty)."""
    data = {TRUST_FILE: base64.b64encode(pem.encode("ascii")).decode("ascii")} if pem else {}
    manifest = {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {
            "name": TRUST_SECRET,
            "namespace": st.NAMESPACE,
            "labels": {"app.kubernetes.io/part-of": "supportx", "supportx.io/purpose": "trust"},
        },
        "type": "Opaque",
        "data": data,
    }
    return json.dumps(manifest).encode("utf-8")


def apply_trust(answer: st.Answer, run: st.Run) -> bool:
    """Write the installation's list into the sign-in server's trust store and restart it."""
    code, out = lic._exec(run, "api", ["workers.trusted_certificates", "bundle"])  # noqa: SLF001 - the installer's one exec helper
    found = lic._answer_line(out)  # noqa: SLF001
    if code != 0 or found is None or "pem" not in found:
        reason = found.get("error") if found else lic.why(out)
        return answer.add("list", False, f"could not read the trusted certificates: {reason}")
    pem = str(found["pem"])
    count = pem.count("BEGIN CERTIFICATE")
    answer.add("list", True, f"{count} trusted certificate(s)")
    code, out = run(
        ["kubectl", "-n", st.NAMESPACE, "apply", "-f", "-"], stdin=_secret_manifest(pem)
    )
    if not answer.add("trust store", code == 0, "written" if code == 0 else st.last_line(out)):
        return False
    code, out = run(["kubectl", "-n", st.NAMESPACE, "rollout", "restart", KEYCLOAK])
    if not answer.add(
        "sign-in server", code == 0, "restarting" if code == 0 else st.last_line(out)
    ):
        return False
    code, out = run(["kubectl", "-n", st.NAMESPACE, "rollout", "status", KEYCLOAK, "--timeout=10m"])
    return answer.add(
        "sign-in server", code == 0, "ready again" if code == 0 else st.last_line(out)
    )


def trust_add(args: argparse.Namespace, run: st.Run) -> st.Answer:
    """Add a certificate file to the installation's list, then apply it."""
    answer = st.Answer("trust add")
    path = Path(args.file)
    try:
        size = path.stat().st_size
    except OSError:
        return answer.refuse("certificate", f"{path}: not readable")
    if size > MAX_CERTIFICATE_FILE:
        return answer.refuse("certificate", f"{path}: larger than 64 KB, not a certificate")
    code, out = lic._exec(  # noqa: SLF001 - the installer's one exec helper
        run, "api", ["workers.trusted_certificates", "add"], stdin=path.read_bytes()
    )
    found = lic._answer_line(out)  # noqa: SLF001
    if code != 0 or found is None or "error" in found or "added" not in found:
        reason = found.get("error") if found else lic.why(out)
        answer.add("certificate", False, f"refused: {reason}")
        return answer
    added: list[dict[str, Any]] = found["added"]
    for cert in added:
        answer.add(
            "certificate",
            True,
            f"trusted: {cert.get('subject')} (until {str(cert.get('not_after', ''))[:10]}; "
            f"SHA-256 {cert.get('fingerprint')})",
        )
    if args.no_apply:
        answer.next = [f"supportx-install trust apply   # {QUIET_WINDOW}"]
        return answer
    apply_trust(answer, run)
    return answer


def trust_apply(args: argparse.Namespace, run: st.Run) -> st.Answer:
    """Apply the installation's list to the sign-in server (restart included)."""
    del args
    answer = st.Answer("trust apply")
    apply_trust(answer, run)
    return answer


def register(commands: Any) -> None:  # noqa: ANN401 - argparse's private subparsers type
    """Add `trust add` and `trust apply`."""
    trust = commands.add_parser("trust", help="Trusted CA certificates (the organisation's own)")
    sub = trust.add_subparsers(dest="trust_command", required=True)
    add = sub.add_parser("add", help="Trust a CA certificate file, then apply it")
    add.add_argument("--file", required=True, help="the certificate file (PEM or DER) on this host")
    add.add_argument(
        "--no-apply",
        action="store_true",
        help=f"only add it; apply later in a quiet window ({QUIET_WINDOW})",
    )
    add.add_argument("--json", action="store_true")
    apply = sub.add_parser(
        "apply", help=f"Put the list into the sign-in server's trust store ({QUIET_WINDOW})"
    )
    apply.add_argument("--json", action="store_true")


COMMANDS = {"add": trust_add, "apply": trust_apply}


def run_command(args: argparse.Namespace) -> int:
    """Run `trust add` or `trust apply`; the exit status."""
    return COMMANDS[args.trust_command](args, st.runner()).print(args.json)
