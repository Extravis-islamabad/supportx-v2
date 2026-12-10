"""The licence worker's API client (WP-013 S2b-2; lane C's review): token per request, names."""

from pathlib import Path

import httpx
import pytest

from app.modules.licensing.infra.kube import (
    TokenAuth,
    in_cluster_client,
    namespace_ok,
    object_name_ok,
    pod_namespace,
)


async def test_the_token_is_read_again_for_every_request(tmp_path: Path) -> None:
    """A rotated bound token is used at once: never a stale 401 read as a refusal."""
    token = tmp_path / "token"
    token.write_text("first\n")
    seen: list[str | None] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("Authorization"))
        return httpx.Response(200, content=b"{}")

    async with httpx.AsyncClient(
        base_url="https://api.test", transport=httpx.MockTransport(handle), auth=TokenAuth(token)
    ) as client:
        await client.get("/x")
        token.write_text("second")  # the kubelet rotated it
        await client.get("/x")
        token.unlink()
        await client.get("/x")
    assert seen == ["Bearer first", "Bearer second", None]


@pytest.mark.parametrize(
    ("name", "label", "subdomain"),
    [
        ("supportx", True, True),
        ("supportx-licence-key", True, True),
        ("a.b-c", False, True),
        ("../kube-system", False, False),
        ("Upper", False, False),
        ("x/y", False, False),
        ("", False, False),
        ("-lead", False, False),
        ("a" * 64, False, True),
        ("a" * 254, False, False),
    ],
)
def test_names_are_dns_1123(name: str, label: bool, subdomain: bool) -> None:
    assert (namespace_ok(name), object_name_ok(name)) == (label, subdomain)


def test_outside_a_cluster_there_is_no_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("KUBERNETES_SERVICE_HOST", raising=False)
    assert in_cluster_client(tmp_path) is None
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.43.0.1")
    assert in_cluster_client(tmp_path) is None  # no token or CA mounted


def test_the_pod_namespace_must_be_a_valid_label(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SUPPORTX_NAMESPACE", raising=False)
    assert pod_namespace(tmp_path) is None
    (tmp_path / "namespace").write_text("supportx\n")
    assert pod_namespace(tmp_path) == "supportx"
    monkeypatch.setenv("SUPPORTX_NAMESPACE", "../evil")
    assert pod_namespace(tmp_path) is None
