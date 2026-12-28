"""One audit entry per API key and reason per window; the next counts the repeats (#1077 note).

A client retrying with a refused key is refused every time, but the Security audit holds one entry
per key and reason every REFUSAL_WINDOW_SECONDS, the next one saying how many came in between.
Without Valkey every refusal is written: the audit never loses one.
"""

import asyncio
import uuid
from typing import Any

import pytest

from app.core.config import Settings
from app.core.valkey import ValkeyNotConfiguredError
from app.modules.identity_access.service import api_keys


class _FakeValkey:
    """SET NX, GETDEL, INCR and EXPIRE as the window uses them; `expire_all` ends the window."""

    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    async def set(self, key: str, value: str, *, nx: bool, ex: int) -> bool:
        del ex
        if nx and key in self.data:
            return False
        self.data[key] = value
        return True

    async def getdel(self, key: str) -> str | None:
        return self.data.pop(key, None)

    async def incr(self, key: str) -> int:
        self.data[key] = str(int(self.data.get(key, "0")) + 1)
        return int(self.data[key])

    async def expire(self, key: str, seconds: int) -> bool:
        del key, seconds
        return True

    def end_window(self) -> None:
        for key in [k for k in self.data if not k.endswith(":held")]:
            del self.data[key]


def _decide(
    settings: Settings, key: uuid.UUID, reason: str, address: str | None = None
) -> int | None:
    return asyncio.run(api_keys._refusal_to_write(settings, key, reason, address))  # noqa: SLF001 - the unit under test


def test_one_entry_per_window_then_the_next_counts_the_repeats(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeValkey()
    monkeypatch.setattr(api_keys, "valkey_client", lambda _settings: fake)
    settings, key = Settings(), uuid.uuid4()
    assert _decide(settings, key, "address_not_allowed") == 0  # the first: written
    assert _decide(settings, key, "address_not_allowed") is None  # held back, counted
    assert _decide(settings, key, "address_not_allowed") is None
    fake.end_window()
    assert _decide(settings, key, "address_not_allowed") == 2  # written, with the 2 in between
    assert _decide(settings, key, "address_not_allowed") is None


def test_each_key_and_reason_has_its_own_window(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeValkey()
    monkeypatch.setattr(api_keys, "valkey_client", lambda _settings: fake)
    settings, one, two = Settings(), uuid.uuid4(), uuid.uuid4()
    assert _decide(settings, one, "owner_managed") == 0
    assert _decide(settings, one, "tenant_ip_not_allowed") == 0  # another reason: its own entry
    assert _decide(settings, two, "owner_managed") == 0  # another key: its own entry


def test_without_valkey_every_refusal_is_written(monkeypatch: pytest.MonkeyPatch) -> None:
    def unconfigured(_settings: Settings) -> Any:  # noqa: ANN401 - the client's own type
        raise ValkeyNotConfiguredError

    monkeypatch.setattr(api_keys, "valkey_client", unconfigured)
    settings, key = Settings(), uuid.uuid4()
    assert _decide(settings, key, "owner_managed") == 0
    assert _decide(settings, key, "owner_managed") == 0  # never held back


def test_a_new_source_address_is_its_own_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    """Lane C's #1143 review: a stolen key tried from another address is written down too."""
    fake = _FakeValkey()
    monkeypatch.setattr(api_keys, "valkey_client", lambda _settings: fake)
    settings, key = Settings(), uuid.uuid4()
    assert _decide(settings, key, "address_not_allowed", "203.0.113.7") == 0
    assert _decide(settings, key, "address_not_allowed", "203.0.113.7") is None  # the same: held
    assert _decide(settings, key, "address_not_allowed", "198.51.100.9") == 0  # a new one: written
    assert _decide(settings, key, "tenant_ip_not_allowed", "198.51.100.9") == 0
    # Not an address reason: one window for the key, wherever the call came from.
    assert _decide(settings, key, "owner_managed", "203.0.113.7") == 0
    assert _decide(settings, key, "owner_managed", "198.51.100.9") is None
