"""The four cloud providers' contracts (REQ-AI-006 AC1, REQ-AI-015, 023; WP-059a S1). No network.

Each test pins what the request carries (address, the key as a secret header only, the data
terms the API offers) and how the answer is read, against a fake `send`.
"""

import json
from typing import Any

import pytest

from app.modules.ai.domain.routing import Fault, fault_of_status
from app.modules.ai.service.cloud import (
    AZURE_API_VERSION,
    CloudConfig,
    CloudProviderError,
    cloud_provider,
)
from app.modules.ai.service.providers import ChatRequest, Message, Tool
from app.shared.egress import EgressError, OutboundRequest, OutboundResponse

KEY = "sk-test-not-a-real-key-123456"
REQUEST = ChatRequest(
    feature="reply_draft",
    messages=(Message("system", "Be brief."), Message("user", "The VPN drops.")),
    max_tokens=50,
)


class FakeSend:
    """Records each request; answers with `body` (or raises `error`)."""

    def __init__(self, body: dict[str, Any], error: EgressError | None = None) -> None:
        self.body = body
        self.error = error
        self.requests: list[OutboundRequest] = []

    async def __call__(self, request: OutboundRequest) -> OutboundResponse:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return OutboundResponse(200, (), json.dumps(self.body).encode())

    @property
    def sent(self) -> dict[str, Any]:
        found: dict[str, Any] = json.loads(self.requests[-1].body)
        return found


OPENAI_ANSWER = {
    "model": "gpt-x-2026-01",
    "choices": [{"message": {"content": "Restart the client."}}],
    "usage": {"prompt_tokens": 12, "completion_tokens": 4},
}


async def test_openai_asks_not_to_store_and_keeps_the_key_secret() -> None:
    send = FakeSend(OPENAI_ANSWER)
    provider = cloud_provider("openai", CloudConfig("gpt-x-2026-01", KEY), send)
    answer = await provider.chat(REQUEST)
    request = send.requests[0]
    assert request.url == "https://api.openai.com/v1/chat/completions"
    assert request.secret_headers == {"Authorization": f"Bearer {KEY}"}
    assert KEY not in json.dumps(dict(request.headers))
    assert KEY.encode() not in request.body
    assert send.sent["store"] is False  # REQ-AI-023: no provider-side storage
    assert send.sent["model"] == "gpt-x-2026-01"
    assert (answer.text, answer.input_tokens, answer.output_tokens) == (
        "Restart the client.",
        12,
        4,
    )
    assert provider.external


async def test_azure_puts_the_deployment_in_the_address_and_the_key_in_api_key() -> None:
    send = FakeSend(OPENAI_ANSWER)
    config = CloudConfig("gpt-x", KEY, endpoint="https://acme.openai.azure.com/", deployment="d1")
    await cloud_provider("azure_openai", config, send).chat(REQUEST)
    assert send.requests[0].url == (
        "https://acme.openai.azure.com/openai/deployments/d1/chat/completions"
        f"?api-version={AZURE_API_VERSION}"
    )
    assert send.requests[0].secret_headers == {"api-key": KEY}
    assert "model" not in send.sent  # the deployment names it


async def test_azure_without_its_endpoint_is_not_configured() -> None:
    with pytest.raises(CloudProviderError) as failed:
        await cloud_provider("azure_openai", CloudConfig("m", KEY), FakeSend({})).chat(REQUEST)
    assert str(failed.value) == "ai_provider_not_configured"


async def test_anthropic_sends_the_system_prompt_apart_and_reads_text_and_tools() -> None:
    send = FakeSend(
        {
            "model": "claude-x-2026-01",
            "content": [
                {"type": "text", "text": "Try "},
                {"type": "text", "text": "this."},
                {"type": "tool_use", "name": "find", "input": {"q": "vpn"}},
            ],
            "usage": {"input_tokens": 9, "output_tokens": 3},
        }
    )
    request = ChatRequest(
        feature="x",
        messages=REQUEST.messages,
        tools=(Tool("find", "Search.", {"type": "object"}),),
    )
    answer = await cloud_provider("anthropic", CloudConfig("claude-x-2026-01", KEY), send).chat(
        request
    )
    assert send.requests[0].url == "https://api.anthropic.com/v1/messages"
    assert send.requests[0].secret_headers["x-api-key"] == KEY
    assert send.sent["system"] == "Be brief."
    assert [m["role"] for m in send.sent["messages"]] == ["user"]
    assert send.sent["tools"][0]["input_schema"] == {"type": "object"}
    assert answer.text == "Try this."
    assert [(c.name, c.arguments) for c in answer.tool_calls] == [("find", {"q": "vpn"})]


async def test_google_maps_roles_and_the_system_instruction() -> None:
    send = FakeSend(
        {
            "candidates": [{"content": {"parts": [{"text": "Reboot."}]}}],
            "usageMetadata": {"promptTokenCount": 7, "candidatesTokenCount": 1},
        }
    )
    request = ChatRequest(
        feature="x",
        messages=(*REQUEST.messages, Message("assistant", "Which?"), Message("user", "Mine.")),
    )
    answer = await cloud_provider("google", CloudConfig("gemini-x", KEY), send).chat(request)
    assert send.requests[0].url.endswith("/models/gemini-x:generateContent")
    assert send.requests[0].secret_headers == {"x-goog-api-key": KEY}
    assert send.sent["systemInstruction"] == {"parts": [{"text": "Be brief."}]}
    assert [c["role"] for c in send.sent["contents"]] == ["user", "model", "user"]
    assert (answer.text, answer.input_tokens) == ("Reboot.", 7)


@pytest.mark.parametrize(
    ("status", "fault"), [(401, Fault.AUTH), (429, Fault.RATE_LIMITED), (503, Fault.UNAVAILABLE)]
)
async def test_a_failed_call_carries_its_status_never_the_key(status: int, fault: Fault) -> None:
    send = FakeSend({}, EgressError("http_status", status=status))
    with pytest.raises(CloudProviderError) as failed:
        await cloud_provider("openai", CloudConfig("m", KEY), send).chat(REQUEST)
    assert failed.value.status == status
    assert fault_of_status(failed.value.status) is fault
    assert KEY not in str(failed.value)


async def test_cloud_providers_stream_in_one_piece_and_never_embed() -> None:
    provider = cloud_provider("openai", CloudConfig("m", KEY), FakeSend(OPENAI_ANSWER))
    assert [p async for p in provider.stream(REQUEST)] == ["Restart the client."]
    with pytest.raises(CloudProviderError):
        await provider.embed(["x"])
