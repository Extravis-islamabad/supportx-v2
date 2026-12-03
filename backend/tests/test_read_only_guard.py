"""Every NEW schedule and consumer states what it does for a read-only tenant (ADR-055, D-201).

The trim (the coordinator, 2026-12-02): what existed before D-201 keeps running (Keep) unless a
lane converts it, so those names sit on the allow-lists below, which count as Keep. A schedule or
consumer added after them must pass `when_read_only=` explicitly: Keep("D-201: ...") with a
reason, Skip(PausedCategory...) or, for schedules running queued jobs, Refuse(...). There is no
ratchet: a converted entry may stay listed (it is simply declared now).

How to declare: docs/architecture/entitlements.md.
"""

import ast
import asyncio
import inspect
import re
from types import ModuleType
from typing import Any

import pytest

from app.core.modules import discover_modules
from app.shared.events.consumers import EXISTING_CONSUMER, ConsumerSpec
from app.shared.schedules import EXISTING_SCHEDULE, ScheduleSpec
from app.shared.tenants import (
    Keep,
    PausedCategory,
    ReadOnlyPolicyError,
    Refuse,
    Skip,
    declare,
    each_tenant,
)
from workers.realtime_fanout.runner import consumer_spec as fanout_spec

# Snapshot of main at 0f943f9a3 (2026-12-02): every schedule declared before ADR-055.
EXISTING_SCHEDULES = frozenset(
    {
        "ai__purge_text",
        "ai__reembed",
        "analytics__pdf_heartbeat",
        "analytics__report_schedules",
        "assets__bulk_jobs",
        "assets__imports",
        "assets__notices",
        "assets__overdue_scans",
        "assets__scan_cleanup",
        "assets__valuations",
        "audit__anchor",
        "audit__exports_expire",
        "audit__partitions",
        "audit__restored_expire",
        "audit__retention",
        "audit__seal_sweep",
        "audit__siem_delivery",
        "audit__verify",
        "automation__purge_runs",
        "automation__workflow_jobs",
        "automation__workflow_wake",
        "cmdb__downtime_states",
        "cmdb__imports",
        "cmdb__sync_runs",
        "identity_access__client_addresses",
        "identity_access__expiry_alerts",
        "identity_access__mfa_enforce",
        "identity_access__people_imports",
        "identity_access__person_erasures",
        "identity_access__session_key_announce",
        "identity_access__sign_in_import",
        "identity_access__sign_in_log_purge",
        "identity_access__support_grants",
        "identity_access__verified_domains",
        "integrations__connector_purge",
        "integrations__directory_sync",
        "integrations__ldap_people",
        "integrations__mail_fetch",
        "knowledge__imports",
        "knowledge__review_due",
        "monitoring_integrations__health",
        "monitoring_integrations__problems",
        "notifications__mail_waiting",
        "service_catalog__lifecycle",
        "sla__safety_net",
        "system__files_purge",
        "system__files_scan_sweep",
        "system__files_scanner_check",
        "system__mail_purge",
        "system__mail_retry",
        "work_items__auto_close",
        "work_items__bulk_jobs",
        "work_items__change_reminders",
        "work_items__custom_field_seal",
        "work_items__drafts_purge",
        "work_items__inactive_approvers",
        "work_items__personal_reminders",
        "work_items__repeat_incidents",
        "work_items__request_approval_reminders",
        "work_items__search_text_rebuild",
        "work_items__task_reminders",
        "work_items__view_audit",
    }
)

# The same snapshot for consumers, the realtime fan-out (workers) included.
EXISTING_CONSUMERS = frozenset(
    {
        "ai__knowledge_embeddings",
        "ai__person_erased",
        "ai__record_embeddings",
        "ai__summary_stale",
        "analytics__export",
        "analytics__report_email",
        "analytics__report_schedule",
        "assets__labels",
        "assets__owner_site_changed",
        "assets__raised_from",
        "audit__export",
        "audit__restore",
        "audit__seal",
        "audit__verify_on_demand",
        "automation__triggers",
        "automation__workflow_commands",
        "automation__workflow_events",
        "automation__workflow_functions",
        "automation__workflow_scheduler",
        "automation__workflow_webhooks",
        "cmdb__asset_sync",
        "cmdb__downtimes",
        "identity_access__client_addresses",
        "identity_access__invalidate_authz",
        "identity_access__keycloak_session_end",
        "identity_access__mfa_roles",
        "identity_access__password_policy_apply",
        "identity_access__service_account_handover",
        "identity_access__sign_in_addresses_audit",
        "identity_access__sign_ins_erased",
        "identity_access__verified_domain_sync",
        "integrations__ldap_federation_apply",
        "knowledge__owner_deactivated",
        "licensing__invalidate_cache",
        "notifications__dispatch",
        "notifications__erasure",
        "realtime__fanout",
        "service_catalog__starter",
        "sla__scheduler",
        "system__dev_event_logger",
        "system__file_scan",
        "system__mail_send",
        "work_items__approver_left",
        "work_items__clarification_answers",
        "work_items__drafts_owner_left",
        "work_items__kept_informed",
        "work_items__search_text_rebuild",
        "work_items__survey_sending",
        "work_items__view_audit",
        "work_items__workflow_waits",
    }
)


class _NoRoutes:
    def event_types(self) -> list[str]:
        return []


def _schedules() -> list[ScheduleSpec]:
    return [s for m in discover_modules() for s in m.schedules if isinstance(s, ScheduleSpec)]


def _consumers() -> list[ConsumerSpec]:
    found = [s for m in discover_modules() for s in m.consumers if isinstance(s, ConsumerSpec)]
    return [*found, fanout_spec(_NoRoutes())]  # type: ignore[arg-type]  # only its name and policy


def test_a_new_schedule_declares_its_read_only_policy() -> None:
    undeclared = sorted(
        s.name
        for s in _schedules()
        if s.when_read_only is EXISTING_SCHEDULE and s.name not in EXISTING_SCHEDULES
    )
    assert undeclared == [], (
        "these schedules must pass when_read_only=Keep('D-201: ...'), Skip(...) or Refuse(...) "
        "and walk tenants with app.shared.tenants.each_tenant (ADR-055; "
        "docs/architecture/entitlements.md)"
    )


def test_a_new_consumer_declares_its_read_only_policy() -> None:
    undeclared = sorted(
        c.name
        for c in _consumers()
        if c.when_read_only is EXISTING_CONSUMER and c.name not in EXISTING_CONSUMERS
    )
    assert undeclared == [], (
        "these consumers must pass when_read_only=Keep('D-201: ...') or Skip(...) (ADR-055; "
        "docs/architecture/entitlements.md)"
    )


def _check(policy: Any, *, consumer: bool) -> None:  # noqa: ANN401 - whatever a spec carries
    if isinstance(policy, Keep):
        assert policy.reason.startswith(("D-201", "ADR-055")), policy
    elif isinstance(policy, Skip | Refuse):
        assert isinstance(policy.category, PausedCategory), policy
        assert not (consumer and isinstance(policy, Refuse)), "a consumer can't Refuse"
    else:  # pragma: no cover - the message is the point
        pytest.fail(f"{policy!r} is not Keep, Skip or Refuse")


def test_every_declared_policy_is_valid() -> None:
    for schedule in _schedules():
        _check(schedule.when_read_only, consumer=False)
    for spec in _consumers():
        _check(spec.when_read_only, consumer=True)


def test_the_first_adopter_is_declared() -> None:
    """Monitoring's topology import pauses (the coordinator's ruling, 2026-12-02)."""
    [topology] = [s for s in _schedules() if s.name == "monitoring_integrations__topology"]
    assert topology.when_read_only == Skip(PausedCategory.TOPOLOGY_IMPORT)


def test_a_policy_is_checked_when_it_is_made() -> None:
    with pytest.raises(ReadOnlyPolicyError):
        Keep("because it seemed fine")
    with pytest.raises(ReadOnlyPolicyError):
        Skip("not_a_category")  # type: ignore[arg-type]  # the runtime check is the point
    with pytest.raises(ReadOnlyPolicyError):
        Refuse("imports")  # type: ignore[arg-type]
    coerced = Skip("reports")  # type: ignore[arg-type]  # a code is coerced to the enum
    assert coerced.category is PausedCategory.REPORTS
    assert Keep("D-201: inbound mail is intake").reason.startswith("D-201")


def _walks(module: ModuleType) -> list[ast.Call]:
    """The module's `each_tenant(...)` calls."""
    calls = [n for n in ast.walk(ast.parse(inspect.getsource(module))) if isinstance(n, ast.Call)]
    return [
        c
        for c in calls
        if (isinstance(c.func, ast.Name) and c.func.id == "each_tenant")
        or (isinstance(c.func, ast.Attribute) and c.func.attr == "each_tenant")
    ]


def test_a_declared_schedule_walks_with_its_own_policy() -> None:
    """A declared policy is the one its handler applies (lane C's #692 review).

    For every schedule with a declared policy: its handler's module calls
    `each_tenant(purpose="<the schedule's name>", when_read_only=<the same policy>)` and never
    lists the tenants itself (`tenant_ids` / `audit_tenant_ids()`), which would skip the policy.
    each_tenant also refuses a mismatch at run time (`tenants.declare`).
    """
    problems: list[str] = []
    for schedule in _schedules():
        if schedule.when_read_only is EXISTING_SCHEDULE:
            continue
        module = inspect.getmodule(schedule.handler)
        assert module is not None, schedule.name
        source = inspect.getsource(module)
        if "audit_tenant_ids" in source or re.search(r"\btenant_ids\(", source):
            problems.append(f"{schedule.name}: lists tenants itself in {module.__name__}")
        matched = False
        for call in _walks(module):
            keywords = {k.arg: k.value for k in call.keywords}
            purpose = keywords.get("purpose")
            if not (isinstance(purpose, ast.Constant) and purpose.value == schedule.name):
                continue
            policy = keywords.get("when_read_only")
            assert policy is not None, schedule.name
            # The expression as the module sees it (a constant name, or a Skip(...) call).
            value = eval(compile(ast.Expression(policy), module.__name__, "eval"), vars(module))  # noqa: S307 - our own source
            if value != schedule.when_read_only:
                problems.append(f"{schedule.name}: walks with {value!r}")
            matched = True
        if not matched:
            problems.append(
                f"{schedule.name}: {module.__name__} has no each_tenant(purpose={schedule.name!r})"
            )
    assert problems == [], problems


def test_each_tenant_refuses_a_walk_unlike_its_schedule() -> None:
    """The run-time half: a walk whose policy differs from its schedule's is a programming error."""
    declare("guard__mismatch", Skip(PausedCategory.TOPOLOGY_IMPORT))
    walk = each_tenant(None, purpose="guard__mismatch", when_read_only=Keep("D-201: test"))  # type: ignore[call-overload]  # no database: refused before any use
    with pytest.raises(ReadOnlyPolicyError):
        asyncio.run(anext(walk))
