"""Monitoring integrations (WP-053 S6; ADR-017, D-001): reading MonetX, never monitoring.

SupportX does no polling and no alert correlation. Through this module only, it reads health,
problems and topology from MonetX (GET only, through `app/shared/egress`) to show live health on
CIs and impact maps and to keep the CMDB's monitored devices and links current.

Public interface for other modules (WP-053 S7a):
- `problem_kind_label(code, language)`: a problem kind's label (an unknown code reads `other`),
  for work items' empty-title fallback (lane A's #647, rule e);
- `register_incident_entry`: wires work items' entry point (#647) once it is on main; until then
  no incident is ever made and the problem paths refuse `monitoring_incidents_not_available`.
"""

from fastapi import FastAPI

from app.core.authorization import PermissionSpec
from app.core.modules import ModuleSpec
from app.modules import integrations, work_items
from app.modules.monitoring_integrations.api.problem_routes import ROUTERS as PROBLEM_ROUTERS
from app.modules.monitoring_integrations.api.routes import ROUTERS
from app.modules.monitoring_integrations.domain.problems import ProblemKind
from app.modules.monitoring_integrations.events import EVENTS
from app.modules.monitoring_integrations.service import catalogue
from app.modules.monitoring_integrations.service.connections import FEATURE, MANAGE
from app.modules.monitoring_integrations.service.health import ensure_cache, refresh_schedule
from app.modules.monitoring_integrations.service.incident_adapter import (
    register as register_incident_entry_adapter,
)
from app.modules.monitoring_integrations.service.incident_port import (
    IncidentEntry,
    IncidentRef,
    IncidentRefused,
    NewIncident,
    clear_incident_entry,
    register_incident_entry,
)
from app.modules.monitoring_integrations.service.problems import (
    CATCH_UP_EVERY,
    ensure_replay,
    problems_schedule,
)
from app.modules.monitoring_integrations.service.realtime import ROUTES
from app.modules.monitoring_integrations.service.topology import (
    WHEN_READ_ONLY as TOPOLOGY_WHEN_READ_ONLY,
)
from app.modules.monitoring_integrations.service.topology import topology_schedule
from app.shared.connectors.ports import ConnectorCategory
from app.shared.labels import plain_label
from app.shared.schedules import ScheduleSpec
from app.shared.tenants import Keep

catalogue.register()  # MonetX in the integrations catalogue (a `monitoring` kind)
# Monitoring connectors are set up through this module's own right, not integrations' (the
# coordinator's Q2 ruling, 2026-11-25; integrations' override map, lane A's WP-055).
integrations.register_set_up_permission(ConnectorCategory.MONITORING, MANAGE)


def problem_kind_label(code: str, language: str) -> str:
    """A problem kind's label in `language`; an unknown code reads as `other`, never raw."""
    kind = code if code in {k.value for k in ProblemKind} else ProblemKind.OTHER.value
    return plain_label(f"monitoring.problem_kind.{kind}", language)


# Work items' empty-title fallback names the kind by our label (lane A's #647).
work_items.register_problem_kind_labels(problem_kind_label)


async def _startup(app: FastAPI) -> None:
    ensure_cache(app.state.settings)
    ensure_replay(app.state.settings)
    # The incident port's real entry point: work items' public API (#647). Tests that register
    # a stand-in replace it; with nothing registered every path refuses (`NOT_AVAILABLE`).
    register_incident_entry_adapter()


module = ModuleSpec(
    name="monitoring_integrations",
    routers=[*ROUTERS, *PROBLEM_ROUTERS],
    feature=FEATURE.value,
    # Health stays open without the feature: it answers `unmonitored` and never asks MonetX
    # (the service checks `has_feature`), so CI pages need no licence branch. The problem
    # webhook is public and checks the licence itself once its tenant is known (S7a).
    # Links (REQ-INT-047) likewise: no licence answers no links, checked in the service.
    router_features=[FEATURE.value, None, None, FEATURE.value, None],
    # Tenant admins hold every permission, as for integrations.manage (the coordinator's Q2).
    permissions=(PermissionSpec(MANAGE),),
    schedules=[
        # Every minute: each connection's hourly import, or its "run now".
        ScheduleSpec(
            "monitoring_integrations__topology",
            60,
            topology_schedule,
            when_read_only=TOPOLOGY_WHEN_READ_ONLY,
        ),
        # Every 15 s: the watched CIs' health, so a change reaches open screens live.
        ScheduleSpec(
            "monitoring_integrations__health",
            15,
            refresh_schedule,
            # D-201: a read of MonetX for open screens; nothing of the tenant's is written.
            when_read_only=Keep("D-201: viewing stays live"),
        ),
        # Every 5 minutes: each connection's problem catch-up (S7a, as approved and documented).
        ScheduleSpec(
            "monitoring_integrations__problems",
            CATCH_UP_EVERY.total_seconds(),
            problems_schedule,
            # D-201: MonetX problems become incidents, which is intake, and intake keeps running.
            when_read_only=Keep("D-201: intake keeps running"),
        ),
    ],
    on_startup=[_startup],
    events=EVENTS,
    realtime=ROUTES,
)

__all__ = [
    "IncidentEntry",
    "IncidentRef",
    "IncidentRefused",
    "NewIncident",
    "clear_incident_entry",
    "module",
    "problem_kind_label",
    "register_incident_entry",
]
