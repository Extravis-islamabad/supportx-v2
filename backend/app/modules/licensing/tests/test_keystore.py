"""The installation's keystore (WP-013 S2b-2; lane C blocks): the key file and the seal Secret."""

import base64
import json
import os
from pathlib import Path

import httpx
import pytest

from app.modules.licensing.infra.keystore import (
    InstallationKeyError,
    Seal,
    SealRead,
    SealStore,
    read_installation_key,
)

SECRET_PATH = "/api/v1/namespaces/supportx/secrets/supportx-licence-seal"


def _key_file(tmp_path: Path, content: bytes, mode: int) -> Path:
    path = tmp_path / "installation.key"
    path.write_bytes(content)
    path.chmod(mode)
    return path


def test_the_key_is_read_from_an_owner_only_file(tmp_path: Path) -> None:
    key = os.urandom(32)  # a fresh key per run: none is ever committed
    assert read_installation_key(_key_file(tmp_path, key, 0o400)) == key


def test_a_kubelet_style_symlink_to_the_file_is_followed(tmp_path: Path) -> None:
    key = os.urandom(32)
    target = _key_file(tmp_path, key, 0o400)
    link = tmp_path / "link.key"
    link.symlink_to(target)
    assert read_installation_key(link) == key


@pytest.mark.parametrize(
    ("content", "mode", "code"),
    [
        (b"\x01" * 32, 0o440, "key_unsafe"),  # group-readable
        (b"\x01" * 32, 0o404, "key_unsafe"),  # world-readable
        (b"\x01" * 32, 0o600, None),  # the owner may also write: still owner-only
        (b"\x01" * 31, 0o400, "key_malformed"),
        (b"\x01" * 33, 0o400, "key_malformed"),
    ],
)
def test_an_unsafe_or_malformed_key_file_is_refused(
    tmp_path: Path, content: bytes, mode: int, code: str | None
) -> None:
    path = _key_file(tmp_path, content, mode)
    if code is None:
        assert read_installation_key(path) == content
        return
    with pytest.raises(InstallationKeyError) as caught:
        read_installation_key(path)
    assert caught.value.code == code
    assert content.hex() not in str(caught.value)  # never the content


def test_a_missing_key_and_a_folder_are_refused(tmp_path: Path) -> None:
    with pytest.raises(InstallationKeyError, match="key_missing"):
        read_installation_key(tmp_path / "absent.key")
    folder = tmp_path / "folder"
    folder.mkdir(mode=0o700)
    with pytest.raises(InstallationKeyError, match="key_unsafe"):
        read_installation_key(folder)


def _b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


def _store(handle: httpx.MockTransport) -> SealStore:
    client = httpx.AsyncClient(base_url="https://api.test", transport=handle)
    return SealStore(client, "supportx", "supportx-licence-seal")


async def test_the_seal_secret_is_read_by_name() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert (request.method, request.url.path) == ("GET", SECRET_PATH)  # never a list
        body = {"data": {"last_seen": _b64("lastseen.v1.1.x"), "chain_head": _b64("7:abc")}}
        return httpx.Response(200, content=json.dumps(body).encode())

    read = await _store(httpx.MockTransport(handle)).read()
    assert read == SealRead(Seal("lastseen.v1.1.x", "7:abc"), None)


@pytest.mark.parametrize(
    ("status", "body", "error"),
    [
        (404, {}, "seal_missing"),
        (403, {}, "forbidden"),
        (500, {}, "unreachable"),
        (200, {"data": {"last_seen": "not base64!"}}, "bad_answer"),
        (200, {"data": {"last_seen": _b64("x" * 600)}}, "bad_answer"),
    ],
)
async def test_a_seal_that_cannot_be_read_is_a_code(status: int, body: object, error: str) -> None:
    def handle(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, content=json.dumps(body).encode())

    read = await _store(httpx.MockTransport(handle)).read()
    assert (read.seal, read.error) == (None, error)


async def test_a_write_merge_patches_only_the_two_seal_fields() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"{}")

    assert await _store(httpx.MockTransport(handle)).write(Seal("lastseen.v1.2.y", "8:def")) is None
    (request,) = seen
    assert (request.method, request.url.path) == ("PATCH", SECRET_PATH)
    assert request.headers["Content-Type"] == "application/merge-patch+json"
    body = json.loads(request.content)
    assert set(body) == {"data"}
    assert set(body["data"]) == {"last_seen", "chain_head"}  # never key material
    assert base64.b64decode(body["data"]["last_seen"]).decode() == "lastseen.v1.2.y"


@pytest.mark.parametrize(("status", "error"), [(404, "seal_missing"), (403, "forbidden")])
async def test_a_refused_write_is_a_code(status: int, error: str) -> None:
    def handle(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, content=b"{}")

    assert await _store(httpx.MockTransport(handle)).write(Seal("lastseen.v1.1.x", None)) == error
