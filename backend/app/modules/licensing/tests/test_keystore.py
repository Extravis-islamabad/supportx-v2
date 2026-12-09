"""The installation's keystore (WP-013 S2b-2; lane C blocks): both Secrets by name, via the API."""

import base64
import json
import os

import httpx
import pytest

from app.modules.licensing.infra.keystore import KeyRead, Seal, SealRead, SecretStore

NS = "supportx"
KEY_PATH = f"/api/v1/namespaces/{NS}/secrets/supportx-licence-key"
SEAL_PATH = f"/api/v1/namespaces/{NS}/secrets/supportx-licence-seal"


def _b64(raw: bytes | str) -> str:
    return base64.b64encode(raw.encode() if isinstance(raw, str) else raw).decode()


def _store(handle: httpx.MockTransport, namespace: str = NS) -> SecretStore:
    client = httpx.AsyncClient(base_url="https://api.test", transport=handle)
    return SecretStore(client, namespace, "supportx-licence-key", "supportx-licence-seal")


def _answer(path: str, status: int, data: object) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        assert (request.method, request.url.path) == ("GET", path)  # by name, never a list
        return httpx.Response(status, content=json.dumps({"data": data}).encode())

    return httpx.MockTransport(handle)


async def test_the_key_is_read_by_name() -> None:
    key = os.urandom(32)  # a fresh key per run: none is ever committed
    read = await _store(_answer(KEY_PATH, 200, {"installation.key": _b64(key)})).read_key()
    assert read == KeyRead(key, None)


@pytest.mark.parametrize(
    ("status", "data", "error"),
    [
        (404, {}, "missing"),
        (403, {}, "forbidden"),
        (401, {}, "forbidden"),
        (500, {}, "unreachable"),
        (200, {}, "bad_answer"),
        (200, {"installation.key": _b64(b"\x01" * 31)}, "bad_answer"),
        (200, {"installation.key": "not base64!"}, "bad_answer"),
        (200, {"installation.key": 7}, "bad_answer"),
    ],
)
async def test_a_key_that_cannot_be_read_is_a_code_never_content(
    status: int, data: object, error: str
) -> None:
    read = await _store(_answer(KEY_PATH, status, data)).read_key()
    assert (read.key, read.error) == (None, error)


async def test_the_seal_is_read_by_name() -> None:
    data = {"last_seen": _b64("lastseen.v1.1.x"), "chain_head": _b64("7:abc")}
    read = await _store(_answer(SEAL_PATH, 200, data)).read_seal()
    assert read == SealRead(Seal("lastseen.v1.1.x", "7:abc"), None)


@pytest.mark.parametrize(
    ("status", "data", "error"),
    [
        (404, {}, "missing"),
        (403, {}, "forbidden"),
        (200, {"last_seen": "not base64!"}, "bad_answer"),
        (200, {"last_seen": _b64("x" * 600)}, "bad_answer"),
    ],
)
async def test_a_seal_that_cannot_be_read_is_a_code(status: int, data: object, error: str) -> None:
    read = await _store(_answer(SEAL_PATH, status, data)).read_seal()
    assert (read.seal, read.error) == (None, error)


async def test_a_seal_write_merge_patches_only_its_two_fields() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"{}")

    error = await _store(httpx.MockTransport(handle)).write_seal(Seal("lastseen.v1.2.y", "8:def"))
    assert error is None
    (request,) = seen
    assert (request.method, request.url.path) == ("PATCH", SEAL_PATH)  # never the key Secret
    assert request.headers["Content-Type"] == "application/merge-patch+json"
    body = json.loads(request.content)
    assert set(body) == {"data"}
    assert set(body["data"]) == {"last_seen", "chain_head"}  # never key material


async def test_an_oversized_seal_is_refused_not_written() -> None:
    def handle(_request: httpx.Request) -> httpx.Response:
        raise AssertionError  # nothing may be sent

    store = _store(httpx.MockTransport(handle))
    assert await store.write_seal(Seal("x" * 600, None)) == "bad_answer"


@pytest.mark.parametrize("namespace", ["../kube-system", "Upper", "a/b"])
async def test_a_bad_name_never_builds_a_path(namespace: str) -> None:
    def handle(_request: httpx.Request) -> httpx.Response:
        raise AssertionError  # nothing may be sent

    store = _store(httpx.MockTransport(handle), namespace)
    assert (await store.read_key()).error == "bad_name"
    assert (await store.read_seal()).error == "bad_name"
    assert await store.write_seal(Seal("lastseen.v1.1.x", None)) == "bad_name"
