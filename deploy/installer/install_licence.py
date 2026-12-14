# The installer's modules sit beside supportx_install.py (no package); a step's ok is a plain
# positional flag (answer.add(name, ok, detail)); BundleChanged carries its file's name.
# ruff: noqa: INP001, FBT003
"""`activation-request`, `import-licence` and `first-tenant` (WP-013; POC, Haider 12-11).

Each runs SupportX's own command inside a running pod with `kubectl exec`, attached: what it
prints comes back here only, never into a pod log (an exec's output is not the container's).

- `activation-request`: the licence worker prints the signed activation request (it alone may
  read the installation key); saved for Extravis, who sign a licence for this installation.
- `import-licence FILE`: the licence goes in on stdin (64 KB at most), checked by the licence
  core, anti-rollback and binding (also while read-only, D-212); the answer names the new state.
- `first-tenant`: the first organisation and its administrator, after the licence (no exception
  to read-only). Runs in a one-off pod made from the index worker's pod spec (the one with the
  migrator role; a tenant row is the migrator's to write, as in seed_dev). The pod only idles;
  the command runs in it by `kubectl exec`, whose output never enters a container log, then the
  pod is deleted. The one-time password is printed once, here only.
"""

from __future__ import annotations  # runs on the host's python3, 3.9 too (lane B's rehearsal)

import json
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

import install_steps as st

if TYPE_CHECKING:
    import argparse

MAX_LICENCE = 64 * 1024
FIRST_TENANT = (
    "supportx-install first-tenant --name NAME --slug SLUG --admin-email EMAIL"
    " --admin-first-name FIRST --admin-last-name LAST --org-domain DOMAIN"
)
SLUG = re.compile(r"^[a-z][a-z0-9-]{1,30}[a-z0-9]$")
EMAIL = re.compile(r"^[^@\s]{1,64}@([a-z0-9-]+(\.[a-z0-9-]+)+)$")
DOMAIN = re.compile(
    r"^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$"
)


def _exec(
    run: st.Run, deploy: str, module: list[str], stdin: bytes | None = None
) -> tuple[int, str]:
    command = ["kubectl", "-n", st.NAMESPACE, "exec"]
    if stdin is not None:
        command.append("-i")
    command += [f"deploy/{st.RELEASE}-{deploy}", "--", "python", "-m", *module]
    return run(command, stdin=stdin) if stdin is not None else run(command)


# The first-tenant pod's own memory: a second app process didn't fit beside the index worker in
# its 512 MiB container (the rehearsal's exec was OOMKilled, and took the worker down with it).
TENANT_POD_RESOURCES = {"requests": {"cpu": "100m", "memory": "384Mi"},
                        "limits": {"cpu": "1", "memory": "768Mi"}}  # fmt: skip
TENANT_POD = "supportx-first-tenant"


# The pod's own process idles and prints nothing: the command runs in it through `kubectl exec`,
# whose output is never the container's log, so no node log collector can ever read the one-time
# password (the coordinator, after `kubectl run -i`: a running pod's stdout IS its log).
IDLE = ["sleep", "900"]
POD_DEADLINE_SECONDS = 1200  # gone on its own if the installer is interrupted before it deletes


def tenant_pod_overrides(deploy: dict[str, Any]) -> dict[str, Any]:
    """A one-off pod made from the index worker's pod spec, for one command.

    Same image, env, Secrets, mounts and security context (the migrator role and the identity
    client are there), its own memory, the command attached on stdin. No init containers, probes
    or ports.
    """
    spec = deploy["spec"]["template"]["spec"]
    (worker,) = [c for c in spec["containers"] if c["name"] == "indexes"]
    container = {
        key: worker[key]
        for key in ("image", "imagePullPolicy", "env", "envFrom", "volumeMounts", "securityContext")
        if key in worker
    }
    container.update(
        name="first-tenant", command=IDLE, resources=TENANT_POD_RESOURCES,
    )  # fmt: skip
    pod_spec = {
        key: spec[key]
        for key in ("serviceAccountName", "securityContext", "volumes", "imagePullSecrets")
        if key in spec
    }
    pod_spec.update(restartPolicy="Never", automountServiceAccountToken=False,
                    activeDeadlineSeconds=POD_DEADLINE_SECONDS, containers=[container])  # fmt: skip
    # The release's labels, so its NetworkPolicies admit it (the database's: name + instance);
    # its own component, so the index worker's ReplicaSet never adopts it.
    labels = dict(deploy["spec"]["template"].get("metadata", {}).get("labels", {}))
    labels["app.kubernetes.io/component"] = "first-tenant"
    return {"apiVersion": "v1", "metadata": {"labels": labels}, "spec": pod_spec}


def _run_pod(run: st.Run, module: list[str], stdin: bytes) -> tuple[int, str]:
    """Start the idle pod, run the command in it by exec (stdin attached), then delete it."""
    code, out = run(
        ["kubectl", "-n", st.NAMESPACE, "get", "deploy", f"{st.RELEASE}-indexes", "-o", "json"]
    )
    if code != 0:
        return code, out
    try:
        overrides = tenant_pod_overrides(json.loads(out))
    except (ValueError, KeyError) as error:
        return 1, f"cannot read the index worker's pod spec: {error}"
    image = overrides["spec"]["containers"][0]["image"]
    pod = ["kubectl", "-n", st.NAMESPACE]
    run([*pod, "delete", "pod", TENANT_POD, "--ignore-not-found", "--wait=true"])
    try:
        code, out = run(
            [*pod, "run", TENANT_POD, "--restart=Never", f"--image={image}",
             f"--overrides={json.dumps(overrides)}"]
        )  # fmt: skip
        if code != 0:
            return code, out
        code, out = run(
            [*pod, "wait", "--for=condition=Ready", f"pod/{TENANT_POD}", "--timeout=5m"]
        )
        if code != 0:
            return code, out
        return run(
            [*pod, "exec", "-i", TENANT_POD, "-c", "first-tenant", "--", "python", "-m", *module],
            stdin=stdin,
        )
    finally:
        run([*pod, "delete", "pod", TENANT_POD, "--ignore-not-found", "--wait=false"])


_KUBECTL_TRAILER = re.compile(r"^(command terminated with exit code \d+|pod \S+ deleted)$")


def why(out: str) -> str:
    """No answer line: the command's own last line, not kubectl's trailer, never a password line.

    On site the operator would otherwise read only "command terminated with exit code 1" (lane
    A's trial 9). The worker's logs carry codes and IDs only; any line naming a password is
    skipped all the same.
    """
    lines = [line.strip() for line in out.splitlines() if line.strip()]
    exit_code = next(
        (line for line in reversed(lines) if line.startswith("command terminated")), ""
    )
    own = [line for line in lines
           if not _KUBECTL_TRAILER.match(line) and "password" not in line.lower()]  # fmt: skip
    last = own[-1][:300] if own else "(no output)"
    code = re.search(r"exit code (\d+)", exit_code)
    return f"{last} (exit {code[1]})" if code else last


# What the operator does next, for the refusals that have one (lane A's trial 10).
NEXT_STEP = {
    "licence_not_active": ": import the licence first: supportx-install import-licence <file>",
    "licence_no_technician_seats": ": the licence allows 0 technicians; ask Extravis for one"
    " with at least 1",
    "admin_email_in_use": ": an account with this address exists outside this organisation;"
    " remove it in Keycloak or use another address",
    "admin_not_a_technician": ": a person with this address exists and is not a technician; use"
    " another address",
    "admin_inactive": ": a person with this address is deactivated; reactivate them or use"
    " another address",
    "tenant_has_an_admin": ": this organisation already has an administrator; sign in as them,"
    " or use --reset-admin with their address",
    # The key Secret's field gone while the installation is recorded (lane C's #924 note).
    "key_field_missing": ": the licence key is gone while this installation is still recorded."
    " That needs a deliberate rebind: send `supportx-install support-bundle` to Extravis, then,"
    ' as Extravis directs, `supportx-install up --rebind-licence` (deployment.md, "After a lost'
    ' keystore (rebind)")',
    "key_corrupt": ": the licence key Secret holds something that is not a valid key: don't"
    " delete or change it, and don't rebind; send `supportx-install support-bundle` to Extravis",
    "activation_not_checked_yet": ": the licence worker has not checked this installation yet;"
    " wait a minute and try again. If it persists, see `kubectl -n supportx logs"
    " deploy/supportx-licence-worker` or run `supportx-install support-bundle`",
}


# first-tenant's answer line carries this marker (backend/workers/first_tenant.py, the same
# constant; a contract test holds them together): lane A's trial 14 took a JSON log line for the
# answer and lost the one-time password.
FIRST_TENANT_ANSWER = "supportx.first_tenant.v1"


def _is_log(found: dict[str, Any]) -> bool:
    """A structlog JSON line (production logs share the exec stream): never an answer."""
    return "event" in found and ("level" in found or "timestamp" in found)


def _answer_line(out: str, kind: str | None = None) -> dict[str, Any] | None:
    """The command's answer line, never a log line.

    The last JSON object that is not a structlog line and, given `kind`, carries that marker.
    """
    for line in reversed(out.splitlines()):
        try:
            found = json.loads(line)
        except ValueError:
            continue
        if not isinstance(found, dict) or _is_log(found):
            continue
        if kind is None or found.get("answer") == kind:
            return found
    return None


def activation_request(args: argparse.Namespace, run: st.Run) -> st.Answer:
    """Print or save the signed activation request."""
    answer = st.Answer("activation-request")
    code, out = _exec(run, "licence-worker", ["workers.licence_activation", "request"])
    found = _answer_line(out)
    if code != 0 or found is None or "error" in found:
        reason = found.get("error") if found else why(out)
        answer.add("request", False, f"refused: {reason}{NEXT_STEP.get(str(reason), '')}")
        return answer
    body = json.dumps(found, indent=2, sort_keys=True) + "\n"
    if args.out:
        Path(args.out).write_text(body, encoding="utf-8")
        answer.add("request", True, f"saved to {args.out}: send it to Extravis")
    else:
        answer.add("request", True, body.strip())
    installation = found.get("installation_id")
    if installation:
        answer.add("installation", True, str(installation))
    answer.next = ["supportx-install import-licence licence.json   (the licence Extravis sends)"]
    return answer


def import_licence(args: argparse.Namespace, run: st.Run) -> st.Answer:
    """Import a signed licence (works while read-only, D-212)."""
    answer = st.Answer("import-licence")
    path = Path(args.file)
    try:
        size = path.stat().st_size
    except OSError:
        return answer.refuse("licence", f"{path}: not readable")
    if size > MAX_LICENCE:
        return answer.refuse("licence", f"{path}: larger than 64 KB, not a licence")
    raw = path.read_bytes()
    code, out = _exec(
        run, "licence-worker", ["workers.licence_check", "--import", "/dev/stdin"], stdin=raw
    )
    found = _answer_line(out)
    if code != 0 or found is None or "error" in found:
        reason = found.get("error") if found else why(out)
        answer.add("licence", False, f"refused: {reason}{NEXT_STEP.get(str(reason), '')}")
        return answer
    answer.add("licence", True, f"imported; the installation is now {found.get('state', '?')}")
    answer.next = [FIRST_TENANT]
    return answer


def first_tenant(args: argparse.Namespace, run: st.Run) -> st.Answer:  # noqa: C901, PLR0911 - one exit per check
    """The first organisation and its administrator; the one-time password shown once."""
    answer = st.Answer("first-tenant")
    if not SLUG.fullmatch(args.slug):
        return answer.refuse("flags", "--slug: 3-32 lowercase letters, digits and hyphens")
    email = args.admin_email.strip()
    match = EMAIL.fullmatch(email.lower())
    if match is None:
        return answer.refuse("flags", "--admin-email is not an email address")
    if not DOMAIN.fullmatch(args.org_domain):
        return answer.refuse("flags", "--org-domain is not a domain name")
    if args.org_domain != match[1]:
        # The organisation's domain decides who Keycloak sends to it: only on purpose.
        return answer.refuse(
            "flags", f"--org-domain {args.org_domain} is not the admin's domain ({match[1]})"
        )
    first, last = args.admin_first_name.strip(), args.admin_last_name.strip()
    if not (_person_name(first) and _person_name(last)):
        return answer.refuse("flags", "--admin-first-name and --admin-last-name: 1-100 characters")
    module = ["workers.first_tenant", "--name", args.name, "--slug", args.slug,
              "--org-domain", args.org_domain, "--admin-first-name", first,
              "--admin-last-name", last, "--admin-email-stdin"]  # fmt: skip
    if args.reset_admin:
        module.append("--reset-admin")
    if not _is_root():
        # The install state and k3s's kubeconfig are root's (0600): without root the recorded
        # licence mode is unreadable (lane A's trial 11) and kubectl can't reach the cluster.
        return answer.refuse("root", "run as root (sudo), as init and up")
    state = st.read_state()
    mode = (state or {}).get("licence_mode")
    if mode == "subscription":
        # Recorded by `up` only after its rehearsal gate (the signed bundle's version): the CI
        # rehearsal's tenant gets a plan; the worker refuses it on anything but a dev build.
        module.append("--rehearsal-plan")
        answer.add("rehearsal plan", True, f"requested (licence mode recorded by up, {st.STATE})")
    elif state is None:
        answer.add("install state", True, f"none at {st.STATE}: a licence must be imported")
    # The address goes on stdin: a command line shows in `ps` and in the API server's audit log.
    code, out = _run_pod(run, module, stdin=email.encode())
    found = _answer_line(out, FIRST_TENANT_ANSWER)
    if code != 0 or found is None or "error" in found:
        reason = found.get("error") if found else why(out)
        answer.add("first tenant", False, f"refused: {reason}{NEXT_STEP.get(str(reason), '')}")
        return answer
    answer.add("tenant", True, f"{args.slug}: {found.get('tenant', 'ready')}")
    answer.add("admin", True, f"{found.get('admin', 'ready')}")
    _sign_in_addresses(answer, run)
    password = found.get("one_time_password")
    if password:
        answer.secret = str(password)
    return answer


def _sign_in_addresses(answer: st.Answer, run: st.Run) -> None:
    """D-190, before anyone signs in: one run of the address job now (QA P3-07), waited for."""
    job = f"{st.RELEASE}-sign-in-addresses-first-tenant"
    run(["kubectl", "-n", st.NAMESPACE, "delete", "job", job, "--ignore-not-found"])
    code, out = run(
        ["kubectl", "-n", st.NAMESPACE, "create", "job", job,
         f"--from=cronjob/{st.RELEASE}-sign-in-addresses"]
    )  # fmt: skip
    if code == 0:
        code, out = run(
            ["kubectl", "-n", st.NAMESPACE, "wait", "--for=condition=complete",
             "--timeout=5m", f"job/{job}"]
        )  # fmt: skip
    answer.add(
        "sign-in addresses",
        code == 0,
        "registered for the console and the portal"
        if code == 0
        else f"the address job did not finish: {st.last_line(out)} (it runs every 2 minutes;"
        " try signing in after that)",
    )


def _is_root() -> bool:
    return os.geteuid() == 0


def _person_name(value: str) -> bool:
    """1 to 100 printable characters: Keycloak's profile requires both names (the rehearsal)."""
    return 0 < len(value) <= 100 and value.isprintable()  # noqa: PLR2004 - the person's limit


def register(commands: Any) -> None:  # noqa: ANN401 - argparse's private subparsers type
    """Add the licence and first-tenant commands."""
    request = commands.add_parser("activation-request", help="The request Extravis signs")
    request.add_argument("--out", help="save it to this file")
    request.add_argument("--json", action="store_true")
    licence = commands.add_parser("import-licence", help="Import the signed licence")
    licence.add_argument("file")
    licence.add_argument("--json", action="store_true")
    tenant = commands.add_parser("first-tenant", help="The first organisation and its admin")
    tenant.add_argument("--name", required=True, help="the organisation's name")
    tenant.add_argument("--slug", required=True, help="its short name (lowercase)")
    tenant.add_argument("--admin-email", required=True)
    tenant.add_argument("--admin-first-name", required=True, help="the administrator's first name")
    tenant.add_argument("--admin-last-name", required=True, help="the administrator's last name")
    tenant.add_argument(
        "--org-domain", required=True, help="the organisation's email domain (must be the admin's)"
    )
    tenant.add_argument(
        "--reset-admin", action="store_true", help="a new one-time password (audited)"
    )
    tenant.add_argument("--json", action="store_true")


COMMANDS = {
    "activation-request": activation_request,
    "import-licence": import_licence,
    "first-tenant": first_tenant,
}


def run_command(args: argparse.Namespace) -> int:
    """Run one of this module's commands; the exit status."""
    return COMMANDS[args.command](args, st.runner()).print(args.json)
