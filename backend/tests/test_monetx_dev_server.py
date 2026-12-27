"""The dev-only MonetX stand-in (tests/dev_servers/monetx.py) answers as the fixture describes."""

import json
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.dev_servers.monetx import FAKE_TOKEN, answer, load_world, serve


@pytest.fixture
def base() -> Iterator[str]:
    server = serve(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def _get(url: str, token: str | None = FAKE_TOKEN) -> tuple[int, object]:
    request = urllib.request.Request(url)  # noqa: S310 - a loopback test server
    if token is not None:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def test_reads_need_the_fake_token(base: str) -> None:
    assert _get(f"{base}/api/v1/devices", token=None)[0] == 401
    assert _get(f"{base}/api/v1/devices", token="wrong")[0] == 401
    status, body = _get(f"{base}/api/v1/devices")
    assert status == 200
    assert isinstance(body, dict)
    assert len(body["items"]) == 5
    assert body["next_cursor"] is None


def test_pages_health_and_unknown_paths(base: str) -> None:
    status, body = _get(f"{base}/api/v1/links?limit=3")
    assert status == 200
    assert isinstance(body, dict)
    assert body["next_cursor"] == "3"
    status, body = _get(f"{base}/api/v1/health?device_ids=dev-rtr-01,nope")
    assert isinstance(body, dict)
    assert [h["device_id"] for h in body["items"]] == ["dev-rtr-01"]
    assert body["items"][0]["status"] == "down"
    assert _get(f"{base}/api/v1/devices/dev-rtr-01")[0] == 404


def test_the_world_matches_the_fixture_shapes() -> None:
    world = load_world()
    ids = {d["id"] for d in world["devices"]}
    assert all(link["from"] in ids and link["to"] in ids for link in world["links"])
    assert set(world["health"]) <= ids
    assert all("since" in h for h in world["health"].values())
    problem = world["problems"][0]
    assert {"id", "version", "state", "severity", "opened_at"} <= set(problem)
    assert answer(world, "/api/v1/problems", {"cursor": "x"})[0] == 400


def test_nothing_that_ships_imports_it() -> None:
    """import-linter can't see tests/: this keeps app, workers and tooling from importing it."""
    root = Path(__file__).resolve().parents[1]
    for package in ("app", "workers", "tooling"):
        for source in (root / package).rglob("*.py"):
            text = source.read_text(encoding="utf-8")
            assert "dev_servers" not in text, source
