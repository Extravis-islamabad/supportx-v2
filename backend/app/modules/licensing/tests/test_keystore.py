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
        # The Secret kept, its key field deleted or emptied (deployment.md's rebind): gone.
        (200, {}, "field_missing"),
        (200, {"installation.key": ""}, "field_missing"),
        # A field that is there but holds no valid key: corrupt, never "gone" (lane C's note).
        (200, {"installation.key": _b64(b"\x01" * 31)}, "corrupt"),
        (200, {"installation.key": "not base64!"}, "corrupt"),
        (200, {"installation.key": 7}, "corrupt"),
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


def _key_secret(data: dict[str, str], version: str = "41") -> bytes:
    return json.dumps({"metadata": {"resourceVersion": version}, "data": data}).encode()


async def test_the_key_is_written_once_with_the_read_version() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "GET":
            return httpx.Response(200, content=_key_secret({}))
        return httpx.Response(200, content=b"{}")

    key = os.urandom(32)
    assert await _store(httpx.MockTransport(handle)).write_key_if_absent(key) is None
    get, patch = seen
    assert (get.method, patch.method, patch.url.path) == ("GET", "PATCH", KEY_PATH)
    body = json.loads(patch.content)
    assert body["metadata"] == {"resourceVersion": "41"}  # atomic: a concurrent writer gets 409
    assert base64.b64decode(body["data"]["installation.key"]) == key


async def test_an_existing_key_is_never_overwritten() -> None:
    sent: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(request.method)
        return httpx.Response(200, content=_key_secret({"installation.key": _b64(b"\x02" * 32)}))

    assert await _store(httpx.MockTransport(handle)).write_key_if_absent(os.urandom(32)) == "exists"
    assert sent == ["GET"]  # no PATCH at all


async def test_a_concurrent_writer_is_a_conflict_never_a_second_key() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, content=_key_secret({}))
        return httpx.Response(409, content=b"{}")  # another writer changed it since our GET

    assert (
        await _store(httpx.MockTransport(handle)).write_key_if_absent(os.urandom(32)) == "conflict"
    )
