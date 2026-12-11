"""Walking tenants under a read-only licence (ADR-055, D-201): policies, port, logging. No I/O."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any, TypeVar

import pytest
from structlog.testing import capture_logs

from app.shared import tenants
from app.shared.tenants import (
    Keep,
    PausedCategory,
    ReadOnlyRefused,
    Refuse,
    Skip,
    TenantTurn,
    WriteState,
    each_tenant,
    stale_on_restore,
)

ACTIVE, GRACE, READ_ONLY = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
STATES = {
    ACTIVE: WriteState(writable=True, state="active"),
    GRACE: WriteState(writable=True, state="grace"),
    READ_ONLY: WriteState(writable=False, state="read_only", reason="suspended"),
}
SKIP = Skip(PausedCategory.REPORTS)


@pytest.fixture(autouse=True)
def _world(monkeypatch: pytest.MonkeyPatch) -> None:
    """Three tenants, the fake port, and fresh per-process memories."""

    async def all_tenants(_database: object) -> list[uuid.UUID]:
        return [ACTIVE, GRACE, READ_ONLY]

    async def port(tenant: uuid.UUID, _session: object) -> WriteState:
        return STATES[tenant]

    monkeypatch.setattr(tenants, "tenant_ids", all_tenants)
    monkeypatch.setattr(tenants, "_write_state", [port])
    monkeypatch.setattr(tenants, "_last_seen", {})
    monkeypatch.setattr(tenants, "_warned", set())


T = TypeVar("T")


async def _all(walk: AsyncIterator[T]) -> list[T]:
    return [item async for item in walk]


# A purpose that is no schedule, so each_tenant never checks it against a declared policy.
def _walk(policy: Any, purpose: str = "probe__walk") -> list[Any]:  # noqa: ANN401 - any policy's items
    return asyncio.run(_all(each_tenant(None, purpose=purpose, when_read_only=policy)))  # type: ignore[call-overload]  # no database: tenant_ids is faked


def test_keep_yields_every_tenant_without_asking_the_licence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def never(*_args: object) -> WriteState:
        raise AssertionError

    monkeypatch.setattr(tenants, "_write_state", [never])
    assert _walk(Keep("D-201: intake")) == [ACTIVE, GRACE, READ_ONLY]


def test_skip_yields_writable_tenants_and_grace_still_runs() -> None:
    assert _walk(SKIP) == [ACTIVE, GRACE]


def test_refuse_yields_a_turn_for_every_tenant_with_a_labelled_refusal() -> None:
    turns = _walk(Refuse(PausedCategory.QUEUED_JOBS))
    assert [(t.tenant_id, t.writable) for t in turns] == [
        (ACTIVE, True),
        (GRACE, True),
        (READ_ONLY, False),
    ]
    refused = turns[2].refusal()
    assert isinstance(turns[2], TenantTurn)
    assert isinstance(refused, ReadOnlyRefused)
    assert refused.code == "read_only_mode"
    assert refused.params == {"category": "queued_jobs", "reason": "suspended"}


def test_a_skip_is_logged_once_per_state_change_not_once_per_run() -> None:
    with capture_logs() as logs:
        for _ in range(3):
            _walk(SKIP)
    skipped = [entry for entry in logs if entry["event"] == "read_only_tenant_skipped"]
    assert len(skipped) == 1
    assert skipped[0]["tenant_id"] == str(READ_ONLY)
    assert skipped[0]["category"] == "reports"
    STATES[READ_ONLY] = WriteState(writable=True, state="active")
    try:
        with capture_logs() as logs:
            assert _walk(SKIP) == [ACTIVE, GRACE, READ_ONLY]
            _walk(SKIP)
        assert [e["event"] for e in logs] == ["read_only_tenant_resumed"]
    finally:
        STATES[READ_ONLY] = WriteState(writable=False, state="read_only", reason="suspended")


def test_without_a_port_every_tenant_is_writable_with_one_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tenants, "_write_state", [])
    with capture_logs() as logs:
        assert _walk(SKIP) == [ACTIVE, GRACE, READ_ONLY]
        _walk(SKIP)
    assert [e["event"] for e in logs] == ["read_only_port_missing"]


def test_a_port_without_a_service_counts_as_writable(monkeypatch: pytest.MonkeyPatch) -> None:
    async def no_service(_tenant: uuid.UUID, _session: object) -> None:
        return None

    monkeypatch.setattr(tenants, "_write_state", [no_service])
    with capture_logs() as logs:
        assert _walk(SKIP) == [ACTIVE, GRACE, READ_ONLY]
    assert [e["event"] for e in logs] == ["read_only_state_unknown"]


def test_a_tenant_whose_state_fails_is_left_out_of_this_run_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def flaky(tenant: uuid.UUID, _session: object) -> WriteState:
        if tenant == GRACE:
            raise OSError
        return STATES[tenant]

    monkeypatch.setattr(tenants, "_write_state", [flaky])
    assert _walk(SKIP) == [ACTIVE]
    assert [t.tenant_id for t in _walk(Refuse(PausedCategory.QUEUED_JOBS))] == [ACTIVE, READ_ONLY]


def test_stale_on_restore_uses_the_24_hour_window() -> None:
    now = datetime(2026, 12, 2, 12, tzinfo=UTC)
    assert timedelta(hours=24) == tenants.RESTORE_WINDOW
    assert stale_on_restore(now - timedelta(hours=25), now)
    assert not stale_on_restore(now - timedelta(hours=23), now)


def test_every_category_is_a_lowercase_code() -> None:
    assert [c.value for c in PausedCategory] == [
        "reports",
        "surveys",
        "ai",
        "automations",
        "topology_import",
        "reminders",
        "queued_jobs",
        "sla_actions",
    ]
