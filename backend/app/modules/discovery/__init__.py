"""Discovery (architecture.md §6.1): import sources on the shared import core.

WP-065 I1 (ADR-059 on ADR-061): a source says where rows come from (a connector), which target
they go to, how they are matched and mapped, how often it runs, and the service identity its runs
act as. Its runs are the core's runs (`source_id`); discovery keeps no second run model. Gated by
the licence feature `discovery` only (rule f). Connectors arrive with I2 (file drops) and I3 (a
REST pull through app/shared/egress); the reconciliation queue with I4.
"""

from app.core.authorization import PermissionSpec
from app.core.modules import ModuleSpec
from app.modules.discovery.api.routes import router
from app.modules.discovery.events import EVENTS
from app.modules.discovery.service import runs
from app.modules.discovery.service.realtime import ROUTES
from app.modules.discovery.service.sources import FEATURE, MANAGE, VIEW
from app.shared.schedules import ScheduleSpec

runs.register()  # the core reads discovery's kinds through discovery (at import: workers too)

# No role defaults: tenant admins hold both (as every permission); an admin may give `view` to
# asset managers. `manage` steers what a source's identity writes (lane B's I1 condition 2).
module = ModuleSpec(
    name="discovery",
    routers=[router],
    feature=FEATURE.value,
    permissions=(PermissionSpec(VIEW, FEATURE.value), PermissionSpec(MANAGE, FEATURE.value)),
    events=EVENTS,
    realtime=ROUTES,
    schedules=[
        # Every minute: each due source's run is queued; the core's worker reads it.
        ScheduleSpec(
            "discovery__import_sources",
            60,
            runs.source_schedule,
            when_read_only=runs.WHEN_READ_ONLY,
        ),
    ],
)

__all__ = ["module"]
