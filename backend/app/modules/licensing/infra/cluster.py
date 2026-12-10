"""The Kubernetes cluster's identity for the licence binding (WP-013 S2b-2; D-213).

The `kube-system` namespace's UID, read from the API server with the pod's own ServiceAccount:
`GET /api/v1/namespaces/kube-system`, `metadata.uid`. The chart grants that ServiceAccount
`get` on `namespaces` with `resourceNames: [kube-system]` and nothing else (lane C's condition 3).

Never raises: a value read is a `uid`; anything else is an `error` code, and the binding check
treats it as **unverified** (`None` to the licence core: `cluster_unverified`, grace and an
alert), never as a changed cluster (lane C's condition 1: an API blip must never make an install
read-only). The raw UID never leaves this module except into the core's salted hash.

Not tenant-aimed egress (ADR-043 §8): the installation's own API server, over the cluster's CA,
the same way tooling/wait_for_job.py reads it. The client (infra/kube.py) reads the
ServiceAccount token on every request, so a rotated token never reads as a refusal.
"""

from dataclasses import dataclass
from typing import Literal

import httpx

PATH = "/api/v1/namespaces/kube-system"
MAX_UID_LENGTH = 64  # a Kubernetes UID is a 36-character UUID; anything else is a bad answer

ReadError = Literal["not_in_cluster", "forbidden", "timeout", "unreachable", "bad_answer"]


@dataclass(frozen=True)
class ClusterRead:
    """The UID when it was read; otherwise why not (never both)."""

    uid: str | None
    error: ReadError | None


async def read_cluster_uid(client: httpx.AsyncClient | None) -> ClusterRead:
    """The `kube-system` namespace's UID, or the reason it couldn't be read."""
    if client is None:
        return ClusterRead(uid=None, error="not_in_cluster")
    try:
        response = await client.get(PATH)
    except httpx.TimeoutException:
        return ClusterRead(uid=None, error="timeout")
    except httpx.HTTPError:
        return ClusterRead(uid=None, error="unreachable")
    return _answer_of(response)


def _answer_of(response: httpx.Response) -> ClusterRead:
    """The UID from an answer, or why the answer carries none."""
    if response.status_code in {401, 403}:
        return ClusterRead(uid=None, error="forbidden")  # missing or revoked RBAC
    uid: object = None
    if response.status_code == 200:  # noqa: PLR2004 - HTTP OK
        try:
            uid = response.json()["metadata"]["uid"]
        except (ValueError, KeyError, TypeError):
            uid = None
    else:
        return ClusterRead(uid=None, error="unreachable")
    if not isinstance(uid, str) or not uid.strip() or len(uid) > MAX_UID_LENGTH:
        return ClusterRead(uid=None, error="bad_answer")
    return ClusterRead(uid=uid.strip(), error=None)
