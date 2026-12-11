"""Temporal activities and read-only licences (ADR-055 §4, D-201).

    @activity.defn(name=WF_FIRE)
    @guarded(WHEN_READ_ONLY, purpose="automation__workflow_wake", tenant_of=_tenant,
             when_skipped=_not_fired)
    async def fire(self, ref: InstanceRef) -> bool: ...

`guarded` asks the tenant's write state (app/shared/tenants.py) before the activity runs. With
`Keep` it returns the activity unchanged. With `Skip`, a read-only tenant's call returns
`when_skipped(self, arg)` instead: a normal result the workflow already understands, so nothing
fails and nothing retries in a storm. The workflow code is untouched (no `workflow.patched`).

Used by the workflow timers only (the trim): SLA timers keep running (D-201 keeps SLA
measuring and its notifications; its actions are gated inside the SLA module).
"""

import functools
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import TypeVar

from app.core.logging import get_logger
from app.shared.tenants import Keep, Skip, write_state

log = get_logger(__name__)

# How long a paused workflow waits before asking again: no hot loop, at most this late on restore.
PAUSED_RECHECK = timedelta(minutes=15)


def recheck_at(now: datetime | None = None) -> str:
    """The wake time a paused workflow is given (ISO 8601): now + PAUSED_RECHECK."""
    return ((now or datetime.now(UTC)) + PAUSED_RECHECK).isoformat()


S = TypeVar("S")
A = TypeVar("A")
R = TypeVar("R")


def guarded(
    policy: Keep | Skip,
    *,
    purpose: str,
    tenant_of: Callable[[A], uuid.UUID],
    when_skipped: Callable[[S, A], Awaitable[R]],
) -> Callable[[Callable[[S, A], Awaitable[R]]], Callable[[S, A], Awaitable[R]]]:
    """Wrap a one-argument activity method: Skip runs `when_skipped` for a read-only tenant."""

    def wrap(activity: Callable[[S, A], Awaitable[R]]) -> Callable[[S, A], Awaitable[R]]:
        if isinstance(policy, Keep):
            return activity

        @functools.wraps(activity)  # keeps the name and annotations Temporal reads
        async def run(self: S, arg: A) -> R:
            tenant = tenant_of(arg)
            state = await write_state(tenant)
            if not state.writable:
                log.debug("read_only_activity_skipped", purpose=purpose, tenant_id=str(tenant))
                return await when_skipped(self, arg)
            return await activity(self, arg)

        return run

    return wrap
