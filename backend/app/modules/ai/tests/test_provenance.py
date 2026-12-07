"""REQ-AI-013 AC1: an AI result says where the model that wrote it runs, never a guess."""

from types import SimpleNamespace
from typing import cast

from app.modules.ai.api.routes import external_of
from app.modules.ai.service.gateway import Gateway


def _gateway(name: str, model: str, *, external: bool) -> Gateway:
    # Only `provider` is read: a stand-in, not a gateway.
    return cast(
        "Gateway",
        SimpleNamespace(provider=SimpleNamespace(name=name, model=model, external=external)),
    )


def test_the_running_provider_says_where_it_runs() -> None:
    assert external_of(
        _gateway("openai_compatible", "m1", external=True), ("openai_compatible", "m1")
    )
    assert (
        external_of(
            _gateway("openai_compatible", "m1", external=False), ("openai_compatible", "m1")
        )
        is False
    )


def test_a_call_by_another_model_or_provider_is_shown_without_a_place() -> None:
    gateway = _gateway("openai_compatible", "m2", external=True)
    assert external_of(gateway, ("openai_compatible", "m1")) is None  # the model changed since
    assert external_of(gateway, ("fake", "m2")) is None
    assert external_of(gateway, None) is None  # no logged call
