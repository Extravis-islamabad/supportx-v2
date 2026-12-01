"""The four cloud providers behind the one `Provider` port (REQ-AI-006; WP-059a S1).

Azure OpenAI, OpenAI, Anthropic and Google, each over its own HTTP API with no vendor SDK, and
every call through the guarded egress client (`app/shared/egress`, ADR-043 §8): the SSRF guard,
the size cap and the egress record apply as to any tenant-aimed call. The key is a secret header,
never logged, never in an error (REQ-AI-015).

- **Data terms (REQ-AI-023):** OpenAI is asked not to store the exchange (`store: false`). The
  others offer no per-request switch: their no-training and zero-retention terms are the
  account's, recorded on the provider row and shown to the admin before they confirm (AC2's
  contract test pins what each request carries).
- **Region:** Azure OpenAI's is its endpoint; Google's and Anthropic's are the account's.
- **Streaming:** the egress client returns whole answers, so a cloud provider's `stream` yields
  the answer in one piece; the local model keeps streaming.
- **Embeddings** are local everywhere (Appendix A, REQ-AI-058): a cloud provider refuses them.

A failed call raises `ProviderError` carrying the HTTP status (None: no answer), which the
gateway turns into a routing fault (`domain/routing.fault_of_status`) for retry and fallback.
"""

import json
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any

from app.modules.ai.service.providers import (
    ChatRequest,
    ChatResult,
    ProviderError,
    ToolCall,
)
from app.shared.egress import EgressError, OutboundRequest, OutboundResponse

Send = Callable[[OutboundRequest], Awaitable[OutboundResponse]]

OPENAI_URL = "https://api.openai.com/v1"
ANTHROPIC_URL = "https://api.anthropic.com/v1"
ANTHROPIC_VERSION = "2023-06-01"
GOOGLE_URL = "https://generativelanguage.googleapis.com/v1beta"
AZURE_API_VERSION = "2024-10-21"
JSON_HEADERS = {"Content-Type": "application/json", "Accept": "application/json"}


class CloudProviderError(ProviderError):
    """A cloud call failed: `status` is the HTTP status, None when nothing answered."""

    def __init__(self, code: str, status: int | None = None) -> None:
        super().__init__(code)
        self.status = status


@dataclass(frozen=True)
class CloudConfig:
    """One provider row's connection, with the key read from the secret store."""

    model: str
    api_key: str
    endpoint: str | None = None  # Azure OpenAI's resource address; others have a fixed one
    deployment: str | None = None  # Azure OpenAI's deployment name


async def _post(send: Send, url: str, body: dict[str, Any], secret: dict[str, str]) -> Any:  # noqa: ANN401 - a provider's JSON
    request = OutboundRequest(
        "POST", url, headers=JSON_HEADERS, secret_headers=secret, body=json.dumps(body).encode()
    )
    try:
        response = await send(request)
    except EgressError as error:
        # The code and status only: never the prompt, the key or the provider's message.
        raise CloudProviderError(error.code, error.status) from None
    try:
        return json.loads(response.body)
    except ValueError:
        msg = "ai_provider_bad_answer"
        raise CloudProviderError(msg, response.status) from None


class _Cloud:
    """What the four share: the port's shape around one `_chat`."""

    name = "cloud"
    external = True
    supports_tools = True
    embedding_model = ""

    def __init__(self, config: CloudConfig, send: Send) -> None:
        self.config = config
        self.model = config.model
        self._send = send

    async def _chat(self, request: ChatRequest) -> ChatResult:
        raise NotImplementedError

    async def chat(self, request: ChatRequest) -> ChatResult:
        """The whole answer."""
        return await self._chat(request)

    async def stream(self, request: ChatRequest) -> AsyncIterator[str]:
        """The whole answer as one piece (the egress client does not stream)."""
        yield (await self._chat(request)).text

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Never: embeddings are local everywhere (REQ-AI-058)."""
        del texts
        msg = "ai_embeddings_local_only"
        raise CloudProviderError(msg)

    async def aclose(self) -> None:
        """Nothing held: each call is one guarded request."""


def _openai_body(request: ChatRequest, model: str | None) -> dict[str, Any]:
    body: dict[str, Any] = {
        "messages": [{"role": m.role, "content": m.content} for m in request.messages],
        "max_tokens": request.max_tokens,
        "temperature": request.temperature,
    }
    if model is not None:
        body["model"] = model
    if request.tools:
        body["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.parameters,
                },
            }
            for t in request.tools
        ]
    return body


def _openai_result(data: Any, model: str) -> ChatResult:  # noqa: ANN401 - a provider's JSON
    choice = ((data.get("choices") or [{}])[0] or {}).get("message") or {}
    calls = tuple(
        ToolCall(c["function"]["name"], json.loads(c["function"].get("arguments") or "{}"))
        for c in choice.get("tool_calls") or []
    )
    usage = data.get("usage") or {}
    return ChatResult(
        text=choice.get("content") or "",
        model=str(data.get("model") or model),
        input_tokens=usage.get("prompt_tokens"),
        output_tokens=usage.get("completion_tokens"),
        tool_calls=calls,
    )


class OpenAIProvider(_Cloud):
    """OpenAI's Chat Completions API; asked not to store the exchange (REQ-AI-023)."""

    name = "openai"

    async def _chat(self, request: ChatRequest) -> ChatResult:
        body = {**_openai_body(request, self.model), "store": False}
        data = await _post(
            self._send,
            f"{(self.config.endpoint or OPENAI_URL).rstrip('/')}/chat/completions",
            body,
            {"Authorization": f"Bearer {self.config.api_key}"},
        )
        return _openai_result(data, self.model)


class AzureOpenAIProvider(_Cloud):
    """Azure OpenAI: the deployment in the address, the key in `api-key`, the region its own."""

    name = "azure_openai"

    async def _chat(self, request: ChatRequest) -> ChatResult:
        if not self.config.endpoint or not self.config.deployment:
            msg = "ai_provider_not_configured"
            raise CloudProviderError(msg)
        url = (
            f"{self.config.endpoint.rstrip('/')}/openai/deployments/{self.config.deployment}"
            f"/chat/completions?api-version={AZURE_API_VERSION}"
        )
        data = await _post(
            self._send, url, _openai_body(request, None), {"api-key": self.config.api_key}
        )
        return _openai_result(data, self.model)


class AnthropicProvider(_Cloud):
    """Anthropic's Messages API: the system prompt apart, text and tool-use blocks back."""

    name = "anthropic"

    async def _chat(self, request: ChatRequest) -> ChatResult:
        system = "\n\n".join(m.content for m in request.messages if m.role == "system")
        body: dict[str, Any] = {
            "model": self.model,
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
            "messages": [
                {"role": m.role, "content": m.content}
                for m in request.messages
                if m.role != "system"
            ],
        }
        if system:
            body["system"] = system
        if request.tools:
            body["tools"] = [
                {"name": t.name, "description": t.description, "input_schema": t.parameters}
                for t in request.tools
            ]
        data = await _post(
            self._send,
            f"{ANTHROPIC_URL}/messages",
            body,
            {"x-api-key": self.config.api_key, "anthropic-version": ANTHROPIC_VERSION},
        )
        blocks = data.get("content") or []
        usage = data.get("usage") or {}
        return ChatResult(
            text="".join(b.get("text") or "" for b in blocks if b.get("type") == "text"),
            model=str(data.get("model") or self.model),
            input_tokens=usage.get("input_tokens"),
            output_tokens=usage.get("output_tokens"),
            tool_calls=tuple(
                ToolCall(str(b.get("name")), dict(b.get("input") or {}))
                for b in blocks
                if b.get("type") == "tool_use"
            ),
        )


class GoogleProvider(_Cloud):
    """Google's Gemini `generateContent`: roles user and model, the system instruction apart."""

    name = "google"

    async def _chat(self, request: ChatRequest) -> ChatResult:
        system = "\n\n".join(m.content for m in request.messages if m.role == "system")
        body: dict[str, Any] = {
            "contents": [
                {
                    "role": "model" if m.role == "assistant" else "user",
                    "parts": [{"text": m.content}],
                }
                for m in request.messages
                if m.role != "system"
            ],
            "generationConfig": {
                "maxOutputTokens": request.max_tokens,
                "temperature": request.temperature,
            },
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if request.tools:
            body["tools"] = [
                {
                    "functionDeclarations": [
                        {"name": t.name, "description": t.description, "parameters": t.parameters}
                        for t in request.tools
                    ]
                }
            ]
        data = await _post(
            self._send,
            f"{GOOGLE_URL}/models/{self.model}:generateContent",
            body,
            {"x-goog-api-key": self.config.api_key},
        )
        parts = (((data.get("candidates") or [{}])[0] or {}).get("content") or {}).get(
            "parts"
        ) or []
        usage = data.get("usageMetadata") or {}
        return ChatResult(
            text="".join(p.get("text") or "" for p in parts),
            model=str(data.get("modelVersion") or self.model),
            input_tokens=usage.get("promptTokenCount"),
            output_tokens=usage.get("candidatesTokenCount"),
            tool_calls=tuple(
                ToolCall(
                    str(p["functionCall"].get("name")), dict(p["functionCall"].get("args") or {})
                )
                for p in parts
                if isinstance(p.get("functionCall"), dict)
            ),
        )


CLOUD_PROVIDERS: dict[str, type[_Cloud]] = {
    "openai": OpenAIProvider,
    "azure_openai": AzureOpenAIProvider,
    "anthropic": AnthropicProvider,
    "google": GoogleProvider,
}


def cloud_provider(kind: str, config: CloudConfig, send: Send) -> _Cloud:
    """The provider of this type (one of `infra.models.PROVIDER_TYPES`)."""
    return CLOUD_PROVIDERS[kind](config, send)
