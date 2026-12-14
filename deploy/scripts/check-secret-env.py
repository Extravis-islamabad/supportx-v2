"""No secret as a literal environment value in a rendered chart (WP-014b, lane A's #764 review).

Anyone who may `get` or `list` pods sees their env values in the pod spec: the monitoring chart's
discovery Roles, `kubectl describe`, every tool with read access. So every container and init
container env entry whose name looks secret-like (a word PASSWORD, SECRET, TOKEN, KEY,
CREDENTIAL, PRIVATE or DSN) must come from `valueFrom` (a Secret) or a mounted file, never a
literal `value:`; and no literal value may be a URL carrying a password in its userinfo
(`scheme://user:pass@host`), unless the password part is a `$(VAR)` reference to a
Secret-backed variable.

    uv run --project backend python deploy/scripts/check-secret-env.py <rendered.yaml>...

Run by deploy/scripts/chart-lint.sh on every profile's render. Exits 1 with one line per finding.
"""

# A standalone script under deploy/scripts (no package), loaded by path from the chart test.
# ruff: noqa: INP001
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml

# Matched per word of the name (split on `_`), so KEYCLOAK and VALKEY are not "KEY".
SECRET_WORDS = frozenset(
    {"PASSWORD", "PASSWD", "PWD", "SECRET", "SECRETS", "TOKEN", "TOKENS", "KEY", "KEYS", "APIKEY",
     "CREDENTIAL", "CREDENTIALS", "PRIVATE", "DSN"}
)  # fmt: skip
# scheme://user:password@ with a literal password ($(VAR) references are resolved by Kubernetes
# from another, Secret-backed variable, so the spec never holds the password itself).
USERINFO = re.compile(r"[a-z][a-z0-9+.-]*://[^/@\s:]*:(?!\$\()[^/@\s]+@", re.IGNORECASE)

# Names that match SECRET_NAME but carry no secret. Each needs a reason; keep this list short.
ALLOWED: dict[str, str] = {
    # The page Keycloak links to for a password reset: a public address, no secret in it.
    "SUPPORTX_PASSWORD_RESET_URL": "a public URL",
    # The licence keystore's two Secrets, by NAME (WP-013 S2b-4): the worker reads them through
    # the Kubernetes API with its own RBAC; the value is `<release>-licence-key`, never the key.
    "SUPPORTX_LICENCE_KEY_SECRET": "a Secret's name",
    "SUPPORTX_LICENCE_SEAL_SECRET": "a Secret's name",
}


def secret_like(name: str, value: str) -> bool:
    """A name that looks like it holds a secret, unless allowed or a mounted file's path."""
    if name in ALLOWED or not SECRET_WORDS.intersection(name.upper().split("_")):
        return False
    # `*_FILE` naming an absolute path points at a mounted file (a Secret volume): allowed.
    return not (name.upper().endswith("_FILE") and value.startswith("/"))


def _containers(node: Any) -> Iterator[tuple[str, dict[str, Any]]]:  # noqa: ANN401 - parsed YAML
    """Every container and init container anywhere in a parsed manifest, with its name."""
    if isinstance(node, dict):
        for key in ("containers", "initContainers"):
            for container in node.get(key) or []:
                if isinstance(container, dict):
                    yield str(container.get("name", "?")), container
        for value in node.values():
            yield from _containers(value)
    elif isinstance(node, list):
        for item in node:
            yield from _containers(item)


def findings(manifests: str, source: str = "<render>") -> list[str]:
    """What breaks the rule in one rendered multi-document YAML."""
    out: list[str] = []
    for doc in yaml.safe_load_all(manifests):
        if not isinstance(doc, dict):
            continue
        obj = f"{doc.get('kind')}/{(doc.get('metadata') or {}).get('name')}"
        for container, spec in _containers(doc):
            for entry in spec.get("env") or []:
                if not isinstance(entry, dict) or "value" not in entry:
                    continue
                name = str(entry.get("name", ""))
                value = str(entry.get("value") or "")
                where = f"{source}: {obj} container {container} env {name}"
                if value and secret_like(name, value):
                    out.append(f"{where}: a secret-like name with a literal value (use valueFrom)")
                elif USERINFO.search(value):
                    out.append(f"{where}: a URL with a literal password in its userinfo")
    return out


def main(paths: list[str]) -> int:
    """Check every file named; exit 1 if anything breaks the rule."""
    found = [
        line
        for path in paths
        for line in findings(Path(path).read_text(encoding="utf-8"), Path(path).name)
    ]
    for line in found:
        sys.stderr.write(f"secret env: {line}\n")
    if found:
        return 1
    sys.stdout.write(f"secret env: no literal secret in {len(paths)} rendered profile(s)\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
