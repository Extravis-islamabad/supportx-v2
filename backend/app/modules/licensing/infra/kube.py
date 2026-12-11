"""The licence worker's client for its own API server (WP-013 S2b-2; lane C's review).

- **The ServiceAccount token is read on every request** (`TokenAuth`): Kubernetes rotates bound
  tokens (about hourly), so a token read once would start answering 401 after a while and the
  licence would be wrongly "unverified".
- **Names are checked before any path is built:** a namespace is a DNS-1123 label, a Secret name
  a DNS-1123 subdomain, so nothing can reach another path.
- The cluster's CA verifies the server; the client is opened and closed per check (`async with`).

Not tenant-aimed egress (ADR-043 §8): the installation's own API server, as
tooling/wait_for_job.py reads it.
"""

import os
import re
import ssl
from collections.abc import Generator
from pathlib import Path

import httpx

SERVICE_ACCOUNT = Path("/var/run/secrets/kubernetes.io/serviceaccount")
TIMEOUT_SECONDS = 5.0
_LABEL = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")
_SUBDOMAIN = re.compile(
    r"^(?=.{1,253}$)[a-z0-9]([-a-z0-9]*[a-z0-9])?(\.[a-z0-9]([-a-z0-9]*[a-z0-9])?)*$"
)


def namespace_ok(name: str) -> bool:
    """A DNS-1123 label (a namespace's name rules)."""
    return bool(_LABEL.fullmatch(name))


def object_name_ok(name: str) -> bool:
    """A DNS-1123 subdomain (a Secret's name rules)."""
    return bool(_SUBDOMAIN.fullmatch(name))


class TokenAuth(httpx.Auth):
    """Bearer auth from the mounted token file, read afresh for every request."""

    def __init__(self, token_file: Path) -> None:
        self._token_file = token_file

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        """Add the current token (an unreadable file sends none: the server answers 401)."""
        try:
            token = self._token_file.read_text(encoding="utf-8").strip()
        except OSError:
            token = ""
        if token:
            request.headers["Authorization"] = f"Bearer {token}"
        yield request


def _api_base() -> str | None:
    host = os.environ.get("KUBERNETES_SERVICE_HOST")
    port = os.environ.get("KUBERNETES_SERVICE_PORT", "443")
    if not host:
        return None
    if ":" in host:  # an IPv6 service address
        host = f"[{host}]"
    return f"https://{host}:{port}"


def in_cluster_client(account: Path = SERVICE_ACCOUNT) -> httpx.AsyncClient | None:
    """A client for the API server (token per request, the cluster CA), or None outside one."""
    base = _api_base()
    token_file, ca_file = account / "token", account / "ca.crt"
    if base is None or not token_file.is_file() or not ca_file.is_file():
        return None
    context = ssl.create_default_context(cafile=str(ca_file))
    return httpx.AsyncClient(
        base_url=base, verify=context, auth=TokenAuth(token_file), timeout=TIMEOUT_SECONDS
    )


def pod_namespace(account: Path = SERVICE_ACCOUNT) -> str | None:
    """The pod's namespace (the ServiceAccount's file, or `SUPPORTX_NAMESPACE`), if valid."""
    found = os.environ.get("SUPPORTX_NAMESPACE")
    if not found:
        try:
            found = (account / "namespace").read_text(encoding="utf-8").strip()
        except OSError:
            return None
    return found if namespace_ok(found) else None
