"""The stored decision in an API process (WP-013 S2b-3; lane C, the coordinator's tests (a), (b)).

- One read at most every 30 s, shared by concurrent requests.
- (a) The worker stores read-only: within the refresh window the provider refuses writes, with
  no restart; a later "active" decision lifts it the same way.
- (b) The shipped entitlement cache TTL stays at or under 300 s (a lost event's bound).
"""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.core.config import Settings
from app.modules.licensing.domain.entitlement import EntitlementState, StateReason
from app.modules.licensing.domain.stored_decision import REFRESH, STATE_MISSING
from app.modules.licensing.infra import installation, licence_state
from app.modules.licensing.infra.installation import InstallationRecord
from app.modules.licensing.infra.licence_state import LicenceState
from app.modules.licensing.infra.stored_binding import StoredBinding

T0 = datetime(2027, 2, 1, 9, 0, tzinfo=UTC)
RECORD = InstallationRecord(uuid.uuid4(), b"\x01" * 32, None, None, "h:" + "ab" * 32)


class FakeDatabase:
    def __init__(self) -> None:
        self.reads = 0
        self.fail = False

    def platform_session(self) -> Any:  # noqa: ANN401 - an async context manager
        database = self

        class Session:
            async def __aenter__(self) -> None:
                database.reads += 1
                if database.fail:
                    msg = "connection refused"
                    raise ConnectionError(msg)

            async def __aexit__(self, *exc: object) -> None:
                return None

        return Session()


@pytest.fixture
def stored(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    state: dict[str, Any] = {"record": RECORD, "state": None}

    async def read_record(_s: object) -> InstallationRecord | None:
        found: InstallationRecord | None = state["record"]
        return found

    async def read_state(_s: object) -> LicenceState | None:
        found: LicenceState | None = state["state"]
        return found

    monkeypatch.setattr(installation, "read", read_record)
    monkeypatch.setattr(licence_state, "read", read_state)
    return state


def _decision(value: str, reasons: tuple[str, ...], at: datetime) -> LicenceState:
    return LicenceState(last_state=value, last_reasons=reasons, decided_at=at)


async def test_one_read_at_most_every_30_seconds_shared_by_concurrent_requests(
    stored: dict[str, Any],
) -> None:
    stored["state"] = _decision("active", (), T0)
    database = FakeDatabase()
    binding = StoredBinding(database)  # type: ignore[arg-type]  # the session surface, faked
    await asyncio.gather(*(binding.current(T0) for _ in range(10)))
    assert database.reads == 1
    await binding.current(T0 + REFRESH - timedelta(seconds=1))
    assert database.reads == 1
    await binding.current(T0 + REFRESH)
    assert database.reads == 2


async def test_a_stored_read_only_decision_reaches_the_api_within_its_window(
    stored: dict[str, Any],
) -> None:
    """(a): no restart, no cache: the next read after the window applies the worker's verdict."""
    stored["state"] = _decision("active", (), T0)
    binding = StoredBinding(FakeDatabase())  # type: ignore[arg-type]  # faked
    assert (await binding.current(T0)).applied.nothing
    stored["state"] = _decision("read_only", ("key_mismatch",), T0 + timedelta(seconds=5))
    within = await binding.current(T0 + REFRESH)
    assert (within.applied.read_only, within.applied.reasons) == (True, ("key_mismatch",))
    stored["state"] = _decision("active", (), T0 + timedelta(minutes=2))
    lifted = await binding.current(T0 + REFRESH * 5)
    assert lifted.applied.nothing


async def test_a_deleted_row_is_read_only_and_a_failed_read_keeps_the_last_state(
    stored: dict[str, Any],
) -> None:
    database = FakeDatabase()
    binding = StoredBinding(database)  # type: ignore[arg-type]  # faked
    stored["state"] = None  # the row was deleted after activation
    missing = await binding.current(T0)
    assert (missing.applied.read_only, missing.applied.reasons) == (True, (STATE_MISSING,))
    database.fail = True
    kept = await binding.current(T0 + REFRESH)
    assert kept.applied == missing.applied  # never a flip to active because the database blinked


async def test_a_cold_start_that_cannot_read_is_grace_never_active(
    stored: dict[str, Any],
) -> None:
    del stored
    database = FakeDatabase()
    database.fail = True
    cold = await StoredBinding(database).current(T0)  # type: ignore[arg-type]  # faked
    assert (cold.applied.read_only, cold.applied.degraded_since) == (False, T0)


async def test_the_provider_refuses_writes_when_the_worker_stored_read_only(
    stored: dict[str, Any],
) -> None:
    """(a) end to end through the provider: Entitlement.status says read-only, licence_binding."""
    from app.modules.licensing.domain.licence import parse_licence  # noqa: PLC0415 - test only
    from app.modules.licensing.infra.providers import (  # noqa: PLC0415 - test only
        LicenceFileProvider,
        NoInstallationCheck,
    )

    raw = (
        b'{"licence_id": "LIC-1", "customer": "Acme", "edition": "professional",'
        b' "issued_at": "2027-01-01", "expires_at": "2028-01-01",'
        b' "maintenance_until": "2028-01-01", "grace_days": 14}'
    )

    class Verifier:
        def verify(self, data: bytes) -> bytes:
            return data

    class Provider(LicenceFileProvider):
        def _read(self) -> Any:  # noqa: ANN401 - the parsed licence document
            return parse_licence(raw)

    stored["state"] = _decision("read_only", ("cluster_changed",), T0)
    clock = [T0]
    provider = Provider(
        __import__("pathlib").Path("/unused"),
        verifier=Verifier(),
        installation=NoInstallationCheck(),
        clock=lambda: clock[0],
        binding=StoredBinding(FakeDatabase()),  # type: ignore[arg-type]  # faked
    )
    status = (await provider.load(uuid.uuid4())).status(T0)
    assert (status.state, status.reason) == (
        EntitlementState.READ_ONLY,
        StateReason.LICENCE_BINDING,
    )


def test_the_shipped_entitlement_cache_ttl_bounds_a_lost_event() -> None:
    """(b): a lost invalidation can't leave writes open for long (the coordinator, 12-11)."""
    default = Settings.model_fields["entitlement_cache_ttl_seconds"].default
    assert 0 < default <= 300
    values = __import__("pathlib").Path(__file__).resolve().parents[5] / "deploy" / "helm"
    for path in values.glob("supportx/values*.yaml"):
        text = path.read_text(encoding="utf-8")
        for line in text.splitlines():
            if "entitlementCacheTtlSeconds" in line or "ENTITLEMENT_CACHE_TTL" in line:
                number = int("".join(ch for ch in line.split(":", 1)[1] if ch.isdigit()) or "0")
                assert number <= 300, path.name
