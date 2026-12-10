"""Configuration history never keeps a secret (REQ-RUL-026; lane B's review), no database.

Every value under a secret-named key, at any depth, is replaced before it is written, for every
caller; a version holding such a value cannot be restored.
"""

from datetime import UTC, datetime

import pytest

from app.core.errors import ValidationFailed
from app.shared.history.config import REDACTED, ConfigVersion, redacted, restorable


def _version(snapshot: dict[str, object]) -> ConfigVersion:
    return ConfigVersion(
        version=3,
        at=datetime.now(UTC),
        actor_type="user",
        actor_id=None,
        kind="updated",
        changed=(),
        snapshot=snapshot,
    )


def test_secret_named_keys_are_redacted_at_any_depth() -> None:
    value = {
        "name": "Rule",
        "api_key": "k-1",
        "actions": [
            {"kind": "webhook", "url": "https://x", "headers": {"Authorization": "Bearer t"}},
            {"kind": "call", "client_secret": "s", "Password": "p", "token_ttl": 5},
        ],
    }
    assert redacted(value) == {
        "name": "Rule",
        "api_key": REDACTED,
        "actions": [
            {"kind": "webhook", "url": "https://x", "headers": {"Authorization": REDACTED}},
            {
                "kind": "call",
                "client_secret": REDACTED,
                "Password": REDACTED,
                "token_ttl": REDACTED,
            },
        ],
    }


def test_a_version_with_a_redacted_value_is_not_restored() -> None:
    with pytest.raises(ValidationFailed) as refused:
        restorable(_version({"actions": [{"private_key": dict(REDACTED)}]}))
    assert refused.value.instance_code == "config_version_redacted"
    assert restorable(_version({"name": "Rule"})) == {"name": "Rule"}


def test_secrets_in_values_are_redacted() -> None:
    """Lane B's shapes: a URL's user info and query, and a header pair's value."""
    value = {
        "url": "https://user:pass@hook.example:8443/x?token=abc#frag",
        "plain": "https://hook.example/x",
        "note": "not a url: token=abc",
        "headers": [
            {"name": "Authorization", "value": "Bearer t"},
            {"name": "X-Api-Key", "value": "k"},
            {"name": "Accept", "value": "application/json"},
        ],
    }
    assert redacted(value) == {
        "url": {**REDACTED, "url": "https://hook.example:8443/x"},
        "plain": "https://hook.example/x",
        "note": "not a url: token=abc",
        "headers": [
            {"name": "Authorization", "value": REDACTED},
            {"name": "X-Api-Key", "value": REDACTED},
            {"name": "Accept", "value": "application/json"},
        ],
    }


def test_a_url_changed_by_redaction_is_never_restored() -> None:
    """Lane B (#863): a URL with a query is marked, not silently stripped, so it is refused."""
    stored = redacted(
        {"conditions": {"field": "link", "op": "eq", "value": "https://portal/x?id=5"}}
    )
    with pytest.raises(ValidationFailed):
        restorable(_version(stored))
