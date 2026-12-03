"""The workflow waker's activities (WP-048b S1): each is one tenant transaction.

The Temporal workflow (`app.modules.automation.infra.temporal`) names them; they call the
automation runtime, which applies only what is new, so a repeated wake changes nothing.

Read-only licences (ADR-055 §4, D-201): workflows that change records pause. For a read-only
tenant `fire` runs nothing and answers False, and `next_wake` answers "ask again in 15 minutes"
for an instance waiting on a timer, so the waker neither fires nor spins. On restore the next
wake runs the timer as normal.
"""

import uuid

from temporalio import activity

from app.core.database import Database
from app.core.tenancy import TenantContext
from app.modules.automation.domain.interpreter import InstanceStatus, TimerFired
from app.modules.automation.infra.models import WorkflowInstance
from app.modules.automation.infra.temporal import WF_FIRE, WF_NEXT_WAKE, InstanceRef
from app.modules.automation.service import workflow_runtime
from app.shared.tenants import PausedCategory, Skip
from workers.read_only import guarded, recheck_at

PURPOSE = "automation__workflow_wake"
WHEN_READ_ONLY = Skip(PausedCategory.AUTOMATIONS)


def _tenant(ref: InstanceRef) -> uuid.UUID:
    return uuid.UUID(ref.tenant_id)


class WorkflowActivities:
    """The waker's two activities, each one tenant transaction."""

    def __init__(self, database: Database) -> None:
        """Bound to the worker's database."""
        self.database = database

    async def _wake_at(self, ref: InstanceRef) -> str | None:
        context = TenantContext(uuid.UUID(ref.tenant_id))
        async with self.database.tenant_session(context) as session:
            found = await session.get(WorkflowInstance, uuid.UUID(ref.instance_id))
            if found is None or found.status != InstanceStatus.WAITING.value:
                return None
            return found.wake_at.isoformat() if found.wake_at is not None else None

    async def _paused_wake(self, ref: InstanceRef) -> str | None:
        """Read-only: still None with no timer; else 15 minutes from now (no hot loop)."""
        return None if await self._wake_at(ref) is None else recheck_at()

    async def _not_fired(self, _ref: InstanceRef) -> bool:
        return False

    @activity.defn(name=WF_NEXT_WAKE)
    @guarded(WHEN_READ_ONLY, purpose=PURPOSE, tenant_of=_tenant, when_skipped=_paused_wake)
    async def next_wake(self, ref: InstanceRef) -> str | None:
        """The instance's next wake time, ISO 8601 (None: no timer to wait for)."""
        return await self._wake_at(ref)

    @activity.defn(name=WF_FIRE)
    @guarded(WHEN_READ_ONLY, purpose=PURPOSE, tenant_of=_tenant, when_skipped=_not_fired)
    async def fire(self, ref: InstanceRef) -> bool:
        """Run the instance with a timer event; whether it was still live."""
        context = TenantContext(uuid.UUID(ref.tenant_id))
        async with self.database.tenant_session(context) as session:
            ran = await workflow_runtime.run(session, uuid.UUID(ref.instance_id), TimerFired())
        return ran is not None
