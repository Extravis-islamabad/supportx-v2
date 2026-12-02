"""Air-gapped AI (REQ-AI-005, D-197): the AI path makes no outbound connection.

With no cloud provider configured (Release 1: WP-059a S1 is paused), every AI call goes to the
installation's own model servers, and nowhere else:

- Static: in the AI module, only `service/providers.py` holds a network client. The gateway,
  embeddings, summaries and writing help reach a model only through the provider.
- Runtime, at the socket: the provider built from the installation's settings is pointed at two
  real local servers (chat and embeddings, like llm-cpu and llm-embed). Every socket the chat,
  streaming and embedding calls open is recorded, and each must be one of those two. Any other
  address, a DNS name resolved outward included, fails the test.
- Without a model at all (the fake), no socket is opened.

The chart's side (weights only from the offline bundle, and no egress for the model servers) is
`make chart-lint`'s ai-bundle profile.
"""

import ast
import json
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from app.modules.ai.service.providers import (
    ChatRequest,
    FakeProvider,
    Message,
    OpenAICompatibleProvider,
    provider_from,
)
from conftest import make_settings

AI = Path(__file__).resolve().parents[1]
NETWORK_MODULES = {"httpx", "httpcore", "requests", "urllib", "aiohttp", "socket", "ssl"}
REQUEST = ChatRequest(
    feature="conversation_summary",
    messages=(Message("system", "Summarise."), Message("user", "The printer on floor 3 jams.")),
)


class _LocalModel(BaseHTTPRequestHandler):
    """A stand-in llama.cpp server: chat (plain and streamed) and embeddings."""

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path.endswith("/embeddings"):
            self._json({"data": [{"embedding": [0.1, 0.2]} for _ in body["input"]]})
        elif body.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for part in ("Paper ", "jam."):
                event = {"choices": [{"delta": {"content": part}}]}
                self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
        else:
            self._json({"model": "qwen3-4b", "choices": [{"message": {"content": "Paper jam."}}]})

    def _json(self, data: dict[str, Any]) -> None:
        raw = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002, ANN401 - stdlib signature
        """Quiet: the test reads the sockets, not the log."""


@pytest.fixture
def local_servers() -> Iterator[tuple[int, int]]:
    """Two local model servers on loopback (chat, embeddings), as llm-cpu and llm-embed."""
    servers = [ThreadingHTTPServer(("127.0.0.1", 0), _LocalModel) for _ in range(2)]
    threads = [threading.Thread(target=s.serve_forever, daemon=True) for s in servers]
    for thread in threads:
        thread.start()
    try:
        yield servers[0].server_address[1], servers[1].server_address[1]
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()


@pytest.fixture
def connections(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, int]]:
    """Every address a socket connects to while the test runs (asyncio's included)."""
    seen: list[tuple[str, int]] = []
    plain, nonblocking = socket.socket.connect, socket.socket.connect_ex

    def connect(self: socket.socket, address: Any) -> None:  # noqa: ANN401 - socket address
        seen.append((str(address[0]), int(address[1])))
        plain(self, address)

    def connect_ex(self: socket.socket, address: Any) -> int:  # noqa: ANN401 - socket address
        seen.append((str(address[0]), int(address[1])))
        return nonblocking(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    return seen


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module.split(".")[0])
            if node.module.startswith("app.shared.egress"):
                found.add("egress")
    return found


def test_req_ai_005_only_the_provider_holds_a_network_client() -> None:
    holders = sorted(
        str(path.relative_to(AI))
        for path in AI.rglob("*.py")
        if "tests" not in path.relative_to(AI).parts
        and _imports(path) & (NETWORK_MODULES | {"egress"})
    )
    assert holders == ["service/providers.py"]


async def test_req_ai_005_every_call_reaches_only_the_installation_s_model_servers(
    local_servers: tuple[int, int], connections: list[tuple[str, int]]
) -> None:
    chat_port, embed_port = local_servers
    settings = make_settings(
        ai_provider="openai_compatible",
        ai_base_url=f"http://127.0.0.1:{chat_port}/v1",
        ai_embedding_base_url=f"http://127.0.0.1:{embed_port}/v1",
        ai_model="qwen3-4b",
        ai_embedding_model="bge-m3",
    )
    provider = provider_from(settings)
    assert isinstance(provider, OpenAICompatibleProvider)
    try:
        assert (await provider.chat(REQUEST)).text == "Paper jam."
        assert "".join([part async for part in provider.stream(REQUEST)]) == "Paper jam."
        assert len(await provider.embed(["printer", "jam"])) == 2
    finally:
        await provider.aclose()
    assert connections, "the calls must have reached the local servers"
    allowed = {("127.0.0.1", chat_port), ("127.0.0.1", embed_port)}
    assert set(connections) <= allowed, f"outbound connection: {set(connections) - allowed}"
    assert {port for _, port in connections} == {chat_port, embed_port}


async def test_req_ai_005_without_a_model_nothing_connects(
    connections: list[tuple[str, int]],
) -> None:
    provider = provider_from(make_settings(ai_provider="fake", ai_fake_echo=True))
    assert isinstance(provider, FakeProvider)
    await provider.chat(REQUEST)
    await provider.embed(["printer"])
    await provider.aclose()
    assert connections == []
