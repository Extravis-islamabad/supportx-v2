"""Make one tenant read-only for a DB test (ADR-055), leaving every other tenant as it is.

Patches the installed entitlement service's `writable_state`, which background work asks (through
`licensing.may_write` and the port in app/shared/tenants.py). The HTTP gate reads the entitlement
itself and is untouched, so a test can still set things up through the API first.
"""

import uuid

import pytest

from app.modules.licensing import EntitlementService, EntitlementState, Status
from app.modules.licensing.domain.entitlement import StateReason


def make_read_only(
    monkeypatch: pytest.MonkeyPatch,
    service: EntitlementService,
    tenant: uuid.UUID,
    state: EntitlementState = EntitlementState.READ_ONLY,
) -> None:
    """`tenant` answers `state` (suspended) from now until the test's monkeypatch undoes it."""
    real = service.writable_state

    async def writable_state(asked: uuid.UUID, session: object = None) -> Status:
        if asked == tenant:
            reason = None if state is EntitlementState.GRACE else StateReason.SUSPENDED
            return Status(state, reason)
        return await real(asked, session)  # type: ignore[arg-type]  # the real session type

    monkeypatch.setattr(service, "writable_state", writable_state)
