"""A provider's fields, checked before anything is stored (WP-059a S1). Pure."""

import pytest

from app.core.errors import ValidationFailed
from app.modules.ai.service.provider_admin import _key, checked


def _codes(error: ValidationFailed) -> set[tuple[str, str]]:
    return {(e.field, e.code) for e in error.errors}


def test_a_new_provider_needs_a_known_type_a_name_and_one_to_twenty_models() -> None:
    with pytest.raises(ValidationFailed) as failed:
        checked({"type": "other", "allowed_models": []}, creating=True)
    assert _codes(failed.value) == {
        ("body.type", "ai_provider_type_unknown"),
        ("body.name", "required"),
        ("body.allowed_models", "ai_provider_models_count"),
    }
    ok = checked(
        {"type": "anthropic", "name": " Claude ", "allowed_models": ["b", "a", "a", " "]},
        creating=True,
    )
    assert ok == {"type": "anthropic", "name": "Claude", "allowed_models": ["a", "b"]}


def test_azure_needs_its_resource_and_deployment_and_an_endpoint_is_https() -> None:
    with pytest.raises(ValidationFailed) as failed:
        checked(
            {"type": "azure_openai", "name": "Az", "allowed_models": ["m"], "endpoint": "http://x"},
            creating=True,
        )
    assert ("body.endpoint", "ai_provider_endpoint_https") in _codes(failed.value)
    assert ("body.deployment", "required") in _codes(failed.value)


def test_a_change_checks_only_what_it_sends() -> None:
    assert checked({"region": " uaenorth ", "no_training": 1}, creating=False) == {
        "region": "uaenorth",
        "no_training": True,
    }


def test_a_typed_mask_is_never_taken_as_a_key() -> None:
    assert _key(None) is None
    assert _key("  ") is None  # nothing typed: the stored key stays
    assert _key(" sk-new ") == "sk-new"
    for mask in ("********", "••••••", "*•*"):
        with pytest.raises(ValidationFailed) as failed:
            _key(mask)
        assert _codes(failed.value) == {("body.api_key", "ai_provider_key_masked")}
