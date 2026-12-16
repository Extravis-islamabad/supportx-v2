"""A stand-in MonetX over HTTP, for on-screen QA on a local stack only (D-172; R5 round, 12-14).

Serves the read API SupportX assumes (tests/fixtures/monetx/monetx-openapi.yaml: devices, links,
health, problems; every operation a GET) from a canned world (tests/fixtures/monetx/
dev-world.json). It lives under tests/ on purpose: no image copies tests/ and the Nuitka build
never includes it, so it can never ship. Nothing in app/, workers/ or tooling/ imports it.

    cd backend && uv run python -m tests.dev_servers.monetx --port 18930

Then, on a dev-profile stack only: SUPPORTX_EGRESS_ALLOW=localhost and
SUPPORTX_EGRESS_EXTRA_PORTS=18930 (loopback is refused outside dev and test), and a MonetX
connection with base URL http://localhost:18930 and the token below. The token is a fixed,
public, made-up value: it guards nothing and must never be used anywhere real.
"""

import argparse
import json
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

# A published, made-up value (see above): not a secret, guards nothing.
FAKE_TOKEN = "fake-monetx-dev-token"
WORLD = Path(__file__).resolve().parents[1] / "fixtures" / "monetx" / "dev-world.json"
PAGE_MAX = 500


def load_world(path: Path = WORLD) -> dict[str, Any]:
    """The canned world, with `since` and `opened_at` set relative to now (so nothing is stale)."""
    world: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    an_hour_ago = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    for health in world["health"].values():
        health.setdefault("since", an_hour_ago)
    for problem in world["problems"]:
        problem.setdefault("opened_at", an_hour_ago)
    return world


def answer(world: dict[str, Any], path: str, query: dict[str, str]) -> tuple[int, Any]:
    """The status and JSON body for one GET, as the OpenAPI fixture describes it."""
    if path in ("/api/v1/devices", "/api/v1/links", "/api/v1/problems"):
        rows = world[path.rsplit("/", 1)[-1]]
        if path == "/api/v1/problems" and query.get("device_ids"):
            # ASSUMED (D-172): one device's problems, as SupportX reads their titles.
            wanted = set(query["device_ids"].split(","))
            rows = [p for p in rows if wanted & set(p.get("device_ids") or [])]
        try:
            start = int(query.get("cursor") or 0)
            limit = min(int(query.get("limit") or PAGE_MAX), PAGE_MAX)
        except ValueError:
            return HTTPStatus.BAD_REQUEST, {"error": "bad_page"}
        end = start + limit
        return HTTPStatus.OK, {
            "items": rows[start:end],
            "next_cursor": str(end) if end < len(rows) else None,
        }
    if path == "/api/v1/health":
        ids = [i for i in query.get("device_ids", "").split(",") if i]
        found = [{"device_id": i, **world["health"][i]} for i in ids if i in world["health"]]
        return HTTPStatus.OK, {"items": found}
    return HTTPStatus.NOT_FOUND, {"error": "not_found"}


def handler_for(world: dict[str, Any]) -> type[BaseHTTPRequestHandler]:
    """A request handler over `world`: GET only, the fake Bearer token required."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.headers.get("Authorization") != f"Bearer {FAKE_TOKEN}":
                self._send(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            parts = urlparse(self.path)
            query = {k: v[0] for k, v in parse_qs(parts.query).items()}
            status, body = answer(world, parts.path, query)
            self._send(status, body)

        def _send(self, status: int, body: Any) -> None:  # noqa: ANN401 - JSON
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002, ANN401 - stdlib
            """Quiet: a line per read would bury the stack's own logs."""

    return Handler


def serve(port: int, host: str = "127.0.0.1") -> ThreadingHTTPServer:
    """A server on `host:port` (loopback only by default); the caller runs `serve_forever`."""
    return ThreadingHTTPServer((host, port), handler_for(load_world()))


def main() -> None:
    """Run the fake MonetX until interrupted."""
    parser = argparse.ArgumentParser(description="A stand-in MonetX for local QA only.")
    parser.add_argument("--port", type=int, default=18930)
    args = parser.parse_args()
    server = serve(args.port)
    print(f"fake MonetX on http://localhost:{args.port} (token {FAKE_TOKEN})")  # noqa: T201
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()


if __name__ == "__main__":
    main()
