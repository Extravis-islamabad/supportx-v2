"""Service catalog module (WP-030 s1, WP-031 s1; architecture.md §6.1, §2.15).

The items people request: their form questions, approval, fulfilment plan, priority, SLA and
group (REQ-SR-001: every service request has an item), in a tree of categories, with a life
(draft, published, retired, planned), search and a starter catalog for new tenants (D-138).
Licensed with `service_request` (Essentials, catalog basics, D-133); the advanced parts need
`catalog` (Professional).

Public interface for other modules: `approver_reach` (who live items could ask to approve,
the portal's Approvals entry), `item_decides` (an existing request's item, for the
approval engine), `requester_question_keys` (the answers a requester may see,
WP-047a), `request_item` (what an item decides for a new service request, with its
form's answers checked), `RequestItem`, `PlanStep`, `rules_of`, `catalog_settings` (the tenant's
catalog settings), `REQUESTER_GROUPS` (what an automatic approval rule may read beyond the
form, WP-047a S2b), and the ports `register_item_usage` / `register_template_check` (work_items
answers them: it depends on the catalog, so the catalog cannot ask it directly).
"""

from app.core.authorization import PermissionSpec
from app.core.modules import ModuleSpec
from app.modules.service_catalog.api.routes import router
from app.modules.service_catalog.domain.items import ESTIMATED_COST, REQUESTER_GROUPS, ApproverKind
from app.modules.service_catalog.domain.pricing import ChargeTo, PricePeriod
from app.modules.service_catalog.domain.pricing import estimate as estimate_cost
from app.modules.service_catalog.events import EVENTS
from app.modules.service_catalog.infra import models  # noqa: F401 - registers the tables
from app.modules.service_catalog.service import person_data, report_names
from app.modules.service_catalog.service.approver_reach import ApproverReach, approver_reach
from app.modules.service_catalog.service.catalog import (
    MANAGE,
    AgainForm,
    ApproverSpec,
    PlanStep,
    RequestItem,
    StageSpec,
    again_form,
    approver_question_keys,
    item_decides,
    item_decides_with,
    item_requestable,
    link_only_allowed,
    request_item,
    requester_question_keys,
    requester_questions,
    rules_of,
    templated_subject,
)
from app.modules.service_catalog.service.item_faces import ItemFace, item_faces
from app.modules.service_catalog.service.ports import (
    register_item_usage,
    register_request_counts,
    register_template_check,
    register_workflow_check,
)
from app.modules.service_catalog.service.realtime import ROUTES
from app.modules.service_catalog.service.schedule import SCHEDULE_EVERY, run_schedule
from app.modules.service_catalog.service.schedule import WHEN_READ_ONLY as LIFECYCLE_READ_ONLY
from app.modules.service_catalog.service.settings import read as catalog_settings
from app.modules.service_catalog.service.starter import on_tenant_provisioned
from app.shared.events import ConsumerSpec
from app.shared.schedules import ScheduleSpec
from app.shared.tenants import Keep

FEATURE = "service_request"

# Admins hold it (every permission); a catalog manager role can be made from it.
PERMISSIONS = (PermissionSpec(MANAGE, FEATURE),)

# ADR-052 (lane B's readiness check): the items' set-up no longer names an erased person.
person_data.register()

module = ModuleSpec(
    name="service_catalog",
    routers=[router],
    events=EVENTS,
    consumers=[
        ConsumerSpec(
            name="service_catalog__starter",
            event_types=("organization.tenant.provisioned",),
            handler=on_tenant_provisioned,
            when_read_only=Keep("D-201: provisioning a new tenant"),
        )
    ],
    schedules=[
        ScheduleSpec(
            "service_catalog__lifecycle",
            SCHEDULE_EVERY,
            run_schedule,
            when_read_only=LIFECYCLE_READ_ONLY,
        )
    ],
    feature=FEATURE,
    permissions=PERMISSIONS,
    realtime=ROUTES,
)

__all__ = [
    "ESTIMATED_COST",
    "REQUESTER_GROUPS",
    "AgainForm",
    "ApproverKind",
    "ApproverReach",
    "ApproverSpec",
    "ChargeTo",
    "ItemFace",
    "PlanStep",
    "PricePeriod",
    "RequestItem",
    "StageSpec",
    "again_form",
    "approver_question_keys",
    "approver_reach",
    "catalog_settings",
    "estimate_cost",
    "item_decides",
    "item_decides_with",
    "item_faces",
    "item_requestable",
    "link_only_allowed",
    "module",
    "register_item_usage",
    "register_request_counts",
    "register_template_check",
    "register_workflow_check",
    "request_item",
    "requester_question_keys",
    "requester_questions",
    "rules_of",
    "templated_subject",
]

report_names.register()  # WP-047b S1: item names in report files (charge-back)
