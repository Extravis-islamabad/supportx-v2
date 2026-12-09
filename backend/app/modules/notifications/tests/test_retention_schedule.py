"""One tenant's failing purge never stops the others' (WP-056 S2a, lane B's #841 review)."""

import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

import pytest

from app.modules.notifications.service import retention


async def test_a_failing_tenant_is_logged_and_the_next_one_still_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first, second = uuid.uuid4(), uuid.uuid4()
    ran: list[uuid.UUID] = []

    async def tenants(*_: Any, **__: Any) -> AsyncIterator[uuid.UUID]:  # noqa: ANN401 - each_tenant's
        for tenant in (first, second):
            yield tenant

    async def purge(_: Any, tenant: uuid.UUID, __: datetime) -> tuple[int, int]:  # noqa: ANN401
        ran.append(tenant)
        if tenant == first:
            msg = "boom"
            raise RuntimeError(msg)
        return (0, 0)

    monkeypatch.setattr(retention, "each_tenant", tenants)
    monkeypatch.setattr(retention, "purge_tenant", purge)
    await retention.retention_schedule(object(), object())  # type: ignore[arg-type]  # unused here
    assert ran == [first, second]
