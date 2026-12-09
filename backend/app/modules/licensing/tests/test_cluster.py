"""Reading the cluster's identity (WP-013 S2b-2, D-213; lane C's condition 1).

Only a UID actually read counts; every failure is a typed error the binding check treats as
unverified (grace and an alert), never as a changed cluster.
"""

import json
from pathlib import Path

import httpx
import pytest

from app.modules.licensing.infra.cluster import (
    PATH,
    ClusterRead,
    in_cluster_client,
    read_cluster_uid,
)

UID = "6f0c1d2e-3a4b-4c5d-8e9f-0a1b2c3d4e5f"


def _client(handler: httpx.MockTransport) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url="https://api.test", transport=handler)


def _answer(status: int, body: object) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == PATH  # the one namespace, never a list
        return httpx.Response(status, content=json.dumps(body).encode())

    return httpx.MockTransport(handle)


async def test_a_uid_read_is_returned() -> None:
    read = await read_cluster_uid(_client(_answer(200, {"metadata": {"uid": f" {UID}\n"}})))
    assert read == ClusterRead(uid=UID, error=None)


@pytest.mark.parametrize(
    ("status", "body", "error"),
    [
        (403, {"reason": "Forbidden"}, "forbidden"),
        (401, {}, "forbidden"),
        (500, {}, "unreachable"),
        (200, {"metadata": {}}, "bad_answer"),
        (200, {"metadata": {"uid": ""}}, "bad_answer"),
        (200, {"metadata": {"uid": 42}}, "bad_answer"),
        (200, {"metadata": {"uid": "x" * 65}}, "bad_answer"),
        (200, ["not", "an", "object"], "bad_answer"),
    ],
)
async def test_an_answer_without_a_uid_is_an_error_never_a_value(
    status: int, body: object, error: str
) -> None:
    assert await read_cluster_uid(_client(_answer(status, body))) == ClusterRead(None, error)  # type: ignore[arg-type]  # error is one of the literal codes


async def test_a_timeout_and_a_connection_failure_are_errors() -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        message = "slow"
        raise httpx.ReadTimeout(message, request=request)

    def down(request: httpx.Request) -> httpx.Response:
        message = "down"
        raise httpx.ConnectError(message, request=request)

    assert (await read_cluster_uid(_client(httpx.MockTransport(slow)))).error == "timeout"
    assert (await read_cluster_uid(_client(httpx.MockTransport(down)))).error == "unreachable"


async def test_outside_a_cluster_there_is_no_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("KUBERNETES_SERVICE_HOST", raising=False)
    assert in_cluster_client(tmp_path) is None
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.43.0.1")
    assert in_cluster_client(tmp_path) is None  # no token or CA mounted
    assert await read_cluster_uid(None) == ClusterRead(uid=None, error="not_in_cluster")
